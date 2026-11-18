import os
import sys
import time
import re
import json
import subprocess
import threading
from typing import List, Callable, Optional, Dict

def get_base_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def find_binary(name: str) -> str:
    # 0. Check PyInstaller _MEIPASS / _internal
    if hasattr(sys, '_MEIPASS'):
        meipass_bin = os.path.join(sys._MEIPASS, "bin", f"{name}.exe")
        if os.path.exists(meipass_bin):
            return meipass_bin

    internal_bin = os.path.join(get_base_dir(), "_internal", "bin", f"{name}.exe")
    if os.path.exists(internal_bin):
        return internal_bin

    # 1. Check local bin/
    local_bin = os.path.join(get_base_dir(), "bin", f"{name}.exe")
    if os.path.exists(local_bin):
        return local_bin
    
    # 2. Check current working dir
    cwd_bin = os.path.join(os.getcwd(), "bin", f"{name}.exe")
    if os.path.exists(cwd_bin):
        return cwd_bin

    # 3. Check system PATH
    import shutil
    p = shutil.which(name)
    if p:
        return p
    
    # 4. Fallback default
    return f"{name}.exe"

FFMPEG_PATH = find_binary("ffmpeg")
FFPROBE_PATH = find_binary("ffprobe")

def get_silent_kwargs() -> dict:
    """返回在 Windows 下完全静默运行、不弹出任何控制台 CMD 窗口的参数"""
    kwargs = {}
    if os.name == 'nt':
        kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        kwargs['startupinfo'] = si
    return kwargs

def natural_sort_key(s: str):
    """自然排序算法：使 ep1, ep2, ep10 按正常人类逻辑排序"""
    return [int(text) if text.isdigit() else text.lower()
            for text in re.split(r'(\d+)', os.path.basename(s))]

class MediaInfo:
    @staticmethod
    def get_video_info(file_path: str) -> Dict:
        """获取视频详细元数据（分辨率、编码、时长、帧率）"""
        cmd = [
            FFPROBE_PATH,
            "-v", "quiet",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            file_path
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', **get_silent_kwargs())
            if res.returncode == 0:
                data = json.loads(res.stdout)
                duration = float(data.get("format", {}).get("duration", 0))
                video_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
                width = int(video_stream.get("width", 0))
                height = int(video_stream.get("height", 0))
                codec = video_stream.get("codec_name", "unknown")
                return {
                    "duration": duration,
                    "width": width,
                    "height": height,
                    "codec": codec,
                    "valid": True
                }
        except Exception:
            pass
        return {"duration": 0, "width": 0, "height": 0, "codec": "unknown", "valid": False}

    @staticmethod
    def format_duration(seconds: float) -> str:
        h = int(seconds // 3600)
        m = int((seconds % 3600) // 60)
        s = int(seconds % 60)
        if h > 0:
            return f"{h:02d}:{m:02d}:{s:02d}"
        return f"{m:02d}:{s:02d}"

class FFmpegMerger:
    format_duration = staticmethod(MediaInfo.format_duration)

    def __init__(self):
        self.process: Optional[subprocess.Popen] = None
        self._active_bgm_processor = None
        self.is_cancelled = False
        self.last_ffmpeg_error = ''

    def check_hardware_encoders(self) -> List[str]:
        """真实检测当前系统和显卡硬件驱动是否真正支持硬件编码器"""
        valid_encoders = ["libx264 (CPU优质编码)"]
        candidates = [
            ("h264_nvenc", "h264_nvenc (NVIDIA显卡硬件极速加速)"),
            ("h264_qsv", "h264_qsv (Intel核显加速)"),
            ("h264_amf", "h264_amf (AMD显卡加速)")
        ]
        for enc_name, label in candidates:
            try:
                cmd = [FFMPEG_PATH, "-f", "lavfi", "-i", "nullsrc=s=64x64:d=0.05", "-c:v", enc_name, "-f", "null", "-"]
                res = subprocess.run(cmd, capture_output=True, text=True, **get_silent_kwargs())
                if res.returncode == 0:
                    valid_encoders.insert(0, label)
            except Exception:
                pass
        return valid_encoders

    def cancel(self):
        self.is_cancelled = True
        if self.process:
            try:
                self.process.terminate()
            except Exception:
                pass
        if getattr(self, "_active_bgm_processor", None) is not None:
            try:
                self._active_bgm_processor.cancel()
            except Exception:
                pass

    def merge_videos(
        self,
        video_files: List[str],
        output_file: str,
        mode: str = "direct_copy", # direct_copy 或 transcode
        crop_percent: float = 0.0, # 画面轻微裁切 0.0~0.05
        speed_factor: float = 1.0, # 1.0, 1.02, 1.05
        normalize_audio: bool = False,
        encoder: str = "auto",
        remove_bgm: bool = False, # True 时合并后自动 AI 消除背景音乐保留纯净人声，False 保持原样无变化
        defingerprint: bool = False, # True 时启用防重/去指纹引擎（见 engine/fingerprint.py）
        definger_preset: str = "standard", # safe / standard / aggressive
        definger_overrides: Optional[Dict] = None, # 覆盖指纹参数（crop / rotate_deg / mirror / seed 等）
        progress_callback: Optional[Callable[[float, str], None]] = None,
        log_callback: Optional[Callable[[str], None]] = None
    ) -> bool:
        """
        核心合并逻辑：
        - 完全保留原片字幕（不进行重写/覆盖，直接随视频流原汁原味透传）
        - 支持秒级极速流复制合并（direct_copy）与智能转码合并（transcode）
        - 开启 defingerprint 时，走单次编码的 filter_complex 全链路，同时完成
          拼接 + 裁切 + 微旋转 + 变速 + 抖动 + 调色 + 音高偏移 + 加噪 + 元数据清洗
        - 具备双重自动降级容错机制：
          1. 极速流拼接遇到流参数微差异时，自动无损转为 CPU libx264 智能转码合并
          2. 硬件加速（NVENC/QSV/AMF）异常时，自动无损降级为 CPU libx264 稳健编码
        """
        self.is_cancelled = False
        if not video_files:
            if log_callback:
                log_callback("[错误] 没有指定任何要合并的视频文件！")
            return False

        # 防重模式强制走转码，因为流复制无法改变任何指纹
        if defingerprint:
            mode = "transcode"

        # 1. 计算总时长，便于计算进度
        total_duration = 0.0
        for f in video_files:
            info = MediaInfo.get_video_info(f)
            total_duration += info.get("duration", 0)

        if log_callback:
            log_callback(f"[信息] 待拼接片段共 {len(video_files)} 集，总时长预估: {MediaInfo.format_duration(total_duration)}")
            mode_desc = "【极速无损合并 (零重编码，秒级完成)】" if mode == "direct_copy" else "【智能标准化转码合并】"
            log_callback(f"[信息] 使用合并模式: {mode_desc}")

        # 2. 生成 concat 文件列表
        out_dir = os.path.dirname(os.path.abspath(output_file))
        os.makedirs(out_dir, exist_ok=True)

        # 预先检测目标输出文件是否被外部视频播放器或系统独占锁定
        if os.path.exists(output_file):
            try:
                with open(output_file, 'a+b') as test_lock:
                    pass
            except PermissionError:
                lock_msg = f"目标文件正在被视频播放器或其他程序占用: {os.path.basename(output_file)}，请先关闭正在播放的播放器窗口或更换输出文件名！"
                self.last_ffmpeg_error = lock_msg
                if log_callback:
                    log_callback(f"[错误] {lock_msg}")
                return False
            except Exception:
                pass

        list_txt_path = os.path.join(out_dir, "_temp_concat_list.txt")
        merge_ext = os.path.splitext(output_file)[1] or ".mp4"
        temp_raw_output = os.path.join(out_dir, f"._tmp_merge_raw_{os.getpid()}_{int(time.time() * 1000)}{merge_ext}")
        target_out = temp_raw_output if remove_bgm else output_file
        concat_weight = (0.25 if mode == "direct_copy" else 0.50) if remove_bgm else 1.0

        # 防重参数：一次性算好，编码阶段和日志阶段共用同一份，避免两次随机结果不一致
        fp_params = None
        raw_overrides = dict(definger_overrides or {})
        hook_intro = bool(raw_overrides.pop("hook_intro", False))
        ambient_bgm_bed = bool(raw_overrides.pop("ambient_bgm_bed", False))
        pip_blur_16_9 = bool(raw_overrides.get("pip_blur_16_9", False) or "16:9" in str(raw_overrides.get("canvas_mode", "")))
        if defingerprint:
            try:
                from engine.fingerprint import build_params, describe as fp_describe
                overrides = dict(raw_overrides)
                # 勾了防重但没显式指定速度/裁切时，用指纹预设里的值兜底
                overrides.setdefault("speed", speed_factor if speed_factor != 1.0 else None)
                overrides.setdefault("crop", crop_percent if crop_percent > 0 else None)
                if normalize_audio:
                    overrides.setdefault("norm_i", -14.0)
                fp_params = build_params(definger_preset, overrides)
                if log_callback:
                    log_callback(f"[防重] 指纹方案: {definger_preset} | {fp_describe(fp_params)}")
                    if hook_intro:
                        log_callback("[防重] 已开启高能片头前置 (Hook Intro)")
                    if pip_blur_16_9:
                        log_callback("[防重] 已开启 16:9 毛玻璃影院画中画模式 (消灭黑边·重构空间结构)")
                    if remove_bgm and ambient_bgm_bed:
                        log_callback("[防重] 去伴奏后将自动铺入零版权轻氛围底乐掩蔽残留")
            except Exception as e:
                if log_callback:
                    log_callback(f"[警告] 防重引擎初始化失败，已回退到普通转码: {e}")
                defingerprint = False
                fp_params = None

        try:
            with open(list_txt_path, "w", encoding="utf-8") as lf:
                for vf in video_files:
                    escaped = os.path.abspath(vf).replace('\\', '/').replace("'", "'\\''")
                    lf.write(f"file '{escaped}'\n")
        except Exception as e:
            if log_callback:
                log_callback(f"[错误] 生成文件列表失败: {e}")
            return False

        # 防重模式的暂存区跟踪（确保 finally 里必清理，不泄露磁盘）
        short_input_dir = os.path.join(out_dir, f"._tmp_fp_in_{os.getpid()}_{int(time.time() * 1000)}")
        created_temp_dirs: List[str] = []

        def _make_short_inputs(files: List[str]) -> List[str]:
            """把分集映射成短名硬链接，绕开 Windows 命令行 32767 字符上限。

            为什么要这么做：
              - 防重模式用 `-i` 逐个喂分集，133 集的绝对路径拼起来轻易超过
                CreateProcess 限制，Popen 直接抛 WinError 206（文件名或扩展名太长）
              - 硬链接不占额外磁盘、不拷贝数据，同盘瞬时完成
              - 跨盘时 CreateHardLink 会失败（Windows 语义），此时退化为直接返回原路径，
                由调用方的长度检查给出可读报错

            路径形态：<输出目录>/.<<短哈希>>/0001.mp4 ... 每条约 30~60 字符，
            133 集总计约 7000 字符，离上限很远。
            """
            # 先估一下原路径的总长度，没必要就不用建链接
            raw_len = sum(len(os.path.abspath(f)) + 6 for f in files)
            if raw_len < 20000:
                return [os.path.abspath(f) for f in files]

            try:
                os.makedirs(short_input_dir, exist_ok=True)
            except Exception as e:
                if log_callback:
                    log_callback(f"[警告] 无法创建短路径暂存目录，将直接用长路径尝试: {e}")
                return [os.path.abspath(f) for f in files]

            out: List[str] = []
            failed_link = 0
            for i, f in enumerate(files):
                src = os.path.abspath(f)
                ext = os.path.splitext(src)[1] or ".mp4"
                dst = os.path.join(short_input_dir, f"{i:04d}{ext}")
                try:
                    if os.path.exists(dst):
                        os.remove(dst)
                    os.link(src, dst)          # 硬链接，同盘零拷贝
                except Exception:
                    # 跨盘 / ReFS / 权限受限：退回复制（慢但不失败）
                    try:
                        import shutil as _sh
                        _sh.copy2(src, dst)
                        failed_link += 1
                    except Exception as e2:
                        if log_callback:
                            log_callback(f"[警告] 第 {i+1} 集无法建立短路径映射，跳过: {e2}")
                        continue
                out.append(dst)

            if log_callback:
                mode = "硬链接" if failed_link == 0 else f"硬链接 + {failed_link} 个回退复制"
                log_callback(
                    f"[防重] 分集路径过长（原 {raw_len} 字符），已映射到短路径暂存区 "
                    f"({mode})，命令行长度压缩至 {sum(len(p)+6 for p in out)} 字符"
                )

            # 链接数量对不上说明有集没处理成功，宁可报错也不要悄悄少拼几集
            if len(out) != len(files):
                raise RuntimeError(
                    f"短路径映射不完整（{len(out)}/{len(files)}），请检查源文件是否可读"
                )
            return out

        def _execute_cmd(ffmpeg_args: List[str], desc: str,
                         progress_range: Optional[tuple] = None,
                         seg_duration: Optional[float] = None) -> bool:
            """执行 ffmpeg 命令。

            progress_range=(lo, hi) 指定本命令在整体进度中的区间，
            配合 seg_duration 把单条命令的时长映射到 [lo, hi]。
            两阶段模式下每集单独跑，必须传这两个参数，否则会用整片总时长
            去算单集进度，表现为进度条卡在「第 1 集的 00:32」反复跳动。
            """
            if log_callback:
                log_callback(f"[执行] {desc}...")
            try:
                self.process = subprocess.Popen(
                    ffmpeg_args,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    universal_newlines=True,
                    encoding='utf-8',
                    errors='ignore',
                    **get_silent_kwargs()
                )

                time_pattern = re.compile(r"time=(\d+):(\d+):(\d+\.\d+)")
                # 进度映射：优先用调用方给的分段区间，否则退回整片模式
                if progress_range and seg_duration and seg_duration > 0:
                    lo, hi = progress_range
                    denom = seg_duration
                elif total_duration > 0:
                    lo, hi = 0.0, concat_weight
                    denom = total_duration
                else:
                    lo = hi = denom = None

                stderr_lines = []
                last_emit = 0.0
                for line in self.process.stdout:
                    if self.is_cancelled:
                        break
                    line_str = line.strip()
                    stderr_lines.append(line_str)
                    if len(stderr_lines) > 50:
                        stderr_lines.pop(0)
                    if log_callback and ("frame=" in line_str or "size=" in line_str or "Error" in line_str or "error" in line_str):
                        log_callback(line_str)

                    match = time_pattern.search(line_str)
                    if match and denom:
                        h, m, s = match.groups()
                        current_sec = int(h) * 3600 + int(m) * 60 + float(s)
                        ratio = min(0.999, current_sec / denom)
                        progress = lo + (hi - lo) * ratio
                        # 节流：ffmpeg 每秒刷新多次，UI 不需要这么密
                        now = time.time()
                        if progress_callback and (now - last_emit) >= 0.25:
                            last_emit = now
                            progress_callback(
                                progress,
                                f"{desc}: {MediaInfo.format_duration(current_sec)} / "
                                f"{MediaInfo.format_duration(denom)}"
                            )

                self.process.wait()
                cmd_success = (self.process.returncode == 0) and not self.is_cancelled
                self.last_ffmpeg_error = "\n".join(stderr_lines[-20:]) if not cmd_success else ""

                try:
                    log_dir = os.path.join(get_base_dir(), "cache")
                    os.makedirs(log_dir, exist_ok=True)
                    with open(os.path.join(log_dir, "ffmpeg_merge.log"), "a", encoding="utf-8") as f_log:
                        f_log.write(f"\n--- Merge Run {time.strftime('%Y-%m-%d %H:%M:%S')} (ReturnCode={self.process.returncode}) [{desc}] ---\n")
                        f_log.write(f"Cmd: {' '.join(ffmpeg_args)}\n")
                        f_log.write("\n".join(stderr_lines[-30:]) + "\n")
                except Exception:
                    pass

                return cmd_success
            except Exception as e:
                self.last_ffmpeg_error = str(e)
                if log_callback:
                    log_callback(f"[异常] 命令执行出错: {e}")
                return False

        # 防重模式：先按预估命令行长度决定走单次编码还是两阶段
        def _probe_all(files: List[str]) -> List[Dict]:
            """一次 ffprobe 拿到时长 + 分辨率 + 是否含音轨，并发执行。

            原来是每集 2 次 ffprobe（get_video_info 一次、_all_have_audio 一次），
            133 集 = 266 次进程启动。合并成 1 次并 8 路并发后降到约 1/16 的开销。
            """
            def one(f):
                cmd = [
                    FFPROBE_PATH, "-v", "quiet", "-print_format", "json",
                    "-show_format", "-show_streams", f,
                ]
                try:
                    r = subprocess.run(cmd, capture_output=True, text=True,
                                       encoding="utf-8", errors="ignore", **get_silent_kwargs())
                    d = json.loads(r.stdout or "{}")
                    v = next((s for s in d.get("streams", [])
                              if s.get("codec_type") == "video"), {})
                    has_a = any(s.get("codec_type") == "audio" for s in d.get("streams", []))
                    return {
                        "duration": float(d.get("format", {}).get("duration") or 0.0),
                        "width": int(v.get("width") or 1080),
                        "height": int(v.get("height") or 1920),
                        "has_audio": has_a,
                    }
                except Exception:
                    return {"duration": 0.0, "width": 1080, "height": 1920, "has_audio": True}

            from concurrent.futures import ThreadPoolExecutor
            try:
                with ThreadPoolExecutor(max_workers=8) as pool:
                    return list(pool.map(one, files))
            except Exception:
                return [one(f) for f in files]

        def _execute_cmd_silent(cmd: List[str], dur: float, on_progress) -> bool:
            """并行安全的执行器：不写 self.process，只回传进度。

            并行跑 N 路时不能共用 self.process（会互相覆盖 returncode），
            所以每条命令独立起 Popen，进度用相对比例回传给调用方汇总。
            """
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    universal_newlines=True,
                    encoding="utf-8",
                    errors="ignore",
                    **get_silent_kwargs(),
                )
            except OSError as e:
                # WinError 206 等启动失败在这里被捕获，而不是崩掉整个线程
                if log_callback:
                    log_callback(f"[异常] 子进程启动失败: {e}")
                return False

            pat = re.compile(r"time=(\d+):(\d+):(\d+\.\d+)")
            last = 0.0
            tail: List[str] = []
            # 读 stderr 拿进度；ffmpeg 的进度只走 stderr
            for line in proc.stderr:
                if self.is_cancelled:
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    break
                line = line.strip()
                if line:
                    tail.append(line)
                    if len(tail) > 40:
                        tail.pop(0)
                m = pat.search(line)
                if m and dur > 0:
                    h, mi, s = m.groups()
                    cur = int(h) * 3600 + int(mi) * 60 + float(s)
                    now = time.time()
                    if now - last >= 0.2:
                        last = now
                        try:
                            on_progress(min(0.999, cur / dur))
                        except Exception:
                            pass

            proc.wait()
            if proc.returncode != 0 and not self.is_cancelled:
                self.last_ffmpeg_error = "\n".join(tail[-15:])
            try:
                on_progress(1.0)
            except Exception:
                pass
            return proc.returncode == 0

        def _build_seg_plan(files: List[str], metas: List[Dict]) -> List[Dict]:
            from engine.fingerprint import compute_segment_trim
            plan: List[Dict] = []
            if hook_intro and len(files) >= 3:
                cand_idxs: List[int] = []
                for frac in (0.38, 0.70):
                    idx = max(1, min(len(files) - 1, int(len(files) * frac)))
                    if idx not in cand_idxs:
                        cand_idxs.append(idx)
                for h_i, src_idx in enumerate(cand_idxs):
                    dur = float(metas[src_idx].get("duration") or 0.0)
                    if dur >= 12.0:
                        st = min(max(2.0, dur * 0.30), dur - 5.2)
                        ed = min(dur - 0.5, st + 4.5)
                        if ed > st + 1.0:
                            plan.append({
                                "file": files[src_idx],
                                "meta": metas[src_idx],
                                "trim": (st, ed),
                                "seg_idx": 9000 + h_i,
                                "is_hook": True,
                            })
            for i, vf in enumerate(files):
                m = metas[i]
                tb = compute_segment_trim(fp_params, float(m.get("duration") or 0.0), seg_idx=i)
                plan.append({
                    "file": vf,
                    "meta": m,
                    "trim": tb,
                    "seg_idx": i,
                    "is_hook": False,
                })
            return plan

        def _definger_needs_two_stage() -> bool:
            """估算单次编码方案的命令行长度，超安全阈值就转两阶段。

            阈值取 24000 而不是 32767：CreateProcess 上限是 32767（含环境块），
            留出余量避免环境变量多的机器上仍然踩线。
            """
            from engine.fingerprint import build_filtergraph
            try:
                probe_info = MediaInfo.get_video_info(video_files[0]) if video_files else {}
                w = int(probe_info.get("width") or 1080)
                h = int(probe_info.get("height") or 1920)
                est_segs = len(video_files) + (2 if hook_intro and len(video_files) >= 3 else 0)
                fg = build_filtergraph(fp_params, w, h, est_segs, has_audio=True, defer_audio_fx=remove_bgm)
                path_len = sum(len(os.path.abspath(f)) + 6 for f in video_files)
                estimate = len(fg) + path_len + 260
                if log_callback and estimate > 24000:
                    log_callback(
                        f"[防重] 单次编码预估命令行 {estimate} 字符，"
                        f"超过安全阈值 24000（系统上限 32767），改用两阶段方案"
                    )
                return estimate > 24000
            except Exception:
                return len(video_files) > 35

        use_two_stage = defingerprint and fp_params is not None and _definger_needs_two_stage()

        def _build_transcode_cmd(vcodec: str) -> List[str]:
            # 防重模式：走多输入 filter_complex，一次性完成拼接与全部指纹扰动
            if defingerprint and fp_params and not use_two_stage:
                return _build_definger_cmd(vcodec)

            first_info = MediaInfo.get_video_info(video_files[0]) if video_files else {}
            in_w = first_info.get("width", 0)
            in_h = first_info.get("height", 0)
            is_portrait = in_h > in_w

            v_filters = []
            if crop_percent > 0:
                crop_w = f"in_w*{1.0 - crop_percent}"
                crop_h = f"in_h*{1.0 - crop_percent}"
                v_filters.append(f"crop={crop_w}:{crop_h}")
                if is_portrait:
                    v_filters.append("scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2")
                else:
                    v_filters.append("scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2")

            if speed_factor != 1.0:
                pts_scale = 1.0 / speed_factor
                v_filters.append(f"setpts={pts_scale}*PTS")

            vf_str = ",".join(v_filters) if v_filters else None

            a_filters = []
            if speed_factor != 1.0:
                a_filters.append(f"atempo={speed_factor}")
            # 当启用消除背景音乐时，将响度标准化延后到纯净人声分离阶段执行，避免原BGM拉偏响度计算
            if normalize_audio and not remove_bgm:
                a_filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")
            af_str = ",".join(a_filters) if a_filters else None

            t_cmd = [
                FFMPEG_PATH,
                "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", list_txt_path,
            ]
            if vf_str:
                t_cmd.extend(["-vf", vf_str])
            t_cmd.extend([
                "-c:v", vcodec,
                "-preset", "veryfast" if vcodec == "libx264" else "p4",
                "-b:v", "4500k",
                "-maxrate", "6000k",
                "-bufsize", "9000k",
            ])
            if af_str:
                t_cmd.extend(["-af", af_str])
            t_cmd.extend([
                "-c:a", "aac",
                "-b:a", "192k",
            ])
            if not remove_bgm:
                t_cmd.extend(["-movflags", "+faststart"])
            t_cmd.append(target_out)
            return t_cmd

        def _build_definger_cmd(vcodec: str) -> List[str]:
            """防重模式（单次编码）专用命令：多输入 + 单次编码全链路扰动。"""
            from engine.fingerprint import (
                build_filtergraph, strip_metadata_args, encode_args, audio_encode_args,
            )

            short_inputs = _make_short_inputs(video_files)
            metas = _probe_all(short_inputs)
            seg_plan = _build_seg_plan(short_inputs, metas)

            first_m = metas[0] if metas else {}
            in_w = int(first_m.get("width") or 1080)
            in_h = int(first_m.get("height") or 1920)
            all_have_audio = all(m.get("has_audio", True) for m in metas)

            seg_trims = [seg["trim"] for seg in seg_plan]
            fg = build_filtergraph(
                fp_params,
                in_w,
                in_h,
                len(seg_plan),
                has_audio=all_have_audio,
                seg_trims=seg_trims,
                defer_audio_fx=remove_bgm,
            )

            cmd: List[str] = [FFMPEG_PATH, "-y"]
            for seg in seg_plan:
                cmd.extend(["-i", seg["file"]])
            cmd.extend(["-filter_complex", fg])
            cmd.extend(["-map", "[outv]"])
            if all_have_audio:
                cmd.extend(["-map", "[outa]"])

            cmd.extend(strip_metadata_args())
            cmd.extend(encode_args(fp_params, vcodec))
            if all_have_audio:
                cmd.extend(audio_encode_args())
            if not remove_bgm:
                cmd.extend(["-movflags", "+faststart"])
            cmd.append(target_out)
            return cmd

        def _all_have_audio(files: List[str]) -> bool:
            for vf in files:
                cmd_probe = [
                    FFPROBE_PATH, "-v", "quiet", "-select_streams", "a",
                    "-show_entries", "stream=index", "-of", "csv=p=0", vf,
                ]
                try:
                    r = subprocess.run(cmd_probe, capture_output=True, text=True,
                                       encoding="utf-8", errors="ignore", **get_silent_kwargs())
                    if not (r.stdout or "").strip():
                        return False
                except Exception:
                    return False
            return True

        def _run_definger_two_stage(vcodec: str) -> bool:
            """两阶段防重：逐集扰动落盘（含可选高能片头与头尾微裁） → concat 拼接。"""
            from engine.fingerprint import (
                build_single_filtergraph, strip_metadata_args,
                encode_args, audio_encode_args,
            )

            seg_dir = os.path.join(out_dir, f"._tmp_fp_seg_{os.getpid()}_{int(time.time() * 1000)}")
            os.makedirs(seg_dir, exist_ok=True)
            created_temp_dirs.append(seg_dir)
            seg_paths: List[str] = []

            stage_a_span = 0.90

            raw_meta = _probe_all(video_files)
            seg_plan = _build_seg_plan(video_files, raw_meta)
            total_seg = max(1, len(seg_plan))

            seg_durations = []
            for seg in seg_plan:
                if seg["trim"] is not None:
                    seg_durations.append(max(0.5, seg["trim"][1] - seg["trim"][0]))
                else:
                    seg_durations.append(seg["meta"]["duration"] or 1.0)
            grand_total = sum(seg_durations) or float(total_seg)

            try:
                cpu = os.cpu_count() or 4
            except Exception:
                cpu = 4
            workers = max(1, min(4, max(1, cpu // 2)))
            if os.environ.get("CPM_FP_FORCE_SERIAL") == "1":
                workers = 1

            fp_local = dict(fp_params)
            fp_local["threads"] = 0

            if log_callback and workers > 1:
                log_callback(f"[防重] 并行处理 {workers} 路，逐段扰动与合片流水线执行（共 {total_seg} 段）")

            completed_seg = [0]
            progress_lock = threading.Lock()
            dur_done = [0.0] * total_seg
            _last_prog = [0.0]

            def _do_one(i: int) -> bool:
                seg = seg_plan[i]
                vf = seg["file"]
                try:
                    meta = seg["meta"]
                    in_w = meta["width"]
                    in_h = meta["height"]
                    has_a = meta["has_audio"]

                    fg = build_single_filtergraph(
                        fp_local,
                        in_w,
                        in_h,
                        seg_idx=seg["seg_idx"],
                        has_audio=has_a,
                        trim_bounds=seg["trim"],
                        defer_audio_fx=remove_bgm,
                    )
                    seg_out = os.path.join(seg_dir, f"{i:04d}.mp4")

                    seg_cmd = [FFMPEG_PATH, "-y"]
                    seg_cmd.extend(["-i", os.path.abspath(vf)])
                    seg_cmd.extend(["-filter_complex", fg])
                    seg_cmd.extend(["-map", "[outv]"])
                    if has_a:
                        seg_cmd.extend(["-map", "[outa]"])
                    seg_cmd.extend(strip_metadata_args())
                    seg_cmd.extend(encode_args(fp_local, vcodec))
                    if has_a:
                        seg_cmd.extend(audio_encode_args())
                    seg_cmd.append(seg_out)

                    if log_callback and i == 0:
                        log_callback(
                            f"[防重] 启用两阶段流水线（逐段防重 → 无缝合片）。单段命令行 "
                            f"{len(subprocess.list2cmdline(seg_cmd))} 字符。"
                        )

                    seg_dur = seg_durations[i] or 1.0

                    def _seg_prog(ratio: float, _i=i):
                        with progress_lock:
                            dur_done[_i] = (seg_durations[_i] or 1.0) * max(0.0, min(1.0, ratio))
                            raw = stage_a_span * (sum(dur_done) / grand_total)
                            n_done = completed_seg[0]
                            if raw > _last_prog[0]:
                                _last_prog[0] = raw
                            val = _last_prog[0]
                        if progress_callback:
                            progress_callback(val, f"指纹扰动 {n_done}/{total_seg} 段")

                    return _execute_cmd_silent(seg_cmd, seg_dur, _seg_prog)
                except Exception as e:
                    if log_callback:
                        log_callback(f"[异常] 第 {i+1} 段: {e}")
                    return False

            if workers <= 1:
                for i in range(total_seg):
                    if self.is_cancelled:
                        break
                    if not _do_one(i):
                        if log_callback:
                            log_callback(f"[错误] 第 {i+1} 段处理失败，已中止")
                        return False
                    seg_paths.append(os.path.join(seg_dir, f"{i:04d}.mp4"))
                    completed_seg[0] += 1
            else:
                from concurrent.futures import ThreadPoolExecutor, as_completed
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futures = {pool.submit(_do_one, i): i for i in range(total_seg)}
                    failed = []
                    for fut in as_completed(futures):
                        idx = futures[fut]
                        if self.is_cancelled:
                            break
                        try:
                            ok = fut.result()
                        except Exception:
                            ok = False
                        if ok:
                            completed_seg[0] += 1
                            seg_paths.append(os.path.join(seg_dir, f"{idx:04d}.mp4"))
                        else:
                            failed.append(idx + 1)
                    if failed:
                        if log_callback:
                            log_callback(f"[错误] 以下片段处理失败: {failed[:10]}")
                        return False
                seg_paths.sort()

            if self.is_cancelled or len(seg_paths) != len(seg_plan):
                return False

            # 阶段 B：无损拼接（进度 90% → 99%）
            if progress_callback:
                progress_callback(stage_a_span, "逐集扰动完成，正在无缝合成长片...")
            seg_list = os.path.join(seg_dir, "_concat.txt")
            with open(seg_list, "w", encoding="utf-8") as lf:
                for p in seg_paths:
                    lf.write(f"file '{os.path.abspath(p).replace(chr(92), '/')}'\n")

            join_cmd = [FFMPEG_PATH, "-y", "-f", "concat", "-safe", "0", "-i", seg_list]
            if remove_bgm:
                # 消 BGM 需要重新编码音频，所以先落到临时文件
                join_cmd.extend(["-c", "copy", "-map_metadata", "-1",
                                 "-fflags", "+bitexact", temp_raw_output])
                join_out = temp_raw_output
            else:
                join_cmd.extend(["-c", "copy", "-map_metadata", "-1",
                                 "-fflags", "+bitexact", "-movflags", "+faststart", target_out])
                join_out = target_out

            # concat 用 -c copy 很快，但 stderr 里仍有 time= 可以映射进度
            ok = _execute_cmd(
                join_cmd, "无缝合成长片",
                progress_range=(stage_a_span, 0.99),
                seg_duration=grand_total,
            )
            if not ok:
                return False

            # 清理逐集中间片
            try:
                import shutil as _sh
                _sh.rmtree(seg_dir, ignore_errors=True)
            except Exception:
                pass
            return True



        success = False
        try:
            if mode == "direct_copy":
                first_info = MediaInfo.get_video_info(video_files[0]) if video_files else {}
                v_codec = first_info.get("codec", "").lower()
                cmd = [
                    FFMPEG_PATH,
                    "-y",
                    "-f", "concat",
                    "-safe", "0",
                    "-i", list_txt_path,
                    "-c", "copy",
                    "-avoid_negative_ts", "make_zero",
                    "-fflags", "+genpts",
                ]
                if "hevc" in v_codec or "h265" in v_codec or "bytevc1" in v_codec:
                    cmd.extend(["-tag:v", "hvc1"])
                if not remove_bgm:
                    cmd.extend(["-movflags", "+faststart"])
                cmd.append(target_out)
                success = _execute_cmd(cmd, "极速无损流复制合并 (零重编码)")
                if not success and not self.is_cancelled:
                    if log_callback:
                        log_callback("[提示] 检测到分集码流或时间戳存在微差异，正在自动无缝降级为【标准化智能转码合并】以保证100%成功率...")
                    t_cmd = _build_transcode_cmd("libx264")
                    success = _execute_cmd(t_cmd, "标准化 CPU 容错转码合并")
            else:
                chosen_vcodec = "libx264"
                if "nvenc" in encoder.lower():
                    chosen_vcodec = "h264_nvenc"
                elif "qsv" in encoder.lower():
                    chosen_vcodec = "h264_qsv"
                elif "amf" in encoder.lower():
                    chosen_vcodec = "h264_amf"
                elif encoder == "auto":
                    hw = self.check_hardware_encoders()
                    if any("nvenc" in h for h in hw):
                        chosen_vcodec = "h264_nvenc"
                    elif any("qsv" in h for h in hw):
                        chosen_vcodec = "h264_qsv"
                    elif any("amf" in h for h in hw):
                        chosen_vcodec = "h264_amf"

                if use_two_stage:
                    success = _run_definger_two_stage(chosen_vcodec)
                    if not success and chosen_vcodec != "libx264" and not self.is_cancelled:
                        if log_callback:
                            log_callback("[提示] 硬件编码在两阶段模式下异常，切换 CPU libx264 重试...")
                        success = _run_definger_two_stage("libx264")
                else:
                    t_cmd = _build_transcode_cmd(chosen_vcodec)
                    success = _execute_cmd(t_cmd, f"智能转码合并 ({chosen_vcodec})")
                    if not success and chosen_vcodec != "libx264" and not self.is_cancelled:
                        if log_callback:
                            log_callback(f"[提示] 显卡驱动加速异常，正在自动无损切换为【CPU libx264 稳健编码】继续拼接...")
                        cpu_cmd = _build_transcode_cmd("libx264")
                        success = _execute_cmd(cpu_cmd, "CPU libx264 稳健转码合并")

            if success and remove_bgm and not self.is_cancelled:
                if log_callback:
                    log_callback("[信息] 分集拼接完成，正在启动 AI 背景音乐处理引擎 (无损透传画面与字幕，防 YouTube 版权识别)...")
                if progress_callback:
                    progress_callback(concat_weight, "分集已拼合，正在启动 AI 人声分离与音频防重...")
                from engine.audio_bgm import AudioBGMProcessor, ensure_builtin_ambient_bgm
                bgm_proc = AudioBGMProcessor()
                self._active_bgm_processor = bgm_proc

                def _bgm_prog(p: float, m: str):
                    scaled = concat_weight + (1.0 - concat_weight) * max(0.0, min(1.0, p))
                    if progress_callback:
                        progress_callback(scaled, m)

                extra_fx = None
                noise_db = 0.0
                noise_seed = 12345
                final_norm = normalize_audio
                if defingerprint and fp_params:
                    from engine.fingerprint import build_standalone_audio_fx_chain
                    extra_fx = build_standalone_audio_fx_chain(fp_params)
                    noise_db = float(fp_params.get("audio_noise_db") or 0.0)
                    noise_seed = int(fp_params.get("seed") or 12345)
                    if float(fp_params.get("norm_i") or 0.0) < 0:
                        final_norm = True

                bgm_mode = "remove"
                bgm_path = None
                bgm_vol = 0.0
                vocal_vol = 1.0
                if ambient_bgm_bed:
                    try:
                        bgm_path = ensure_builtin_ambient_bgm()
                        bgm_mode = "replace"
                        bgm_vol = 0.075
                        vocal_vol = 1.05
                    except Exception as e_amb:
                        if log_callback:
                            log_callback(f"[警告] 内置氛围底乐生成失败，回退为纯去伴奏: {e_amb}")

                try:
                    success = bgm_proc.process_video(
                        input_video=temp_raw_output,
                        output_video=output_file,
                        mode=bgm_mode,
                        engine="ai",
                        bgm_audio_path=bgm_path,
                        vocal_volume=vocal_vol,
                        bgm_volume=bgm_vol,
                        normalize_audio=final_norm,
                        progress_callback=_bgm_prog,
                        log_callback=log_callback,
                        extra_audio_filter=extra_fx,
                        audio_noise_db=noise_db,
                        audio_noise_seed=noise_seed,
                    )
                    if not success:
                        self.last_ffmpeg_error = bgm_proc.last_error or "消除背景音乐失败"
                finally:
                    self._active_bgm_processor = None

            if success:
                if progress_callback:
                    progress_callback(1.0, "合并完成！")
                if log_callback:
                    try:
                        log_callback(f"[成功] 视频合并圆满成功！输出文件: {output_file}")
                    except Exception:
                        pass
                return True
            else:
                if log_callback:
                    try:
                        ret_c = getattr(self.process, 'returncode', 'unknown')
                        log_callback(f"[警告] 任务未正常结束 (退出码: {ret_c})")
                    except Exception:
                        pass
                return False
        except Exception as e:
            if log_callback:
                try:
                    log_callback(f"[异常] 执行出错: {e}")
                except Exception:
                    pass
            return False
        finally:
            for tmp_p in (list_txt_path, temp_raw_output):
                if tmp_p and os.path.exists(tmp_p):
                    try:
                        os.remove(tmp_p)
                    except Exception:
                        pass
            # 清理所有暂存目录（硬链接短路径与两阶段分集目录），避免失败/取消后残留
            for d_p in set([short_input_dir] + created_temp_dirs):
                if d_p and os.path.isdir(d_p):
                    try:
                        import shutil as _sh
                        _sh.rmtree(d_p, ignore_errors=True)
                    except Exception:
                        pass
