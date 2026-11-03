import os
import json
import time
import requests
from typing import Dict, Any, Optional, Tuple, List
from PIL import Image
import io
from engine.config_store import load_json_config, save_json_config, get_base_dir, get_user_data_dir

SETTINGS_FILE = os.path.join(get_user_data_dir(), "ai_settings.json")
AI_CACHE_DIR = os.path.join(get_base_dir(), "cache", "ai_backgrounds")

DEFAULT_PROVIDERS = {
    "custom": {
        "name": "自定义 / OpenAI 兼容接口",
        "base_url": "https://api.openai.com/v1",
        "default_model": "dall-e-3",
        "models": ["dall-e-3", "dall-e-2"]
    },
    "openai": {
        "name": "OpenAI 官方接口",
        "base_url": "https://api.openai.com/v1",
        "default_model": "dall-e-3",
        "models": ["dall-e-3"]
    }
}

GENRE_PROMPTS = {
    "古装宫廷": "cinematic movie poster shot, magnificent ancient Chinese imperial palace grand hall at sunset, charismatic handsome Chinese emperor / prince in ornate embroidered gold dragon robes and elegant noble consort in flowing silk hanfu, intense dramatic gaze, warm lantern and candlelight, volumetric cinematic lighting, photorealistic masterpiece, 8k resolution, 16:9 widescreen, no text, no watermark",
    "修仙玄幻": "cinematic movie poster shot, epic Chinese xianxia fantasy world, powerful handsome male immortal cultivator in flowing glowing robes standing on mystical mountain cliff, storm clouds with golden lightning, floating ancient runes and glowing sword energy, majestic volumetric lighting, 8k resolution, photorealistic masterpiece, 16:9 widescreen, no text, no watermark",
    "都市豪门": "cinematic movie poster shot, luxurious modern penthouse at night overlooking glowing city skyline through glass wall, handsome charismatic billionaire CEO in sharp tailored black suit and elegant beautiful heroine, intense romantic and powerful tension, warm golden ambient lights, shallow depth of field, 8k resolution, photorealistic, 16:9 widescreen, no text, no watermark",
    "战神修罗": "cinematic movie poster shot, epic dark battlefield under crimson twilight sky, battle-hardened handsome warrior commander in dark armor with burning red aura, fiery floating embers and smoke, intense commanding presence, cinematic lighting, hyper-realistic, 8k resolution, 16:9 widescreen, no text, no watermark",
    "青春校园": "cinematic movie poster shot, handsome high school youth and charming sweet female student in uniforms standing in sunlit school hallway, warm nostalgic golden hour sunbeams and soft bokeh, beautiful photorealistic anime aesthetic, 8k resolution, 16:9 widescreen, no text, no watermark",
    "现代悬疑": "cinematic movie poster shot, moody dark rainy city street at midnight, mysterious handsome detective in trench coat under streetlamp with reflections on wet asphalt, cyan and magenta neon rim lights, atmospheric mist and shadows, cinematic noir thriller style, 8k resolution, 16:9 widescreen, no text, no watermark",
    "现代甜宠": "cinematic movie poster shot, luxury aesthetic flower cafe patio in golden hour sunshine, handsome charming male lead and beautiful sweet female lead looking affectionately at each other, soft pastel colors, warm cozy romantic bokeh, cinematic commercial style, 8k resolution, 16:9 widescreen, no text, no watermark"
}

class AIService:
    @staticmethod
    def load_settings() -> Dict[str, Any]:
        """加载 AI 引擎配置（优先从系统用户级持久化目录加载，确保升级/修改永不丢失）"""
        default_cfg = {
            "enabled": False,
            "provider": "custom",
            "api_key": "",
            "base_url": "https://api.openai.com/v1",
            "model": "dall-e-3",
            "prompt_style": "修仙玄幻"
        }
        return load_json_config("ai_settings.json", default_cfg)

    @staticmethod
    def save_settings(cfg: Dict[str, Any]) -> bool:
        """持久化保存 AI 引擎配置（双重保险写入系统用户级目录与本地 cache 目录）"""
        return save_json_config("ai_settings.json", cfg)

    @staticmethod
    def test_connection(api_key: str, base_url: str, model: str) -> Tuple[bool, str]:
        """测试 AI 服务连通性与 API Key 有效性"""
        if not api_key or not api_key.strip():
            return False, "❌ 请先填写 API Key！"
        
        base_url = base_url.strip().rstrip("/")
        headers = {
            "Authorization": f"Bearer {api_key.strip()}",
            "Content-Type": "application/json"
        }
        
        # 优先测试 models 列表或简短测试
        test_url = f"{base_url}/models"
        try:
            t0 = time.time()
            resp = requests.get(test_url, headers=headers, timeout=8)
            cost_ms = int((time.time() - t0) * 1000)
            if resp.status_code == 200:
                return True, f"✅ 连通成功！模型列表可用 (延迟: {cost_ms}ms)"
            elif resp.status_code == 401 or resp.status_code == 403:
                return False, f"❌ 认证失败: API Key 无效或过期 (HTTP {resp.status_code})"
        except Exception:
            pass

        # 兜底测试：发送单次超轻量生图或鉴权检测
        try:
            gen_url = f"{base_url}/images/generations"
            payload = {
                "model": model.strip(),
                "prompt": "test connection, cinematic movie shot",
                "n": 1
            }
            # 根据模型类型自适应尺寸参数
            if "flux" in model.lower():
                payload["image_size"] = "1024x576"
            elif "dall-e" in model.lower():
                payload["size"] = "1024x1024"
            else:
                payload["size"] = "1024x576"

            t0 = time.time()
            resp = requests.post(gen_url, headers=headers, json=payload, timeout=12)
            cost_ms = int((time.time() - t0) * 1000)
            if resp.status_code == 200:
                return True, f"✅ 连通成功！生图端点正常响应 (延迟: {cost_ms}ms)"
            else:
                err_msg = resp.text[:120]
                return False, f"⚠️ HTTP {resp.status_code}: {err_msg}"
        except Exception as e:
            return False, f"❌ 网络或接口异常: {e}"

    @classmethod
    def build_full_prompt(
        cls,
        drama_title: str = "",
        style_genre: str = "修仙玄幻",
        custom_prompt: str = ""
    ) -> Tuple[str, str]:
        """
        生成标准高定 AI 封面生图英文提示词 (正向 Prompt + 负向 Prompt)
        包含完整的人物主体与电影级场景构图，直出 16:9 出海爆款短剧封面图
        """
        base_prompt = GENRE_PROMPTS.get(style_genre, GENRE_PROMPTS.get("修仙玄幻", ""))
        if custom_prompt and custom_prompt.strip():
            pos_prompt = f"{custom_prompt.strip()}, {base_prompt}"
        else:
            pos_prompt = base_prompt

        # 补全出海爆款关键画质与构图标签
        tags = [
            "16:9 widescreen composition",
            "8k resolution",
            "cinematic volumetric lighting",
            "photorealistic masterpiece",
            "dramatic movie poster composition",
            "no text",
            "no watermark",
            "no logo"
        ]
        for t in tags:
            if t.lower() not in pos_prompt.lower():
                pos_prompt += f", {t}"

        neg_prompt = (
            "text, watermark, typography, logo, signature, low quality, worst quality, "
            "distorted eyes, deformed face, extra limbs, bad anatomy, blurry, out of frame, "
            "jpeg artifacts"
        )
        return pos_prompt, neg_prompt

    @classmethod
    def generate_16_9_background(
        cls,
        drama_title: str = "",
        style_genre: str = "修仙玄幻",
        custom_prompt: str = ""
    ) -> Tuple[bool, str, Optional[Image.Image]]:
        """
        调用 AI 直出 16:9 完整封面图（包含主角人物与电影级场景），专为 YouTube 头部爆款短剧打造
        """
        cfg = cls.load_settings()
        api_key = cfg.get("api_key", "").strip()
        base_url = cfg.get("base_url", "").strip().rstrip("/")
        model = cfg.get("model", "").strip() or "dall-e-3"

        if not api_key:
            return False, "未配置 AI API Key，请在【引擎与设置】中配置！", None

        # 构建高定 16:9 提示词（含人物与环境）
        full_prompt, _ = cls.build_full_prompt(drama_title, style_genre, custom_prompt)

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }

        # 优先选择 16:9 比例 (1024x576 或 1792x1024)
        is_dalle3 = "dall-e-3" in model.lower()
        target_size = "1792x1024" if is_dalle3 else "1024x576"

        payload = {
            "model": model,
            "prompt": full_prompt,
            "n": 1,
            "size": target_size,
            "image_size": target_size
        }

        gen_url = f"{base_url}/images/generations"
        try:
            resp = requests.post(gen_url, headers=headers, json=payload, timeout=60)
            if resp.status_code != 200:
                err_detail = resp.text[:200]
                return False, f"AI 接口返回错误 (HTTP {resp.status_code}): {err_detail}", None

            data = resp.json()
            image_url = ""
            b64_data = ""

            if "data" in data and len(data["data"]) > 0:
                item = data["data"][0]
                if "url" in item and item["url"]:
                    image_url = item["url"]
                elif "b64_json" in item and item["b64_json"]:
                    b64_data = item["b64_json"]
            elif "images" in data and len(data["images"]) > 0:
                im_item = data["images"][0]
                if isinstance(im_item, str):
                    if im_item.startswith("http"):
                        image_url = im_item
                    else:
                        b64_data = im_item
                elif isinstance(im_item, dict):
                    image_url = im_item.get("url", "")
                    b64_data = im_item.get("b64_json", "")

            img = None
            if image_url:
                img_resp = requests.get(image_url, timeout=30)
                if img_resp.status_code == 200:
                    img = Image.open(io.BytesIO(img_resp.content)).convert("RGBA")
            elif b64_data:
                import base64
                img_bytes = base64.b64decode(b64_data)
                img = Image.open(io.BytesIO(img_bytes)).convert("RGBA")

            if img is None:
                return False, "未能从 AI 服务解析出有效图像数据", None

            # 统一自适应规范至 1280x720 超清爆款画幅
            if img.size != (1280, 720):
                c_w, c_h = img.size
                scale = max(1280 / c_w, 720 / c_h)
                nw, nh = int(c_w * scale), int(c_h * scale)
                img_res = img.resize((nw, nh), Image.Resampling.LANCZOS)
                left = (nw - 1280) // 2
                top = (nh - 720) // 2
                img = img_res.crop((left, top, left + 1280, top + 720))

            # 缓存生成的背景图
            os.makedirs(AI_CACHE_DIR, exist_ok=True)
            safe_title = "".join(c for c in drama_title if c.isalnum() or c in ("-", "_")).strip() or "cover"
            cache_name = f"{safe_title}_{int(time.time())}.png"
            cache_p = os.path.join(AI_CACHE_DIR, cache_name)
            img.save(cache_p, "PNG")

            return True, f"成功生成 16:9 完整封面图并缓存至 {cache_name}", img
        except requests.exceptions.Timeout:
            return False, "请求 AI 服务超时（60s），请检查网络代理或更换轻量生图模型", None
        except Exception as e:
            return False, f"生成异常: {e}", None
