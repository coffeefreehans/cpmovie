import gc
import os
import sys
import re
import time
import json
import wave
import shutil
import threading
import subprocess
from typing import Optional, Callable, Dict, Any, List, Tuple

import numpy as np
import requests
import onnxruntime as ort

from engine.config_store import get_user_data_dir, get_base_dir
from engine.ffmpeg_mgr import FFMPEG_PATH, FFPROBE_PATH, get_silent_kwargs


VOCAL_MODEL_FILENAME = "Kim_Vocal_2.onnx"
VOCAL_MODEL_MIN_BYTES = 50 * 1024 * 1024  # ~66.7 MB official size
VOCAL_MODEL_URLS = [
    "https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/Kim_Vocal_2.onnx",
    "https://ghfast.top/https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/Kim_Vocal_2.onnx",
    "https://mirror.ghproxy.com/https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/Kim_Vocal_2.onnx",
]

# Official UVR MDX-Net Kim_Vocal_2 inference configuration
MDX_SAMPLE_RATE = 44100
MDX_N_FFT = 7680
MDX_HOP_LENGTH = 1024
MDX_DIM_F = 3072
MDX_DIM_T = 256
MDX_COMPENSATE = 1.009
MDX_TRIM = MDX_N_FFT // 2                    # 3840
MDX_CHUNK_SIZE = MDX_HOP_LENGTH * (MDX_DIM_T - 1)  # 261120
MDX_GEN_SIZE = MDX_CHUNK_SIZE - 2 * MDX_TRIM       # 253440
MDX_XFADE = 1024
MDX_STEP = MDX_GEN_SIZE - MDX_XFADE                # 252416

BGM_VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".flv", ".ts", ".webm", ".avi", ".m4v"}
BGM_AUDIO_EXTS = {".mp3", ".wav", ".aac", ".m4a", ".flac", ".ogg"}
BGM_MEDIA_EXTS = BGM_VIDEO_EXTS | BGM_AUDIO_EXTS


def suggest_bgm_output_path(
    input_path: str,
    mode: str = "remove",
    output_dir: Optional[str] = None,
) -> str:
    """生成不会覆盖原片的默认输出路径（保留扩展名并附加 _去音乐 / _换音乐 后缀）"""
    suffix = "_换音乐" if mode == "replace" else "_去音乐"
    in_abs = os.path.abspath(input_path)
    target_dir = os.path.abspath(output_dir.strip()) if (output_dir and output_dir.strip()) else os.path.dirname(in_abs)
    stem, ext = os.path.splitext(os.path.basename(in_abs))
    stem = re.sub(r"_(?:去音乐|换音乐)$", "", stem)
    ext = ext or ".mp4"
    return os.path.join(target_dir, f"{stem}{suffix}{ext}")


def ensure_builtin_ambient_bgm(duration_sec: float = 32.0) -> str:
    """生成并缓存一段纯数学合成的零版权柔和氛围铺底音垫 (.wav)，可无限无缝循环。"""
    cache_dir = os.path.join(get_user_data_dir(), "cache")
    os.makedirs(cache_dir, exist_ok=True)
    out_path = os.path.join(cache_dir, "builtin_ambient_pad_v1.wav")
    if os.path.isfile(out_path) and os.path.getsize(out_path) > 1024 * 100:
        return out_path

    sr = 44100
    n = int(sr * max(12.0, duration_sec))
    t = np.linspace(0.0, float(n) / sr, n, endpoint=False, dtype=np.float32)

    # 柔和影视氛围和弦频点（确保周期与 duration 整数对齐以无缝循环）
    base_freqs = [146.83, 220.00, 293.66, 369.99, 440.00]
    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)
    for idx, f0 in enumerate(base_freqs):
        # 对齐整数周期防止首尾跳转咔嗒声
        cycles = max(1, int(round(f0 * (n / sr))))
        freq_exact = cycles * (sr / float(n))
        lfo_cycles = idx + 2
        lfo = 0.65 + 0.35 * np.sin(2.0 * np.pi * (lfo_cycles * (sr / float(n))) * t + idx * 1.1)
        amp = 0.14 / (idx + 1.0)
        left += amp * lfo * np.sin(2.0 * np.pi * freq_exact * t + idx * 0.4)
        right += amp * lfo * np.sin(2.0 * np.pi * freq_exact * t + idx * 0.4 + 0.45)

    # 叠入极轻微平滑低通环境底息增强自然空间感（向量化瞬间完成）
    rng = np.random.default_rng(20261115)
    kernel = np.ones(24, dtype=np.float32) / 24.0
    raw_n_l = np.convolve(rng.normal(0.0, 0.004, n).astype(np.float32), kernel, mode="same")
    raw_n_r = np.convolve(rng.normal(0.0, 0.004, n).astype(np.float32), kernel, mode="same")
    left = np.clip(left + raw_n_l, -0.8, 0.8)
    right = np.clip(right + raw_n_r, -0.8, 0.8)

    stereo = np.stack([left, right], axis=1)
    pcm = (np.clip(stereo, -0.95, 0.95) * 32767.0).astype("<i2")

    tmp_path = out_path + f".tmp_{os.getpid()}"
    with wave.open(tmp_path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    os.replace(tmp_path, out_path)
    return out_path


def get_vocal_model_dir() -> str:
    d = os.path.join(get_user_data_dir(), "models")
    os.makedirs(d, exist_ok=True)
    return d


def find_vocal_model_path() -> Optional[str]:
    """查找本地已缓存或内置的 AI 人声分离模型 (.onnx)"""
    candidates = [
        os.path.join(get_user_data_dir(), "models", VOCAL_MODEL_FILENAME),
        os.path.join(get_base_dir(), "models", VOCAL_MODEL_FILENAME),
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models", VOCAL_MODEL_FILENAME),
    ]
    if hasattr(sys, "_MEIPASS"):
        candidates.append(os.path.join(sys._MEIPASS, "models", VOCAL_MODEL_FILENAME))
    for p in candidates:
        try:
            if os.path.isfile(p) and os.path.getsize(p) >= VOCAL_MODEL_MIN_BYTES:
                return p
        except Exception:
            pass
    return None


def is_vocal_model_ready() -> bool:
    return find_vocal_model_path() is not None


def download_vocal_model(
    progress_callback: Optional[Callable[[float, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> str:
    """下载并原子缓存 Kim_Vocal_2.onnx 到持久化用户目录"""
    existing = find_vocal_model_path()
    if existing:
        return existing

    target_dir = get_vocal_model_dir()
    target_path = os.path.join(target_dir, VOCAL_MODEL_FILENAME)
    tmp_path = target_path + ".downloading"

    last_err = None
    for idx, url in enumerate(VOCAL_MODEL_URLS):
        if cancel_check and cancel_check():
            raise RuntimeError("用户已取消模型下载")
        try:
            if progress_callback:
                src_tag = "官方源" if idx == 0 else f"加速镜像 {idx}"
                progress_callback(0.02, f"正在连接 {src_tag} 下载 AI 人声分离模型 (~64MB)...")

            with requests.get(url, stream=True, timeout=25) as r:
                r.raise_for_status()
                total = int(r.headers.get("content-length") or 0)
                downloaded = 0
                with open(tmp_path, "wb") as f:
                    for chunk in r.iter_content(chunk_size=256 * 1024):
                        if cancel_check and cancel_check():
                            raise RuntimeError("用户已取消模型下载")
                        if not chunk:
                            continue
                        f.write(chunk)
                        downloaded += len(chunk)
                        if progress_callback and total > 0:
                            pct = min(0.98, downloaded / float(total))
                            mb_d = downloaded / (1024 * 1024)
                            mb_t = total / (1024 * 1024)
                            progress_callback(pct * 0.15, f"正在下载 AI 人声模型: {mb_d:.1f} / {mb_t:.1f} MB")

            if os.path.getsize(tmp_path) < VOCAL_MODEL_MIN_BYTES:
                raise RuntimeError("下载的模型文件不完整")

            os.replace(tmp_path, target_path)
            if progress_callback:
                progress_callback(0.15, "AI 人声分离模型已就绪，开始分离音频...")
            return target_path
        except Exception as e:
            last_err = e
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass
            if cancel_check and cancel_check():
                raise

    raise RuntimeError(f"下载 AI 人声分离模型失败: {last_err}")


class NumpyMDXSTFT:
    """Bit-accurate NumPy equivalent of PyTorch STFT/ISTFT used by UVR MDX-Net."""

    def __init__(self, n_fft: int = MDX_N_FFT, hop_length: int = MDX_HOP_LENGTH, dim_f: int = MDX_DIM_F):
        self.n_fft = n_fft
        self.hop_length = hop_length
        self.dim_f = dim_f
        self.n_bins = n_fft // 2 + 1
        # Periodic Hann window matching torch.hann_window(n_fft, periodic=True)
        self.window = (0.5 * (1.0 - np.cos(2.0 * np.pi * np.arange(n_fft, dtype=np.float64) / n_fft))).astype(np.float32)
        self.win_sq = self.window ** 2

    def stft(self, wave: np.ndarray) -> np.ndarray:
        """wave: (2, T) float32 -> (4, dim_f, n_frames) float32"""
        pad_len = self.n_fft // 2
        padded = np.pad(wave, ((0, 0), (pad_len, pad_len)), mode="reflect")
        c, total_len = padded.shape
        n_frames = 1 + (total_len - self.n_fft) // self.hop_length
        shape = (c, n_frames, self.n_fft)
        strides = (padded.strides[0], padded.strides[1] * self.hop_length, padded.strides[1])
        frames = np.lib.stride_tricks.as_strided(padded, shape=shape, strides=strides)
        spec = np.fft.rfft(frames * self.window, n=self.n_fft, axis=-1)
        spec_f = spec[:, :, : self.dim_f].transpose(0, 2, 1)  # (2, dim_f, n_frames)
        out = np.empty((c * 2, self.dim_f, n_frames), dtype=np.float32)
        out[0::2] = spec_f.real
        out[1::2] = spec_f.imag
        return out

    def istft(self, spec: np.ndarray, expected_len: int) -> np.ndarray:
        """spec: (4, dim_f, n_frames) float32 -> (2, expected_len) float32"""
        ch4, f_dim, n_frames = spec.shape
        c = ch4 // 2
        complex_spec = np.zeros((c, n_frames, self.n_bins), dtype=np.complex64)
        complex_spec[:, :, :f_dim] = (
            spec[0::2].transpose(0, 2, 1) + 1j * spec[1::2].transpose(0, 2, 1)
        )
        frames = np.fft.irfft(complex_spec, n=self.n_fft, axis=-1).astype(np.float32)
        frames *= self.window

        out_len = self.n_fft + self.hop_length * (n_frames - 1)
        out = np.zeros((c, out_len), dtype=np.float32)
        win_sq_sum = np.zeros(out_len, dtype=np.float32)
        for i in range(n_frames):
            s = i * self.hop_length
            e = s + self.n_fft
            out[:, s:e] += frames[:, i, :]
            win_sq_sum[s:e] += self.win_sq
        out /= np.maximum(win_sq_sum, 1e-8)[None, :]
        pad_len = self.n_fft // 2
        return out[:, pad_len : pad_len + expected_len]


# Single shared ONNX Runtime session behind lock so we avoid multi-session arena memory bloat
_ORT_SESSION_LOCK = threading.Lock()
_ORT_SESSION: Optional[ort.InferenceSession] = None
_ORT_SESSION_MODEL_PATH: str = ""


def _get_mdx_session(model_path: str) -> ort.InferenceSession:
    global _ORT_SESSION, _ORT_SESSION_MODEL_PATH
    with _ORT_SESSION_LOCK:
        if _ORT_SESSION is not None and _ORT_SESSION_MODEL_PATH == model_path:
            return _ORT_SESSION
        so = ort.SessionOptions()
        cpu_cnt = os.cpu_count() or 4
        so.intra_op_num_threads = max(2, min(6, (cpu_cnt // 2) if cpu_cnt >= 8 else cpu_cnt))
        so.inter_op_num_threads = 1
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        so.log_severity_level = 3
        _ORT_SESSION = ort.InferenceSession(model_path, sess_options=so, providers=["CPUExecutionProvider"])
        _ORT_SESSION_MODEL_PATH = model_path
        return _ORT_SESSION


def probe_media_streams(file_path: str) -> Dict[str, Any]:
    """探测音视频流信息（时长、是否有视频流/音频流/字幕流、字幕编码）"""
    info: Dict[str, Any] = {
        "duration": 0.0,
        "has_video": False,
        "has_audio": False,
        "has_subtitle": False,
        "video_stream_index": -1,
        "subtitle_codec": "",
        "video_codec": "",
        "audio_codec": "",
        "width": 0,
        "height": 0,
        "valid": False,
    }
    if not file_path or not os.path.exists(file_path):
        return info
    try:
        cmd = [
            FFPROBE_PATH,
            "-v", "quiet",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            file_path,
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore", **get_silent_kwargs())
        if res.returncode == 0 and res.stdout:
            data = json.loads(res.stdout)
            info["duration"] = float(data.get("format", {}).get("duration") or 0.0)
            for s in data.get("streams", []):
                ct = s.get("codec_type", "")
                if ct == "video" and not info["has_video"]:
                    # Ignore attached album art mjpeg inside audio files
                    disp = s.get("disposition", {})
                    if not disp.get("attached_pic"):
                        info["has_video"] = True
                        info["video_stream_index"] = int(s.get("index") if s.get("index") is not None else 0)
                        info["video_codec"] = s.get("codec_name", "")
                        info["width"] = int(s.get("width") or 0)
                        info["height"] = int(s.get("height") or 0)
                elif ct == "audio" and not info["has_audio"]:
                    info["has_audio"] = True
                    info["audio_codec"] = s.get("codec_name", "")
                elif ct == "subtitle" and not info["has_subtitle"]:
                    info["has_subtitle"] = True
                    info["subtitle_codec"] = s.get("codec_name", "")
            if info["duration"] <= 0.0:
                for s in data.get("streams", []):
                    d = float(s.get("duration") or 0.0)
                    if d > info["duration"]:
                        info["duration"] = d
            info["valid"] = info["has_video"] or info["has_audio"]
    except Exception:
        pass
    return info


class AudioBGMProcessor:
    """
    背景音乐消除与替换核心引擎：
    - mode="remove": 提取纯净人声对白，消除原片背景音乐 (防 YouTube Content ID 版权声明)
    - mode="replace": 消除原片背景音乐 (或叠加保留)，并混入指定无版权配乐 (支持音量调节/循环/尾奏淡出)
    - 视频流 -c:v copy 零重编码无损透传，字幕流完整保留；流式分块处理，1~3 小时大长片内存恒定 <120MB。
    """

    def __init__(self):
        self.is_cancelled = False
        self._cancel_lock = threading.Lock()
        self.last_error = ""
        self._decode_proc: Optional[subprocess.Popen] = None
        self._mux_proc: Optional[subprocess.Popen] = None
        self._stft = NumpyMDXSTFT()

    def cancel(self):
        with self._cancel_lock:
            self.is_cancelled = True
        for proc in (self._decode_proc, self._mux_proc):
            if proc is not None:
                try:
                    proc.terminate()
                except Exception:
                    pass

    @staticmethod
    def _fmt_dur(sec: float) -> str:
        h = int(sec // 3600)
        m = int((sec % 3600) // 60)
        s = int(sec % 60)
        return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"

    def _separate_chunk(self, sess: ort.InferenceSession, in_name: str, chunk: np.ndarray) -> np.ndarray:
        """对单个 (2, 261120) 片段执行 AI 人声分离，内含安全峰值归一化与静音跳过优化"""
        peak = float(np.max(np.abs(chunk)))
        if peak < 1e-4:
            # 静音黑场直接跳过神经网络推理
            return np.zeros_like(chunk)

        scale = (peak / 0.75) if peak > 0.02 else 1.0
        norm_chunk = (chunk / scale).astype(np.float32, copy=False)
        spec = self._stft.stft(norm_chunk)
        spec[:, :3, :] = 0.0
        spec_out = sess.run(None, {in_name: spec[None, ...]})[0][0]
        voc = self._stft.istft(spec_out, expected_len=MDX_CHUNK_SIZE)
        return (voc * (MDX_COMPENSATE * scale)).astype(np.float32, copy=False)

    def _build_mux_cmd(
        self,
        input_video: str,
        temp_output: str,
        media_info: Dict[str, Any],
        mode: str,
        engine: str,
        remove_orig_bgm: bool,
        bgm_audio_path: Optional[str],
        vocal_volume: float,
        bgm_volume: float,
        fade_out_sec: float,
        normalize_audio: bool,
        use_pcm_pipe: bool,
        extra_audio_filter: Optional[str] = None,
        audio_noise_db: float = 0.0,
        audio_noise_seed: int = 12345,
    ) -> list:
        cmd = [FFMPEG_PATH, "-y", "-v", "error", "-i", input_video]

        # Input 1 (optional): isolated vocal PCM from Python pipe
        pcm_idx = None
        if use_pcm_pipe:
            pcm_idx = 1
            cmd.extend(["-f", "f32le", "-ar", str(MDX_SAMPLE_RATE), "-ac", "2", "-i", "pipe:0"])

        # Input BGM (for replace mode)
        bgm_idx = None
        if mode == "replace" and bgm_audio_path:
            bgm_idx = 2 if use_pcm_pipe else 1
            cmd.extend(["-stream_loop", "-1", "-i", bgm_audio_path])

        has_vid = bool(media_info.get("has_video", True))
        duration = float(media_info.get("duration") or 0.0)

        # Build audio filter graph
        if use_pcm_pipe:
            base_a_label = f"[{pcm_idx}:a]"
            if engine == "ai":
                # 轻度滤除 85Hz 以下底鼓共振并确保平滑人声底噪
                voc_chain = f"highpass=f=85,volume={vocal_volume:.3f}"
            else:
                # pure fast DSP fallback filter
                voc_chain = f"highpass=f=110,lowpass=f=7200,afftdn=nf=-20,volume={vocal_volume:.3f}"
        else:
            base_a_label = "[0:a]"
            if engine == "fast" and remove_orig_bgm:
                voc_chain = f"highpass=f=115,lowpass=f=7200,afftdn=nf=-22,volume={vocal_volume:.3f}"
            else:
                voc_chain = f"volume={vocal_volume:.3f}"

        filters = []
        if mode == "replace" and bgm_idx is not None:
            if media_info.get("has_audio", True):
                filters.append(f"{base_a_label}{voc_chain}[voc]")
                bgm_parts = [f"aresample={MDX_SAMPLE_RATE}", "aformat=channel_layouts=stereo", f"volume={bgm_volume:.3f}"]
                if duration > 1.0:
                    fade_in_d = min(1.0, max(0.2, duration * 0.1))
                    bgm_parts.append(f"afade=t=in:st=0:d={fade_in_d:.2f}")
                    if fade_out_sec > 0.0 and duration > fade_out_sec + 0.5:
                        st = max(0.0, duration - fade_out_sec)
                        bgm_parts.append(f"afade=t=out:st={st:.2f}:d={fade_out_sec:.2f}")
                filters.append(f"[{bgm_idx}:a]{','.join(bgm_parts)}[bgm]")
                filters.append("[voc][bgm]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[amix_pre]")
            else:
                # 静音视频纯配乐模式
                bgm_parts = [f"aresample={MDX_SAMPLE_RATE}", "aformat=channel_layouts=stereo", f"volume={bgm_volume:.3f}"]
                if duration > 1.0 and fade_out_sec > 0.0 and duration > fade_out_sec + 0.5:
                    st = max(0.0, duration - fade_out_sec)
                    bgm_parts.append(f"afade=t=out:st={st:.2f}:d={fade_out_sec:.2f}")
                filters.append(f"[{bgm_idx}:a]{','.join(bgm_parts)}[amix_pre]")
        else:
            filters.append(f"{base_a_label}{voc_chain}[amix_pre]")

        # 统一收尾链：可选附加音频防重滤波 + 掩蔽底噪 + 响度控制/限幅
        cur_label = "[amix_pre]"
        fx_clean = (extra_audio_filter or "").strip()
        if fx_clean:
            filters.append(f"{cur_label}{fx_clean}[afx]")
            cur_label = "[afx]"

        tail_norm = "loudnorm=I=-14:TP=-1.5:LRA=11" if normalize_audio else "alimiter=limit=0.96"
        if float(audio_noise_db or 0.0) < 0.0:
            amp = 10.0 ** (float(audio_noise_db) / 20.0)
            filters.append(
                f"anoisesrc=c=white:a={amp:.8f}:r=48000:seed={int(audio_noise_seed) or 12345},"
                "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[anz]"
            )
            filters.append(
                f"{cur_label}[anz]amix=inputs=2:duration=first:dropout_transition=0:weights=1 {amp:.8f},"
                f"{tail_norm},aresample=async=1:first_pts=0[aout]"
            )
        else:
            filters.append(f"{cur_label}{tail_norm}[aout]")

        cmd.extend(["-filter_complex", ";".join(filters)])

        if has_vid:
            vid_idx = media_info.get("video_stream_index", -1)
            vid_map = f"0:{vid_idx}" if isinstance(vid_idx, int) and vid_idx >= 0 else "0:v:0"
            cmd.extend(["-map", vid_map, "-map", "[aout]"])
            if media_info.get("has_subtitle"):
                sub_c = (media_info.get("subtitle_codec") or "").lower()
                out_ext = os.path.splitext(temp_output)[1].lower()
                if out_ext == ".mp4" and sub_c in ("subrip", "srt", "ass", "ssa"):
                    cmd.extend(["-map", "0:s?", "-c:s", "mov_text"])
                elif out_ext == ".mp4" and sub_c not in ("mov_text", "tx3g", ""):
                    # 不兼容 MP4 的图形字幕略过软封装（短剧字幕均已硬压在画面中）
                    pass
                else:
                    cmd.extend(["-map", "0:s?", "-c:s", "copy"])

            v_codec = (media_info.get("video_codec") or "").lower()
            cmd.extend(["-c:v", "copy"])
            if ("hevc" in v_codec or "h265" in v_codec or "bytevc1" in v_codec) and temp_output.lower().endswith(".mp4"):
                cmd.extend(["-tag:v", "hvc1"])
            if duration > 0 and mode == "replace" and not media_info.get("has_audio", True):
                cmd.extend(["-t", f"{duration:.3f}"])
        else:
            cmd.extend(["-map", "[aout]"])

        out_ext = os.path.splitext(temp_output)[1].lower()
        if out_ext == ".wav":
            cmd.extend(["-c:a", "pcm_s16le"])
        elif out_ext == ".mp3":
            cmd.extend(["-c:a", "libmp3lame", "-b:a", "192k"])
        else:
            cmd.extend(["-c:a", "aac", "-b:a", "192k"])

        if out_ext in (".mp4", ".mov", ".m4a"):
            cmd.extend(["-movflags", "+faststart"])

        # 统一清空容器元数据：BGM 阶段是最后一道封装，上游若做过指纹清洗，
        # 这里重新封装会把 encoder/creation_time 又写回去，等于前功尽弃。
        # -map_metadata -1 只能清继承来的标签，muxer 自己写的 "encoder: Lavf..." 必须靠
        # -fflags +bitexact 抑制（bitexact = 不写任何非确定性标识）。
        cmd.extend(["-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact"])

        cmd.append(temp_output)
        return cmd

    def process_video(
        self,
        input_video: str,
        output_video: str,
        mode: str = "remove",          # "remove" 或 "replace"
        engine: str = "ai",            # "ai" (Kim_Vocal_2) 或 "fast" (FFmpeg频谱滤波)
        remove_orig_bgm: bool = True,  # replace 模式下是否消除原片 BGM（默认 True）
        bgm_audio_path: Optional[str] = None,
        vocal_volume: float = 1.0,
        bgm_volume: float = 0.22,
        fade_out_sec: float = 2.0,
        normalize_audio: bool = False,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        log_callback: Optional[Callable[[str], None]] = None,
        _reset_cancel: bool = True,
        extra_audio_filter: Optional[str] = None,
        audio_noise_db: float = 0.0,
        audio_noise_seed: int = 12345,
    ) -> bool:
        """处理单个视频或音频文件的背景音乐消除或替换，支持实时进度回调与中途取消。"""
        if _reset_cancel:
            with self._cancel_lock:
                self.is_cancelled = False
        elif self.is_cancelled:
            self.last_error = "任务已取消"
            return False
        self.last_error = ""
        self._decode_proc = None
        self._mux_proc = None

        def _log(msg: str):
            if log_callback:
                try:
                    log_callback(msg)
                except Exception:
                    pass

        def _prog(pct: float, msg: str):
            if progress_callback:
                try:
                    progress_callback(max(0.0, min(1.0, float(pct))), msg)
                except Exception:
                    pass

        if not input_video or not os.path.exists(input_video):
            self.last_error = f"输入文件不存在: {input_video}"
            _log(f"[错误] {self.last_error}")
            return False

        if mode == "replace":
            if not bgm_audio_path or not os.path.exists(bgm_audio_path):
                self.last_error = "替换背景音乐模式下必须选择有效的新背景音乐文件！"
                _log(f"[错误] {self.last_error}")
                return False

        media_info = probe_media_streams(input_video)
        if not media_info.get("valid"):
            self.last_error = "无法解析输入媒体流，请确认文件未损坏且完整。"
            _log(f"[错误] {self.last_error}")
            return False

        duration = float(media_info.get("duration") or 0.0)
        has_audio = bool(media_info.get("has_audio", False))

        out_abs = os.path.abspath(output_video)
        out_dir = os.path.dirname(out_abs)
        os.makedirs(out_dir, exist_ok=True)
        out_stem, out_ext = os.path.splitext(out_abs)
        if not out_ext:
            out_ext = os.path.splitext(input_video)[1] or ".mp4"
            out_abs = out_stem + out_ext

        # 检查目标输出是否被占用
        if os.path.exists(out_abs):
            try:
                with open(out_abs, "a+b"):
                    pass
            except PermissionError:
                self.last_error = f"目标文件正在被播放器或其他程序占用: {os.path.basename(out_abs)}"
                _log(f"[错误] {self.last_error}")
                return False
            except Exception:
                pass

        temp_output = os.path.join(out_dir, f"._tmp_bgm_{os.getpid()}_{int(time.time() * 1000)}{out_ext}")

        need_ai_sep = has_audio and (engine == "ai") and (mode == "remove" or (mode == "replace" and remove_orig_bgm))

        # 没有音频流的情况
        if not has_audio:
            if mode == "remove":
                _log("[提示] 检测到原视频不含音轨，直接无损复制输出...")
                _prog(0.5, "无音轨视频，直接无损导出...")
                try:
                    shutil.copy2(input_video, temp_output)
                    os.replace(temp_output, out_abs)
                    _prog(1.0, "处理完成！")
                    return True
                except Exception as e:
                    self.last_error = str(e)
                    return False
            else:
                need_ai_sep = False

        sess = None
        if need_ai_sep:
            model_path = find_vocal_model_path()
            if not model_path:
                try:
                    model_path = download_vocal_model(
                        progress_callback=progress_callback,
                        cancel_check=lambda: self.is_cancelled,
                    )
                except Exception as e:
                    if self.is_cancelled:
                        self.last_error = "任务已取消"
                        return False
                    _log(f"[警告] AI 人声分离模型不可用 ({e})，自动降级为极速离线语音滤波模式...")
                    need_ai_sep = False
                    engine = "fast"

            if need_ai_sep and model_path:
                _prog(0.05 if is_vocal_model_ready() else 0.16, "正在加载 AI 人声分离引擎...")
                _log(f"[信息] 加载 AI 模型: {os.path.basename(model_path)}")
                sess = _get_mdx_session(model_path)

        try:
            if need_ai_sep and sess is not None:
                return self._run_streaming_ai_pipeline(
                    input_video=input_video,
                    temp_output=temp_output,
                    final_output=out_abs,
                    media_info=media_info,
                    sess=sess,
                    mode=mode,
                    bgm_audio_path=bgm_audio_path,
                    vocal_volume=vocal_volume,
                    bgm_volume=bgm_volume,
                    fade_out_sec=fade_out_sec,
                    normalize_audio=normalize_audio,
                    progress_callback=progress_callback,
                    log_callback=log_callback,
                    extra_audio_filter=extra_audio_filter,
                    audio_noise_db=audio_noise_db,
                    audio_noise_seed=audio_noise_seed,
                )
            else:
                return self._run_direct_ffmpeg_pipeline(
                    input_video=input_video,
                    temp_output=temp_output,
                    final_output=out_abs,
                    media_info=media_info,
                    mode=mode,
                    engine=engine,
                    remove_orig_bgm=remove_orig_bgm,
                    bgm_audio_path=bgm_audio_path,
                    vocal_volume=vocal_volume,
                    bgm_volume=bgm_volume,
                    fade_out_sec=fade_out_sec,
                    normalize_audio=normalize_audio,
                    progress_callback=progress_callback,
                    log_callback=log_callback,
                    extra_audio_filter=extra_audio_filter,
                    audio_noise_db=audio_noise_db,
                    audio_noise_seed=audio_noise_seed,
                )
        finally:
            if os.path.exists(temp_output):
                try:
                    os.remove(temp_output)
                except Exception:
                    pass

    def _run_streaming_ai_pipeline(
        self,
        input_video: str,
        temp_output: str,
        final_output: str,
        media_info: Dict[str, Any],
        sess: ort.InferenceSession,
        mode: str,
        bgm_audio_path: Optional[str],
        vocal_volume: float,
        bgm_volume: float,
        fade_out_sec: float,
        normalize_audio: bool,
        progress_callback: Optional[Callable[[float, str], None]],
        log_callback: Optional[Callable[[str], None]],
        extra_audio_filter: Optional[str] = None,
        audio_noise_db: float = 0.0,
        audio_noise_seed: int = 12345,
    ) -> bool:
        duration = float(media_info.get("duration") or 0.0)
        est_samples = max(1, int(duration * MDX_SAMPLE_RATE)) if duration > 0 else 0
        in_name = sess.get_inputs()[0].name

        def _log(msg: str):
            if log_callback:
                try:
                    log_callback(msg)
                except Exception:
                    pass

        def _prog(pct: float, msg: str):
            if progress_callback:
                try:
                    progress_callback(max(0.0, min(1.0, float(pct))), msg)
                except Exception:
                    pass

        decode_cmd = [
            FFMPEG_PATH, "-v", "error", "-i", input_video,
            "-vn", "-ac", "2", "-ar", str(MDX_SAMPLE_RATE), "-f", "f32le", "pipe:1"
        ]
        mux_cmd = self._build_mux_cmd(
            input_video=input_video,
            temp_output=temp_output,
            media_info=media_info,
            mode=mode,
            engine="ai",
            remove_orig_bgm=True,
            bgm_audio_path=bgm_audio_path,
            vocal_volume=vocal_volume,
            bgm_volume=bgm_volume,
            fade_out_sec=fade_out_sec,
            normalize_audio=normalize_audio,
            use_pcm_pipe=True,
            extra_audio_filter=extra_audio_filter,
            audio_noise_db=audio_noise_db,
            audio_noise_seed=audio_noise_seed,
        )

        _log(f"[执行] 启动流式 AI 人声分离与无损封装 (预计总时长: {self._fmt_dur(duration)})")
        _prog(0.08, "正在启动 AI 人声分离流式管线...")

        decode_errs = []
        mux_errs = []

        self._decode_proc = subprocess.Popen(
            decode_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=4 * 1024 * 1024,
            **get_silent_kwargs(),
        )
        self._mux_proc = subprocess.Popen(
            mux_cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            bufsize=4 * 1024 * 1024,
            **get_silent_kwargs(),
        )

        def _drain_err(pipe, box):
            try:
                for raw in pipe:
                    line = raw.decode("utf-8", errors="ignore").strip()
                    if line:
                        box.append(line)
                        if len(box) > 30:
                            box.pop(0)
            except Exception:
                pass

        t_dec_err = threading.Thread(target=_drain_err, args=(self._decode_proc.stderr, decode_errs), daemon=True)
        t_mux_err = threading.Thread(target=_drain_err, args=(self._mux_proc.stderr, mux_errs), daemon=True)
        t_dec_err.start()
        t_mux_err.start()

        # Crossfade ramps
        lin = np.linspace(0.0, np.pi, MDX_XFADE, endpoint=False, dtype=np.float32)
        fade_out_w = (0.5 * (1.0 + np.cos(lin))).astype(np.float32)[None, :]
        fade_in_w = (1.0 - fade_out_w).astype(np.float32)

        in_buf = np.zeros((2, MDX_TRIM), dtype=np.float32)
        total_read_samples = 0
        total_written_samples = 0
        eof_reached = False
        prev_tail: Optional[np.ndarray] = None
        read_block_bytes = 252416 * 8  # stereo float32 (~2MB per read)
        chunks_done = 0

        try:
            while not self.is_cancelled:
                # Fill buffer until we have at least one full CHUNK_SIZE or decode hits EOF
                while not eof_reached and in_buf.shape[1] < MDX_CHUNK_SIZE and not self.is_cancelled:
                    raw = self._decode_proc.stdout.read(read_block_bytes)
                    if not raw:
                        eof_reached = True
                        break
                    usable_len = len(raw) - (len(raw) % 8)
                    if usable_len > 0:
                        arr = np.frombuffer(raw[:usable_len], dtype="<f4").reshape(-1, 2).T
                        total_read_samples += arr.shape[1]
                        in_buf = np.concatenate([in_buf, arr], axis=1)

                if self.is_cancelled:
                    break

                if eof_reached and total_written_samples >= total_read_samples:
                    break

                # Ensure in_buf has >= CHUNK_SIZE at EOF by padding zeros cleanly
                if in_buf.shape[1] < MDX_CHUNK_SIZE:
                    pad_need = MDX_CHUNK_SIZE - in_buf.shape[1]
                    in_buf = np.concatenate([in_buf, np.zeros((2, pad_need), dtype=np.float32)], axis=1)

                wave_chunk = in_buf[:, :MDX_CHUNK_SIZE]
                voc_full = self._separate_chunk(sess, in_name, wave_chunk)
                voc_valid = voc_full[:, MDX_TRIM : MDX_CHUNK_SIZE - MDX_TRIM]  # shape (2, MDX_GEN_SIZE)

                if prev_tail is None:
                    out_block = voc_valid[:, :MDX_STEP]
                    prev_tail = voc_valid[:, MDX_STEP:].copy()
                else:
                    blended = prev_tail * fade_out_w + voc_valid[:, :MDX_XFADE] * fade_in_w
                    out_block = np.concatenate([blended, voc_valid[:, MDX_XFADE:MDX_STEP]], axis=1)
                    prev_tail = voc_valid[:, MDX_STEP:].copy()

                # At EOF cap written samples to exact original sample length
                if eof_reached:
                    rem = max(0, total_read_samples - total_written_samples)
                    if out_block.shape[1] > rem:
                        out_block = out_block[:, :rem]

                if out_block.shape[1] > 0:
                    interleaved = np.clip(out_block.T, -1.0, 1.0).astype("<f4", copy=False)
                    self._mux_proc.stdin.write(interleaved.tobytes())
                    total_written_samples += out_block.shape[1]

                # Advance rolling input buffer by MDX_STEP
                if in_buf.shape[1] > MDX_STEP:
                    in_buf = in_buf[:, MDX_STEP:]
                else:
                    in_buf = np.zeros((2, 0), dtype=np.float32)

                chunks_done += 1
                proc_sec = total_written_samples / float(MDX_SAMPLE_RATE)
                if est_samples > 0:
                    frac = min(0.96, 0.08 + 0.88 * (total_written_samples / float(est_samples)))
                    _prog(frac, f"AI 消除音乐中: {self._fmt_dur(proc_sec)} / {self._fmt_dur(duration)} ({int(frac*100)}%)")
                else:
                    _prog(0.5, f"AI 消除音乐中: 已处理 {self._fmt_dur(proc_sec)}")

                if chunks_done % 5 == 0 and est_samples > 0:
                    pct_int = min(99, int(total_written_samples * 100 / float(est_samples)))
                    _log(f"[进度] AI 人声分离 {pct_int}% ({self._fmt_dur(proc_sec)} / {self._fmt_dur(duration)})")

            if self._mux_proc and self._mux_proc.stdin:
                try:
                    self._mux_proc.stdin.close()
                except Exception:
                    pass

            if self.is_cancelled:
                self.cancel()
                for prc in (self._decode_proc, self._mux_proc):
                    if prc is not None:
                        try:
                            prc.wait(timeout=4)
                        except subprocess.TimeoutExpired:
                            try:
                                prc.kill()
                                prc.wait(timeout=2)
                            except Exception:
                                pass
                        except Exception:
                            pass
                self.last_error = "用户已取消任务"
                _log("[警告] 任务已被用户取消")
                return False

            _prog(0.97, "正在完成无损音视频封包...")
            dec_rc = self._decode_proc.wait()
            mux_rc = self._mux_proc.wait()
            t_dec_err.join(timeout=1.0)
            t_mux_err.join(timeout=1.0)

            if dec_rc != 0 or mux_rc != 0 or not os.path.exists(temp_output) or os.path.getsize(temp_output) < 512:
                err_txt = "\n".join(decode_errs + mux_errs)
                self.last_error = err_txt or f"FFmpeg 退出异常 (dec={dec_rc}, mux={mux_rc})"
                _log(f"[错误] {self.last_error}")
                return False

            os.replace(temp_output, final_output)
            _prog(1.0, "处理完成！")
            _log(f"[成功] 背景音乐处理完成 -> {final_output}")
            return True
        except Exception as e:
            self.cancel()
            for prc in (self._decode_proc, self._mux_proc):
                if prc is not None:
                    try:
                        prc.wait(timeout=3)
                    except Exception:
                        try:
                            prc.kill()
                        except Exception:
                            pass
            t_dec_err.join(timeout=1.0)
            t_mux_err.join(timeout=1.0)
            err_extra = "\n".join(decode_errs + mux_errs).strip()
            self.last_error = f"{e}\n{err_extra}".strip() if err_extra else str(e)
            _log(f"[异常] 处理失败: {self.last_error}")
            return False
        finally:
            self._close_proc_pipes(self._decode_proc)
            self._close_proc_pipes(self._mux_proc)
            self._decode_proc = None
            self._mux_proc = None

    @staticmethod
    def _close_proc_pipes(prc: Optional[subprocess.Popen]):
        if prc is None:
            return
        for stream_attr in ("stdin", "stdout", "stderr"):
            st = getattr(prc, stream_attr, None)
            if st is not None:
                try:
                    st.close()
                except Exception:
                    pass

    def _run_direct_ffmpeg_pipeline(
        self,
        input_video: str,
        temp_output: str,
        final_output: str,
        media_info: Dict[str, Any],
        mode: str,
        engine: str,
        remove_orig_bgm: bool,
        bgm_audio_path: Optional[str],
        vocal_volume: float,
        bgm_volume: float,
        fade_out_sec: float,
        normalize_audio: bool,
        progress_callback: Optional[Callable[[float, str], None]],
        log_callback: Optional[Callable[[str], None]],
        extra_audio_filter: Optional[str] = None,
        audio_noise_db: float = 0.0,
        audio_noise_seed: int = 12345,
    ) -> bool:
        duration = float(media_info.get("duration") or 0.0)

        def _log(msg: str):
            if log_callback:
                try:
                    log_callback(msg)
                except Exception:
                    pass

        def _prog(pct: float, msg: str):
            if progress_callback:
                try:
                    progress_callback(max(0.0, min(1.0, float(pct))), msg)
                except Exception:
                    pass

        mux_cmd = self._build_mux_cmd(
            input_video=input_video,
            temp_output=temp_output,
            media_info=media_info,
            mode=mode,
            engine=engine,
            remove_orig_bgm=remove_orig_bgm,
            bgm_audio_path=bgm_audio_path,
            vocal_volume=vocal_volume,
            bgm_volume=bgm_volume,
            fade_out_sec=fade_out_sec,
            normalize_audio=normalize_audio,
            use_pcm_pipe=False,
            extra_audio_filter=extra_audio_filter,
            audio_noise_db=audio_noise_db,
            audio_noise_seed=audio_noise_seed,
        )
        # Switch -v error to -v info only if we want progress, or insert -progress / -stats
        mux_cmd = [mux_cmd[0], "-y", "-stats", "-v", "warning"] + mux_cmd[4:]
        _log(f"[执行] 启动 FFmpeg 快速音频处理与无损封包...")
        _prog(0.15, "正在处理音频并封装...")

        self._mux_proc = subprocess.Popen(
            mux_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            universal_newlines=True,
            encoding="utf-8",
            errors="ignore",
            **get_silent_kwargs(),
        )
        time_pat = re.compile(r"time=(\d+):(\d+):(\d+\.\d+)")
        err_lines = []
        try:
            for line in self._mux_proc.stdout:
                if self.is_cancelled:
                    break
                ls = line.strip()
                if ls:
                    err_lines.append(ls)
                    if len(err_lines) > 30:
                        err_lines.pop(0)
                m = time_pat.search(ls)
                if m and duration > 0:
                    hh, mm, ss = m.groups()
                    cur = int(hh) * 3600 + int(mm) * 60 + float(ss)
                    pct = min(0.98, cur / duration)
                    _prog(pct, f"已处理: {self._fmt_dur(cur)} / {self._fmt_dur(duration)}")

            if self.is_cancelled:
                self.cancel()
                try:
                    self._mux_proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    try:
                        self._mux_proc.kill()
                        self._mux_proc.wait(timeout=2)
                    except Exception:
                        pass
                except Exception:
                    pass
                self.last_error = "用户已取消任务"
                return False

            self._mux_proc.wait()
            if self._mux_proc.returncode != 0 or not os.path.exists(temp_output) or os.path.getsize(temp_output) < 512:
                self.last_error = "\n".join(err_lines[-15:]) or f"FFmpeg 退出码: {self._mux_proc.returncode}"
                _log(f"[错误] {self.last_error}")
                return False

            os.replace(temp_output, final_output)
            _prog(1.0, "处理完成！")
            _log(f"[成功] 输出保存至: {final_output}")
            return True
        except Exception as e:
            self.last_error = str(e)
            _log(f"[异常] 快速处理失败: {self.last_error}")
            return False
        finally:
            self._close_proc_pipes(self._mux_proc)
            self._mux_proc = None

    @staticmethod
    def plan_batch_outputs(
        input_files: List[str],
        mode: str = "remove",
        output_dir: Optional[str] = None,
    ) -> List[Tuple[str, str]]:
        """为批量队列生成安全且互不冲突的 (输入路径, 输出路径) 对列表。"""
        planned: List[Tuple[str, str]] = []
        seen_out: set = set()
        for raw_in in input_files:
            in_abs = os.path.abspath(raw_in)
            cand = suggest_bgm_output_path(in_abs, mode=mode, output_dir=output_dir)
            norm_c = os.path.normcase(os.path.abspath(cand))
            if norm_c in seen_out:
                d = os.path.dirname(cand)
                stem, ext = os.path.splitext(os.path.basename(cand))
                idx = 2
                while True:
                    cand_n = os.path.join(d, f"{stem}_{idx}{ext}")
                    norm_n = os.path.normcase(os.path.abspath(cand_n))
                    if norm_n not in seen_out:
                        cand = cand_n
                        norm_c = norm_n
                        break
                    idx += 1
            seen_out.add(norm_c)
            planned.append((in_abs, cand))
        return planned

    def process_batch(
        self,
        items: List[Tuple[str, str]],
        mode: str = "remove",
        engine: str = "ai",
        remove_orig_bgm: bool = True,
        bgm_audio_path: Optional[str] = None,
        vocal_volume: float = 1.0,
        bgm_volume: float = 0.22,
        fade_out_sec: float = 2.0,
        normalize_audio: bool = False,
        skip_existing: bool = False,
        item_start_callback: Optional[Callable[[int, int, str, str], None]] = None,
        item_progress_callback: Optional[Callable[[int, int, float, float, str], None]] = None,
        item_done_callback: Optional[Callable[[int, int, str, str, str, str], None]] = None,
        log_callback: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        """顺序流式批量处理队列，自动复用 AI 模型会话、支持断点跳过、单集失败隔离与中途安全取消。"""
        with self._cancel_lock:
            self.is_cancelled = False
        self.last_error = ""
        t0 = time.time()

        total = len(items)
        succeeded: List[Tuple[str, str]] = []
        skipped: List[Tuple[str, str]] = []
        failed: List[Tuple[str, str]] = []

        def _log(msg: str):
            if log_callback:
                try:
                    log_callback(msg)
                except Exception:
                    pass

        if total == 0:
            return {"total": 0, "succeeded": [], "skipped": [], "failed": [], "cancelled": False, "elapsed": 0.0}

        if mode == "replace" and (not bgm_audio_path or not os.path.exists(bgm_audio_path)):
            err_m = "替换背景音乐模式下必须选择有效的新背景音乐文件！"
            self.last_error = err_m
            _log(f"[错误] {err_m}")
            for i, (in_p, out_p) in enumerate(items):
                failed.append((in_p, err_m))
                if item_done_callback:
                    try:
                        item_done_callback(i, total, "failed", in_p, out_p, err_m)
                    except Exception:
                        pass
            return {"total": total, "succeeded": [], "skipped": [], "failed": failed, "cancelled": False, "elapsed": 0.0}

        _log(f"[批量] 启动队列处理，共 {total} 个文件 | 模式={'替换背景音乐' if mode == 'replace' else '消除背景音乐'} | 引擎={engine.upper()}")

        active_engine = engine
        need_ai = (active_engine == "ai") and (mode == "remove" or (mode == "replace" and remove_orig_bgm))
        if need_ai and not find_vocal_model_path():
            has_pending = any(
                not (
                    skip_existing
                    and os.path.normcase(os.path.abspath(ri)) != os.path.normcase(os.path.abspath(ro))
                    and os.path.isfile(ro)
                    and os.path.getsize(ro) >= 512
                )
                for ri, ro in items
            )
            if has_pending:
                try:
                    download_vocal_model(
                        progress_callback=(
                            (lambda p, m: item_progress_callback(0, total, p, p * 0.05, m))
                            if item_progress_callback else None
                        ),
                        cancel_check=lambda: self.is_cancelled,
                    )
                except Exception as dl_ex:
                    if self.is_cancelled:
                        return {"total": total, "succeeded": [], "skipped": [], "failed": [], "cancelled": True, "elapsed": time.time() - t0}
                    _log(f"[警告] AI 人声分离模型不可用 ({dl_ex})，本批次自动切换为极速离线语音滤波模式...")
                    active_engine = "fast"

        for idx, (raw_in, raw_out) in enumerate(items):
            if self.is_cancelled:
                _log(f"[批量] 用户已取消，终止剩余 {total - idx} 个任务")
                break

            in_p = os.path.abspath(raw_in)
            out_p = os.path.abspath(raw_out)

            if item_start_callback:
                try:
                    item_start_callback(idx, total, in_p, out_p)
                except Exception:
                    pass

            if (
                skip_existing
                and os.path.normcase(in_p) != os.path.normcase(out_p)
                and os.path.isfile(out_p)
                and os.path.getsize(out_p) >= 512
            ):
                msg_skip = "已跳过 (目标文件已存在)"
                skipped.append((in_p, out_p))
                _log(f"[跳过 {idx + 1}/{total}] {os.path.basename(in_p)} -> 目标已存在 ({os.path.basename(out_p)})")
                if item_progress_callback:
                    try:
                        item_progress_callback(idx, total, 1.0, (idx + 1.0) / float(total), f"⏭ [{idx + 1}/{total}] 已跳过: {os.path.basename(in_p)}")
                    except Exception:
                        pass
                if item_done_callback:
                    try:
                        item_done_callback(idx, total, "skipped", in_p, out_p, msg_skip)
                    except Exception:
                        pass
                continue

            _log(f"──▶ [第 {idx + 1}/{total} 项] {os.path.basename(in_p)} -> {out_p}")

            def _item_prog(p: float, msg: str, _idx=idx):
                ip = max(0.0, min(1.0, float(p)))
                overall = (_idx + ip) / float(total)
                if item_progress_callback:
                    try:
                        item_progress_callback(_idx, total, ip, overall, msg)
                    except Exception:
                        pass

            ok = self.process_video(
                input_video=in_p,
                output_video=out_p,
                mode=mode,
                engine=active_engine,
                remove_orig_bgm=remove_orig_bgm,
                bgm_audio_path=bgm_audio_path,
                vocal_volume=vocal_volume,
                bgm_volume=bgm_volume,
                fade_out_sec=fade_out_sec,
                normalize_audio=normalize_audio,
                progress_callback=_item_prog,
                log_callback=_log,
                _reset_cancel=False,
            )

            if self.is_cancelled:
                if item_done_callback:
                    try:
                        item_done_callback(idx, total, "cancelled", in_p, out_p, "用户已取消任务")
                    except Exception:
                        pass
                break

            if ok and os.path.exists(out_p):
                succeeded.append((in_p, out_p))
                if item_done_callback:
                    try:
                        item_done_callback(idx, total, "completed", in_p, out_p, "处理完成")
                    except Exception:
                        pass
            else:
                err_txt = self.last_error or "未知处理错误"
                failed.append((in_p, err_txt))
                _log(f"[失败 {idx + 1}/{total}] {os.path.basename(in_p)}: {err_txt}")
                if item_done_callback:
                    try:
                        item_done_callback(idx, total, "failed", in_p, out_p, err_txt)
                    except Exception:
                        pass

            if (idx + 1) % 5 == 0:
                gc.collect()

        elapsed = time.time() - t0
        _log(
            f"[批量汇总] 耗时 {elapsed:.1f}s | 成功 {len(succeeded)} · 跳过 {len(skipped)} · 失败 {len(failed)}"
            + (" (用户中途取消)" if self.is_cancelled else "")
        )
        return {
            "total": total,
            "succeeded": succeeded,
            "skipped": skipped,
            "failed": failed,
            "cancelled": bool(self.is_cancelled),
            "elapsed": elapsed,
        }
