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
        if length <= 6:
            return [title]
        elif length <= 12:
            mid = (length + 1) // 2
            return [title[:mid], title[mid:]]
        else:
            if length <= 16:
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

        if "cinema_gold" in style or "gold" in style:  # 顶级豪门盛宴 · 璀璨暗金 (YouTube 爆款首选)
            c_top = (58, 38, 14, 255)
            c_mid = (28, 18, 6, 255)
            c_bot = (10, 6, 2, 255)
            bloom_col = (255, 195, 45, 120)
            flare_col = (255, 230, 140, 90)
        elif "guofeng_ink" in style or "guofeng" in style or "ink" in style:  # 国风古装宫廷 · 典雅朱墨暗金
            c_top = (48, 14, 18, 255)
            c_mid = (24, 8, 10, 255)
            c_bot = (10, 4, 6, 255)
            bloom_col = (255, 190, 60, 110)
            flare_col = (255, 220, 120, 80)
        elif "crimson_war" in style or "war" in style:  # 逆袭热血战神 · 猩红烈焰
            c_top = (72, 12, 18, 255)
            c_mid = (36, 6, 10, 255)
            c_bot = (8, 2, 4, 255)
            bloom_col = (255, 38, 48, 120)
            flare_col = (255, 180, 70, 90)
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
        else:  # poster_blur (原片电影感弥散 · 智能自适应)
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
                    return cls.create_background("cinema_gold")
            else:
                return cls.create_background("cinema_gold")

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
    def draw_corner_badge(
        cls,
        canvas: Image.Image,
        text: str,
        pos: str = "top_left"
    ) -> Image.Image:
        """
        绘制短剧爆款状态角标水印（对标 YouTube 头部热门短剧/漫剧截图：如「持续更新中......」「1-80集纯享合集」）
        """
        clean_text = "".join(c for c in (text or "").strip() if ord(c) < 10000).strip()
        if not clean_text:
            return canvas

        font = cls.get_font(21, is_chinese=True, bold=True)
        d = ImageDraw.Draw(canvas)
        bbox = d.textbbox((0, 0), clean_text, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]

        pad_x = 18
        pad_y = 8
        bw = tw + pad_x * 2 + 16  # 为左侧指示红点预留空间
        bh = th + pad_y * 2

        if pos == "top_left":
            bx = 40
            by = 35
        elif pos == "top_right":
            bx = cls.WIDTH - bw - 40
            by = 35
        else:
            bx = 40
            by = 35

        layer = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)

        # 阴影
        ld.rounded_rectangle([bx + 2, by + 2, bx + bw + 2, by + bh + 2], radius=8, fill=(0, 0, 0, 150))
        # 半透深色磨砂背景 + 暖金发光边框
        ld.rounded_rectangle([bx, by, bx + bw, by + bh], radius=8, fill=(20, 20, 26, 230), outline=(245, 158, 11, 230), width=2)
        # 左侧动态提示红点 (高亮白芯)
        dot_x = bx + 14
        dot_y = by + bh // 2
        ld.ellipse([dot_x - 5, dot_y - 5, dot_x + 5, dot_y + 5], fill=(239, 68, 68, 255))
        ld.ellipse([dot_x - 2, dot_y - 2, dot_x + 2, dot_y + 2], fill=(255, 255, 255, 255))

        canvas = Image.alpha_composite(canvas, layer)
        td = ImageDraw.Draw(canvas)
        td.text((bx + 26, by + pad_y - 2), clean_text, font=font, fill=(254, 240, 138, 255), stroke_width=1, stroke_fill=(0, 0, 0))
        return canvas

    @classmethod
    def draw_watermark(
        cls,
        canvas: Image.Image,
        text: str,
        pos: str = "bottom_right"
    ) -> Image.Image:
        """
        绘制专属频道/作者防盗水印（对标 YouTube 截图：如「关注 星月漫剧场」「星月漫剧场」）
        """
        clean_text = "".join(c for c in (text or "").strip() if ord(c) < 10000).strip()
        if not clean_text:
            return canvas

        has_follow_tag = clean_text.startswith("关注") and len(clean_text) > 2
        if has_follow_tag:
            tag_text = "关注"
            brand_text = clean_text[2:].strip()
        else:
            tag_text = ""
            brand_text = clean_text

        font_tag = cls.get_font(15, is_chinese=True, bold=True)
        font_brand = cls.get_font(23, is_chinese=True, bold=True)

        d = ImageDraw.Draw(canvas)
        brand_bbox = d.textbbox((0, 0), brand_text, font=font_brand)
        brand_w = brand_bbox[2] - brand_bbox[0]
        brand_h = brand_bbox[3] - brand_bbox[1]

        if tag_text:
            tag_bbox = d.textbbox((0, 0), tag_text, font=font_tag)
            tag_w = tag_bbox[2] - tag_bbox[0] + 16
            tag_h = 28
            total_w = tag_w + 10 + brand_w + 24
            total_h = max(tag_h, brand_h) + 16
        else:
            tag_w = 0
            tag_h = 0
            total_w = brand_w + 32
            total_h = brand_h + 16

        if pos == "bottom_right":
            # 避开 YouTube 右下角视频时长标签 (如 10:35) 的遮挡安全区
            wx = cls.WIDTH - total_w - 40
            wy = cls.HEIGHT - total_h - 75
        elif pos == "bottom_left":
            wx = 40
            wy = cls.HEIGHT - total_h - 40
        elif pos == "top_right":
            wx = cls.WIDTH - total_w - 40
            wy = 35
        else:
            wx = cls.WIDTH - total_w - 40
            wy = cls.HEIGHT - total_h - 75

        layer = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT), (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)

        # 磨砂发光胶囊底座
        ld.rounded_rectangle([wx + 2, wy + 2, wx + total_w + 2, wy + total_h + 2], radius=total_h // 2, fill=(0, 0, 0, 160))
        ld.rounded_rectangle([wx, wy, wx + total_w, wy + total_h], radius=total_h // 2, fill=(15, 17, 26, 215), outline=(56, 189, 248, 180), width=1)

        curr_x = wx + 12
        if tag_text:
            tag_y = wy + (total_h - tag_h) // 2
            # 霓虹粉紫发光关注标签
            ld.rounded_rectangle([curr_x, tag_y, curr_x + tag_w, tag_y + tag_h], radius=tag_h // 2, fill=(236, 72, 153, 245), outline=(244, 114, 182, 230), width=1)
            ld.text((curr_x + 8, tag_y + 4), tag_text, font=font_tag, fill=(255, 255, 255))
            curr_x += tag_w + 10

        canvas = Image.alpha_composite(canvas, layer)
        td = ImageDraw.Draw(canvas)
        brand_y = wy + (total_h - brand_h) // 2 - 2

        # 品牌文字带阴影与描边
        td.text((curr_x + 1, brand_y + 1), brand_text, font=font_brand, fill=(0, 0, 0, 200))
        td.text((curr_x, brand_y), brand_text, font=font_brand, fill=(254, 240, 138), stroke_width=1, stroke_fill=(0, 0, 0))
        return canvas

    @classmethod
    @classmethod
    def generate_viral_thumbnail(
        cls,
        character_img=None,
        style: str = "poster_blur",
        show_character: bool = True,
        show_main_title: bool = True,
        main_title: str = "短剧大片",
        show_sub_title: bool = False,
        sub_title: str = "",
        sub_title_pos: str = "below",
        show_badge: bool = True,
        badge_text: str = "持续更新中......",
        badge_pos: str = "top_left",
        badge_style: str = "youtube_red",
        show_watermark: bool = False,
        watermark_text: str = "关注 星月漫剧场",
        watermark_pos: str = "bottom_right",
        title_color_scheme: str = "gold_white",
        char_side: str = "right",
        char_scale: float = 1.0,
        custom_bg=None,
        show_4k: bool = True,
        output_path=None
    ):
        """
        合成对标 YouTube 头部播放量大号的工业级短剧爆款封面（1280x720 标准出海画幅，支持自定义标题、副标题、角标与防盗水印）
        """
        from PIL import Image, ImageDraw, ImageFilter, ImageEnhance

        # 1. 创建背景（优先原片电影感弥散或 AI 场景图）
        canvas = cls.create_background(style, character_img, custom_bg=custom_bg)
        if "war" in style or "crimson" in style:
            canvas = cls.draw_ember_particles(canvas, count=28)

        # 2. 判断是否居中排版 (未启用人物立绘或无立绘图片时，自动转为 16:9 全画幅场景大片模式)
        effective_char = character_img if show_character else None
        is_centered = (effective_char is None)

        if is_centered:
            text_start_x = int(cls.WIDTH * 0.06)
            avail_text_w = int(cls.WIDTH * 0.88)
        else:
            text_start_x = int(cls.WIDTH * 0.06)
            avail_text_w = int(cls.WIDTH * 0.48)

        if effective_char:
            char = effective_char.convert("RGBA")
            is_transparent = cls.is_cutout_transparent(char)

            if not is_transparent:
                char = cls.apply_edge_feather(char)
            else:
                char = cls.clean_isolated_specks(char)

            bbox = char.getbbox()
            if bbox:
                char = char.crop(bbox)

            target_h = int(cls.HEIGHT * 0.95 * char_scale)
            aspect = char.width / max(1, char.height)
            target_w = int(target_h * aspect)
            max_char_w = int(cls.WIDTH * 0.50)
            if target_w > max_char_w:
                target_w = max_char_w
                target_h = int(target_w / aspect)

            if char.width < 320:
                char = ImageEnhance.Sharpness(char).enhance(1.5)

            char = char.resize((target_w, target_h), Image.Resampling.LANCZOS)

            # 电影级柔和阴影
            alpha_ch = char.split()[-1]
            shadow_mask = alpha_ch.filter(ImageFilter.GaussianBlur(radius=16))
            shadow_img = Image.new("RGBA", char.size, (0, 0, 0, 210))
            shadow_img.putalpha(shadow_mask)

            # 坐标计算 (默认为角色在右侧，标题在左侧，最符合中文从左到右阅读习惯)
            if char_side == "left":
                char_x = int(cls.WIDTH * 0.02)
                char_y = cls.HEIGHT - target_h
                text_start_x = max(int(cls.WIDTH * 0.44), char_x + target_w + 24)
                avail_text_w = cls.WIDTH - text_start_x - int(cls.WIDTH * 0.03)
            else:
                char_x = cls.WIDTH - target_w - int(cls.WIDTH * 0.02)
                char_y = cls.HEIGHT - target_h
                text_start_x = int(cls.WIDTH * 0.06)
                avail_text_w = max(300, char_x - text_start_x - 20)

            # 贴入真实阴影层与人物本体
            canvas.paste(shadow_img, (char_x + 12, char_y + 12), shadow_img)
            canvas.paste(char, (char_x, char_y), char)

            # 底部自然黑影渐变融底
            fade_h = 44
            fade_overlay = Image.new("RGBA", (cls.WIDTH, fade_h), (0, 0, 0, 0))
            f_draw = ImageDraw.Draw(fade_overlay)
            for fy in range(fade_h):
                fa = int(230 * (fy / float(fade_h)))
                f_draw.line([(0, fy), (cls.WIDTH, fy)], fill=(0, 0, 0, fa))
            canvas.paste(fade_overlay, (0, cls.HEIGHT - fade_h), fade_overlay)

        # 3. 绘制角标水印 (左上角或右上角)
        if show_badge and badge_pos in ["top_left", "top_right"]:
            canvas = cls.draw_corner_badge(canvas, badge_text, pos=badge_pos)

        # 4. 动态计算标题排版尺寸与居中位置
        lines = []
        title_font = None
        title_total_h = 0
        line_height = 0

        clean_t = (main_title or "").strip()
        if show_main_title and clean_t:
            lines = cls.smart_split_title(clean_t)
            t_len = len(clean_t)

            if is_centered:
                # 满画幅全景大片模式 (对标《燃烧的世界》《爷爷刀快》)
                if len(lines) == 1:
                    if t_len <= 4:
                        base_font_size = 120
                    elif t_len <= 6:
                        base_font_size = 110
                    elif t_len <= 8:
                        base_font_size = 98
                    elif t_len <= 11:
                        base_font_size = 86
                    else:
                        base_font_size = 76
                    line_height = int(base_font_size * 1.15)
                else:
                    if any(len(l) > 7 for l in lines):
                        base_font_size = 80
                    else:
                        base_font_size = 94
                    line_height = int(base_font_size * 1.15)
            else:
                # 侧边人物模式
                if len(lines) == 1:
                    if t_len <= 3:
                        base_font_size = 116
                    elif t_len <= 5:
                        base_font_size = 100
                    elif t_len <= 7:
                        base_font_size = 88
                    else:
                        base_font_size = 76
                    line_height = int(base_font_size * 1.12)
                else:
                    if any(len(l) > 6 for l in lines):
                        base_font_size = 72
                    else:
                        base_font_size = 84
                    line_height = int(base_font_size * 1.14)

            # 校验是否超出可用宽度，自适应缩小
            test_font = cls.get_font(base_font_size, is_chinese=True, bold=True)
            td_chk = ImageDraw.Draw(canvas)
            for l in lines:
                bb = td_chk.textbbox((0, 0), l, font=test_font)
                while (bb[2] - bb[0]) > avail_text_w and base_font_size > 44:
                    base_font_size -= 4
                    test_font = cls.get_font(base_font_size, is_chinese=True, bold=True)
                    bb = td_chk.textbbox((0, 0), l, font=test_font)
                line_height = int(base_font_size * 1.14)

            title_font = test_font
            title_total_h = len(lines) * line_height

        # 合计高度计算（居中模式时根据下方占用排版高度）
        badge_clean = "".join(c for c in (badge_text or "").strip() if ord(c) < 10000).strip()
        has_belt = (show_badge and badge_pos == "belt" and bool(badge_clean))
        badge_h = 44 if has_belt else 0

        clean_sub = (sub_title or "").strip()
        if clean_sub in ["THE LEGEND RETURNS · AWAKEN", "AWAKEN SSS-RANK SYSTEM", "SWEET ROMANCE"]:
            clean_sub = ""
        has_sub = (show_sub_title and bool(clean_sub))
        sub_h = 48 if (has_sub and sub_title_pos == "above") else (38 if (has_sub and sub_title_pos == "below") else 0)

        spacing_badge = 18 if (title_total_h and badge_h) else 0
        spacing_sub = 16 if (has_sub and (title_total_h or badge_h)) else 0
        total_block_h = title_total_h + spacing_badge + badge_h + spacing_sub + sub_h

        # 视觉居中计算
        if is_centered:
            # 满画幅电影大片：靠下方居中黄金分割，留出上方场景大景深
            curr_y = max(int(cls.HEIGHT * 0.42), int((cls.HEIGHT * 0.90 - total_block_h)))
        else:
            curr_y = max(75, int((cls.HEIGHT * 0.92 - total_block_h) / 2))

        # 5. 绘制副标题 (上方前缀标模式，如「穿越大明之」)
        if has_sub and sub_title_pos == "above":
            font_sub_top = cls.get_font(40 if is_centered else 38, is_chinese=True, bold=True)
            td_chk = ImageDraw.Draw(canvas)
            bb_sub = td_chk.textbbox((0, 0), clean_sub, font=font_sub_top)
            sub_w = bb_sub[2] - bb_sub[0]
            sub_x = int((cls.WIDTH - sub_w) / 2) if is_centered else (text_start_x + 4)
            cls.render_3d_text(
                canvas, clean_sub,
                (sub_x, curr_y),
                font_sub_top,
                fill_color=(251, 113, 133),  # 霓虹粉红
                stroke_color=(0, 0, 0),
                stroke_width=4,
                shadow_offset=(3, 3)
            )
            curr_y += 50

        # 6. 绘制大片 3D 艺术立体主标题
        if show_main_title and lines and title_font:
            if "crimson" in title_color_scheme or "red" in title_color_scheme:
                color_palette = [(244, 63, 94), (255, 215, 0), (255, 255, 255)]
            elif "cyan" in title_color_scheme or "blue" in title_color_scheme:
                color_palette = [(56, 189, 248), (255, 255, 255), (255, 215, 0)]
            elif "pink" in title_color_scheme:
                color_palette = [(244, 114, 182), (255, 222, 60), (255, 255, 255)]
            else:  # gold_white (经典 YouTube 爆款璀璨金白配色)
                color_palette = [(255, 222, 60), (255, 255, 255), (56, 189, 248)]

            td_chk = ImageDraw.Draw(canvas)
            for idx, line in enumerate(lines):
                col = color_palette[idx % len(color_palette)]
                bb_l = td_chk.textbbox((0, 0), line, font=title_font)
                lw = bb_l[2] - bb_l[0]
                line_x = int((cls.WIDTH - lw) / 2) if is_centered else text_start_x
                cls.render_3d_text(
                    canvas, line,
                    (line_x, curr_y),
                    title_font,
                    fill_color=col,
                    stroke_color=(0, 0, 0),
                    stroke_width=9,
                    shadow_offset=(7, 7)
                )
                curr_y += line_height

        # 7. 绘制播放合集腰带 (胶囊红标模式)
        if has_belt:
            curr_y += spacing_badge
            badge_font = cls.get_font(24, is_chinese=any(ord(c) > 127 for c in badge_clean), bold=True)
            temp_draw = ImageDraw.Draw(canvas)
            b_bbox = temp_draw.textbbox((0, 0), badge_clean, font=badge_font)
            bw = (b_bbox[2] - b_bbox[0]) + 52
            bh = 44

            badge_x = int((cls.WIDTH - bw) / 2) if is_centered else text_start_x
            badge_y = curr_y

            badge_layer = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT), (0, 0, 0, 0))
            bl_draw = ImageDraw.Draw(badge_layer)

            # 投影
            for s_off in range(1, 4):
                bl_draw.rounded_rectangle(
                    [badge_x + s_off, badge_y + s_off, badge_x + bw + s_off, badge_y + bh + s_off],
                    radius=bh // 2, fill=(0, 0, 0, 60 - s_off * 15)
                )

            # 配色胶囊
            if "gold" in badge_style or "black" in badge_style:
                bl_draw.rounded_rectangle([badge_x, badge_y, badge_x + bw, badge_y + bh], radius=bh // 2, fill=(20, 20, 24, 245))
                bl_draw.rounded_rectangle([badge_x, badge_y, badge_x + bw, badge_y + bh], radius=bh // 2, outline=(245, 158, 11, 230), width=2)
                tri_col = (245, 158, 11, 255)
                badge_text_col = (255, 255, 255)
            elif "guofeng" in badge_style or "cinnabar" in badge_style:
                bl_draw.rounded_rectangle([badge_x, badge_y, badge_x + bw, badge_y + bh], radius=bh // 2, fill=(153, 27, 27, 245))
                bl_draw.rounded_rectangle([badge_x, badge_y, badge_x + bw, badge_y + bh], radius=bh // 2, outline=(251, 191, 36, 230), width=2)
                tri_col = (251, 191, 36, 255)
                badge_text_col = (255, 255, 255)
            else:
                bl_draw.rounded_rectangle([badge_x, badge_y, badge_x + bw, badge_y + bh], radius=bh // 2, fill=(229, 9, 20, 250))
                bl_draw.rounded_rectangle([badge_x, badge_y, badge_x + bw, badge_y + bh], radius=bh // 2, outline=(255, 255, 255, 160), width=1)
                tri_col = (255, 255, 255, 255)
                badge_text_col = (255, 255, 255)

            # 绘制播放小三角 ▶
            tri_x = badge_x + 18
            tri_y = badge_y + bh // 2
            bl_draw.polygon([
                (tri_x - 4, tri_y - 7),
                (tri_x - 4, tri_y + 7),
                (tri_x + 7, tri_y)
            ], fill=tri_col)

            canvas = Image.alpha_composite(canvas, badge_layer)

            # 绘制文字
            t_draw = ImageDraw.Draw(canvas)
            t_draw.text(
                (badge_x + 32, badge_y + 7),
                badge_clean,
                font=badge_font,
                fill=badge_text_col,
                stroke_width=1,
                stroke_fill=(0, 0, 0)
            )
            curr_y = badge_y + bh

        # 8. 绘制副标题 (下方看点副标模式，如「山河为证 · 重塑大明」)
        if has_sub and sub_title_pos == "below":
            curr_y += spacing_sub
            sub_font = cls.get_font(24 if is_centered else 23, is_chinese=True, bold=True)
            s_draw = ImageDraw.Draw(canvas)
            s_bbox = s_draw.textbbox((0, 0), clean_sub, font=sub_font)
            sw = s_bbox[2] - s_bbox[0] + 32
            sh = 38
            sub_y = curr_y

            sub_x = int((cls.WIDTH - sw) / 2) if is_centered else text_start_x

            sub_layer = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT), (0, 0, 0, 0))
            sl_draw = ImageDraw.Draw(sub_layer)
            sl_draw.rounded_rectangle([sub_x, sub_y, sub_x + sw, sub_y + sh], radius=6, fill=(15, 23, 42, 215), outline=(245, 158, 11, 180), width=1)
            sl_draw.rectangle([sub_x, sub_y, sub_x + 4, sub_y + sh], fill=(245, 158, 11, 255))
            canvas = Image.alpha_composite(canvas, sub_layer)

            t_draw = ImageDraw.Draw(canvas)
            t_draw.text((sub_x + 16, sub_y + 5), clean_sub, font=sub_font, fill=(254, 240, 138))

        # 9. 绘制专属频道/作者防盗水印
        if show_watermark and watermark_text.strip():
            canvas = cls.draw_watermark(canvas, watermark_text, pos=watermark_pos)

        # 10. 叠加 4K 金标
        if show_4k:
            canvas = cls.draw_4k_badge(canvas)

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
        show_character: bool = True,
        show_main_title: bool = True,
        main_title: str = "",
        show_sub_title: bool = False,
        sub_title: str = "",
        sub_title_pos: str = "below",
        show_badge: bool = True,
        badge_text: str = "",
        badge_pos: str = "top_left",
        show_watermark: bool = False,
        watermark_text: str = "",
        watermark_pos: str = "bottom_right",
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
            sub_t_show = (sub_title or "").strip()
            if sub_t_show in ["THE LEGEND RETURNS · AWAKEN", "AWAKEN SSS-RANK SYSTEM", "SWEET ROMANCE"]:
                sub_t_show = ""
            badge_show = badge_text or ("持续更新中......" if ep_count == 0 else f"1-{ep_count} 纯享合集")

            main_t_desc = main_t_show if show_main_title else "(未启用主标题)"
            sub_t_desc = f"{sub_t_show} [位置: {sub_title_pos}]" if (show_sub_title and sub_t_show) else "(未启用副标题)"
            badge_desc = f"{badge_show} [位置: {badge_pos}]" if (show_badge and badge_show) else "(未启用角标)"
            wm_desc = f"{watermark_text} [位置: {watermark_pos}]" if (show_watermark and watermark_text) else "(未启用专属频道水印)"

            txt_lines = [
                "=" * 80,
                f"🎬 《{drama_title or '短剧'}》 YouTube 头部爆款出海短剧 - 封面全套材料包与设计提示词清单",
                "=" * 80,
                f"生成时间: {now_str}",
                f"短剧名称: 《{drama_title or '短剧'}》",
                f"总集数: {ep_count if ep_count else '多'} 集",
                "",
                "-" * 80,
                "一、爆款封面核心设计排版文案 (Design Typography & Watermarks)",
                "-" * 80,
                f"【主标题 (Main Title)】: {main_t_desc}",
                f"【副标题 (看点/前缀标)】: {sub_t_desc}",
                f"【角标徽标 (Corner Badge)】: {badge_desc}",
                f"【专属频道水印 (Watermark)】: {wm_desc}",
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
                f"3. 《{drama_title}》1-{ep_count if ep_count else '全'}集 纯享全集，一口气看个爽！",
                f"4. {'[' + sub_t_show + '] ' if sub_t_show else ''}《{drama_title}》全集完整版，4小时无广告连播！",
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

            # 兜底确保 01_原片海报.jpg 必定存在
            if not os.path.exists(p01):
                if char_img is not None:
                    try:
                        cls.save_thumbnail_image(char_img, p01)
                        exported_files.append("01_原片海报.jpg")
                    except Exception:
                        pass
                else:
                    for cand_post in [
                        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "test_shoufu_v2.jpg"),
                        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "test_shoufu.jpg")
                    ]:
                        if cand_post and os.path.exists(cand_post):
                            try:
                                shutil.copy2(cand_post, p01)
                                exported_files.append("01_原片海报.jpg")
                                break
                            except Exception:
                                pass

            # 3. 导出 02_人物透明立绘.png
            p02 = os.path.join(out_dir, "02_人物透明立绘.png")
            if char_img is not None:
                try:
                    char_rgba = char_img.convert("RGBA")
                    char_rgba.save(p02, "PNG")
                    exported_files.append("02_人物透明立绘.png")
                except Exception:
                    pass
            else:
                for cand_cut in [
                    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "test_shoufu_v2.jpg"),
                    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "test_shoufu.jpg")
                ]:
                    if cand_cut and os.path.exists(cand_cut):
                        try:
                            im = Image.open(cand_cut).convert("RGBA")
                            im.save(p02, "PNG")
                            exported_files.append("02_人物透明立绘.png")
                            break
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
                    character_image=char_img if show_character else None,
                    show_character=show_character,
                    show_main_title=show_main_title,
                    main_title=main_t_show,
                    show_sub_title=show_sub_title,
                    sub_title=sub_t_show,
                    sub_title_pos=sub_title_pos,
                    show_badge=show_badge,
                    badge_text=badge_show,
                    badge_pos=badge_pos,
                    show_watermark=show_watermark,
                    watermark_text=watermark_text,
                    watermark_pos=watermark_pos,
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
