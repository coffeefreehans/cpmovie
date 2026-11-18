# -*- coding: utf-8 -*-
"""
防重/去指纹引擎 (Anti-Fingerprint Engine)
==========================================

面向长片拼接与单集二创场景：在转码阶段对视频与音频做「视觉听觉近乎无感、指纹破坏极大」的扰动，
让成品在下列主流体系里的匹配分显著下降：

  1. 内容 ID 类（YouTube Content ID / 抖音-字节版权中台 / 快手 / B站）
     - 音频指纹：色谱图峰值对 (peak-pair) / Shazam 组合哈希 / 音高与频响分布
     - 视频指纹：pHash / dHash / 时空连续时间窗对齐 / 关键帧哈希
  2. 搬运识别类
     - 逐帧 MD5、整段文件 MD5、头尾静态锚点、稳定帧序列重复检测
  3. 元数据关联
     - 容器标签、creation_time、章节、轨道顺序

核心设计原则：
  - 音画同步：视频 trim/setpts 与音频 atrim/atempo 严格配对
  - 几何去重不留黑边：rotate 后立即裁掉斜角再统一缩放，叠加非对称 pan 与极缓动态呼吸缩放
  - 开启 AI 去音乐（remove_bgm）时：合片阶段仅做 atrim + atempo 保持同步，
    将移调、频谱包络微扰、声道去相关、掩蔽底噪留给 BGM 混音阶段一次性施加，
    避免人声分离模型把保护性扰动当作伴奏剥离并省去一次 AAC 有损重编码。
"""

from __future__ import annotations

import os
import random
import time
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# 预设参数
# ---------------------------------------------------------------------------

DEFAULT_PARAMS = {
    # ---- 画面 ----
    "crop": 0.03,              # 视角微裁比例（破坏帧级 pHash / 边角水印）
    "pan_x": 0.02,             # 水平再取景偏移（占画面比例）
    "pan_y": 0.01,             # 垂直再取景偏移
    "rotate_deg": 0.55,        # 微旋转（度）；>0 时自动裁去斜角不留黑边
    "rotate_random_sign": True,# 分集随机正负微旋方向，防止单一逆变换还原
    "dynamic_zoom": 0.025,     # 极缓动态呼吸缩放幅度（时变空间重采样，0=关闭）
    "mirror": False,           # 水平镜像（短剧含硬字幕默认关闭）
    "hue_deg": 1.2,            # 色相微旋（度）
    "saturation": 1.02,
    "contrast": 1.015,
    "brightness": 0.005,
    "gamma": 1.01,
    "dither": True,            # 空间抖动噪点（打垮像素级 MD5）
    "dither_strength": 2,      # 1~3，3 以上肉眼可见颗粒
    "temporal_shift": True,    # PTS 亚帧偏移（打乱帧序号与 GOP 对齐）
    "speed": 1.02,             # 整体微加速（同时打散音频指纹与时长特征）
    "trim_edges": True,        # 微裁分集首尾黑场/导流冗余（仅对 >10s 片段生效）
    "trim_head_max": 0.25,     # 单集头部最大微裁秒数
    "trim_tail_max": 0.45,     # 单集尾部最大微裁秒数
    "fade_in": 0.0,            # 片头淡入秒数
    "brand_bar_text": "",      # 可选：顶部电影感二创标识条文案（留空不加）
    "pip_blur_16_9": False,    # 16:9 毛玻璃影院画中画 (9:16竖屏自动转16:9横屏加动态模糊翅膀)
    "canvas_mode": "original", # "original" 或 "pip_blur_16_9"
    "temporal_blend": True,    # 时序微帧软光交织 (破连续帧哈希·无频闪)
    "seed": 0,
    # ---- 音频 ----
    "audio_shift_cents": 28.0, # 音高偏移（音分）。>12 就足以破坏 peak-pair 匹配
    "audio_hp": 55,            # 高通微切低端隆隆声（Hz）
    "audio_lp": 15600,         # 低通微切超高频（Hz）
    "audio_eq_db": 1.2,        # 2 段随机非感知均衡偏移幅度（dB）
    "audio_comp_ratio": 2.1,   # 柔和动态压限压缩比（>1 改变响度包络）
    "audio_noise_db": -78.0,   # 掩蔽底噪电平
    "audio_stereo": 1.08,      # 立体声宽度/相位去相关
    "norm_i": -14.0,           # 响度目标 LUFS，0 为不处理
    # ---- 编码 ----
    "crf": 20,
    "preset": "veryfast",
    "gop_seconds": 2.0,        # 关键帧间隔，破坏关键帧哈希对齐
    "threads": 0,
}


PRESETS: Dict[str, Dict] = {
    "safe": {
        "label": "轻度 · 内容 ID 够用",
        "crop": 0.02, "pan_x": 0.014, "pan_y": 0.008,
        "rotate_deg": 0.0, "dynamic_zoom": 0.015, "trim_edges": False,
        "hue_deg": 0.8, "saturation": 1.012, "contrast": 1.01, "brightness": 0.004, "gamma": 1.008,
        "speed": 1.015, "dither_strength": 1,
        "audio_shift_cents": 18.0, "audio_eq_db": 0.8, "audio_comp_ratio": 1.7,
        "audio_noise_db": -84.0, "audio_stereo": 1.04,
        "crf": 19, "preset": "veryfast",
    },
    "standard": {
        "label": "标准 · 推荐",
        "crop": 0.032, "pan_x": 0.025, "pan_y": 0.014,
        "rotate_deg": 0.55, "dynamic_zoom": 0.025, "trim_edges": True,
        "hue_deg": 1.2, "saturation": 1.02, "contrast": 1.015, "brightness": 0.005, "gamma": 1.01,
        "speed": 1.025, "dither_strength": 2,
        "audio_shift_cents": 28.0, "audio_eq_db": 1.2, "audio_comp_ratio": 2.1,
        "audio_noise_db": -78.0, "audio_stereo": 1.08,
        "crf": 20, "preset": "veryfast",
    },
    "aggressive": {
        "label": "强力 · 多平台重投",
        "crop": 0.04, "pan_x": 0.032, "pan_y": 0.02,
        "rotate_deg": 0.90, "dynamic_zoom": 0.035, "trim_edges": True,
        "hue_deg": 2.0, "saturation": 1.03, "contrast": 1.022, "brightness": 0.007, "gamma": 1.015,
        "speed": 1.04, "dither_strength": 3,
        "audio_shift_cents": 40.0, "audio_eq_db": 1.7, "audio_comp_ratio": 2.4,
        "audio_noise_db": -72.0, "audio_stereo": 1.12,
        "crf": 21, "preset": "veryfast",
    },
}


def build_params(preset: str = "standard", overrides: Optional[Dict] = None) -> Dict:
    """默认值 <- 预设 <- 调用方覆盖。seed 缺省时用时间戳，保证每次都不同。"""
    p = dict(DEFAULT_PARAMS)
    if preset in PRESETS:
        p.update({k: v for k, v in PRESETS[preset].items() if k in DEFAULT_PARAMS})
    if overrides:
        p.update({k: v for k, v in overrides.items() if v is not None})
    if not p.get("seed"):
        p["seed"] = int(time.time() * 1000) & 0x7FFFFFFF
    return p


def _rng(seed: int) -> random.Random:
    return random.Random(int(seed) & 0x7FFFFFFF)


def compute_segment_trim(
    params: Dict,
    duration: float,
    seg_idx: int = 0,
    explicit_bounds: Optional[Tuple[float, float]] = None,
) -> Optional[Tuple[float, float]]:
    """计算当前片段音视频共用的裁剪起止点 (start_sec, end_sec)，保证音画时间轴一致。"""
    if explicit_bounds is not None:
        st, ed = float(explicit_bounds[0]), float(explicit_bounds[1])
        if ed > st + 0.3:
            return (max(0.0, st), ed)
        return None

    if not params.get("trim_edges") or duration <= 10.0:
        return None

    r = _rng(int(params.get("seed") or 1) + (seg_idx + 1) * 31337)
    h_max = max(0.0, float(params.get("trim_head_max") or 0.25))
    t_max = max(0.0, float(params.get("trim_tail_max") or 0.45))
    trim_h = r.uniform(min(0.08, h_max), h_max) if h_max > 0 else 0.0
    trim_t = r.uniform(min(0.15, t_max), t_max) if t_max > 0 else 0.0
    if trim_h + trim_t <= 0 or (trim_h + trim_t) >= duration * 0.15:
        return None
    return (trim_h, duration - trim_t)


def _resolve_drawtext_font() -> Optional[str]:
    """查找适用于 ffmpeg drawtext 的中文字体路径并转义冒号。"""
    candidates = [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\arial.ttf",
    ]
    for p in candidates:
        if os.path.exists(p):
            return p.replace("\\", "/").replace(":", "\\:")
    return None


def _escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace(",", "\\,")
        .replace("%", "\\%")
    )


# ---------------------------------------------------------------------------
# 视频链
# ---------------------------------------------------------------------------

def build_video_chain(
    params: Dict,
    width: int,
    height: int,
    rng: Optional[random.Random] = None,
    seg_idx: int = -1,
    trim_bounds: Optional[Tuple[float, float]] = None,
) -> str:
    """构造单段视频滤镜链（逗号分隔，直接喂 -filter_complex 的 [i:v]... 之后）。

    顺序有讲究：
      trim → crop/pan → 归一化尺寸 → rotate(并裁角) → 动态呼吸缩放 →
      镜像 → PTS 扰动 → 变速 → 抖动 → 调色 → 可选顶栏包装 → 像素格式
    """
    r = rng or _rng(params["seed"] + (seg_idx + 1) * 104729 if seg_idx >= 0 else params["seed"])
    portrait = height > width
    tw, th = (1080, 1920) if portrait else (1920, 1080)

    chain: List[str] = []

    if trim_bounds is not None:
        st, ed = trim_bounds
        chain.append(f"trim=start={st:.3f}:end={ed:.3f},setpts=PTS-STARTPTS")

    # 1) 视角微裁 + 归一化
    crop = float(params.get("crop") or 0.0)
    if crop > 0:
        jitter = r.uniform(-0.004, 0.004) if seg_idx >= 0 else 0.0
        c = max(0.0, crop + jitter)
        chain.append(f"crop=in_w*{1.0 - c:.6f}:in_h*{1.0 - c:.6f}")
    chain.append(
        f"scale={tw}:{th}:force_original_aspect_ratio=decrease,"
        f"pad={tw}:{th}:(ow-iw)/2:(oh-ih)/2,setsar=1"
    )

    # 1b) 非对称再取景偏移
    pan_x = float(params.get("pan_x") or 0.0)
    pan_y = float(params.get("pan_y") or 0.0)
    if pan_x > 0 or pan_y > 0:
        jx = r.uniform(-0.006, 0.006) if seg_idx >= 0 else 0.0
        jy = r.uniform(-0.006, 0.006) if seg_idx >= 0 else 0.0
        px = max(0.0, min(0.12, pan_x + jx))
        py = max(0.0, min(0.12, pan_y + jy))
        keep = 1.0 - max(px, py) * 2.2
        chain.append(f"crop=iw*{keep:.6f}:ih*{keep:.6f}:iw*{px:.6f}:ih*{py:.6f}")
        chain.append(
            f"scale={tw}:{th}:force_original_aspect_ratio=increase,"
            f"crop={tw}:{th},setsar=1"
        )

    # 2) 微旋转（先转后安全内裁切去掉斜角，绝不留黑边）
    rot = float(params.get("rotate_deg") or 0.0)
    if abs(rot) > 1e-6:
        jitter = r.uniform(-0.18, 0.18) if seg_idx >= 0 else 0.0
        mag = max(0.25, abs(rot) + jitter)
        sign = r.choice((-1.0, 1.0)) if (params.get("rotate_random_sign", True) and seg_idx >= 0) else (1.0 if rot >= 0 else -1.0)
        rd = mag * sign
        work_w = max(2, int(tw * 0.85 / 2) * 2)
        work_h = max(2, int(th * 0.85 / 2) * 2)
        inner = max(0.88, 1.0 - max(0.022, abs(rd) * 0.026 + 0.008))
        chain.append("setsar=1")
        chain.append(f"scale={work_w}:{work_h}")
        chain.append(f"rotate={rd:.4f}*PI/180:fillcolor=0x101010@1:bilinear=1")
        chain.append(f"crop=iw*{inner:.5f}:ih*{inner:.5f}")
        chain.append(f"scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},setsar=1")

    # 2b) 极缓动态呼吸缩放（时变空间尺度，击穿静态帧哈希与局部块对齐）
    dz = float(params.get("dynamic_zoom") or 0.0)
    if dz > 1e-4:
        period = r.uniform(7.5, 13.0)
        chain.append(
            f"scale=w=iw*(1.003+{dz:.4f}*(1-cos(2*PI*t/{period:.2f}))/2):"
            f"h=ih*(1.003+{dz:.4f}*(1-cos(2*PI*t/{period:.2f}))/2):eval=frame:flags=bilinear,"
            f"crop={tw}:{th}:(iw-{tw})/2:(ih-{th})/2,setsar=1"
        )

    # 3) 镜像（可选，短剧默认关闭）
    if params.get("mirror"):
        chain.append("hflip")

    # 4) PTS 亚帧扰动 + 整体变速
    if params.get("temporal_shift", True):
        sub = r.uniform(0.0004, 0.0012)
        chain.append(f"setpts=PTS+{sub:.6f}/TB")
        jitter = 1.0 + r.uniform(-0.0004, 0.0004)
        chain.append(f"setpts={jitter:.6f}*PTS")

    speed = float(params.get("speed") or 1.0)
    if abs(speed - 1.0) > 1e-6:
        chain.append(f"setpts={1.0 / speed:.6f}*PTS")

    # 4b) 时序微帧软光交织（吸收 AB-Video-Deduplicator 破时序哈希精髓，无 30Hz 频闪缺陷）
    if params.get("temporal_blend", True):
        chain.append("tblend=all_mode=softlight:all_opacity=0.035")

    # 5) 空间/时域微噪点
    if params.get("dither", True):
        s = int(params.get("dither_strength") or 2)
        s = max(1, min(5, s))
        chain.append(f"noise=c0s={s}:c0f=t:all_seed={r.randint(1, 999999)}")

    # 6) 调色微扰
    hue = float(params.get("hue_deg") or 0.0)
    if abs(hue) > 1e-6:
        chain.append(f"hue=h={hue:.3f}")

    sat = float(params.get("saturation") or 1.0)
    con = float(params.get("contrast") or 1.0)
    bri = float(params.get("brightness") or 0.0)
    gam = float(params.get("gamma") or 1.0)
    if abs(sat - 1.0) > 1e-6 or abs(con - 1.0) > 1e-6 or abs(bri) > 1e-6 or abs(gam - 1.0) > 1e-6:
        chain.append(
            f"eq=saturation={sat:.4f}:contrast={con:.4f}:brightness={bri:.4f}:gamma={gam:.4f}"
        )

    # 7) 可选顶部二创标题/频道遮幅条（增强视觉独特性与 YPP 二创识别度）
    bar_text = (params.get("brand_bar_text") or "").strip()
    if bar_text:
        bar_h = 66 if portrait else 54
        font_sz = 26 if portrait else 24
        chain.append(f"drawbox=x=0:y=0:w=iw:h={bar_h}:color=black@0.58:t=fill")
        font_file = _resolve_drawtext_font()
        txt_esc = _escape_drawtext(bar_text[:48])
        font_arg = f"fontfile='{font_file}':" if font_file else ""
        chain.append(
            f"drawtext={font_arg}text='{txt_esc}':fontcolor=white@0.90:fontsize={font_sz}:"
            f"x=(w-text_w)/2:y=({bar_h}-text_h)/2:shadowcolor=black@0.65:shadowx=1:shadowy=1"
        )

    chain.append("format=yuv420p")
    return ",".join(chain)


# ---------------------------------------------------------------------------
# 音频链（共享构造，支持“合片时一次做完”或“留待去 BGM 后一次性施加”）
# ---------------------------------------------------------------------------

def build_audio_fx_parts(
    params: Dict,
    r: random.Random,
    include_atempo: bool = True,
    include_pitch_and_fx: bool = True,
) -> List[str]:
    """构造音频扰动子链（不含 atrim 与 anoisesrc 混音）。"""
    chain: List[str] = []

    if include_atempo:
        speed = float(params.get("speed") or 1.0)
        if abs(speed - 1.0) > 1e-6:
            chain.append(f"atempo={speed:.6f}")

    if include_pitch_and_fx:
        cents = float(params.get("audio_shift_cents") or 0.0)
        if abs(cents) > 1e-6:
            pitch = 2.0 ** (cents / 1200.0)
            chain.append(f"rubberband=pitch={pitch:.6f}:tempo=1.0:transients=smooth:formant=shifted")

        hp = int(params.get("audio_hp") or 0)
        lp = int(params.get("audio_lp") or 0)
        if hp > 0:
            chain.append(f"highpass=f={hp}")
        if lp > 0:
            chain.append(f"lowpass=f={lp}")

        eq_db = float(params.get("audio_eq_db") or 0.0)
        if eq_db > 0.05:
            g1 = r.uniform(0.55 * eq_db, eq_db)
            g2 = -r.uniform(0.45 * eq_db, eq_db)
            chain.append(f"equalizer=f={r.uniform(160, 240):.0f}:width_type=o:w=1.2:g={g1:.2f}")
            chain.append(f"equalizer=f={r.uniform(2600, 3600):.0f}:width_type=o:w=1.2:g={g2:.2f}")

        comp_ratio = float(params.get("audio_comp_ratio") or 1.0)
        if comp_ratio > 1.02:
            chain.append(f"acompressor=threshold=0.089:ratio={comp_ratio:.2f}:attack=20:release=250")

        w = float(params.get("audio_stereo") or 1.0)
        if abs(w - 1.0) > 1e-6:
            side = min(2.0, max(0.1, w))
            chain.append(
                f"stereotools=mlev=1:slev={side:.4f}"
                f":base={r.uniform(-0.06, 0.06):.4f}"
                f":phase={r.uniform(0.0, 7.0):.4f}"
            )

    chain.append("aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo")
    return chain


def build_audio_chain(
    params: Dict,
    rng: Optional[random.Random] = None,
    trim_bounds: Optional[Tuple[float, float]] = None,
    tempo_only: bool = False,
) -> str:
    """单段音频链。tempo_only=True 时仅保留裁剪与变速，完整指纹留给 BGM 混音阶段。"""
    r = rng or _rng(params["seed"])
    chain: List[str] = []
    if trim_bounds is not None:
        st, ed = trim_bounds
        chain.append(f"atrim=start={st:.3f}:end={ed:.3f},asetpts=PTS-STARTPTS")
    chain.extend(
        build_audio_fx_parts(
            params,
            r,
            include_atempo=True,
            include_pitch_and_fx=not tempo_only,
        )
    )
    return ",".join(chain) if chain else "anull"


def build_standalone_audio_fx_chain(params: Dict) -> str:
    """生成给 AudioBGMProcessor 终混阶段使用的音频防重滤波链（不含 atempo 与 anoisesrc）。"""
    r = _rng(int(params.get("seed") or 1) + 991)
    parts = build_audio_fx_parts(params, r, include_atempo=False, include_pitch_and_fx=True)
    return ",".join(parts)


def build_audio_dither_input(params: Dict, idx: int) -> str:
    """零输入的底噪源定义（放进 filter_complex 的独立行）。"""
    r = _rng(params["seed"] + 7717 + idx)
    ndb = float(params.get("audio_noise_db"))
    amp = 10 ** (ndb / 20.0) if ndb < 0 else 0.0
    return (
        f"anoisesrc=c=white:a={amp:.8f}:r=48000:seed={r.randint(1, 999999)},"
        f"aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[nz{idx}]"
    )


def build_audio_post(params: Dict) -> str:
    """concat 之后的音频后处理：响度归一 + 时间轴对齐。"""
    post: List[str] = []
    norm_i = float(params.get("norm_i") or 0.0)
    if norm_i < 0:
        post.append(f"loudnorm=I={norm_i}:TP=-1.5:LRA=11")
    post.append("aresample=async=1:first_pts=0")
    return ",".join(post)


# ---------------------------------------------------------------------------
# 单段滤镜图（两阶段方案用）
# ---------------------------------------------------------------------------

def build_single_filtergraph(
    params: Dict,
    width: int,
    height: int,
    seg_idx: int = 0,
    has_audio: bool = True,
    trim_bounds: Optional[Tuple[float, float]] = None,
    defer_audio_fx: bool = False,
) -> str:
    """单集专用的 -filter_complex，输出固定标签 [outv]/[outa]。"""
    portrait = height > width
    is_pip = bool(params.get("pip_blur_16_9") or (params.get("canvas_mode") == "pip_blur_16_9"))

    video = build_video_chain(params, width, height, None, seg_idx=seg_idx, trim_bounds=trim_bounds)
    if is_pip and portrait:
        parts = [
            f"[0:v]{video}[v_core]",
            "[v_core]split=2[v_bg_in][v_fg_in]",
            "[v_bg_in]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,gblur=sigma=26:steps=2,eq=brightness=-0.08[bg]",
            "[v_fg_in]scale=-2:1080:force_original_aspect_ratio=decrease[fg]",
            "[bg][fg]overlay=(W-w)/2:(H-h)/2[outv]",
        ]
    else:
        parts = [f"[0:v]{video}[outv]"]

    if has_audio:
        audio = build_audio_chain(
            params,
            _rng(params["seed"] + seg_idx * 17),
            trim_bounds=trim_bounds,
            tempo_only=defer_audio_fx,
        )
        if defer_audio_fx:
            parts.append(f"[0:a]{audio},aresample=async=1:first_pts=0[outa]")
        else:
            post = build_audio_post(params)
            amp = float(params.get("audio_noise_db") or 0.0)
            if amp < 0:
                parts.append(f"[0:a]{audio}[sa]")
                parts.append(
                    f"anoisesrc=c=white:a={10 ** (amp / 20.0):.8f}:r=48000"
                    f":seed={(params['seed'] + seg_idx * 7717) % 999983 + 1},"
                    f"aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[nz]"
                )
                parts.append(
                    f"[sa][nz]amix=inputs=2:duration=first:dropout_transition=0"
                    f":weights=1 {10 ** (amp / 20.0):.8f},{post}[outa]"
                )
            else:
                parts.append(f"[0:a]{audio},{post}[outa]")

    return ";".join(parts)


# ---------------------------------------------------------------------------
# 完整滤镜图（单次编码，集数较少时用）
# ---------------------------------------------------------------------------

def build_filtergraph(
    params: Dict,
    width: int,
    height: int,
    n_segments: int,
    has_audio: bool = True,
    seg_trims: Optional[List[Optional[Tuple[float, float]]]] = None,
    defer_audio_fx: bool = False,
) -> str:
    """生成完整 -filter_complex 表达式（单次编码）。"""
    r = _rng(params["seed"])
    n = max(1, n_segments)

    parts: List[str] = []
    for i in range(n):
        tb = seg_trims[i] if (seg_trims and i < len(seg_trims)) else None
        parts.append(f"[{i}:v]{build_video_chain(params, width, height, None, seg_idx=i, trim_bounds=tb)}[v{i}]")
        if has_audio:
            # 每段独立派生轻量音频随机微调
            a_seg = build_audio_chain(
                params,
                _rng(params["seed"] + i * 17),
                trim_bounds=tb,
                tempo_only=defer_audio_fx,
            )
            parts.append(f"[{i}:a]{a_seg}[a{i}]")

    if has_audio:
        ins = "".join(f"[v{i}][a{i}]" for i in range(n))
        parts.append(f"{ins}concat=n={n}:v=1:a=1[vc][ac]")
    else:
        ins = "".join(f"[v{i}]" for i in range(n))
        parts.append(f"{ins}concat=n={n}:v=1:a=0[vc]")

    v_tail: List[str] = []
    fade = float(params.get("fade_in") or 0.0)
    if fade > 0:
        v_tail.append(f"fade=t=in:st=0:d={fade:.2f}")
    v_tail.append("format=yuv420p")

    portrait = height > width
    is_pip = bool(params.get("pip_blur_16_9") or (params.get("canvas_mode") == "pip_blur_16_9"))
    if is_pip and portrait:
        v_tail_str = ("," + ",".join(v_tail)) if v_tail else ""
        parts.append("[vc]split=2[v_bg_in][v_fg_in]")
        parts.append("[v_bg_in]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,gblur=sigma=26:steps=2,eq=brightness=-0.08[bg]")
        parts.append("[v_fg_in]scale=-2:1080:force_original_aspect_ratio=decrease[fg]")
        parts.append(f"[bg][fg]overlay=(W-w)/2:(H-h)/2{v_tail_str}[outv]")
    else:
        parts.append(f"[vc]{','.join(v_tail)}[outv]")

    if has_audio:
        if defer_audio_fx:
            parts.append("[ac]aresample=async=1:first_pts=0[outa]")
        else:
            amp = float(params.get("audio_noise_db"))
            a_post = build_audio_post(params)
            if amp < 0:
                parts.append(build_audio_dither_input(params, 0))
                parts.append(
                    f"[ac][nz0]amix=inputs=2:duration=first:dropout_transition=0:"
                    f"weights=1 {10 ** (amp / 20.0):.8f},{a_post}[outa]"
                )
            else:
                parts.append(f"[ac]{a_post}[outa]")

    return ";".join(parts)


# ---------------------------------------------------------------------------
# 元数据与编码参数
# ---------------------------------------------------------------------------

def strip_metadata_args() -> List[str]:
    """抹掉容器全部标签、章节、creation_time 与 muxer 非确定性字段。"""
    return ["-map_metadata", "-1", "-map_chapters", "-1", "-fflags", "+bitexact"]


def encode_args(params: Dict, encoder: str = "libx264") -> List[str]:
    """编码参数：重设 GOP + 统一编码规格。"""
    crf = int(params.get("crf") or 20)
    preset = params.get("preset") or "veryfast"
    fps = 24.0
    gop = max(12, int(round(fps * float(params.get("gop_seconds") or 2.0))))
    threads = int(params.get("threads") or 0)

    args: List[str] = []
    if threads > 0:
        args.extend(["-threads", str(threads)])

    if "nvenc" in encoder:
        args += [
            "-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr",
            "-cq", str(crf), "-b:v", "0", "-g", str(gop),
            "-tune", "hq", "-spatial_aq", "1",
        ]
        return args
    if "qsv" in encoder:
        args += ["-c:v", "h264_qsv", "-global_quality", str(crf), "-preset", "medium", "-g", str(gop)]
        return args
    if "amf" in encoder:
        args += ["-c:v", "h264_amf", "-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf + 2), "-g", str(gop)]
        return args

    args += [
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
        "-g", str(gop), "-keyint_min", str(gop), "-sc_threshold", "0",
        "-x264-params", "bframes=3:ref=4:8x8dct=1",
    ]
    return args


def audio_encode_args() -> List[str]:
    return ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]


def describe(params: Dict) -> str:
    """写进日志的参数摘要。"""
    canvas = params.get("canvas_mode", "original")
    if params.get("pip_blur_16_9"):
        canvas = "pip_blur_16_9"
    tblend = "on" if params.get("temporal_blend", True) else "off"
    items = [
        f"seed={params.get('seed')} canvas={canvas} tblend={tblend}",
        f"crop={params.get('crop')} rot={params.get('rotate_deg')}° zoom={params.get('dynamic_zoom')}",
        f"trim={params.get('trim_edges')} mirror={params.get('mirror')}",
        f"hue={params.get('hue_deg')}° sat={params.get('saturation')} speed={params.get('speed')}x",
        f"pitch=+{params.get('audio_shift_cents')}cent eq=±{params.get('audio_eq_db')}dB "
        f"comp={params.get('audio_comp_ratio')} noise={params.get('audio_noise_db')}dB",
    ]
    return " | ".join(items)
