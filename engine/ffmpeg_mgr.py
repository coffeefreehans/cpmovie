import os
import sys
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
    def __init__(self):
        self.process: Optional[subprocess.Popen] = None
        self.is_cancelled = False

    def check_hardware_encoders(self) -> List[str]:
        """检测当前系统支持的硬件编码器"""
        encoders = ["libx264 (CPU优质编码)"]
        try:
            cmd = [FFMPEG_PATH, "-hide_banner", "-encoders"]
            res = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore', **get_silent_kwargs())
            output = res.stdout
            if "h264_nvenc" in output:
                encoders.insert(0, "h264_nvenc (NVIDIA显卡硬件极速加速)")
            if "h264_qsv" in output:
                encoders.append("h264_qsv (Intel核显加速)")
            if "h264_amf" in output:
                encoders.append("h264_amf (AMD显卡加速)")
        except Exception:
            pass
        return encoders

    def cancel(self):
        self.is_cancelled = True
        if self.process:
            try:
                self.process.terminate()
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
        progress_callback: Optional[Callable[[float, str], None]] = None,
        log_callback: Optional[Callable[[str], None]] = None
    ) -> bool:
        """
        核心合并逻辑：
        - 完全保留原片字幕（不进行重写/覆盖，直接随视频流原汁原味透传）
        - 支持秒级极速流复制合并（direct_copy）
        - 支持标准化转码与微重构过审合并（transcode）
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
            log_callback(f"[信息] 使用合并模式: {'【极速无损合并 (零重编码，几十秒完成)】' if mode == 'direct_copy' else '【智能标准化转码合并】'}")

        # 2. 生成 concat 文件列表
        list_txt_path = os.path.join(os.path.dirname(output_file), "_temp_concat_list.txt")
        try:
            with open(list_txt_path, "w", encoding="utf-8") as lf:
                for vf in video_files:
                    # FFmpeg 要求转义单引号
                    escaped = vf.replace("'", "'\\''")
                    lf.write(f"file '{escaped}'\n")
        except Exception as e:
            if log_callback:
                log_callback(f"[错误] 生成文件列表失败: {e}")
            return False

        # 3. 构建 FFmpeg 命令
        creation_flag = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0

        if mode == "direct_copy" and crop_percent == 0.0 and speed_factor == 1.0 and not normalize_audio:
            # 极速流复制合并 (无损，保留所有字幕、音频流)
            cmd = [
                FFMPEG_PATH,
                "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", list_txt_path,
                "-c", "copy",
                "-movflags", "+faststart",
                output_file
            ]
        else:
            # 智能转码合并：支持微裁切、微变速、音量标准化，保留原片字幕流
            # 确定编码器
            chosen_vcodec = "libx264"
            if "nvenc" in encoder.lower():
                chosen_vcodec = "h264_nvenc"
            elif "qsv" in encoder.lower():
                chosen_vcodec = "h264_qsv"
            elif encoder == "auto":
                hw = self.check_hardware_encoders()
                if any("nvenc" in h for h in hw):
                    chosen_vcodec = "h264_nvenc"

            # 视频滤镜构建
            v_filters = []
            if crop_percent > 0:
                # 裁切四周 (例如 2%)
                crop_w = f"in_w*{1.0 - crop_percent}"
                crop_h = f"in_h*{1.0 - crop_percent}"
                v_filters.append(f"crop={crop_w}:{crop_h}")
                v_filters.append("scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2")
            else:
                v_filters.append("scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2")

            if speed_factor != 1.0:
                # 视频微加速 pts
                pts_scale = 1.0 / speed_factor
                v_filters.append(f"setpts={pts_scale}*PTS")

            vf_str = ",".join(v_filters)

            # 音频滤镜构建
            a_filters = []
            if speed_factor != 1.0:
                a_filters.append(f"atempo={speed_factor}")
            if normalize_audio:
                a_filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")
            af_str = ",".join(a_filters) if a_filters else None

            cmd = [
                FFMPEG_PATH,
                "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", list_txt_path,
                "-vf", vf_str,
                "-c:v", chosen_vcodec,
                "-preset", "fast" if chosen_vcodec == "libx264" else "p4",
                "-b:v", "4500k",
                "-maxrate", "6000k",
                "-bufsize", "9000k",
            ]
            if af_str:
                cmd.extend(["-af", af_str])
            cmd.extend([
                "-c:a", "aac",
                "-b:a", "192k",
                "-movflags", "+faststart",
                output_file
            ])

        if log_callback:
            log_callback(f"[执行] 启动拼接任务...")

        # 4. 运行并监控进度
        try:
            self.process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                universal_newlines=True,
                encoding='utf-8',
                errors='ignore',
                **get_silent_kwargs()
            )

            time_pattern = re.compile(r"time=(\d+):(\d+):(\d+\.\d+)")

            for line in self.process.stdout:
                if self.is_cancelled:
                    break
                line_str = line.strip()
                if log_callback and ("frame=" in line_str or "size=" in line_str or "Error" in line_str):
                    log_callback(line_str)

                # 解析进度
                match = time_pattern.search(line_str)
                if match and total_duration > 0:
                    h, m, s = match.groups()
                    current_sec = int(h) * 3600 + int(m) * 60 + float(s)
                    progress = min(0.99, current_sec / total_duration)
                    if progress_callback:
                        progress_callback(progress, f"已处理: {MediaInfo.format_duration(current_sec)} / {MediaInfo.format_duration(total_duration)}")

            self.process.wait()
            success = (self.process.returncode == 0) and not self.is_cancelled
            
            # 清理临时列表
            if os.path.exists(list_txt_path):
                try:
                    os.remove(list_txt_path)
                except Exception:
                    pass

            if success:
                if progress_callback:
                    progress_callback(1.0, "合并完成！")
                if log_callback:
                    log_callback(f"🎉 视频合并圆满成功！输出文件: {output_file}")
                return True
            else:
                if log_callback:
                    log_callback(f"[警告] 任务未正常结束 (退出码: {self.process.returncode})")
                return False

        except Exception as e:
            if log_callback:
                log_callback(f"[异常] 执行出错: {e}")
            return False
