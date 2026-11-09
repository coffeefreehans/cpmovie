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
        progress_callback: Optional[Callable[[float, str], None]] = None,
        log_callback: Optional[Callable[[str], None]] = None
    ) -> bool:
        """
        核心合并逻辑：
        - 完全保留原片字幕（不进行重写/覆盖，直接随视频流原汁原味透传）
        - 支持秒级极速流复制合并（direct_copy）与智能转码合并（transcode）
        - 具备双重自动降级容错机制：
          1. 极速流拼接遇到流参数微差异时，自动无损转为 CPU libx264 智能转码合并
          2. 硬件加速（NVENC/QSV/AMF）异常时，自动无损降级为 CPU libx264 稳健编码
        """
        self.is_cancelled = False
        if not video_files:
            if log_callback:
                log_callback("[错误] 没有指定任何要合并的视频文件！")
            return False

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
        try:
            with open(list_txt_path, "w", encoding="utf-8") as lf:
                for vf in video_files:
                    escaped = os.path.abspath(vf).replace('\\', '/').replace("'", "'\\''")
                    lf.write(f"file '{escaped}'\n")
        except Exception as e:
            if log_callback:
                log_callback(f"[错误] 生成文件列表失败: {e}")
            return False

        def _execute_cmd(ffmpeg_args: List[str], desc: str) -> bool:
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
                stderr_lines = []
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
                    if match and total_duration > 0:
                        h, m, s = match.groups()
                        current_sec = int(h) * 3600 + int(m) * 60 + float(s)
                        raw_progress = min(0.99, current_sec / total_duration)
                        progress = raw_progress * concat_weight
                        if progress_callback:
                            stage_prefix = "拼接阶段" if remove_bgm else "已处理"
                            progress_callback(progress, f"{stage_prefix}: {MediaInfo.format_duration(current_sec)} / {MediaInfo.format_duration(total_duration)}")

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

        def _build_transcode_cmd(vcodec: str) -> List[str]:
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

                t_cmd = _build_transcode_cmd(chosen_vcodec)
                success = _execute_cmd(t_cmd, f"智能转码合并 ({chosen_vcodec})")
                if not success and chosen_vcodec != "libx264" and not self.is_cancelled:
                    if log_callback:
                        log_callback(f"[提示] 显卡驱动加速异常，正在自动无损切换为【CPU libx264 稳健编码】继续拼接...")
                    cpu_cmd = _build_transcode_cmd("libx264")
                    success = _execute_cmd(cpu_cmd, "CPU libx264 稳健转码合并")

            if success and remove_bgm and not self.is_cancelled:
                if log_callback:
                    log_callback("[信息] 分集拼接完成，正在启动 AI 背景音乐消除引擎 (画质与字幕无损透传，防 YouTube 版权识别)...")
                if progress_callback:
                    progress_callback(concat_weight, "分集已拼合，正在启动 AI 消除背景音乐...")
                from engine.audio_bgm import AudioBGMProcessor
                bgm_proc = AudioBGMProcessor()
                self._active_bgm_processor = bgm_proc

                def _bgm_prog(p: float, m: str):
                    scaled = concat_weight + (1.0 - concat_weight) * max(0.0, min(1.0, p))
                    if progress_callback:
                        progress_callback(scaled, m)

                try:
                    success = bgm_proc.process_video(
                        input_video=temp_raw_output,
                        output_video=output_file,
                        mode="remove",
                        engine="ai",
                        normalize_audio=normalize_audio,
                        progress_callback=_bgm_prog,
                        log_callback=log_callback,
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
