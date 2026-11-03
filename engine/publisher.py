# -*- coding: utf-8 -*-
"""
CPMovie Studio - 视频发布中心核心引擎 (engine/publisher.py)
涵盖：
1. 账号管理器 (AccountManager): 支持多账号管理、Google/YouTube OAuth 2.0 登录授权、凭证刷新与演示账号
   - 采用 threading.RLock() 彻底根除死锁
2. 发布排期调度器 (PublishScheduler): 
   - 默认仅保存排期，严禁擅自自动上传！
   - 仅在时间到达或用户手动点击【立即上传】时才执行上传
"""

import os
import sys
import json
import time
import uuid
import math
import shutil
import logging
import threading
import webbrowser
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Any, Optional, Callable
from urllib.parse import urlencode, parse_qs, urlparse
from http.server import HTTPServer, BaseHTTPRequestHandler

import requests

logger = logging.getLogger("Publisher")

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"
YOUTUBE_UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/userinfo.profile"
]

def get_base_dir() -> str:
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


from engine.config_store import load_json_config, save_json_config, get_user_data_dir, get_base_dir

# =========================================================================
# 1. 账号管理器 (AccountManager) - 彻底使用 RLock 防死锁
# =========================================================================
class AccountManager:
    """管理 YouTube 及海外短剧分发平台账号"""
    def __init__(self, storage_dir: Optional[str] = None):
        self.base_dir = storage_dir or os.path.join(get_base_dir(), "cache")
        os.makedirs(self.base_dir, exist_ok=True)
        self.accounts_file = os.path.join(self.base_dir, "publish_accounts.json")
        self.lock = threading.RLock()  # 必须使用可重入锁 RLock 杜绝死锁！
        self.accounts: List[Dict[str, Any]] = []
        self.load_accounts()

    def load_accounts(self):
        with self.lock:
            try:
                loaded = load_json_config("publish_accounts.json", {})
                if isinstance(loaded, dict) and "accounts" in loaded:
                    loaded_list = loaded["accounts"]
                elif isinstance(loaded, list):
                    loaded_list = loaded
                else:
                    loaded_list = []
                self.accounts = [a for a in loaded_list if a.get("id") != "acc_demo_us_01" and "Demo888" not in a.get("channel_id", "")]
            except Exception as e:
                logger.error(f"加载账号列表失败: {e}")
                self.accounts = []

    def save_accounts(self):
        with self.lock:
            try:
                save_json_config("publish_accounts.json", {"accounts": self.accounts})
            except Exception as e:
                logger.error(f"保存账号列表失败: {e}")

    def get_all_accounts(self) -> List[Dict[str, Any]]:
        with self.lock:
            return list(self.accounts)

    def get_account_by_id(self, acc_id: str) -> Optional[Dict[str, Any]]:
        with self.lock:
            for acc in self.accounts:
                if acc.get("id") == acc_id:
                    return acc
        return None

    def get_default_account(self) -> Optional[Dict[str, Any]]:
        with self.lock:
            for acc in self.accounts:
                if acc.get("is_default"):
                    return acc
            if self.accounts:
                return self.accounts[0]
        return None

    def set_default_account(self, acc_id: str):
        with self.lock:
            for acc in self.accounts:
                acc["is_default"] = (acc.get("id") == acc_id)
        self.save_accounts()

    def add_or_update_account(self, acc_dict: Dict[str, Any]) -> Dict[str, Any]:
        with self.lock:
            acc_id = acc_dict.get("id") or f"acc_{uuid.uuid4().hex[:8]}"
            acc_dict["id"] = acc_id
            if "created_at" not in acc_dict:
                acc_dict["created_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            found = False
            for idx, existing in enumerate(self.accounts):
                if existing.get("id") == acc_id or (existing.get("channel_id") and existing.get("channel_id") == acc_dict.get("channel_id")):
                    self.accounts[idx] = acc_dict
                    found = True
                    break
            if not found:
                if not self.accounts:
                    acc_dict["is_default"] = True
                self.accounts.append(acc_dict)

        self.save_accounts()
        return acc_dict

    def delete_account(self, acc_id: str) -> bool:
        """彻底安全删除账号，绝不死锁"""
        deleted = False
        with self.lock:
            orig_len = len(self.accounts)
            self.accounts = [a for a in self.accounts if a.get("id") != acc_id]
            if len(self.accounts) < orig_len:
                deleted = True
                if self.accounts and not any(a.get("is_default") for a in self.accounts):
                    self.accounts[0]["is_default"] = True

        if deleted:
            self.save_accounts()
        return deleted


# =========================================================================
# 2. 本地 OAuth 2.0 授权服务器
# =========================================================================
class OAuthCallbackHandler(BaseHTTPRequestHandler):
    auth_code = None
    error = None

    def do_GET(self):
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)

        if "code" in params:
            OAuthCallbackHandler.auth_code = params["code"][0]
            self.send_response(200)
            self.send_header("Content-type", "text/html; charset=utf-8")
            self.end_headers()
            html = """
            <html>
            <head><title>CPMovie Studio 授权成功</title></head>
            <body style="font-family: sans-serif; background: #09090b; color: #f8fafc; text-align: center; padding-top: 80px;">
                <div style="display: inline-block; background: #141418; border: 1px solid #26262e; border-radius: 12px; padding: 40px; box-shadow: 0 8px 30px rgba(0,0,0,0.5);">
                    <h1 style="color: #10b981; margin-bottom: 10px;">🎉 YouTube 账号授权成功！</h1>
                    <p style="color: #94a3b8; font-size: 15px;">CPMovie Studio 已成功连接您的 YouTube 频道。</p>
                    <p style="color: #64748b; font-size: 13px; margin-top: 20px;">您可以关闭此浏览器标签页，并返回桌面端继续操作。</p>
                </div>
            </body>
            </html>
            """
            self.wfile.write(html.encode("utf-8"))
        elif "error" in params:
            OAuthCallbackHandler.error = params["error"][0]
            self.send_response(400)
            self.send_header("Content-type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"<h1>Authorization Failed / \xe6\x8e\x88\xe6\x9d\x83\xe5\xa4\xb1\xe8\xb4\xa5</h1>")
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass


def start_google_oauth_flow(client_id: str, client_secret: str, port: int = 8092, timeout: int = 120, cancel_event: Optional[threading.Event] = None) -> Dict[str, Any]:
    redirect_uri = f"http://localhost:{port}/oauth2callback"
    auth_params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(YOUTUBE_SCOPES),
        "access_type": "offline",
        "prompt": "consent"
    }
    auth_url = f"{GOOGLE_AUTH_URL}?{urlencode(auth_params)}"
    OAuthCallbackHandler.auth_code = None
    OAuthCallbackHandler.error = None

    server = None
    for p in range(port, port + 5):
        try:
            server = HTTPServer(("localhost", p), OAuthCallbackHandler)
            redirect_uri = f"http://localhost:{p}/oauth2callback"
            auth_params["redirect_uri"] = redirect_uri
            auth_url = f"{GOOGLE_AUTH_URL}?{urlencode(auth_params)}"
            break
        except Exception:
            continue

    if not server:
        raise RuntimeError("无法启动本地 OAuth 接收服务，端口可能被占用。")

    webbrowser.open(auth_url)

    start_time = time.time()
    server.timeout = 1.0
    while time.time() - start_time < timeout:
        if cancel_event and cancel_event.is_set():
            break
        server.handle_request()
        if cancel_event and cancel_event.is_set():
            break
        if OAuthCallbackHandler.auth_code:
            break
        if OAuthCallbackHandler.error:
            raise RuntimeError(f"Google 授权被拒绝: {OAuthCallbackHandler.error}")

    code = OAuthCallbackHandler.auth_code
    server.server_close()

    if cancel_event and cancel_event.is_set():
        raise InterruptedError("用户已取消授权")

    if not code:
        raise TimeoutError("等待用户浏览器授权超时（超过120秒），请重试。")

    token_resp = requests.post(
        GOOGLE_TOKEN_URL,
        data={
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code"
        },
        timeout=20
    )
    if token_resp.status_code != 200:
        err_msg = token_resp.text
        try:
            err_json = token_resp.json()
            err_msg = err_json.get("error_description") or err_json.get("error") or token_resp.text
        except Exception:
            pass
        raise RuntimeError(f"换取 Access Token 失败: {err_msg}")

    token_data = token_resp.json()
    access_token = token_data.get("access_token")
    refresh_token = token_data.get("refresh_token")

    headers = {"Authorization": f"Bearer {access_token}"}
    ch_resp = requests.get(
        f"{YOUTUBE_API_BASE}/channels?part=snippet,statistics&mine=true",
        headers=headers,
        timeout=15
    )
    ch_info = {"title": "YouTube Channel", "id": "UC_Unknown", "avatar": ""}
    if ch_resp.status_code == 200:
        items = ch_resp.json().get("items", [])
        if items:
            item = items[0]
            ch_info["id"] = item.get("id", "")
            ch_info["title"] = item.get("snippet", {}).get("title", "YouTube Channel")
            ch_info["avatar"] = item.get("snippet", {}).get("thumbnails", {}).get("default", {}).get("url", "")
            ch_info["subscriber_count"] = item.get("statistics", {}).get("subscriberCount", "0")

    return {
        "channel_id": ch_info["id"],
        "name": ch_info["title"],
        "avatar": ch_info["avatar"],
        "subscriber_count": ch_info.get("subscriber_count", "0"),
        "auth_type": "oauth2",
        "client_id": client_id,
        "client_secret": client_secret,
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_expiry": time.time() + token_data.get("expires_in", 3600)
    }


# =========================================================================
# 3. 发布排期调度器 (PublishScheduler) - 默认只保存，严禁擅自自动上传
# =========================================================================
class PublishScheduler:
    """管理视频定时排期发布与上传调度"""
    def __init__(self, account_mgr: AccountManager, storage_dir: Optional[str] = None):
        self.account_mgr = account_mgr
        self.base_dir = storage_dir or os.path.join(get_base_dir(), "cache")
        os.makedirs(self.base_dir, exist_ok=True)
        self.tasks_file = os.path.join(self.base_dir, "publish_tasks.json")
        self.lock = threading.RLock()  # 可重入锁防死锁
        self.tasks: List[Dict[str, Any]] = []
        self.load_tasks()

        self.listeners: List[Callable[[str, Dict[str, Any]], None]] = []

        # 启动后台守护调度线程
        self.is_running = True
        self.scheduler_thread = threading.Thread(target=self._scheduler_loop, daemon=True)
        self.scheduler_thread.start()

    def add_listener(self, callback: Callable[[str, Dict[str, Any]], None]):
        self.listeners.append(callback)

    def _notify_listeners(self, event_type: str, task: Dict[str, Any]):
        for l in self.listeners:
            try:
                l(event_type, task)
            except Exception as e:
                logger.error(f"Listener error: {e}")

    def load_tasks(self):
        with self.lock:
            try:
                loaded = load_json_config("publish_tasks.json", {})
                if isinstance(loaded, dict) and "tasks" in loaded:
                    self.tasks = loaded["tasks"]
                elif isinstance(loaded, list):
                    self.tasks = loaded
                else:
                    self.tasks = []
            except Exception as e:
                logger.error(f"加载发布任务失败: {e}")
                self.tasks = []

    def save_tasks(self):
        with self.lock:
            try:
                save_json_config("publish_tasks.json", {"tasks": self.tasks})
            except Exception as e:
                logger.error(f"保存发布任务失败: {e}")

    def get_all_tasks(self) -> List[Dict[str, Any]]:
        with self.lock:
            return list(self.tasks)

    def get_task_by_id(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self.lock:
            for t in self.tasks:
                if t.get("id") == task_id:
                    return t
        return None

    def create_publish_task(
        self,
        drama_title: str,
        video_path: str,
        cover_path: str,
        title: str,
        description: str,
        tags: str,
        account_id: str,
        privacy_status: str = "scheduled",
        scheduled_time: str = "",
        timezone_str: str = "Local"
    ) -> Dict[str, Any]:
        """
        创建新的排期发布任务。
        【极其重要】：此方法只进行排期登记与保存，绝不擅自启动上传！
        只有在时间到达或用户手动点击【立即上传】时才执行。
        """
        task_id = f"pub_{uuid.uuid4().hex[:10]}"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if not scheduled_time:
            tomorrow = datetime.now() + timedelta(days=1)
            scheduled_time = tomorrow.strftime("%Y-%m-%d 20:00:00")

        acc = self.account_mgr.get_account_by_id(account_id) or self.account_mgr.get_default_account()
        acc_name = acc.get("name") if acc else "默认频道"

        task = {
            "id": task_id,
            "drama_title": drama_title,
            "video_path": video_path,
            "cover_path": cover_path,
            "title": title,
            "description": description,
            "tags": tags,
            "account_id": acc.get("id") if acc else "",
            "account_name": acc_name,
            "platform": "youtube",
            "privacy_status": privacy_status,
            "scheduled_time": scheduled_time,
            "timezone": timezone_str,
            "status": "pending",  # pending (排期就绪未上传), uploading, scheduled_online, published, failed, cancelled
            "status_text": f"⏳ 已预定排期 (等待到达 {scheduled_time} 发布，暂未上传)",
            "progress": 0.0,
            "upload_speed": "0.0 MB/s",
            "uploaded_bytes": 0,
            "total_bytes": os.path.getsize(video_path) if (video_path and os.path.exists(video_path)) else 0,
            "youtube_video_id": "",
            "youtube_url": "",
            "error_msg": "",
            "created_at": now_str
        }

        with self.lock:
            self.tasks.insert(0, task)
        self.save_tasks()
        self._notify_listeners("created", task)

        # 核心注意：绝不在此处自动调用 self.start_task_upload_async(task_id)！
        return task

    def start_task_upload_async(self, task_id: str):
        """显式启动单个任务的上传（用户主动点击或定时到达）"""
        t = threading.Thread(target=self._run_upload_task, args=(task_id,), daemon=True)
        t.start()

    def _run_upload_task(self, task_id: str):
        task = self.get_task_by_id(task_id)
        if not task:
            return

        task["status"] = "uploading"
        task["status_text"] = "🚀 正在连接 YouTube 上传高清长片..."
        task["progress"] = 2.0
        self.save_tasks()
        self._notify_listeners("progress", task)

        video_path = task.get("video_path", "")
        cover_path = task.get("cover_path", "")
        acc_id = task.get("account_id", "")
        acc = self.account_mgr.get_account_by_id(acc_id) or self.account_mgr.get_default_account()

        is_real_api = bool(acc and acc.get("auth_data", {}).get("access_token"))

        try:
            if is_real_api:
                self._real_youtube_upload_flow(task, acc)
            elif acc:
                self._manual_studio_flow(task, acc)
            else:
                raise RuntimeError("请先在发布平台账号管理中添加或绑定频道后再发布！")

        except Exception as e:
            logger.exception(f"上传执行异常: {e}")
            task["status"] = "failed"
            task["status_text"] = f"❌ 发布异常: {str(e)}"
            task["error_msg"] = str(e)
            self.save_tasks()
            self._notify_listeners("error", task)

    def _manual_studio_flow(self, task: Dict[str, Any], acc: Optional[Dict[str, Any]]):
        """免 API 模式：自动将中英双语文案拷入剪贴板，并在浏览器打开 YouTube Studio 上传入口与本地视频"""
        import webbrowser
        task["status"] = "uploading"
        task["status_text"] = "📋 正在整理文案与封面资料包..."
        task["progress"] = 50.0
        self.save_tasks()
        self._notify_listeners("progress", task)
        
        # 组装资料包文字
        title = task.get("title", "")
        desc = task.get("description", "")
        tags = ", ".join(task.get("tags", []))
        full_clip = f"【视频标题】\n{title}\n\n【视频简介】\n{desc}\n\n【后台标签】\n{tags}"
        
        # 写入 Windows 剪贴板
        try:
            import subprocess
            subprocess.run(["clip.exe"], input=full_clip.encode("gbk", errors="ignore"), check=False, **get_silent_kwargs())
        except Exception:
            pass
            
        time.sleep(0.3)
        # 打开 YouTube Studio 上传页面
        try:
            webbrowser.open("https://studio.youtube.com/channel/videos/upload?d=pt")
        except Exception:
            pass

        # 唤醒输出目录
        v_path = task.get("video_path", "")
        if v_path and os.path.exists(v_path):
            try:
                os.system(f'explorer /select,"{os.path.abspath(v_path)}"')
            except Exception:
                pass
                
        task["progress"] = 100.0
        task["status"] = "completed"
        task["status_text"] = "✅ 文案与标签已复制到剪贴板，已打开 YouTube Studio 与视频目录，请直接拖拽视频发布！"
        self.save_tasks()
        self._notify_listeners("completed", task)

    def _real_youtube_upload_flow(self, task: Dict[str, Any], acc: Dict[str, Any]):
        access_token = acc.get("auth_data", {}).get("access_token")
        video_path = task["video_path"]
        if not os.path.exists(video_path):
            raise FileNotFoundError(f"本地视频文件不存在: {video_path}")

        file_size = os.path.getsize(video_path)
        task["total_bytes"] = file_size
        tags_list = [t.strip() for t in task.get("tags", "").split(",") if t.strip()]

        snippet = {
            "title": task["title"],
            "description": task["description"],
            "tags": tags_list[:40],
            "categoryId": "24"
        }

        status: Dict[str, Any] = {
            "selfDeclaredMadeForKids": False
        }

        if task["privacy_status"] == "scheduled":
            status["privacyStatus"] = "private"
            dt_sched = datetime.strptime(task["scheduled_time"], "%Y-%m-%d %H:%M:%S")
            iso_utc = dt_sched.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            status["publishAt"] = iso_utc
        else:
            status["privacyStatus"] = task.get("privacy_status", "public")

        body = {
            "snippet": snippet,
            "status": status
        }

        init_headers = {
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(file_size),
            "X-Upload-Content-Type": "video/mp4"
        }
        params = {
            "uploadType": "resumable",
            "part": "snippet,status"
        }

        init_resp = requests.post(
            YOUTUBE_UPLOAD_URL,
            headers=init_headers,
            params=params,
            json=body,
            timeout=30
        )

        if init_resp.status_code not in [200, 201]:
            raise RuntimeError(f"初始化 YouTube 视频上传失败 ({init_resp.status_code}): {init_resp.text}")

        upload_url = init_resp.headers.get("Location")
        if not upload_url:
            raise RuntimeError("YouTube 未返回有效的断点上传 Location 地址")

        chunk_size = 8 * 1024 * 1024
        uploaded_bytes = 0
        video_id = ""

        with open(video_path, "rb") as f:
            while uploaded_bytes < file_size:
                if task.get("status") == "cancelled":
                    return

                chunk = f.read(chunk_size)
                cur_len = len(chunk)
                start_byte = uploaded_bytes
                end_byte = start_byte + cur_len - 1

                chunk_headers = {
                    "Content-Range": f"bytes {start_byte}-{end_byte}/{file_size}",
                    "Content-Length": str(cur_len),
                    "Content-Type": "video/mp4"
                }

                c_start_t = time.time()
                c_resp = requests.put(upload_url, headers=chunk_headers, data=chunk, timeout=120)
                c_dur = max(time.time() - c_start_t, 0.01)

                if c_resp.status_code in [200, 201]:
                    res_json = c_resp.json()
                    video_id = res_json.get("id", "")
                    uploaded_bytes += cur_len
                    break
                elif c_resp.status_code == 308:
                    uploaded_bytes += cur_len
                    pct = round((uploaded_bytes / file_size) * 92.0, 1)
                    speed_mb = (cur_len / (1024 * 1024)) / c_dur
                    task["progress"] = pct
                    task["uploaded_bytes"] = uploaded_bytes
                    task["upload_speed"] = f"{speed_mb:.1f} MB/s"
                    task["status_text"] = f"🚀 正在上传视频长片 ({pct}% - {task['upload_speed']})..."
                    self.save_tasks()
                    self._notify_listeners("progress", task)
                else:
                    raise RuntimeError(f"上传分块失败 HTTP {c_resp.status_code}: {c_resp.text}")

        cover_path = task.get("cover_path", "")
        if video_id and cover_path and os.path.exists(cover_path):
            task["status_text"] = "🎨 正在上传并设置 YouTube 1280x720 封面..."
            self.save_tasks()
            self._notify_listeners("progress", task)
            try:
                thumb_headers = {"Authorization": f"Bearer {access_token}"}
                thumb_files = {"media": open(cover_path, "rb")}
                t_resp = requests.post(
                    f"{YOUTUBE_API_BASE}/thumbnails/set",
                    headers=thumb_headers,
                    params={"videoId": video_id},
                    files=thumb_files,
                    timeout=30
                )
                logger.info(f"封面上传状态: {t_resp.status_code}")
            except Exception as te:
                logger.warning(f"设置封面出现轻微告警: {te}")

        task["youtube_video_id"] = video_id
        task["youtube_url"] = f"https://youtu.be/{video_id}"
        task["progress"] = 100.0

        if task.get("privacy_status") == "scheduled":
            task["status"] = "scheduled_online"
            task["status_text"] = f"✅ 已成功预定上线！(YouTube已锁定预定于 {task.get('scheduled_time')} 准时公开)"
        else:
            task["status"] = "published"
            task["status_text"] = f"🎉 视频已成功公开上线！(链接: {task['youtube_url']})"

        self.save_tasks()
        self._notify_listeners("completed", task)

    def _scheduler_loop(self):
        """后台轮巡守护线程：仅在预定时间到达时才触发发布"""
        while self.is_running:
            try:
                now = datetime.now()
                for task in self.get_all_tasks():
                    if task.get("status") == "pending":
                        sched_str = task.get("scheduled_time", "")
                        if sched_str:
                            try:
                                sched_dt = datetime.strptime(sched_str, "%Y-%m-%d %H:%M:%S")
                                # 到了用户预定的精确时间，才自动启动上传发布
                                if now >= sched_dt:
                                    logger.info(f"任务 {task['id']} 预定时间已到达 ({sched_str})，启动自动发布流水线！")
                                    self.start_task_upload_async(task["id"])
                            except Exception:
                                pass
            except Exception as e:
                logger.error(f"调度循环异常: {e}")

            time.sleep(5)

    def cancel_task(self, task_id: str):
        task = self.get_task_by_id(task_id)
        if task:
            task["status"] = "cancelled"
            task["status_text"] = "🚫 排期已被用户取消"
            self.save_tasks()
            self._notify_listeners("cancelled", task)

    def delete_task(self, task_id: str):
        with self.lock:
            self.tasks = [t for t in self.tasks if t.get("id") != task_id]
        self.save_tasks()
        self._notify_listeners("deleted", {"id": task_id})


_account_manager = None
_publish_scheduler = None

def get_account_manager() -> AccountManager:
    global _account_manager
    if _account_manager is None:
        _account_manager = AccountManager()
    return _account_manager

def get_publish_scheduler() -> PublishScheduler:
    global _publish_scheduler
    if _publish_scheduler is None:
        _publish_scheduler = PublishScheduler(get_account_manager())
    return _publish_scheduler
