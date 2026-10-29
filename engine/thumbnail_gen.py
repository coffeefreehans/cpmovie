import os
import math
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance
from typing import Optional, Tuple, List

class ThumbnailGenerator:
    WIDTH = 1280
    HEIGHT = 720

    @staticmethod
    def get_font(size: int, is_chinese: bool = True, bold: bool = True) -> ImageFont.FreeTypeFont:
        """加载 Windows 系统内置的超粗中英文字体，杜绝方块豆腐块乱码"""
        if is_chinese:
            candidates = [
                "C:\\Windows\\Fonts\\msyhbd.ttc",   # 微软雅黑 粗体 (标准商业级高清中文字体)
                "C:\\Windows\\Fonts\\simhei.ttf",   # 黑体
                "C:\\Windows\\Fonts\\msyh.ttc",     # 微软雅黑 常规
                "C:\\Windows\\Fonts\\simsun.ttc",   # 宋体
            ]
        else:
            candidates = [
                "C:\\Windows\\Fonts\\impact.ttf",   # 英文 Impact 极粗爆款字体
                "C:\\Windows\\Fonts\\arialbd.ttf",  # Arial Bold
                "C:\\Windows\\Fonts\\msyhbd.ttc",
            ]
        for f in candidates:
            if os.path.exists(f):
                try:
                    return ImageFont.truetype(f, size)
                except Exception:
                    pass
        return ImageFont.load_default()

    @staticmethod
    def remove_background(input_image_path: str, output_image_path: Optional[str] = None) -> Image.Image:
        """使用 rembg 深度学习模型自动抠图提取纯净透明角色"""
        try:
            from rembg import remove
            with open(input_image_path, 'rb') as i:
                input_bytes = i.read()
                output_bytes = remove(input_bytes)
            import io
            img = Image.open(io.BytesIO(output_bytes)).convert("RGBA")
            if output_image_path:
                img.save(output_image_path, "PNG")
            return img
        except Exception:
            return Image.open(input_image_path).convert("RGBA")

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
        if length <= 7:
            return [title]
        elif length <= 15:
            mid = length // 2
            return [title[:mid], title[mid:]]
        else:
            if length <= 18:
                mid = length // 2
                return [title[:mid], title[mid:]]
            p1 = length // 3
            p2 = (length * 2) // 3
            return [title[:p1], title[p1:p2], title[p2:]]

    @classmethod
    def create_background(cls, style: str = "poster_blur", character_img: Optional[Image.Image] = None) -> Image.Image:
        """生成工业级出海短剧爆款背景（支持原片电影感弥散扩展与高光氛围）"""
        # 1. 优先使用原片海报生成高定电影感弥散背景 (Netflix / YouTube 官方同款)
        if ("poster_blur" in style or style == "default") and character_img is not None:
            try:
                c_w, c_h = character_img.size
                scale = max(cls.WIDTH / c_w, cls.HEIGHT / c_h)
                nw, nh = int(c_w * scale), int(c_h * scale)
                bg_raw = character_img.convert("RGBA").resize((nw, nh), Image.Resampling.LANCZOS)
                
                left = (nw - cls.WIDTH) // 2
                top = (nh - cls.HEIGHT) // 2
                bg_crop = bg_raw.crop((left, top, left + cls.WIDTH, top + cls.HEIGHT))

                # 电影级柔焦弥散
                bg_blur = bg_crop.filter(ImageFilter.GaussianBlur(radius=26))

                # 压暗高光并提升暗部层次，确保前景文字立体可读
                enhancer_b = ImageEnhance.Brightness(bg_blur.convert("RGB"))
                bg_dark = enhancer_b.enhance(0.55).convert("RGBA")
                enhancer_c = ImageEnhance.Color(bg_dark.convert("RGB"))
                bg = enhancer_c.enhance(1.35).convert("RGBA")

                # 叠加暗角 Vignette
                vignette = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT), (0, 0, 0, 0))
                v_draw = ImageDraw.Draw(vignette)
                for i in range(160):
                    a = int(180 * (i / 160.0))
                    v_draw.rectangle([i, i, cls.WIDTH - i, cls.HEIGHT - i], outline=(0, 0, 0, 180 - a), width=2)
                bg = Image.alpha_composite(bg, vignette.filter(ImageFilter.GaussianBlur(radius=25)))
                return bg
            except Exception:
                pass

        # 2. 预设专业电影质感背景
        bg = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT))
        draw = ImageDraw.Draw(bg)

        if "crimson_war" in style: # 猩红修罗战神
            c_top = (48, 12, 18, 255)
            c_bot = (12, 4, 6, 255)
            bloom_col = (235, 40, 50, 85)
        elif "dark_theater" in style: # 都市悬疑暗夜
            c_top = (14, 20, 32, 255)
            c_bot = (5, 6, 12, 255)
            bloom_col = (30, 150, 230, 75)
        elif "purple_romance" in style: # 现代豪门甜宠
            c_top = (32, 14, 42, 255)
            c_bot = (8, 4, 14, 255)
            bloom_col = (190, 55, 235, 80)
        else: # cinema_gold (顶级暗金盛宴，默认)
            c_top = (38, 28, 14, 255)
            c_bot = (10, 8, 4, 255)
            bloom_col = (245, 175, 40, 85)

        for y in range(cls.HEIGHT):
            ratio = (y / cls.HEIGHT) ** 0.85
            r = int(c_top[0] * (1 - ratio) + c_bot[0] * ratio)
            g = int(c_top[1] * (1 - ratio) + c_bot[1] * ratio)
            b = int(c_top[2] * (1 - ratio) + c_bot[2] * ratio)
            draw.line([(0, y), (cls.WIDTH, y)], fill=(r, g, b, 255))

        # 叠加右侧剧名辐射高光与氛围耀斑
        bloom = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT), (0, 0, 0, 0))
        b_draw = ImageDraw.Draw(bloom)
        cx, cy = int(cls.WIDTH * 0.42), int(cls.HEIGHT * 0.46)
        max_r = int(cls.WIDTH * 0.48)
        for r in range(max_r, 0, -20):
            alpha = int(bloom_col[3] * ((1.0 - r / max_r) ** 1.3))
            b_draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(bloom_col[0], bloom_col[1], bloom_col[2], alpha))
        bloom = bloom.filter(ImageFilter.GaussianBlur(36))
        bg = Image.alpha_composite(bg, bloom)

        # 电影级暗角 Vignette
        vignette = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT), (0, 0, 0, 0))
        v_draw = ImageDraw.Draw(vignette)
        for i in range(140):
            a = int(160 * (i / 140.0))
            v_draw.rectangle([i, i, cls.WIDTH - i, cls.HEIGHT - i], outline=(0, 0, 0, 160 - a), width=2)
        bg = Image.alpha_composite(bg, vignette.filter(ImageFilter.GaussianBlur(radius=22)))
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
        stroke_width: int = 7,
        shadow_offset: Tuple[int, int] = (6, 6)
    ):
        """绘制香香漫剧级 3D 凸出艺术字（多层深度黑描边与立体投影）"""
        draw = ImageDraw.Draw(canvas)
        x, y = pos

        # 1. 深度立体投影
        if shadow_offset != (0, 0):
            sx, sy = shadow_offset
            draw.text((x + sx + 2, y + sy + 2), text, font=font, fill=(0, 0, 0, 200), stroke_width=stroke_width, stroke_fill=(0, 0, 0, 200))
            draw.text((x + sx, y + sy), text, font=font, fill=(0, 0, 0, 255), stroke_width=stroke_width, stroke_fill=(0, 0, 0, 255))

        # 2. 超粗黑色描边 + 高饱和正面主色
        draw.text((x, y), text, font=font, fill=fill_color, stroke_width=stroke_width, stroke_fill=stroke_color)

    @classmethod
    def render_text_with_outline(cls, canvas: Image.Image, text: str, pos: Tuple[int, int], font: ImageFont.FreeTypeFont, fill_color: Tuple[int, int, int], stroke_color: Tuple[int, int, int] = (0, 0, 0), stroke_width: int = 6, shadow_offset: Tuple[int, int] = (6, 6)):
        """向后兼容接口"""
        cls.render_3d_text(canvas, text, pos, font, fill_color, stroke_color, stroke_width, shadow_offset)

    @classmethod
    def generate_viral_thumbnail(
        cls,
        character_img: Optional[Image.Image] = None,
        style: str = "poster_blur",
        main_title: str = "短剧大片",
        sub_title: str = "THE LEGEND RETURNS · AWAKEN",
        badge_text: str = "FULL EPISODE 1-80",
        char_side: str = "left",
        char_scale: float = 1.0,
        output_path: Optional[str] = None
    ) -> Image.Image:
        """
        合成专业工业级出海 YouTube 短剧爆款封面（1280x720）
        - 电影级原片弥散/质感暗金背景
        - 大气立体的人物立绘（带自然真实投影，告别粗糙紫光）
        - 智能双行撞色 3D 标题（杜绝方块乱码，高对比度金黄/亮白）
        - 鲜艳 YouTube 爆款红/金角标
        """
        # 1. 创建高定背景
        canvas = cls.create_background(style, character_img)

        # 2. 贴入人物立绘主体
        text_start_x = int(cls.WIDTH * 0.44)
        if character_img:
            char = character_img.convert("RGBA")
            target_h = int(cls.HEIGHT * 0.94 * char_scale)
            aspect = char.width / max(1, char.height)
            target_w = int(target_h * aspect)
            if target_w > int(cls.WIDTH * 0.55):
                target_w = int(cls.WIDTH * 0.55)
                target_h = int(target_w / aspect)

            char = char.resize((target_w, target_h), Image.Resampling.LANCZOS)

            # 电影级自然柔和黑影 (Realistic Drop Shadow)
            alpha_ch = char.split()[-1]
            shadow_mask = alpha_ch.filter(ImageFilter.GaussianBlur(radius=16))
            shadow_img = Image.new("RGBA", char.size, (0, 0, 0, 185))
            shadow_img.putalpha(shadow_mask)

            # 计算坐标
            if char_side == "left":
                char_x = int(cls.WIDTH * 0.03)
                char_y = cls.HEIGHT - target_h
                text_start_x = max(int(cls.WIDTH * 0.43), char_x + target_w + 20)
            else:
                char_x = cls.WIDTH - target_w - int(cls.WIDTH * 0.02)
                char_y = cls.HEIGHT - target_h
                text_start_x = int(cls.WIDTH * 0.05)

            # 贴入真实阴影层与人物本体
            canvas.paste(shadow_img, (char_x + 12, char_y + 14), shadow_img)
            canvas.paste(char, (char_x, char_y), char)

            # 底部自然渐变消隐（解决抠图底部平直裁切生硬问题）
            fade_overlay = Image.new("RGBA", (cls.WIDTH, 50), (0, 0, 0, 0))
            f_draw = ImageDraw.Draw(fade_overlay)
            for fy in range(50):
                fa = int(220 * (fy / 50.0))
                f_draw.line([(0, fy), (cls.WIDTH, fy)], fill=(0, 0, 0, fa))
            canvas.paste(fade_overlay, (0, cls.HEIGHT - 50), fade_overlay)

        # 3. 绘制角标 Badge（如 🔥 FULL EPISODE 1-86）
        if badge_text:
            badge_str = badge_text.strip()
            if not badge_str.startswith(("🔥", "🔴", "🎬", "✨")):
                badge_str = f"🔥 {badge_str}"

            badge_font = cls.get_font(28, is_chinese=any(ord(c) > 127 for c in badge_str), bold=True)
            temp_draw = ImageDraw.Draw(canvas)
            bbox = temp_draw.textbbox((0, 0), badge_str, font=badge_font)
            bw = (bbox[2] - bbox[0]) + 32
            bh = (bbox[3] - bbox[1]) + 16

            badge_x = text_start_x
            badge_y = int(cls.HEIGHT * 0.16)

            # 绘制圆角高对比红色胶囊底框
            badge_layer = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT), (0, 0, 0, 0))
            bl_draw = ImageDraw.Draw(badge_layer)
            b_bg_col = (225, 25, 45, 250) if "war" in style or "crimson" in style else (235, 30, 45, 250)
            bl_draw.rounded_rectangle([badge_x, badge_y, badge_x + bw, badge_y + bh], radius=8, fill=b_bg_col)
            bl_draw.rounded_rectangle([badge_x, badge_y, badge_x + bw, badge_y + bh], radius=8, outline=(255, 255, 255, 90), width=1)
            canvas = Image.alpha_composite(canvas, badge_layer)

            # 绘制角标文字
            cls.render_3d_text(
                canvas, badge_str,
                (badge_x + 16, badge_y + 7),
                badge_font,
                fill_color=(255, 255, 255),
                stroke_color=(0, 0, 0),
                stroke_width=2,
                shadow_offset=(0, 0)
            )

        # 4. 绘制主爆款标题（智能双行撞色 3D 艺术字）
        if main_title:
            lines = cls.smart_split_title(main_title)
            max_len = max(len(l) for l in lines)
            
            if max_len <= 5:
                base_font_size = 78
            elif max_len <= 8:
                base_font_size = 68
            elif max_len <= 11:
                base_font_size = 58
            else:
                base_font_size = 50

            title_font = cls.get_font(base_font_size, is_chinese=True, bold=True)
            
            # 香香漫剧最强双色撞色（第一行金黄、第二行纯白）
            color_palette = [
                (255, 225, 45),   # 璀璨黄金 (Eye-Catching Gold)
                (255, 255, 255),  # 纯净亮白 (Pure White)
                (56, 189, 248),   # 炫彩冰蓝 (Electric Cyan)
            ]
            if "crimson_war" in style:
                color_palette[0] = (255, 75, 75)

            curr_y = int(cls.HEIGHT * 0.28)
            line_height = int(base_font_size * 1.18)

            for idx, line in enumerate(lines):
                col = color_palette[idx % len(color_palette)]
                cls.render_3d_text(
                    canvas, line,
                    (text_start_x, curr_y),
                    title_font,
                    fill_color=col,
                    stroke_color=(0, 0, 0),
                    stroke_width=7,
                    shadow_offset=(6, 6)
                )
                curr_y += line_height

        # 5. 绘制副标题（英文爽点 Hook / 情绪关键词）
        if sub_title:
            sub_text = sub_title.strip()
            sub_has_cn = any(ord(c) > 127 for c in sub_text)
            sub_font = cls.get_font(32, is_chinese=sub_has_cn, bold=True)
            
            s_draw = ImageDraw.Draw(canvas)
            s_bbox = s_draw.textbbox((0, 0), sub_text, font=sub_font)
            sw = (s_bbox[2] - s_bbox[0]) + 20
            sh = (s_bbox[3] - s_bbox[1]) + 10

            sub_bg_y = curr_y + 12
            sub_layer = Image.new("RGBA", (cls.WIDTH, cls.HEIGHT), (0, 0, 0, 0))
            sl_draw = ImageDraw.Draw(sub_layer)
            sl_draw.rounded_rectangle([text_start_x - 4, sub_bg_y, text_start_x + sw, sub_bg_y + sh], radius=6, fill=(0, 0, 0, 160))
            canvas = Image.alpha_composite(canvas, sub_layer)

            cls.render_3d_text(
                canvas, sub_text,
                (text_start_x + 6, sub_bg_y + 4),
                sub_font,
                fill_color=(56, 189, 248) if "theater" in style or "cyber" in style else (240, 240, 240),
                stroke_color=(0, 0, 0),
                stroke_width=3,
                shadow_offset=(2, 2)
            )

        # 6. 保存或返回
        if output_path:
            final_img = canvas.convert("RGB")
            final_img.save(output_path, "JPEG", quality=95, subsampling=0)
        return canvas

    @classmethod
    def create_complete_thumbnail(cls, character_image: Optional[Image.Image] = None, **kwargs) -> Image.Image:
        if "character_image" in kwargs and character_image is None:
            character_image = kwargs.pop("character_image")
        return cls.generate_viral_thumbnail(character_img=character_image, **kwargs)
