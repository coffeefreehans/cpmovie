import os
import math
import shutil
import time
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance
from typing import Optional, Tuple, List, Dict, Any

class ThumbnailGenerator:
    WIDTH = 1280
    HEIGHT = 720

    @classmethod
    def get_font(cls, size: int, is_chinese: bool = True, bold: bool = True) -> ImageFont.FreeTypeFont:
        """加载 Windows 系统内置的超粗中英文字体，杜绝方块豆腐块乱码"""
        windir = os.environ.get("WINDIR", "C:\\Windows")
        fonts_dir = os.path.join(windir, "Fonts")

        if is_chinese:
            candidates = [
                os.path.join(fonts_dir, "msyhbd.ttc"),   # 微软雅黑 粗体
                os.path.join(fonts_dir, "simhei.ttf"),   # 黑体
                os.path.join(fonts_dir, "msyh.ttc"),     # 微软雅黑 常规
                os.path.join(fonts_dir, "dengb.ttf"),    # 等线 粗体
                os.path.join(fonts_dir, "simsun.ttc"),   # 宋体
                "C:\\Windows\\Fonts\\msyhbd.ttc",
                "C:\\Windows\\Fonts\\simhei.ttf",
                "C:\\Windows\\Fonts\\msyh.ttc",
                "C:\\Windows\\Fonts\\simsun.ttc",
            ]
        else:
            candidates = [
                os.path.join(fonts_dir, "impact.ttf"),   # 英文 Impact 极粗爆款字体
                os.path.join(fonts_dir, "arialbd.ttf"),  # Arial Bold
                os.path.join(fonts_dir, "seguiemb.ttf"), # Segoe UI Bold
                os.path.join(fonts_dir, "msyhbd.ttc"),
                "C:\\Windows\\Fonts\\impact.ttf",
                "C:\\Windows\\Fonts\\arialbd.ttf",
            ]

        for f in candidates:
            if os.path.exists(f):
                try:
                    if f.lower().endswith(".ttc"):
                        font = ImageFont.truetype(f, size, index=0)
                    else:
                        font = ImageFont.truetype(f, size)
                    if is_chinese:
                        mask = font.getmask("中")
                        if mask.size[0] > 0 and mask.size[1] > 0:
                            return font
                    else:
                        return font
                except Exception:
                    pass

        # 兜底匹配
        if is_chinese and os.path.isdir(fonts_dir):
            try:
                for fn in os.listdir(fonts_dir):
                    if fn.lower().endswith((".ttf", ".ttc")):
                        full_p = os.path.join(fonts_dir, fn)
                        try:
                            f_obj = ImageFont.truetype(full_p, size, index=0 if full_p.lower().endswith(".ttc") else None)
                            m = f_obj.getmask("中")
                            if m.size[0] > 0 and m.size[1] > 0:
                                return f_obj
                        except Exception:
                            continue
            except Exception:
                pass

        return ImageFont.load_default()

    @staticmethod
    def clean_isolated_specks(img: Image.Image) -> Image.Image:
        """使用连通域分析滤除 rembg 提取角色时在天空/边缘留下的微小噪点和悬浮杂质色块"""
        try:
            import cv2
            import numpy as np
            rgba = np.array(img.convert("RGBA"))
            alpha = rgba[:, :, 3]
            binary = (alpha > 35).astype(np.uint8)
            num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(binary, connectivity=8)
            if num_labels <= 2:
                return img

            areas = stats[1:, cv2.CC_STAT_AREA]
            max_idx = int(np.argmax(areas) + 1)
            max_area = stats[max_idx, cv2.CC_STAT_AREA]

            # 保留面积不小于主体 12% 的连通域（允许双人或多人同框立绘）
            valid = {max_idx}
            for i in range(1, num_labels):
                if stats[i, cv2.CC_STAT_AREA] >= max_area * 0.12:
                    valid.add(i)

            mask = np.isin(labels, list(valid))
            alpha[~mask] = 0
            rgba[:, :, 3] = alpha
            cleaned = Image.fromarray(rgba, "RGBA")
            bbox = cleaned.getbbox()
            if bbox:
                cleaned = cleaned.crop(bbox)
            return cleaned
        except Exception:
            return img

    @staticmethod
    def is_cutout_transparent(img: Image.Image) -> bool:
        """检测输入立绘是否已经拥有纯净透明背景"""
        if img.mode not in ("RGBA", "LA"):
            return False
        alpha = img.split()[-1]
        extrema = alpha.getextrema()
        if extrema[0] == 0:
            hist = alpha.histogram()
            zero_count = hist[0]
            total = img.width * img.height
            return (zero_count / float(total)) > 0.04
        return False

    @staticmethod
    def apply_edge_feather(img: Image.Image) -> Image.Image:
        """针对尚未抠图的原片方形海报，采用电影级羽化融图，消除生硬方形直角"""
        w, h = img.size
        rgba = img.convert("RGBA")
        alpha = rgba.split()[-1]

        mask = Image.new("L", (w, h), 255)
        m_draw = ImageDraw.Draw(mask)

        # 右侧渐变羽化消隐 (让人物自然融入右侧暗调背景)
        fade_w = min(120, int(w * 0.35))
        for x in range(w - fade_w, w):
            ratio = (w - x) / float(fade_w)
            a = int(255 * (ratio ** 1.3))
            m_draw.line([(x, 0), (x, h)], fill=a)

        # 顶部轻微羽化消隐
        fade_top = min(36, int(h * 0.1))
        for y in range(fade_top):
            ratio = y / float(fade_top)
            a = int(255 * (ratio ** 1.2))
            for x in range(w):
                cur = mask.getpixel((x, y))
                mask.putpixel((x, y), min(cur, a))

        # 底部羽化消隐
        fade_bot = min(40, int(h * 0.12))
        for y in range(h - fade_bot, h):
            ratio = (h - y) / float(fade_bot)
            a = int(255 * (ratio ** 1.2))
            for x in range(w):
                cur = mask.getpixel((x, y))
                mask.putpixel((x, y), min(cur, a))

        final_alpha = Image.composite(mask, alpha, mask)
        rgba.putalpha(final_alpha)
        return rgba

    @classmethod
    def remove_background(cls, input_image_path: str, output_image_path: Optional[str] = None) -> Image.Image:
        """使用 rembg 深度学习模型自动抠图提取纯净透明角色立绘并自动清理孤立杂质"""
        try:
            from rembg import remove
            with open(input_image_path, 'rb') as i:
                input_bytes = i.read()
                output_bytes = remove(input_bytes)
            import io
            img = Image.open(io.BytesIO(output_bytes)).convert("RGBA")
            img = cls.clean_isolated_specks(img)
            bbox = img.getbbox()
            if bbox:
                img = img.crop(bbox)
            if output_image_path:
                os.makedirs(os.path.dirname(os.path.abspath(output_image_path)), exist_ok=True)
                img.save(output_image_path, "PNG")
            return img
        except Exception:
            img = Image.open(input_image_path).convert("RGBA")
            bbox = img.getbbox()
            if bbox:
                img = img.crop(bbox)
            return img

    @staticmethod
    def smart_split_title(title: str) -> List[str]:
        """智能分行长短剧标题，实现均衡高冲击力的香香漫剧排版"""
        title = title.strip()
        if not title:
            return ["短剧大片"]

        has_chinese = any(ord(c) > 127 for c in title)
        if not has_chinese:
            words = title.split()
            if len(words) <= 3:
                return [title]
            mid = len(words) // 2
            return [" ".join(words[:mid]), " ".join(words[mid:])]

        # 中文分行处理
        length = len(title)
        if length <= 5:
            return [title]
        elif length <= 12:
            mid = (length + 1) // 2
            return [title[:mid], title[mid:]]
        else:
            if length <= 18:
                mid = (length + 1) // 2
                return [title[:mid], title[mid:]]
            p1 = length // 3
            p2 = (length * 2) // 3
            return [title[:p1], title[p1:p2], title[p2:]]

    @classmethod
    def create_background(cls, style: str = "crimson_war", character_img: Optional[Image.Image] = None, custom_bg: Optional[Image.Image] = None) -> Image.Image:
        """生成工业级出海短剧爆款背景（支持 AI 16:9 场景图、电影级猩红暗金渐变与辐射高光氛围）"""
        if custom_bg is not None:
            try:
                bg = custom_bg.convert("RGBA")
                if bg.size != (cls.WIDTH, cls.HEIGHT):
                    c_w, c_h = bg.size
                    scale = max(cls.WIDTH / c_w, cls.HEIGHT / c_h)
                    nw, nh = int(c_w * scale), int(c_h * scale)
                    bg_res = bg.resize((nw, nh), Image.Resampling.LANCZOS)
                    left = (nw - cls.WIDTH) // 2
                    top = (nh - cls.HEIGHT) // 2
                    bg = bg_res.crop((left, top, left + cls.WIDTH, top + cls.HEIGHT))
                enhancer_c = ImageEnhance.Color(bg.convert("RGB"))
                bg = enhancer_c.enhance(1.15).convert("RGBA")
                # 叠加电影级暗部渐变 (Vignette)，确保前景大字清晰锐利
                vignette = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT), (0, 0, 0, 0))
                v_draw = ImageDraw.Draw(vignette)
                for i in range(160):
                    a = int(180 * (i / 160.0))
                    v_draw.rectangle([i, i, cls.WIDTH - i, cls.HEIGHT - i], outline=(0, 0, 0, 180 - a), width=2)
                bot_dark_h = int(cls.HEIGHT * 0.45)
                for by in range(bot_dark_h):
                    alpha = int(190 * (by / float(bot_dark_h)))
                    v_draw.line([(0, cls.HEIGHT - bot_dark_h + by), (cls.WIDTH, cls.HEIGHT - bot_dark_h + by)], fill=(0, 0, 0, alpha))
                bg = Image.alpha_composite(bg, vignette)
                return bg
            except Exception as e:
                print(f"[ThumbnailGen] 自定义背景处理异常: {e}")
        """生成工业级出海短剧爆款背景（支持电影级猩红暗金渐变与辐射高光氛围）"""
        bg = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT))
        draw = ImageDraw.Draw(bg)

        if "crimson_war" in style or "war" in style:  # 逆袭修罗战神 · 猩红烈焰 (香香漫剧首选)
            c_top = (72, 12, 18, 255)
            c_mid = (36, 6, 10, 255)
            c_bot = (8, 2, 4, 255)
            bloom_col = (255, 38, 48, 120)
            flare_col = (255, 180, 70, 90)
        elif "cinema_gold" in style or "gold" in style:  # 顶级豪门盛宴 · 璀璨暗金
            c_top = (58, 38, 14, 255)
            c_mid = (28, 18, 6, 255)
            c_bot = (10, 6, 2, 255)
            bloom_col = (255, 195, 45, 120)
            flare_col = (255, 230, 140, 90)
        elif "dark_theater" in style or "theater" in style:  # 都市悬疑商战 · 幽深暗夜
            c_top = (18, 28, 48, 255)
            c_mid = (10, 16, 28, 255)
            c_bot = (4, 6, 12, 255)
            bloom_col = (40, 160, 255, 110)
            flare_col = (100, 220, 255, 80)
        elif "purple_romance" in style or "purple" in style:  # 现代豪门甜宠 · 极光幻紫
            c_top = (56, 18, 66, 255)
            c_mid = (28, 8, 36, 255)
            c_bot = (8, 3, 12, 255)
            bloom_col = (220, 60, 255, 110)
            flare_col = (255, 140, 255, 80)
        else:  # poster_blur (原片电影感弥散)
            if character_img is not None:
                try:
                    c_w, c_h = character_img.size
                    scale = max(cls.WIDTH / c_w, cls.HEIGHT / c_h)
                    nw, nh = int(c_w * scale), int(c_h * scale)
                    bg_raw = character_img.convert("RGBA").resize((nw, nh), Image.Resampling.LANCZOS)
                    left = (nw - cls.WIDTH) // 2
                    top = (nh - cls.HEIGHT) // 2
                    bg_crop = bg_raw.crop((left, top, left + cls.WIDTH, top + cls.HEIGHT))
                    bg_blur = bg_crop.filter(ImageFilter.GaussianBlur(radius=36))

                    enhancer_b = ImageEnhance.Brightness(bg_blur.convert("RGB"))
                    bg_dark = enhancer_b.enhance(0.35).convert("RGBA")
                    enhancer_c = ImageEnhance.Color(bg_dark.convert("RGB"))
                    bg = enhancer_c.enhance(1.50).convert("RGBA")
                    bloom_col = (255, 180, 50, 90)
                    flare_col = (255, 220, 120, 70)
                except Exception:
                    return cls.create_background("crimson_war")
            else:
                return cls.create_background("crimson_war")

        if "poster_blur" not in style or character_img is None:
            for y in range(cls.HEIGHT):
                ratio = y / float(cls.HEIGHT)
                if ratio < 0.45:
                    sub_r = ratio / 0.45
                    r = int(c_top[0] * (1 - sub_r) + c_mid[0] * sub_r)
                    g = int(c_top[1] * (1 - sub_r) + c_mid[1] * sub_r)
                    b = int(c_top[2] * (1 - sub_r) + c_mid[2] * sub_r)
                else:
                    sub_r = (ratio - 0.45) / 0.55
                    r = int(c_mid[0] * (1 - sub_r) + c_bot[0] * sub_r)
                    g = int(c_mid[1] * (1 - sub_r) + c_bot[1] * sub_r)
                    b = int(c_mid[2] * (1 - sub_r) + c_bot[2] * sub_r)
                draw.line([(0, y), (cls.WIDTH, y)], fill=(r, g, b, 255))

        # 叠加右侧剧名辐射高光与氛围耀斑
        bloom = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT), (0, 0, 0, 0))
        b_draw = ImageDraw.Draw(bloom)
        cx, cy = int(cls.WIDTH * 0.62), int(cls.HEIGHT * 0.42)
        max_r = int(cls.WIDTH * 0.45)
        for r in range(max_r, 0, -15):
            alpha = int(bloom_col[3] * ((1.0 - r / float(max_r)) ** 1.5))
            b_draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(bloom_col[0], bloom_col[1], bloom_col[2], alpha))

        # 核心高亮耀斑
        max_flare = int(cls.WIDTH * 0.22)
        for r in range(max_flare, 0, -10):
            alpha = int(flare_col[3] * ((1.0 - r / float(max_flare)) ** 1.8))
            b_draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(flare_col[0], flare_col[1], flare_col[2], alpha))

        bloom = bloom.filter(ImageFilter.GaussianBlur(32))
        bg = Image.alpha_composite(bg, bloom)

        # 电影级暗角 Vignette
        vignette = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT), (0, 0, 0, 0))
        v_draw = ImageDraw.Draw(vignette)
        for i in range(160):
            a = int(210 * (i / 160.0))
            v_draw.rectangle([i, i, cls.WIDTH - i, cls.HEIGHT - i], outline=(0, 0, 0, 210 - a), width=2)
        bg = Image.alpha_composite(bg, vignette.filter(ImageFilter.GaussianBlur(radius=24)))
        return bg

    @classmethod
    def render_3d_text(
        cls,
        canvas: Image.Image,
        text: str,
        pos: Tuple[int, int],
        font: ImageFont.FreeTypeFont,
        fill_color: Tuple[int, int, int],
        stroke_color: Tuple[int, int, int] = (0, 0, 0),
        stroke_width: int = 8,
        shadow_offset: Tuple[int, int] = (8, 8)
    ):
        """绘制香香漫剧级 3D 凸出艺术字（多层深度黑描边与电影级立体投影）"""
        draw = ImageDraw.Draw(canvas)
        x, y = pos
        sx, sy = shadow_offset
        max_depth = max(sx, sy, 4)

        # 1. 深度立体投影阶梯绘制 (多步递进黑影，呈现真正 3D 挤出厚度)
        for d in range(max_depth, 0, -2):
            alpha = int(255 * (0.35 + 0.65 * (d / float(max_depth))))
            draw.text(
                (x + d, y + d), text, font=font,
                fill=(0, 0, 0, alpha),
                stroke_width=stroke_width,
                stroke_fill=(0, 0, 0, alpha)
            )

        # 2. 超粗黑色描边 + 高饱和正面主色
        draw.text(
            (x, y), text, font=font,
            fill=fill_color,
            stroke_width=stroke_width,
            stroke_fill=stroke_color
        )

    @classmethod
    def render_text_with_outline(cls, canvas: Image.Image, text: str, pos: Tuple[int, int], font: ImageFont.FreeTypeFont, fill_color: Tuple[int, int, int], stroke_color: Tuple[int, int, int] = (0, 0, 0), stroke_width: int = 6, shadow_offset: Tuple[int, int] = (6, 6)):
        cls.render_3d_text(canvas, text, pos, font, fill_color, stroke_color, stroke_width, shadow_offset)

    @classmethod
    def draw_4k_badge(cls, canvas: Image.Image) -> Image.Image:
        """
        绘制 YouTube 头部爆款专属 4K ULTRA HD 金属拉丝质感金标
        完全对标用户截图右上角的品质角标
        """
        badge_w, badge_h = 76, 36
        badge_x = cls.WIDTH - badge_w - 28
        badge_y = 24

        badge_layer = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT), (0, 0, 0, 0))
        b_draw = ImageDraw.Draw(badge_layer)

        b_draw.rounded_rectangle(
            [badge_x, badge_y, badge_x + badge_w, badge_y + badge_h],
            radius=6,
            fill=(10, 10, 15, 230),
            outline=(234, 179, 8, 255),
            width=2
        )

        font_4k = cls.get_font(21, is_chinese=False, bold=True)
        t_bbox = b_draw.textbbox((0, 0), "4K", font=font_4k)
        tw = t_bbox[2] - t_bbox[0]
        th = t_bbox[3] - t_bbox[1]
        tx = badge_x + (badge_w - tw) // 2
        ty = badge_y + (badge_h - th) // 2 - 2

        b_draw.text((tx + 1, ty + 1), "4K", font=font_4k, fill=(0, 0, 0, 255))
        b_draw.text((tx, ty), "4K", font=font_4k, fill=(255, 225, 45, 255))

        return Image.alpha_composite(canvas, badge_layer)

    @classmethod
    def draw_ember_particles(cls, canvas: Image.Image, count: int = 35) -> Image.Image:
        """叠加电影感浮尘金光粒子/星火氛围 (Sparks & Embers)"""
        import random
        sparks = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT), (0, 0, 0, 0))
        s_draw = ImageDraw.Draw(sparks)
        rng = random.Random(42)
        for _ in range(count):
            sx = rng.randint(20, cls.WIDTH - 20)
            sy = rng.randint(40, cls.HEIGHT - 40)
            sr = rng.randint(2, 6)
            alpha = rng.randint(80, 210)
            col = rng.choice([
                (255, 215, 0, alpha),
                (255, 120, 40, alpha),
                (255, 255, 255, alpha),
                (255, 80, 80, alpha),
            ])
            s_draw.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=col)
        sparks = sparks.filter(ImageFilter.GaussianBlur(1.2))
        return Image.alpha_composite(canvas, sparks)

    @classmethod
    def generate_viral_thumbnail(
        cls,
        character_img: Optional[Image.Image] = None,
        style: str = "crimson_war",
        main_title: str = "短剧大片",
        sub_title: str = "THE LEGEND RETURNS · AWAKEN",
        badge_text: str = "1-80 纯享合集",
        char_side: str = "left",
        char_scale: float = 1.0,
        custom_bg: Optional[Image.Image] = None,
        show_4k: bool = True,
        output_path: Optional[str] = None
    ) -> Image.Image:
        """
        合成专业工业级出海 YouTube 短剧爆款封面（1280x720 标准画幅）
        """
        # 1. 创建高定电影质感背景
        canvas = cls.create_background(style, character_img, custom_bg=custom_bg)
        canvas = cls.draw_ember_particles(canvas, count=35)

        # 2. 贴入人物立绘主体
        text_start_x = int(cls.WIDTH * 0.44)
        if character_img:
            char = character_img.convert("RGBA")
            is_transparent = cls.is_cutout_transparent(char)

            # 如果尚未抠图（方形原图），应用自然羽化融图，消除硬边直角
            if not is_transparent:
                char = cls.apply_edge_feather(char)
            else:
                # 已抠图透明：清理孤立噪点
                char = cls.clean_isolated_specks(char)

            # 裁切纯透明外框边缘，让立绘在画面中挺拔饱满
            bbox = char.getbbox()
            if bbox:
                char = char.crop(bbox)

            target_h = int(cls.HEIGHT * 0.95 * char_scale)
            aspect = char.width / max(1, char.height)
            target_w = int(target_h * aspect)
            max_char_w = int(cls.WIDTH * 0.48)
            if target_w > max_char_w:
                target_w = max_char_w
                target_h = int(target_w / aspect)

            # 锐化低分率海报，使人物边缘与细节更清晰立体
            if char.width < 320:
                char = ImageEnhance.Sharpness(char).enhance(1.6)

            char = char.resize((target_w, target_h), Image.Resampling.LANCZOS)

            # 电影级自然柔和黑影 (Realistic Drop Shadow)
            alpha_ch = char.split()[-1]
            shadow_mask = alpha_ch.filter(ImageFilter.GaussianBlur(radius=18))
            shadow_img = Image.new("RGBA", char.size, (0, 0, 0, 220))
            shadow_img.putalpha(shadow_mask)

            # 计算坐标
            if char_side == "left":
                char_x = int(cls.WIDTH * 0.02)
                char_y = cls.HEIGHT - target_h
                text_start_x = max(int(cls.WIDTH * 0.42), char_x + target_w + 20)
            else:
                char_x = cls.WIDTH - target_w - int(cls.WIDTH * 0.02)
                char_y = cls.HEIGHT - target_h
                text_start_x = int(cls.WIDTH * 0.05)

            # 贴入真实阴影层与人物本体
            canvas.paste(shadow_img, (char_x + 14, char_y + 14), shadow_img)
            canvas.paste(char, (char_x, char_y), char)

            # 底部自然渐变消隐（解决立绘底部裁切平直生硬问题）
            fade_h = 48
            fade_overlay = Image.new("RGBA", (cls.WIDTH, fade_h), (0, 0, 0, 0))
            f_draw = ImageDraw.Draw(fade_overlay)
            for fy in range(fade_h):
                fa = int(240 * (fy / float(fade_h)))
                f_draw.line([(0, fy), (cls.WIDTH, fy)], fill=(0, 0, 0, fa))
            canvas.paste(fade_overlay, (0, cls.HEIGHT - fade_h), fade_overlay)

        # 3. 绘制 YouTube 官方红胶囊角标（杜绝乱码方块豆腐块）
        if badge_text:
            raw_badge = badge_text.strip()
            # 严格过滤任何无法在 TTF 中正常渲染的 Emoji 字符，彻底杜绝 [] 乱码
            badge_clean = "".join(c for c in raw_badge if ord(c) < 10000).strip()
            if not badge_clean:
                badge_clean = "FULL EPISODE COMPLETE"

            badge_font = cls.get_font(26, is_chinese=any(ord(c) > 127 for c in badge_clean), bold=True)
            temp_draw = ImageDraw.Draw(canvas)
            b_bbox = temp_draw.textbbox((0, 0), badge_clean, font=badge_font)
            bw = (b_bbox[2] - b_bbox[0]) + 46  # 预留左侧播放小三角与边距
            bh = (b_bbox[3] - b_bbox[1]) + 16

            badge_x = text_start_x
            badge_y = int(cls.HEIGHT * 0.15)

            # 绘制圆角高对比红色胶囊底框 (YouTube 官方红 #E50914)
            badge_layer = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT), (0, 0, 0, 0))
            bl_draw = ImageDraw.Draw(badge_layer)
            b_bg_col = (229, 9, 20, 255)
            bl_draw.rounded_rectangle([badge_x, badge_y, badge_x + bw, badge_y + bh], radius=bh // 2, fill=b_bg_col)
            bl_draw.rounded_rectangle([badge_x, badge_y, badge_x + bw, badge_y + bh], radius=bh // 2, outline=(255, 255, 255, 120), width=1)

            # 原生矢量白色播放小三角 ▶ (无需依赖任何字体 Emoji)
            tri_x = badge_x + 16
            tri_y = badge_y + bh // 2
            bl_draw.polygon([
                (tri_x - 3, tri_y - 6),
                (tri_x - 3, tri_y + 6),
                (tri_x + 6, tri_y)
            ], fill=(255, 255, 255, 250))

            canvas = Image.alpha_composite(canvas, badge_layer)

            # 绘制角标文字
            t_draw = ImageDraw.Draw(canvas)
            t_draw.text(
                (badge_x + 28, badge_y + 7),
                badge_clean,
                font=badge_font,
                fill=(255, 255, 255),
                stroke_width=1,
                stroke_fill=(0, 0, 0)
            )

        # 4. 绘制大片级 3D 主标题（智能自适应字号 + 香香漫剧最强双色撞色）
        if main_title:
            clean_t = main_title.strip()
            lines = cls.smart_split_title(clean_t)
            t_len = len(clean_t)

            # 动态字号计算：确保 2 字标题（如《归路》）超大震撼，多字标题排版均衡
            if t_len <= 3:
                base_font_size = 112
                line_height = 120
            elif t_len <= 6:
                base_font_size = 90
                line_height = 98
            elif t_len <= 12:
                base_font_size = 76
                line_height = 84
            else:
                base_font_size = 64
                line_height = 72

            title_font = cls.get_font(base_font_size, is_chinese=True, bold=True)

            # 香香漫剧经典双色撞色（第一行金黄、第二行纯白、第三行冰蓝）
            color_palette = [
                (255, 225, 45),   # 璀璨黄金 (Eye-Catching Radiant Gold)
                (255, 255, 255),  # 纯净亮白 (Pure White)
                (56, 189, 248),   # 炫彩冰蓝 (Electric Cyan)
            ]

            curr_y = int(cls.HEIGHT * 0.26)
            if len(lines) == 1:
                curr_y = int(cls.HEIGHT * 0.28)

            for idx, line in enumerate(lines):
                col = color_palette[idx % len(color_palette)]
                cls.render_3d_text(
                    canvas, line,
                    (text_start_x, curr_y),
                    title_font,
                    fill_color=col,
                    stroke_color=(0, 0, 0),
                    stroke_width=9,
                    shadow_offset=(8, 8)
                )
                curr_y += line_height

        # 5. 绘制副标题（英文爽点 Hook，智能边界适配，绝不裁切）
        if sub_title:
            sub_text = sub_title.strip()
            sub_has_cn = any(ord(c) > 127 for c in sub_text)

            # 动态计算可用宽度，自动降级字号，杜绝截断
            avail_w = cls.WIDTH - text_start_x - 36
            sub_size = 32
            sub_font = cls.get_font(sub_size, is_chinese=sub_has_cn, bold=True)
            temp_draw = ImageDraw.Draw(canvas)
            s_bbox = temp_draw.textbbox((0, 0), sub_text, font=sub_font)
            sw = s_bbox[2] - s_bbox[0]

            while sw > avail_w and sub_size > 18:
                sub_size -= 2
                sub_font = cls.get_font(sub_size, is_chinese=sub_has_cn, bold=True)
                s_bbox = temp_draw.textbbox((0, 0), sub_text, font=sub_font)
                sw = s_bbox[2] - s_bbox[0]

            sh = s_bbox[3] - s_bbox[1]
            sub_bg_y = curr_y + 14

            # 副标题半透黑底卡片与左侧冰蓝高亮条
            sub_layer = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT), (0, 0, 0, 0))
            sl_draw = ImageDraw.Draw(sub_layer)
            sl_draw.rounded_rectangle([text_start_x - 6, sub_bg_y - 4, text_start_x + sw + 20, sub_bg_y + sh + 12], radius=6, fill=(0, 0, 0, 185))
            sl_draw.rectangle([text_start_x - 6, sub_bg_y - 4, text_start_x - 2, sub_bg_y + sh + 12], fill=(56, 189, 248, 255))
            canvas = Image.alpha_composite(canvas, sub_layer)

            cls.render_3d_text(
                canvas, sub_text,
                (text_start_x + 8, sub_bg_y + 3),
                sub_font,
                fill_color=(245, 245, 245),
                stroke_color=(0, 0, 0),
                stroke_width=3,
                shadow_offset=(3, 3)
            )

        # 6. 叠加 4K 金标
        if show_4k:
            canvas = cls.draw_4k_badge(canvas)

        # 7. 保存或返回
        if output_path:
            cls.save_thumbnail_image(canvas, output_path)
        return canvas

    @classmethod
    def save_thumbnail_image(cls, img: Image.Image, output_path: str):
        """安全保存封面图像，支持各种扩展名与 RGBA/RGB 格式自动转换"""
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        ext = os.path.splitext(output_path)[1].lower()
        if ext in [".jpg", ".jpeg"]:
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                bg = Image.new("RGB", img.size, (15, 15, 20))
                bg.paste(img, mask=img.split()[-1])
                bg.save(output_path, "JPEG", quality=95, subsampling=0)
            else:
                img.convert("RGB").save(output_path, "JPEG", quality=95, subsampling=0)
        else:
            img.save(output_path, "PNG")

    @classmethod
    def create_complete_thumbnail(cls, character_image: Optional[Image.Image] = None, **kwargs) -> Image.Image:
        if "character_image" in kwargs and character_image is None:
            character_image = kwargs.pop("character_image")
        return cls.generate_viral_thumbnail(character_img=character_image, **kwargs)

    @classmethod
    def export_materials_bundle(
        cls,
        output_dir: str,
        drama_title: str,
        ep_count: int = 0,
        main_title: str = "",
        sub_title: str = "",
        badge_text: str = "",
        style_genre: str = "修仙玄幻",
        bg_style: str = "crimson_war",
        custom_prompt: str = "",
        char_img: Optional[Image.Image] = None,
        orig_cover_path: Optional[str] = None,
        custom_bg: Optional[Image.Image] = None,
        final_thumbnail: Optional[Image.Image] = None,
        show_4k: bool = True
    ) -> Tuple[bool, str, List[str]]:
        """
        一键导出全套封面设计材料包与提示词文案：
        1. 00_封面提示词与设计文案.txt (包含正向提示词、负向提示词、推荐生图参数、YouTube 爆款标题推荐)
        2. 01_原片海报.jpg (原始宣发封面海报)
        3. 02_人物透明立绘.png (AI 智能抠图纯净透明角色立绘 RGBA)
        4. 03_场景背景大图.png (16:9 场景背景大图 1280x720)
        5. 04_爆款封面合成图.jpg (YouTube 标准 1280x720 最终合成爆款封面)
        6. 04_爆款封面合成图.png (爆款封面无损高保真版 1280x720)
        """
        try:
            from engine.ai_service import AIService
            out_dir = os.path.abspath(output_dir)
            os.makedirs(out_dir, exist_ok=True)
            exported_files = []

            # 1. 生成 00_封面提示词与设计文案.txt
            pos_prompt, neg_prompt = AIService.build_full_prompt(drama_title, style_genre, custom_prompt)
            now_str = time.strftime("%Y-%m-%d %H:%M:%S")

            main_t_show = main_title or drama_title or "短剧"
            sub_t_show = sub_title or "THE LEGEND RETURNS · AWAKEN"
            badge_show = badge_text or (f"1-{ep_count} 纯享合集" if ep_count else "1-80 纯享合集")

            txt_lines = [
                "=" * 80,
                f"🎬 《{drama_title or '短剧'}》 YouTube 头部爆款出海短剧 - 封面全套材料包与设计提示词清单",
                "=" * 80,
                f"生成时间: {now_str}",
                f"短剧名称: 《{drama_title or '短剧'}》",
                f"总集数: {ep_count if ep_count else '多'} 集",
                "",
                "-" * 80,
                "一、爆款封面核心设计排版文案 (Design Typography & Copywriting)",
                "-" * 80,
                f"【主标题 (Main Title)】: {main_t_show}",
                f"【副标题 (Hook Subtitle)】: {sub_t_show}",
                f"【爆款合集腰带 (Badge Pill)】: {badge_show}",
                f"【4K 金属金标 (4K Ultra HD)】: {'已启用 (右上角 4K ULTRA HD 金属立体金标)' if show_4k else '未启用'}",
                f"【视觉风格基调】: 题材: {style_genre} | 背景色调: {bg_style}",
                "",
                "-" * 80,
                "二、AI 场景生图 - 标准正向提示词 (Positive Prompt - 可直接粘贴至 Midjourney / SD / Flux / DALL-E)",
                "-" * 80,
                pos_prompt,
                "",
                "-" * 80,
                "三、AI 场景生图 - 标准负面提示词 (Negative Prompt)",
                "-" * 80,
                neg_prompt,
                "",
                "-" * 80,
                "四、AI 生图推荐参数配置 (Recommended Generation Settings)",
                "-" * 80,
                "画幅比例 (Aspect Ratio): 16:9 (1280x720 / 1920x1080 / 1792x1024)",
                "生图模型推荐: FLUX.1-schnell / FLUX.1-dev / Midjourney v6 / SDXL / DALL-E 3",
                "采样方法 (Sampler): Euler a / DPM++ 2M Karras",
                "采样步数 (Steps): 25 ~ 35 步",
                "提示词引导系数 (CFG Scale): 6.0 ~ 7.5",
                "",
                "-" * 80,
                "五、YouTube 头部爆款标题推荐 (High-CTR Title Templates)",
                "-" * 80,
                f"1. 《{drama_title}》{badge_show}，一口气从头爽到尾！超清4K完整版 #短剧 #爽剧合集",
                f"2. 《{drama_title}》全集纯享无删减大合集，全程高能逆袭疯狂打脸！",
                f"3. 《{drama_title}》第一季完整版合集，逆袭觉醒最强神王！一口气看完",
                f"4. [{sub_t_show}] 《{drama_title}》1-{ep_count if ep_count else '全'}集 纯享全集，4小时一口气看个够！",
                "",
                "-" * 80,
                "六、全套材料包文件说明 (Material Files Checklist)",
                "-" * 80,
                "00_封面提示词与设计文案.txt   -> 完整的生图提示词、负向提示词与爆款标题文案",
                "01_原片海报.jpg             -> 剧集原始宣发海报/封面大图",
                "02_人物透明立绘.png          -> 经 AI 智能抠图分离的纯净角色透明免抠图 (带 Alpha 通道)",
                "03_场景背景大图.png          -> 16:9 超清电影级场景背景底图 (1280x720)",
                "04_爆款封面合成图.jpg        -> 工业级出海短剧合成标准爆款封面图 (1280x720)",
                "04_爆款封面合成图.png        -> 爆款封面无损高保真版 (1280x720)",
                "=" * 80
            ]

            txt_path = os.path.join(out_dir, "00_封面提示词与设计文案.txt")
            with open(txt_path, "w", encoding="utf-8") as f:
                f.write("\n".join(txt_lines))
            exported_files.append("00_封面提示词与设计文案.txt")

            # 2. 导出 01_原片海报.jpg
            p01 = os.path.join(out_dir, "01_原片海报.jpg")
            if orig_cover_path and os.path.exists(orig_cover_path):
                try:
                    shutil.copy2(orig_cover_path, p01)
                    exported_files.append("01_原片海报.jpg")
                except Exception:
                    pass
            elif char_img is not None and not cls.is_cutout_transparent(char_img):
                try:
                    cls.save_thumbnail_image(char_img, p01)
                    exported_files.append("01_原片海报.jpg")
                except Exception:
                    pass

            # 3. 导出 02_人物透明立绘.png
            if char_img is not None:
                p02 = os.path.join(out_dir, "02_人物透明立绘.png")
                try:
                    char_rgba = char_img.convert("RGBA")
                    char_rgba.save(p02, "PNG")
                    exported_files.append("02_人物透明立绘.png")
                except Exception:
                    pass

            # 4. 导出 03_场景背景大图.png
            p03 = os.path.join(out_dir, "03_场景背景大图.png")
            try:
                if custom_bg is not None:
                    bg_to_save = custom_bg.convert("RGBA")
                    if bg_to_save.size != (cls.WIDTH, cls.HEIGHT):
                        bg_to_save = bg_to_save.resize((cls.WIDTH, cls.HEIGHT), Image.Resampling.LANCZOS)
                else:
                    bg_to_save = cls.create_background(style=bg_style, character_img=None, custom_bg=None)
                bg_to_save.save(p03, "PNG")
                exported_files.append("03_场景背景大图.png")
            except Exception:
                pass

            # 5. 导出 04_爆款封面合成图.jpg & .png
            thumb_to_save = final_thumbnail
            if thumb_to_save is None:
                thumb_to_save = cls.create_complete_thumbnail(
                    character_image=char_img,
                    badge_text=badge_show,
                    main_title=main_t_show,
                    sub_title=sub_t_show,
                    style=bg_style,
                    custom_bg=custom_bg,
                    show_4k=show_4k
                )

            p04_jpg = os.path.join(out_dir, "04_爆款封面合成图.jpg")
            p04_png = os.path.join(out_dir, "04_爆款封面合成图.png")
            cls.save_thumbnail_image(thumb_to_save, p04_jpg)
            cls.save_thumbnail_image(thumb_to_save, p04_png)
            exported_files.append("04_爆款封面合成图.jpg")
            exported_files.append("04_爆款封面合成图.png")

            return True, f"成功导出 {len(exported_files)} 个素材与文案文件至:\n{out_dir}", exported_files
        except Exception as e:
            return False, f"导出材料包失败: {e}", []
