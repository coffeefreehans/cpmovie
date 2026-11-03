import os
import sys
import time
import threading
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from typing import List, Dict, Optional, Callable

# 全局高并发长连接池 Session (彻底避免 TCP 频繁握手与 Windows TIME_WAIT 端口枯竭卡顿)
_DOWNLOAD_SESSION = None

def get_download_session() -> requests.Session:
    global _DOWNLOAD_SESSION
    if _DOWNLOAD_SESSION is None:
        _DOWNLOAD_SESSION = requests.Session()
        adapter = HTTPAdapter(
            pool_connections=30,
            pool_maxsize=30,
            max_retries=Retry(total=2, backoff_factor=0.2, status_forcelist=[500, 502, 503, 504])
        )
        _DOWNLOAD_SESSION.mount("https://", adapter)
        _DOWNLOAD_SESSION.mount("http://", adapter)
    return _DOWNLOAD_SESSION

def is_valid_playable_mp4(file_path: str) -> bool:
    """验证文件是否存在且为已完成解密的标准无损坏 MP4 文件"""
    if not os.path.exists(file_path):
        return False
    if os.path.getsize(file_path) < 1024 * 100:
        return False
    try:
        with open(file_path, "rb") as f:
            header = f.read(65536)
        if b"encv" in header or b"sinf" in header:
            return False
        return True
    except Exception:
        return False

class DownloadTask:
    def __init__(self, task_id: str, series_id: str, series_title: str, ep_index: int, vid: str, save_path: str):
        self.task_id = task_id
        self.series_id = series_id
        self.series_title = series_title
        self.ep_index = ep_index
        self.vid = vid
        self.save_path = save_path
        
        self.url = ""
        self.spade_a = ""  # CENC DRM 加密标识
        self.status = "waiting" # waiting, downloading, completed, failed, paused
        self.total_bytes = 0
        self.downloaded_bytes = 0
        self.speed = 0.0 # bytes/sec
        self.progress = 0.0 # 0.0 ~ 1.0
        self.error_msg = ""
        self.cancel_requested = False

    def to_dict(self) -> Dict:
        return {
            "task_id": self.task_id,
            "series_id": self.series_id,
            "series_title": self.series_title,
            "ep_index": self.ep_index,
            "vid": self.vid,
            "save_path": self.save_path,
            "status": self.status,
            "total_bytes": self.total_bytes,
            "downloaded_bytes": self.downloaded_bytes,
            "speed": self.speed,
            "progress": self.progress,
            "error_msg": self.error_msg
        }

class DownloadManager:
    """
    工业级多任务并发短剧下载调度中心：
    - 多线程并发池 (1~10 线程动态无感热切换)
    - 共享长连接池与零握手延迟加速
    - 内存平滑速度与进度计算 (不轰炸 Tkinter 事件总线，消除界面微卡死)
    - 临时文件 (.tmp) 写入与原子重命名防残缺机制
    - 暂停 / 继续 / 一键重试失败
    - 磁盘反向扫描补登，避免重复下载
    """

    def __init__(self, max_concurrency: int = 3):
        self.max_concurrency = max_concurrency
        self.tasks: Dict[str, DownloadTask] = {}
        self.lock = threading.Lock()
        self.active_workers: Dict[str, threading.Thread] = {}
        self.is_running = True
        self.on_task_updated: Optional[Callable[[DownloadTask], None]] = None
        self.on_stats_updated: Optional[Callable[[Dict], None]] = None

        # 启动常驻后台调度循环
        self.dispatcher_thread = threading.Thread(target=self._dispatcher_loop, daemon=True)
        self.dispatcher_thread.start()

    def set_max_concurrency(self, n: int):
        """动态热调整最大并发数 (1~15)"""
        with self.lock:
            self.max_concurrency = max(1, min(15, int(n)))

    def get_active_tasks(self) -> List[DownloadTask]:
        """获取当前正在活跃下载中的任务（数量 <= max_concurrency），供 UI 毫秒级刷新"""
        with self.lock:
            active_ids = list(self.active_workers.keys())
            return [self.tasks[tid] for tid in active_ids if tid in self.tasks]

    def _notify_listeners(self):
        """兼容 UI 调用的通知触发器"""
        pass

    def add_task(self, series_id: str, series_title: str, ep_index: int, vid: str, save_dir: str, notify: bool = True) -> str:
        from engine.hongguo_api import clean_title
        series_title = clean_title(series_title)
        save_dir = os.path.normpath(save_dir)
        parent_d, folder_name = os.path.split(save_dir)
        if folder_name:
            folder_name = clean_title(folder_name)
            save_dir = os.path.join(parent_d, folder_name)
        os.makedirs(save_dir, exist_ok=True)
        task_id = f"{series_id}_{ep_index:03d}_{vid}"
        filename = f"ep{ep_index:02d}.mp4"
        save_path = os.path.join(save_dir, filename)

        with self.lock:
            # 只有当本地文件存在且为已解密的标准播放文件时，才标记为已完成
            if is_valid_playable_mp4(save_path):
                task = DownloadTask(task_id, series_id, series_title, ep_index, vid, save_path)
                task.status = "completed"
                task.total_bytes = os.path.getsize(save_path)
                task.downloaded_bytes = task.total_bytes
                task.progress = 1.0
                self.tasks[task_id] = task
                if notify:
                    self._notify_update(task)
                return task_id
            elif os.path.exists(save_path):
                # 本地存在残缺或未解密的旧文件，安全清除以备重新全新下载
                try:
                    os.remove(save_path)
                except Exception:
                    pass

            if task_id in self.tasks:
                existing = self.tasks[task_id]
                if existing.status in ("failed", "paused"):
                    existing.status = "waiting"
                    existing.error_msg = ""
                    existing.cancel_requested = False
                    if notify:
                        self._notify_update(existing)
                return task_id

            task = DownloadTask(task_id, series_id, series_title, ep_index, vid, save_path)
            self.tasks[task_id] = task

        if notify:
            self._notify_update(task)
        return task_id

    def add_batch(self, series_id: str, series_title: str, vids: List[str], save_dir: str, start_ep: int = 1) -> List[str]:
        os.makedirs(save_dir, exist_ok=True)
        added_ids = []
        for i, vid in enumerate(vids):
            ep_idx = start_ep + i
            tid = self.add_task(series_id, series_title, ep_idx, vid, save_dir, notify=False)
            added_ids.append(tid)
        return added_ids

    def start_all(self):
        with self.lock:
            for task in self.tasks.values():
                if task.status in ["paused", "failed"]:
                    task.status = "waiting"
                    task.cancel_requested = False
                    task.error_msg = ""
                    self._notify_update(task)

    def start(self):
        """兼容调度器启动与重试激活"""
        self.start_all()

    def shutdown(self):
        self.pause_all()

    def pause_all(self):
        with self.lock:
            for task in self.tasks.values():
                if task.status in ["waiting", "downloading"]:
                    task.status = "paused"
                    task.cancel_requested = True
                    task.speed = 0.0
                    self._notify_update(task)

    def retry_series_failed(self, series_title: str):
        with self.lock:
            for task in self.tasks.values():
                if task.series_title == series_title and task.status in ['failed', 'paused']:
                    task.status = 'waiting'
                    task.error_msg = ''
                    task.url = ''
                    task.cancel_requested = False
                    self._notify_update(task)

    def retry_failed(self, force_all: bool = True):
        with self.lock:
            for task in self.tasks.values():
                if task.status == "failed":
                    task.status = "waiting"
                    task.error_msg = ""
                    task.url = ""
                    task.cancel_requested = False
                    self._notify_update(task)

    def pause_task(self, task_id: str):
        with self.lock:
            task = self.tasks.get(task_id)
            if task and task.status in ["waiting", "downloading"]:
                task.status = "paused"
                task.cancel_requested = True
                task.speed = 0.0
                self._notify_update(task)

    def resume_task(self, task_id: str):
        with self.lock:
            task = self.tasks.get(task_id)
            if task and task.status in ["paused", "failed"]:
                task.status = "waiting"
                task.cancel_requested = False
                task.error_msg = ""
                task.url = ""
                self._notify_update(task)

    def retry_task(self, task_id: str):
        """无论当前是失败、已完成、已暂停还是下载中，强制重置并重新调度下载该集"""
        with self.lock:
            task = self.tasks.get(task_id)
            if not task:
                return
            task.cancel_requested = True
            if os.path.exists(task.save_path):
                try:
                    os.remove(task.save_path)
                except Exception:
                    pass
            tmp_f = task.save_path + ".tmp"
            if os.path.exists(tmp_f):
                try:
                    os.remove(tmp_f)
                except Exception:
                    pass
            task.status = "waiting"
            task.cancel_requested = False
            task.error_msg = ""
            task.url = ""
            task.spade_a = ""
            task.progress = 0.0
            task.downloaded_bytes = 0
            task.speed = 0.0
            self._notify_update(task)

    def pause_series(self, series_title: str):
        """一键暂停某部短剧的所有未完成任务"""
        with self.lock:
            for task in self.tasks.values():
                if task.series_title == series_title and task.status in ["waiting", "downloading"]:
                    task.status = "paused"
                    task.cancel_requested = True
                    task.speed = 0.0
                    self._notify_update(task)

    def resume_series(self, series_title: str):
        """一键继续/开始某部短剧的所有暂停或失败任务"""
        with self.lock:
            for task in self.tasks.values():
                if task.series_title == series_title and task.status in ["paused", "failed"]:
                    task.status = "waiting"
                    task.cancel_requested = False
                    task.error_msg = ""
                    self._notify_update(task)

    def delete_task(self, task_id: str, delete_file: bool = False):
        with self.lock:
            task = self.tasks.get(task_id)
            if not task:
                return
            task.cancel_requested = True
            if delete_file:
                if os.path.exists(task.save_path):
                    try:
                        os.remove(task.save_path)
                    except Exception:
                        pass
                tmp_file = task.save_path + ".tmp"
                if os.path.exists(tmp_file):
                    try:
                        os.remove(tmp_file)
                    except Exception:
                        pass
            del self.tasks[task_id]

    def clear_completed(self):
        with self.lock:
            to_del = [tid for tid, t in self.tasks.items() if t.status == "completed"]
            for tid in to_del:
                del self.tasks[tid]

    def clear_failed(self):
        with self.lock:
            to_del = [tid for tid, t in self.tasks.items() if t.status == "failed"]
            for tid in to_del:
                del self.tasks[tid]

    def clear_all(self):
        with self.lock:
            for t in self.tasks.values():
                t.cancel_requested = True
            self.tasks.clear()

    def get_stats(self) -> Dict:
        with self.lock:
            total = len(self.tasks)
            downloading = sum(1 for t in self.tasks.values() if t.status == "downloading")
            waiting = sum(1 for t in self.tasks.values() if t.status == "waiting")
            completed = sum(1 for t in self.tasks.values() if t.status == "completed")
            failed = sum(1 for t in self.tasks.values() if t.status == "failed")
            paused = sum(1 for t in self.tasks.values() if t.status == "paused")
            total_speed = sum(t.speed for t in self.tasks.values() if t.status == "downloading")

            return {
                "total": total,
                "downloading": downloading,
                "waiting": waiting,
                "completed": completed,
                "failed": failed,
                "paused": paused,
                "total_speed": total_speed
            }

    def get_tasks_list(self) -> List[DownloadTask]:
        with self.lock:
            ts = list(self.tasks.values())
            ts.sort(key=lambda t: (t.series_title, t.ep_index))
            return ts

    def get_completed_files(self, series_id: Optional[str] = None) -> List[str]:
        with self.lock:
            files = []
            for t in self.tasks.values():
                if t.status == "completed" and os.path.exists(t.save_path):
                    if series_id is None or t.series_id == series_id:
                        files.append(t.save_path)
            files.sort()
            return files

    def _notify_update(self, task: DownloadTask):
        """只在任务状态改变 (等待->下载中->完成/失败/暂停) 时向 UI 投递局部刷新，消除高频重绘卡顿"""
        if self.on_task_updated:
            try:
                self.on_task_updated(task)
            except Exception:
                pass

    def _dispatcher_loop(self):
        while self.is_running:
            time.sleep(0.25)
            tasks_to_start = []
            with self.lock:
                current_active = len(self.active_workers)
                slots_available = self.max_concurrency - current_active
                if slots_available > 0:
                    for task in self.tasks.values():
                        if task.status == "waiting" and task.task_id not in self.active_workers:
                            task.status = "downloading"
                            task.cancel_requested = False
                            # 预先占位，防止其他并发循环重复选取
                            self.active_workers[task.task_id] = None
                            tasks_to_start.append(task)
                            if len(tasks_to_start) >= slots_available:
                                break

            # 在锁外启动线程和发送通知，绝不阻塞任何外部 get_stats() 或主线程！
            for task in tasks_to_start:
                self._notify_update(task)
                t = threading.Thread(target=self._worker_download, args=(task,), daemon=True)
                with self.lock:
                    self.active_workers[task.task_id] = t
                t.start()

    def _worker_download(self, task: DownloadTask):
        tmp_path = task.save_path + ".tmp"

        def _get_headers_for_url(u: str) -> dict:
            h = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
                'Accept': '*/*',
                'Accept-Encoding': 'identity;q=1, *;q=0',
            }
            if any(d in u for d in ['qznovelvod.com', 'fqnovelvod.com', 'douyinvod.com']):
                h['User-Agent'] = 'com.phoenix.read/71532 (Linux; U; Android 9; SM-N9860; Build/PQ3A.190705.10241111;tt-ok/3.12.13.20)'
            elif 'hongguoduanju.com' in u:
                h['Referer'] = 'https://hongguoduanju.com/'
            elif 'novelquickapp.com' in u:
                h['Referer'] = 'https://novelquickapp.com/'
            return h

        session = get_download_session()
        max_retries = 3

        try:
            for attempt in range(1, max_retries + 1):
                if task.cancel_requested:
                    task.status = "paused"
                    task.speed = 0.0
                    return

                try:

                    # 1. 解析直链与 CENC 解密密钥参数 (带 3 次微重试)
                    if not task.url:
                        from engine.hongguo_api import fetch_episode_stream_info
                        stream_info = None
                        for s_try in range(2):
                            if task.cancel_requested:
                                task.status = "paused"
                                task.speed = 0.0
                                return
                            try:
                                stream_info = fetch_episode_stream_info(task.series_id, task.vid, timeout=5)
                                if stream_info and stream_info.get("url"):
                                    break
                            except Exception:
                                pass
                            time.sleep(0.4 * (s_try + 1))

                        if not stream_info or not stream_info.get("url"):
                            # 全自动静默刷新官方授权并重试解析
                            try:
                                from engine.hongguo_api import auto_acquire_hongguo_auth
                                ok, msg, info = auto_acquire_hongguo_auth()
                                if ok:
                                    stream_info = fetch_episode_stream_info(task.series_id, task.vid, timeout=8)
                            except Exception:
                                pass

                        if stream_info and stream_info.get("url"):
                            cand_u = stream_info["url"]
                            if "/video/public/" not in cand_u and "360p.mp4" not in cand_u:
                                task.url = cand_u
                                task.spade_a = stream_info.get("spade_a", "")
                            else:
                                stream_info = None
                        if not task.url:
                            try:
                                from engine.hongguo_api import auto_acquire_hongguo_auth, fetch_episode_stream_info
                                auto_acquire_hongguo_auth()
                                stream_info = fetch_episode_stream_info(task.series_id, task.vid, timeout=8)
                                if stream_info and stream_info.get("url"):
                                    cand_u = stream_info["url"]
                                    if "/video/public/" not in cand_u and "360p.mp4" not in cand_u:
                                        task.url = cand_u
                                        task.spade_a = stream_info.get("spade_a", "")
                            except Exception:
                                pass
                            if not task.url:
                                raise RuntimeError(f"《{task.title}》第 {task.ep_index} 集拉取失败（官方接口限制或需要账号授权，可点击【🔄 重试】）")

                    # 2. 检查是否有未完成的断点临时文件
                    existing_bytes = 0
                    if os.path.exists(tmp_path):
                        existing_bytes = os.path.getsize(tmp_path)

                    req_headers = _get_headers_for_url(task.url)
                    if existing_bytes > 0:
                        req_headers['Range'] = f"bytes={existing_bytes}-"

                    # 3. 发起流式下载 (连接 10s，读取 30s)
                    try:
                        resp = session.get(task.url, headers=req_headers, stream=True, timeout=(10, 30))
                    except Exception as net_err:
                        raise RuntimeError(f"连接下载节点异常: {net_err}")

                    # 智能应对 CDN 鉴权限制 (403 或 404 时自动切换 Referer 重试)
                    if resp.status_code in (403, 404):
                        alt_headers = dict(req_headers)
                        if 'Referer' in alt_headers:
                            alt_headers.pop('Referer', None)
                        else:
                            alt_headers['Referer'] = 'https://hongguoduanju.com/'
                        try:
                            alt_resp = session.get(task.url, headers=alt_headers, stream=True, timeout=(10, 30))
                            if alt_resp.status_code in (200, 206):
                                resp = alt_resp
                                req_headers = alt_headers
                        except Exception:
                            pass

                    # 如果直链仍然失效 (403/404/410)，清空 task.url 以便下一轮自动重新获取新鲜直链
                    if resp.status_code in (403, 404, 410):
                        task.url = ""
                        if os.path.exists(tmp_path) and existing_bytes < 1024 * 50:
                            try:
                                os.remove(tmp_path)
                            except Exception:
                                pass
                        from engine.hongguo_api import get_hongguo_cookie
                        # 自动重新握手刷新凭据
                        from engine.hongguo_api import auto_acquire_hongguo_auth
                        auto_acquire_hongguo_auth()
                        raise RuntimeError(f"直链鉴权失效(HTTP {resp.status_code})，正在重新拉取最新直链...")

                    if resp.status_code == 206:
                        # 断点续传成功响应
                        cr = resp.headers.get('Content-Range', '')
                        m_total = re.search(r'/(\d+)', cr)
                        total_len = int(m_total.group(1)) if m_total else (existing_bytes + int(resp.headers.get('content-length', 0)))
                        task.total_bytes = total_len
                        task.downloaded_bytes = existing_bytes
                        file_mode = "ab"
                    elif resp.status_code == 200:
                        # 全量全新下载
                        total_len = int(resp.headers.get('content-length', 0))
                        task.total_bytes = total_len
                        task.downloaded_bytes = 0
                        file_mode = "wb"
                    elif resp.status_code == 416: # Range 越界，说明可能已完成
                        if existing_bytes > 1024 * 50:
                            file_mode = None
                        else:
                            req_headers.pop('Range', None)
                            resp = session.get(task.url, headers=req_headers, stream=True, timeout=(10, 30))
                            total_len = int(resp.headers.get('content-length', 0))
                            task.total_bytes = total_len
                            task.downloaded_bytes = 0
                            file_mode = "wb"
                    else:
                        raise RuntimeError(f"HTTP 响应异常 {resp.status_code}")

                    last_time = time.time()
                    last_bytes = task.downloaded_bytes
                    os.makedirs(os.path.dirname(tmp_path), exist_ok=True)

                    if file_mode:
                        with open(tmp_path, file_mode) as f:
                            for chunk in resp.iter_content(chunk_size=256 * 1024):
                                if task.cancel_requested:
                                    task.status = "paused"
                                    task.speed = 0.0
                                    return

                                if chunk:
                                    f.write(chunk)
                                    task.downloaded_bytes += len(chunk)

                                    now = time.time()
                                    dt = now - last_time
                                    if dt >= 0.4:
                                        db = task.downloaded_bytes - last_bytes
                                        inst_speed = db / dt
                                        task.speed = inst_speed if task.speed == 0.0 else (task.speed * 0.7 + inst_speed * 0.3)
                                        task.progress = (task.downloaded_bytes / task.total_bytes) if task.total_bytes > 0 else 0.5
                                        last_time = now
                                        last_bytes = task.downloaded_bytes

                    # 4. 下载完成完整性校验与 CENC 自动无损解密
                    if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 1024 * 50:
                        if os.path.exists(task.save_path):
                            try:
                                os.remove(task.save_path)
                            except Exception:
                                pass

                        # 自动 CENC DRM 无损解密与 MP4 结构修复
                        if task.spade_a:
                            try:
                                from engine.cenc_decryptor import derive_key, decrypt_mp4_file
                                key = derive_key(task.spade_a)
                                if key:
                                    decrypt_mp4_file(tmp_path, task.save_path, key)
                                    try:
                                        os.remove(tmp_path)
                                    except Exception:
                                        pass
                                else:
                                    os.rename(tmp_path, task.save_path)
                            except Exception as dec_err:
                                print(f"[DownloadManager] CENC 解密异常: {dec_err}")
                                os.rename(tmp_path, task.save_path)
                        else:
                            os.rename(tmp_path, task.save_path)

                        # 校验视频有效性，杜绝 10 秒预览残片
                        try:
                            from engine.ffmpeg_mgr import MediaInfo
                            minfo = MediaInfo.get_video_info(task.save_path)
                            dur = minfo.get("duration", 0)
                            if 0 < dur <= 20:
                                try:
                                    os.remove(task.save_path)
                                except Exception:
                                    pass
                                task.url = ""
                                raise RuntimeError(f"检测到为平台 10 秒试看预览残片 (时长 {dur:.1f}s)，已自动拦截保护！请点击【🔄 重试】重新拉取完整正片")
                        except RuntimeError:
                            raise
                        except Exception:
                            pass

                        task.status = "completed"
                        task.progress = 1.0
                        task.speed = 0.0
                        task.error_msg = ""
                        return
                    else:
                        raise RuntimeError("下载文件校验失败(未达预期大小)")

                except Exception as inner_e:
                    if task.cancel_requested:
                        task.status = "paused"
                        task.speed = 0.0
                        return

                    if attempt < max_retries:
                        if "版权保护" in str(inner_e):
                            raise inner_e
                        task.error_msg = f"网络抖动重试({attempt}/{max_retries})..."
                        self._notify_update(task)
                        time.sleep(0.8 * attempt)
                    else:
                        raise inner_e

        except Exception as e:
            if not task.cancel_requested:
                task.status = "failed"
                task.error_msg = str(e)
                task.speed = 0.0
        finally:
            with self.lock:
                if task.task_id in self.active_workers:
                    del self.active_workers[task.task_id]
            self._notify_update(task)
