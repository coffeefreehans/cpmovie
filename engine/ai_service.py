import os
import json
import time
import requests
from typing import Dict, Any, Optional, Tuple, List
from PIL import Image
import io

def get_base_dir() -> str:
    """获取程序工作根目录"""
    import sys
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SETTINGS_FILE = os.path.join(get_base_dir(), "cache", "ai_settings.json")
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
    "古装宫廷": "magnificent ancient Chinese imperial palace grand hall at sunset, ornate vermilion pillars, carved golden ornaments, soft silk curtains, warm candle and lantern glow, majestic cinematic atmosphere, 8k resolution, photorealistic, 16:9 widescreen, no text, no characters",
    "修仙玄幻": "cinematic dark fantasy immortal cultivation world, misty mystical towering mountains, storm clouds with golden lightning, floating ancient runes and glowing embers, dramatic volumetric lighting, 8k resolution, photorealistic masterpiece, 16:9 widescreen, no text, no characters",
    "都市豪门": "luxurious modern penthouse interior at night, floor-to-ceiling glass windows overlooking glowing metropolis skyline, warm golden ambient lights, sparkling crystal chandeliers, cinematic shallow depth of field, 8k resolution, photorealistic, 16:9 widescreen, no text, no characters",
    "战神修罗": "epic dramatic battlefield under crimson twilight sky, ruined ancient fortress, embers floating in the dark air, smoke and volumetric rim light, hyper-realistic, dark cinematic atmosphere, 8k resolution, 16:9 widescreen, no text, no characters",
    "青春校园": "sunlit high school campus corridor, soft gentle breeze through large windows, sunbeams casting shadows, warm nostalgic bokeh, anime aesthetic photorealistic, 8k resolution, 16:9 widescreen, no text, no characters",
    "现代悬疑": "moody dark rainy city street at midnight, wet asphalt reflecting vibrant neon signs in cyan and magenta, atmospheric mist and shadows, cinematic noir thriller style, 8k resolution, 16:9 widescreen, no text, no characters",
    "现代甜宠": "aesthetic luxury cafe patio with blooming flowers in golden hour sunshine, warm cozy romantic bokeh, soft pastel tones, cinematic commercial style, 8k resolution, 16:9 widescreen, no text, no characters"
}

class AIService:
    @staticmethod
    def load_settings() -> Dict[str, Any]:
        """加载 AI 引擎配置"""
        default_cfg = {
            "enabled": False,
            "provider": "custom",
            "api_key": "",
            "base_url": "https://api.openai.com/v1",
            "model": "dall-e-3",
            "prompt_style": "修仙玄幻"
        }
        if os.path.exists(SETTINGS_FILE):
            try:
                with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    default_cfg.update(data)
            except Exception as e:
                print(f"[AIService] 读取配置异常: {e}")
        return default_cfg

    @staticmethod
    def save_settings(cfg: Dict[str, Any]) -> bool:
        """持久化保存 AI 引擎配置"""
        try:
            os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            return True
        except Exception as e:
            print(f"[AIService] 保存配置异常: {e}")
            return False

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
                "prompt": "test connection, solid color background",
                "n": 1
            }
            # 根据模型类型自适应尺寸参数
            if "dall-e" in model.lower():
                payload["size"] = "1024x1024"
            else:
                payload["image_size"] = "1024x576"
                payload["size"] = "1024x576"
            
            t0 = time.time()
            resp = requests.post(gen_url, headers=headers, json=payload, timeout=12)
            cost_ms = int((time.time() - t0) * 1000)
            if resp.status_code == 200:
                return True, f"✅ 连通成功！AI 生图接口响应正常 (延迟: {cost_ms}ms)"
            else:
                err_text = resp.text[:200]
                return False, f"❌ 接口返回错误 (HTTP {resp.status_code}): {err_text}"
        except Exception as e:
            return False, f"❌ 网络连接超时或无法连接接口: {str(e)[:150]}"

    @classmethod
    def build_full_prompt(
        cls,
        drama_title: str = "",
        style_genre: str = "修仙玄幻",
        custom_prompt: str = ""
    ) -> Tuple[str, str]:
        """
        生成标准高定 AI 场景生图英文提示词 (正向 Prompt + 负向 Prompt)
        专为 16:9 出海爆款短剧封面场景打造，支持直接粘贴至 Midjourney / SD / Flux / DALL-E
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
            "hyper-detailed background",
            "no text",
            "no watermark",
            "no characters"
        ]
        for t in tags:
            if t.lower() not in pos_prompt.lower():
                pos_prompt += f", {t}"

        neg_prompt = (
            "text, watermark, typography, logo, signature, low quality, worst quality, "
            "distorted, bad anatomy, extra limbs, blurry, out of frame, human, person, "
            "character, face, cartoon, drawing, illustration"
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
        调用 AI 生成 16:9 超清电影级影视质感背景图（绝不带文字、绝不带主体人物，专为封面衬底设计）
        """
        cfg = cls.load_settings()
        api_key = cfg.get("api_key", "").strip()
        base_url = cfg.get("base_url", "").strip().rstrip("/")
        model = cfg.get("model", "").strip() or "dall-e-3"

        if not api_key:
            return False, "未配置 AI API Key，请在【引擎与设置】中配置！", None

        # 构建高定 16:9 提示词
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
            print(f"[AIService] 发起 AI 背景生图: model={model}, size={target_size}, prompt={full_prompt[:60]}...")
            resp = requests.post(gen_url, headers=headers, json=payload, timeout=60)
            if resp.status_code != 200:
                # 尝试兼容标准 1024x1024 尺寸
                if "size" in resp.text.lower() or "resolution" in resp.text.lower():
                    payload["size"] = "1024x1024"
                    payload.pop("image_size", None)
                    resp = requests.post(gen_url, headers=headers, json=payload, timeout=60)

            if resp.status_code != 200:
                err_msg = resp.text[:200]
                return False, f"AI 生图失败 (HTTP {resp.status_code}): {err_msg}", None

            data = resp.json()
            items = data.get("data", [])
            if not items:
                return False, "AI 返回数据为空", None

            img_url = items[0].get("url")
            b64_val = items[0].get("b64_json")

            pil_img = None
            if img_url:
                img_resp = requests.get(img_url, timeout=20)
                if img_resp.status_code == 200:
                    pil_img = Image.open(io.BytesIO(img_resp.content)).convert("RGBA")
            elif b64_val:
                import base64
                img_bytes = base64.b64decode(b64_val)
                pil_img = Image.open(io.BytesIO(img_bytes)).convert("RGBA")

            if not pil_img:
                return False, "未能成功解析 AI 返回的图像数据", None

            # 强制统一标准化为 1280x720 超清 16:9 画幅
            if pil_img.size != (1280, 720):
                pil_img = pil_img.resize((1280, 720), Image.Resampling.LANCZOS)

            # 缓存保存到本地
            os.makedirs(AI_CACHE_DIR, exist_ok=True)
            cache_name = f"ai_bg_{int(time.time())}.png"
            cache_path = os.path.join(AI_CACHE_DIR, cache_name)
            pil_img.save(cache_path, "PNG")

            return True, f"✅ AI 16:9 电影背景生成成功！({cache_name})", pil_img

        except Exception as e:
            return False, f"生图请求异常: {str(e)[:150]}", None
