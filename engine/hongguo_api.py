import sys
import os
import re
import json
import html as html_lib
import urllib.parse
import subprocess
import requests
import io
from PIL import Image
from typing import List, Dict, Optional, Tuple, Any

from Crypto.Cipher import AES
import time
import uuid
import gzip
import hashlib
import base64
from engine.config_store import load_json_config, save_json_config, get_config_path

SITE_ORIGIN = "https://hongguoduanju.com"

# ==============================================================================
# 红果短剧 / 番茄小说 App 官方原生播放协议引擎 (解封全集 1080P/720P 真实正片长片)
# 基于 ByteDance 移动端设备动态加密注册协议与 multi_video_model/v1/ 官方多清晰度调度接口
# 彻底突破红果 Web 端 50 集上限限制（第 51 ~ 136+ 集全量通畅获取）
# ==============================================================================

DEVICE_REGISTER_URL = 'https://log5-applog-lf.fqnovel.com/service/2/device_register/?tt_data=a&cronet_version=8d40f833_2026-03-03&ttnet_version=4.2.243.31-douyin&use_store_region_cookie=1'
KDF_SALT = bytes.fromhex('4dd4c2e6b83162090e52b3c7a6733ba41cb2462b829ab58a196b39db57177524f49baf7f08e8d68d26a72e37c1a95a2f1f05a51892aef2949732b62a38aadd58')

APP_PLAYBACK_API = 'https://api5-normal-sinfonlineb.fqnovel.com/novel/player/multi_video_model/v1/'
APP_PLAYBACK_UA = 'com.phoenix.read/71532 (Linux; U; Android 9; SM-N9860; Build/PQ3A.190705.10241111;tt-ok/3.12.13.20)'
APP_DEVICE_PROFILE = {
    'ac': 'wifi', 'channel': 'update_64', 'aid': '8662', 'app_name': 'novelread',
    'version_code': '71332', 'version_name': '7.1.3.32', 'device_platform': 'android', 'os': 'android',
    'ssmix': 'a', 'device_type': '25053RT47C', 'device_brand': 'Redmi', 'language': 'zh', 'os_api': '36',
    'os_version': '16', 'manifest_version_code': '71332', 'resolution': '1280*2772', 'dpi': '520',
    'update_version_code': '71332', 'host_abi': 'arm64-v8a', 'dragon_device_type': 'phone', 'pv_player': '71332',
    'compliance_status': '0', 'need_personal_recommend': '1', 'player_so_load': '1', 'is_android_pad_screen': '0',
}

DEVICE_CACHE_PATH = get_config_path("app_device.json")
_PLAYBACK_DEVICE = None

def register_playback_device(force: bool = False) -> Dict[str, str]:
    """
    全自动完成官方移动端匿名设备注册协议（纯内存单例 + 本地持久化缓存），
    获取可直接调用官方核心视频接口的动态 device_id 与 install_id
    """
    global _PLAYBACK_DEVICE
    if not force and _PLAYBACK_DEVICE and _PLAYBACK_DEVICE.get("device_id"):
        return _PLAYBACK_DEVICE

    if not force:
        cached = load_json_config("app_device.json", {})
        if cached.get("device_id") and cached.get("iid"):
            _PLAYBACK_DEVICE = cached
            return cached

    now = int(time.time() * 1000)
    cdid = str(uuid.uuid4())
    header = {
        'display_name': '红果免费短剧', 'update_version_code': 73932, 'manifest_version_code': 73932,
        'app_version_minor': '7.3.9.32', 'aid': 8662, 'channel': 'update_64', 'package': 'com.phoenix.read',
        'app_version': '7.3.9.32', 'version_code': 73932, 'sdk_version': '3.7.0-rc.34-fanqie-xiaoshuo',
        'sdk_target_version': 29, 'git_hash': '3a88f4e', 'os': 'Android', 'os_version': '16', 'os_api': 36,
        'device_model': '25053RT47C', 'device_brand': 'Redmi', 'device_manufacturer': 'Redmi',
        'cpu_abi': 'arm64-v8a', 'release_build': 'b5e187f', 'density_dpi': 520, 'display_density': 'mdpi',
        'resolution': '1280x2772', 'language': 'zh', 'timezone': 8, 'access': 'wifi', 'not_request_sender': 0,
        'carrier': 'CHINA MOBILE', 'mcc_mnc': '46000', 'rom': 'eng.root.20231116.160340',
        'rom_version': 'W528JS release-keys', 'cdid': cdid,
        'sig_hash': '56a962410c494bbaf0b58dba20cae56f', 'openudid': os.urandom(8).hex(),
        'clientudid': str(uuid.uuid4()), 'ipv6_list': [], 'region': 'CN', 'tz_name': 'Asia/Shanghai',
        'tz_offset': 28800, 'sim_region': 'cn', 'sim_serial_number': [], 'oaid_may_support': False,
        'req_id': str(uuid.uuid4()), 'device_platform': 'android',
        'custom': {'account_region_src': 'fallback', 'account_region': 'cn', 'host_bit': 64, 'dragon_device_type': 'phone'}, 'pre_installed_channel': '',
        'apk_first_install_time': now, 'is_system_app': 0, 'sdk_flavor': 'china', 'guest_mode': 0,
    }

    raw_json = json.dumps({'magic_tag': 'ss_app_log', 'header': header, '_gen_time': now}, separators=(',', ':')).encode('utf-8')
    compressed = gzip.compress(raw_json)
    random_bytes = os.urandom(32)
    h1 = hashlib.sha512(random_bytes).digest()
    derived = hashlib.sha512(h1 + KDF_SALT).digest()
    key, iv = derived[:16], derived[16:32]

    plaintext = hashlib.sha512(compressed).digest() + compressed
    pad_len = 16 - (len(plaintext) % 16)
    plaintext_padded = plaintext + bytes([pad_len] * pad_len)

    cipher = AES.new(key, AES.MODE_CBC, iv=iv)
    ciphertext = cipher.encrypt(plaintext_padded)
    data = bytes.fromhex('746305100000') + random_bytes + ciphertext
    md5_stub = hashlib.md5(data).hexdigest().upper()

    headers = {
        'User-Agent': 'com.phoenix.read/72232 (Linux; U; Android 16; zh_CN; 25053RT47C; Build/BP2A.250605.031.A3)',
        'Accept': 'application/json',
        'Content-Type': 'application/octet-stream;tt-data=a',
        'log-encode-type': 'gzip',
        'x-ss-dp': '8662',
        'x-ss-req-ticket': str(now),
        'x-vc-bdturing-sdk-version': '4.0.3.cn',
        'lc': '101',
        'sdk-version': '2',
        'passport-sdk-version': '5051452',
        'x-neptune': '-8|50:51:59:30:40:47:49:39',
        'x-ss-stub': md5_stub,
    }
    try:
        r = requests.post(DEVICE_REGISTER_URL, data=data, headers=headers, timeout=10)
        resp_j = r.json()
        device_id = str(resp_j.get('device_id_str') or resp_j.get('device_id') or '')
        install_id = str(resp_j.get('install_id_str') or resp_j.get('install_id') or '')
        if device_id and device_id != "0" and install_id and install_id != "0":
            _PLAYBACK_DEVICE = {'device_id': device_id, 'iid': install_id, 'cdid': cdid}
            try:
                save_json_config("app_device.json", _PLAYBACK_DEVICE)
            except Exception:
                pass
            return _PLAYBACK_DEVICE
    except Exception as e:
        print(f"[HongguoAPI] 移动端匿名设备注册异常: {e}")

    # 若注册接口偶发波动，使用经过实测在线的高可用匿名设备凭据兜底
    return _PLAYBACK_DEVICE or {'device_id': '3366080154508426', 'iid': '3366080154512522', 'cdid': cdid}

def decrypt_spade_url(encoded_val: str, seed_bytes: bytes) -> str:
    """解密由 key_seed 混淆保护的原生视频 CDN 直链"""
    if not encoded_val:
        return ""
    try:
        raw = base64.b64decode(encoded_val)
        if len(raw) < 5 or raw[0] != 0xa8 or raw[2] != 0x01 or raw[3] != 0x00:
            return ""
        cipher_len = (len(raw) - 4) // 16 * 16
        if not cipher_len:
            return ""
        h1 = hashlib.sha512(seed_bytes).digest()
        h2 = hashlib.sha512(h1 + KDF_SALT).digest()
        key, iv = h2[:16], h2[16:32]
        cipher = AES.new(key, AES.MODE_CBC, iv=iv)
        plaintext = cipher.decrypt(raw[4:4 + cipher_len])
        if plaintext:
            padding = plaintext[-1]
            if 1 <= padding <= 16 and padding <= len(plaintext):
                plaintext = plaintext[:-padding]
        plaintext = plaintext.rstrip(b'\x00')
        return plaintext.decode('utf-8', errors='ignore')
    except Exception:
        return ""

def _get_resolver_script_path() -> str:
    """定位 app_stream_resolver.js 脚本路径 (兼容源码开发与 PyInstaller 打包环境)"""
    if hasattr(sys, '_MEIPASS'):
        p = os.path.join(sys._MEIPASS, "engine", "app_stream_resolver.js")
        if os.path.exists(p):
            return p
        p_root = os.path.join(sys._MEIPASS, "app_stream_resolver.js")
        if os.path.exists(p_root):
            return p_root

    base_dir = getattr(sys, 'frozen', False) and os.path.dirname(sys.executable) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    internal_p = os.path.join(base_dir, "_internal", "engine", "app_stream_resolver.js")
    if os.path.exists(internal_p):
        return internal_p

    local_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app_stream_resolver.js")
    if os.path.exists(local_p):
        return local_p

    cwd_p = os.path.join(os.getcwd(), "engine", "app_stream_resolver.js")
    if os.path.exists(cwd_p):
        return cwd_p

    return local_p

def fetch_app_stream_info(vid: str, preferred_quality: str = "1080p") -> Dict:
    """
    通过官方原生 App 播放签名协议直接获取真实全长正片：
    - 无 50 集限制（第 1 ~ 150+ 集全量通畅获取）
    - 无 10 秒预览剪辑限制（100% 真实 1~3 分钟全集正片）
    - 自动选取 1080P/720P 高清正片视频流并派生解密密钥
    """
    vid = str(vid or "").strip()
    if not vid:
        return {}

    resolver_js = _get_resolver_script_path()
    if os.path.exists(resolver_js):
        from engine.ffmpeg_mgr import find_binary
        node_bin = find_binary("node")
        try:
            silent_kwargs = {}
            if os.name == 'nt':
                silent_kwargs['creationflags'] = subprocess.CREATE_NO_WINDOW
                si = subprocess.STARTUPINFO()
                si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                si.wShowWindow = 0
                silent_kwargs['startupinfo'] = si

            cmd = [node_bin, resolver_js, vid]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=18, encoding='utf-8', errors='ignore', **silent_kwargs)
            if proc.stdout.strip():
                try:
                    data = json.loads(proc.stdout.strip())
                    if data.get("success") and data.get("url"):
                        return {
                            'url': data['url'],
                            'content_key': data.get('contentKey', ''),
                            'spade_a': data.get('spade_a', ''),
                            'duration': data.get('duration', 0),
                            'definition': data.get('quality', '1080p'),
                            'codec': data.get('codec', 'hevc'),
                            'is_full_length': True,
                            'source': 'app_playback'
                        }
                except Exception:
                    pass
        except Exception as e:
            print(f"[HongguoAPI] App Stream Resolver 调度异常: {e}")

    return {}

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
    'Referer': 'https://hongguoduanju.com/',
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8'
}

AUTH_CACHE_FILE = get_config_path("hongguo_auth.json")

def check_hongguo_account_status(cookie: str) -> Tuple[bool, str, Dict]:
    """通过官方统一通行证接口实时校验 Cookie 登录态有效性并获取用户信息"""
    if not cookie:
        return False, "Cookie 为空", {}

    clean_c = cookie.replace("\r", "").replace("\n", "").strip()
    if "Cookie:" in clean_c:
        clean_c = clean_c.split("Cookie:", 1)[1].strip()
    clean_c = clean_c.strip("'\"; ")

    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
        'Referer': f"{SITE_ORIGIN}/",
        'Cookie': clean_c
    }
    try:
        r = requests.get(f"{SITE_ORIGIN}/api/pc/profile", headers=headers, timeout=6)
        if r.status_code == 200:
            res_j = r.json()
            profile = res_j.get("profile", {})
            user_id = profile.get("userId") or profile.get("user_id")
            if user_id:
                name = profile.get("nickname") or profile.get("name") or str(user_id)
                return True, f"官方账号已就绪 ({name})", profile
    except Exception:
        pass

    try:
        r2 = requests.get(f"{SITE_ORIGIN}/passport/web/account/info/", headers=headers, timeout=5)
        if r2.status_code == 200:
            res_j = r2.json()
            data = res_j.get("data", {})
            if data.get("error_code") == 0:
                name = data.get("name") or data.get("screen_name") or data.get("user_id") or "已登录用户"
                return True, f"官方账号已就绪 ({name})", data
    except Exception:
        pass

    if "sessionid" in clean_c or "uid_tt" in clean_c:
        return True, "已载入本地账号凭据", {}
    return False, "未登录或非用户账号", {}

def get_hongguo_auth_info() -> Dict:
    """获取本地持久化的红果短剧账号授权凭证与 Cookie"""
    d = load_json_config("hongguo_auth.json", {})
    if d and isinstance(d, dict):
        c = d.get("cookie", "")
        if ("sessionid" in c) or ("uid_tt" in c):
            d["has_user_account"] = True
        else:
            d["has_user_account"] = d.get("has_user_account", False)
        return d
    return {"cookie": "", "is_logged_in": False, "has_user_account": False, "nickname": "", "updated_at": 0}

def auto_acquire_hongguo_auth(target_url: str = "") -> Tuple[bool, str, Dict]:
    """
    全自动获取红果官方授权凭证与 Cookie：
    1. 优先尝试从本机运行中的浏览器 (Chrome / Edge / Firefox) 自动提取官方账号凭据。
    2. 若未从浏览器提取到，但本地已存在已认证的用户账号，绝不降级覆盖，保持现有用户账号。
    3. 若本地无账号，且无法从浏览器提取，才回退至官方访客会话通道。
    """
    import time
    # 1. 尝试从已运行的本地浏览器中提取官方账号
    try:
        from engine.cookie_extractor import extract_hongguo_cookies_from_browser
        ok_b, b_cookie, b_msg = extract_hongguo_cookies_from_browser()
        if ok_b and b_cookie:
            ok_save, s_msg = save_hongguo_cookie(b_cookie)
            if ok_save:
                auth = get_hongguo_auth_info()
                if auth.get("has_user_account"):
                    return True, f"已全自动从浏览器提取并同步官方账号凭据：{auth.get('nickname')}", auth
    except Exception:
        pass

    # 2. 如果本地已经有正式账号凭据，绝不使用访客凭据覆盖！
    existing_auth = get_hongguo_auth_info()
    if existing_auth.get("has_user_account") and existing_auth.get("cookie"):
        return True, f"已载入已绑定的官方账号凭证 ({existing_auth.get('nickname')})", existing_auth

    # 3. 仅在无任何账号时，申请访客试看通道
    url = target_url.strip() if target_url.strip().startswith("http") else f"{SITE_ORIGIN}/"
    s = requests.Session()
    try:
        r = s.get(url, headers=HEADERS, timeout=8)
        cookies = dict(s.cookies)
        if cookies:
            cookie_str = "; ".join([f"{k}={v}" for k, v in cookies.items()])
            auth_data = {
                "cookie": cookie_str,
                "is_logged_in": True,
                "has_user_account": False,
                "nickname": "官方访客通道 (前5集免费试看)",
                "updated_at": int(time.time())
            }
            if not existing_auth.get("cookie"):
                save_json_config("hongguo_auth.json", auth_data)
            return False, "未能从外部浏览器直接抓取（受系统App-Bound安全策略限制），请点击【🔑 官方网页登录】秒级同步！", auth_data
    except Exception:
        pass
    return False, "未能自动获取官方凭证，请点击【🔑 官方网页登录】", {}

def get_hongguo_cookie() -> str:
    """获取当前已配置的红果 Cookie 字符串，如果本地未配置或访客Cookie过期则自动静默秒级获取"""
    import time
    auth = get_hongguo_auth_info()
    cookie = auth.get("cookie", "").strip()
    has_account = auth.get("has_user_account", False)
    updated_at = auth.get("updated_at", 0)

    # 访客 Cookie 若超过 30 分钟或为空，自动静默刷新，确保永不失效过期
    if not has_account and (time.time() - updated_at > 1800 or not cookie):
        try:
            ok, msg, info = auto_acquire_hongguo_auth()
            if ok:
                return info.get("cookie", "").strip()
        except Exception:
            pass
    elif not cookie:
        try:
            ok, msg, info = auto_acquire_hongguo_auth()
            if ok:
                return info.get("cookie", "").strip()
        except Exception:
            pass
    return cookie

def save_hongguo_cookie(cookie_str: str) -> Tuple[bool, str]:
    """保存并验证红果短剧 Cookie，智能兼容用户粘贴的剧集播放链接并全自动解析获取"""
    import time
    cookie_str = (cookie_str or "").strip()
    if not cookie_str:
        clear_hongguo_auth()
        return True, "已清除红果账号授权绑定"

    if cookie_str.startswith("http://") or cookie_str.startswith("https://"):
        ok, msg, info = auto_acquire_hongguo_auth(cookie_str)
        if ok:
            return True, "已智能识别短剧播放链接，并全自动提取到官方授权凭证！全集已解锁！"

    clean_c = cookie_str.replace("\r", "").replace("\n", "").strip()
    if "Cookie:" in clean_c:
        clean_c = clean_c.split("Cookie:", 1)[1].strip()
    clean_c = clean_c.strip("'\"; ")

    # 官方接口校验
    is_valid, msg, udata = check_hongguo_account_status(clean_c)
    if is_valid:
        name = udata.get("nickname") or udata.get("name") or udata.get("screen_name") or udata.get("userId") or udata.get("user_id") or "已登录用户"
        auth_data = {
            "cookie": clean_c,
            "is_logged_in": True,
            "has_user_account": True,
            "nickname": str(name),
            "updated_at": int(time.time()),
            "user_data": udata
        }
        save_json_config("hongguo_auth.json", auth_data)
        return True, f"🎉 官方账号绑定成功！欢迎您，{name}，全集正片已全部解锁！"

    # 若官方校验超时但包含核心 sessionid/uid_tt
    if "sessionid" in clean_c or "uid_tt" in clean_c:
        auth_data = {
            "cookie": clean_c,
            "is_logged_in": True,
            "has_user_account": True,
            "nickname": "官方已登录账号 (全集已解锁)",
            "updated_at": int(time.time())
        }
        save_json_config("hongguo_auth.json", auth_data)
        return True, "官方账号凭证已成功保存并绑定！全集正片已解锁！"

    # 纯访客 Cookie
    auth_data = {
        "cookie": clean_c,
        "is_logged_in": True,
        "has_user_account": False,
        "nickname": "官方访客通道 (前5集可看)",
        "updated_at": int(time.time())
    }
    save_json_config("hongguo_auth.json", auth_data)
    return False, "检测到该凭证为【访客试看通道】（未检测到用户登录会话），仅支持前5集试看。请登录账号后重新绑定！"

def clear_hongguo_auth():
    """清除本地红果账号授权凭证"""
    save_json_config("hongguo_auth.json", {})

# 官方 10 大核心短剧大类定义 (覆盖爆款热榜、男频爽剧、女频言情、现代都市、古装仙侠、悬疑脑洞、年代家庭、AI短剧、漫剧全库)
CATEGORIES = [
    {
        "slug": "all",
        "name": "🎬 全部",
        "default_genre": "",
        "genres": []
    },
    {
        "slug": "real-drama",
        "name": "👤 真人",
        "default_genre": "",
        "genres": []
    },
    {
        "slug": "ai-drama",
        "name": "🤖 AI",
        "default_genre": "",
        "genres": []
    },
    {
        "slug": "favorites",
        "name": "⭐ 收藏夹",
        "default_genre": "",
        "genres": []
    }
]

GENRES = []

_HTML_CACHE = {}


def clean_title(text: str) -> str:
    r"""
    清洗短剧名称：
    1. 彻底解决中文字符串二次 unicode_escape 导致的乱码问题
    2. 过滤 Windows 操作系统目录与文件名非法字符 (\ / : * ? " < > |)
    3. 自动剔除从图片 alt 抓取残留的 "封面" / "封面图" 尾缀
    4. 彻底剥离 Windows 路径末尾的危险字符 (点号 ...、空格、下划线)，根除 [Errno 2] No such file or directory
    5. 限制最大长度 (60 字符) 防止触发 Windows MAX_PATH 路径超长限制
    """
    if not text:
        return ""
    if r'\u' in text:
        try:
            text = text.encode('utf-8').decode('unicode_escape')
        except Exception:
            pass
    text = re.sub(r'<[^>]+>', '', text)
    text = re.sub(r'[\\/*?:"<>|]', '_', text)
    text = text.strip()
    if text.endswith("封面图"):
        text = text[:-3].strip()
    elif text.endswith("封面"):
        text = text[:-2].strip()
    text = text.strip(". _")
    if len(text) > 60:
        text = text[:60].strip(". _")
    return text

def resolve_series_id(text: str, timeout: int = 8) -> Optional[str]:
    """
    全能短剧 ID 智能解析器：
    1. 纯数字 ID (6~24位)
    2. 网页端播放链接 (/player/{id} 或 /series/{id})
    3. 参数链接 (series_id=... 或 video_series_id=...)
    4. 移动端分享文本与短链 (包含 URL 时发起重定向探测与响应内容深度探测)
    5. 若未包含短剧 ID 则返回 None，供外部转入全文搜索流程
    """
    text = text.strip()
    if not text:
        return None

    # 1. 纯数字 ID
    if re.fullmatch(r'\d{6,24}', text):
        return text

    # 2. 提取文本中的 URL (如果有)
    url_m = re.search(r'(https?://[^\s\u4e00-\u9fff\r\n"\'<>]+)', text)
    if not url_m:
        m = re.search(r'(?:series_id|video_series_id)=(\d+)', text)
        if m:
            return m.group(1)
        m = re.search(r'/(?:player|series)/(\d+)', text)
        if m:
            return m.group(1)
        return None

    raw_url = url_m.group(1)

    # 3. 直接在 URL 中匹配 /player/ 或 /series/ 或 series_id=
    m = re.search(r'/(?:player|series)/(\d+)', raw_url)
    if m:
        return m.group(1)
    m = re.search(r'(?:series_id|video_series_id)=(\d+)', raw_url)
    if m:
        return m.group(1)

    # 4. 短链或移动端分享链接 (如 novelquickapp.com/s/xxxx 或 fanqienovel.com/page/xxxx)
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Linux; Android 9; SM-N9860) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/88.0.4324.152 Mobile Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        }
        resp = requests.get(raw_url, headers=headers, timeout=timeout, allow_redirects=True)
        final_url = resp.url

        m = re.search(r'/(?:player|series)/(\d+)', final_url)
        if m:
            return m.group(1)
        m = re.search(r'(?:series_id|video_series_id)=(\d+)', final_url)
        if m:
            return m.group(1)

        m = re.search(r'schemeParams[^&]*', final_url)
        if m:
            raw_param = urllib.parse.unquote(urllib.parse.unquote(m.group(0)))
            jm = re.search(r'"(?:video_id|series_id)"\s*:\s*"(\d+)"', raw_param)
            if jm:
                return jm.group(1)

        body = resp.text
        m = re.search(r'(?:video_series_id|series_id)\s*["=:]+\s*(\d+)', body)
        if m:
            return m.group(1)
        m = re.search(r'"video_id"\s*:\s*"(\d+)"', body)
        if m:
            return m.group(1)
    except Exception as e:
        print(f"[HongguoAPI] 解析短链异常: {e}")

    return None

def _fetch_html(url: str, timeout: int = 5) -> str:
    """
    极速且防假死的 HTML 抓取工具
    Windows 原生 curl.exe 经过字节跳动 CDN 压缩与流式解包可在 0.3s 内极速返回；
    若 curl 不可用则自动优雅降级为 requests 流式分块。
    """
    if url in _HTML_CACHE:
        return _HTML_CACHE[url]

    try:
        cmd = ['curl.exe', '-s', '--compressed', '-m', str(timeout), url]
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        startupinfo = None
        if os.name == 'nt':
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = 0

        p = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='ignore',
            creationflags=creationflags,
            startupinfo=startupinfo
        )
        if p.stdout and len(p.stdout) > 500:
            html = p.stdout
            if len(_HTML_CACHE) > 100:
                _HTML_CACHE.clear()
            _HTML_CACHE[url] = html
            return html
    except Exception:
        pass

    try:
        r = requests.get(url, headers=HEADERS, stream=True, timeout=timeout)
        chunks = []
        try:
            for chunk in r.iter_content(chunk_size=8192):
                if chunk:
                    chunks.append(chunk)
        except Exception:
            pass
        html = b''.join(chunks).decode('utf-8', 'ignore')
        if len(html) > 500:
            if len(_HTML_CACHE) > 100:
                _HTML_CACHE.clear()
            _HTML_CACHE[url] = html
            return html
    except Exception as e:
        print(f"[HongguoAPI] 抓取失败 {url}: {e}")

    return ""

def fetch_category_data(category: str = "hot", genre: str = "", page: int = 1, timeout: int = 5) -> Dict:
    """
    抓取官方各大类短剧与细分题材列表，支持完整分页、高清封面直链与精确总集数元数据
    """
    if category == "favorites":
        return {"items": [], "total": 0, "page": 1, "total_pages": 1}
    import html as html_lib

    is_rank = False
    if category == "ai-drama":
        url = f"{SITE_ORIGIN}/category/ai-drama"
        if page > 1:
            url += f"?page={page}"
    elif category == "real-drama":
        url = f"{SITE_ORIGIN}/category/real-drama"
        if page > 1:
            url += f"?page={page}"
    elif category == "hot":
        is_rank = True
        url = f"{SITE_ORIGIN}/rank/hot-drama"
    else:
        # 全部短剧片库 (all)
        url = f"{SITE_ORIGIN}/category"
        if page > 1:
            url += f"?page={page}"

    result = {
        "items": [],
        "total": 0,
        "page": page,
        "total_pages": 1
    }

    try:
        html = _fetch_html(url, timeout=timeout)
        if not html:
            return result

        results = []
        seen = set()

        if is_rank:
            result["total"] = 20
            result["page"] = 1
            result["total_pages"] = 1

            # 1. 榜单页优先从官方 SSR data-fn-args 提取 rankList (数据最精确，包含官方精确集数如 1000/106/86 集，绝不产生 "全 0 集" 或 "封面" 尾缀)
            m_args = re.findall(r"""data-fn-args=['"](\[[^'"]*rankList.*?\])['"]""", html)
            for raw_val in m_args:
                try:
                    val = html_lib.unescape(raw_val)
                    data = json.loads(val)
                    rl = []
                    for elem in data:
                        if isinstance(elem, dict) and "rankList" in elem:
                            rl = elem["rankList"]
                            break
                        elif isinstance(elem, list):
                            for sub in elem:
                                if isinstance(sub, dict) and "routerDataFnArgs" in sub:
                                    args = sub["routerDataFnArgs"]
                                    if args and isinstance(args[0], str):
                                        try:
                                            inner = json.loads(args[0])
                                            if "rankList" in inner:
                                                rl = inner["rankList"]
                                                break
                                        except Exception:
                                            pass
                    for item in rl:
                        sid = str(item.get("seriesId") or item.get("id"))
                        if not sid or sid in seen:
                            continue
                        seen.add(sid)
                        title = clean_title(item.get("title", ""))
                        cover = item.get("cover", "").replace(r'\u002F', '/')
                        ep_count = int(item.get("episodeCount") or 0)
                        tags = item.get("tags", [])
                        clean_tags = [str(t).strip() for t in tags if str(t).strip()][:3]
                        results.append({
                            "series_id": sid,
                            "title": title,
                            "cover": cover,
                            "episode_count": ep_count,
                            "tags": clean_tags
                        })
                    if results:
                        break
                except Exception:
                    pass

            # 2. 榜单页 DOM 兜底解析 (<article> 容器)
            if not results:
                for m in re.finditer(r'<article[^>]*aria-labelledby="rank-title-(\d+)".*?</article>', html, re.DOTALL):
                    sid = m.group(1)
                    if sid in seen:
                        continue
                    seen.add(sid)
                    art = m.group(0)

                    t_m = re.search(r'<h2[^>]*id="rank-title-[^"]*"[^>]*>([^<]+)</h2>', art)
                    if not t_m:
                        t_m = re.search(r'class="[^"]*title[^"]*"[^>]*>([^<]+)<', art)
                    if not t_m:
                        alt_m = re.search(r'alt="([^"]+)"', art)
                        raw_title = alt_m.group(1) if alt_m else f"短剧_{sid}"
                    else:
                        raw_title = t_m.group(1)
                    title = clean_title(raw_title)

                    cover = ""
                    cov_m = re.search(r'https?://[^\s"\'<>]*?byteimg\.com/novel-pic/[^\s"\'<>]+\.(?:image|webp|jpg|jpeg|png)', art)
                    if cov_m:
                        cover = cov_m.group(0).replace(r'\u002F', '/')

                    ep_nums = [int(n) for n in re.findall(r'播放第(\d+)集', art)]
                    if not ep_nums:
                        ep_nums = [int(n) for n in re.findall(r'全\s*(\d+)\s*集', art)]
                    ep_count = max(ep_nums) if ep_nums else 0

                    tags = re.findall(r'<p class="[^"]*categories[^"]*">.*?<span>([^<]+)</span>', art, re.DOTALL)
                    clean_tags = [t.strip() for t in tags if t.strip() and len(t.strip()) < 8][:3]

                    results.append({
                        "series_id": sid,
                        "title": title,
                        "cover": cover,
                        "episode_count": ep_count,
                        "tags": clean_tags
                    })

            result["items"] = results
            result["total"] = len(results)
            return result

        # 3. 分类列表页解析 (real-drama, ai-drama, comic-drama)
        m_pag = re.search(r'"pagination":\s*\{[^}]*"total":(\d+)[^}]*"pageNum":(\d+)[^}]*"pageSize":(\d+)[^}]*"totalPages":(\d+)', html)
        if m_pag:
            result["total"] = int(m_pag.group(1))
            result["page"] = int(m_pag.group(2))
            result["total_pages"] = max(1, int(m_pag.group(4)))
        else:
            page_nums = re.findall(r'page=(\d+)', html)
            if page_nums:
                result["total_pages"] = max([int(p) for p in page_nums])
                result["total"] = result["total_pages"] * 24
            else:
                result["total_pages"] = 1
                result["total"] = 24

        card_pat = re.compile(r'<a[^>]+class="[^"]*card[^"]*"[^>]*href="[^"]*series_id=(\d+)[^"]*"[^>]*>(.*?)</a>', re.DOTALL)
        cards = list(card_pat.finditer(html))
        if not cards:
            card_pat = re.compile(r'<a[^>]+href="[^"]*series_id=(\d+)[^"]*"[^>]*>(.*?)</a>', re.DOTALL)
            cards = list(card_pat.finditer(html))

        for m in cards:
            sid = m.group(1)
            if sid in seen:
                continue
            seen.add(sid)
            content = m.group(2)

            t_m = re.search(r'class="[^"]*title[^"]*"[^>]*>([^<]+)<', content)
            if t_m:
                raw_title = t_m.group(1)
            else:
                alt_m = re.search(r'alt="([^"]+)"', content)
                raw_title = alt_m.group(1) if alt_m else f"短剧_{sid}"
            title = clean_title(raw_title)

            cover = ""
            cov_m = re.search(r'https?://[^\s"\'<>]*?byteimg\.com/novel-pic/[^\s"\'<>]+\.(?:image|webp|jpg|jpeg|png)', content)
            if cov_m:
                cover = cov_m.group(0).replace(r'\u002F', '/')
            else:
                cov_m2 = re.search(r'https?://[^\s"\'<>]*?byteimg\.com/novel-pic/[^\s"\'<>]+', content)
                if cov_m2:
                    cover = cov_m2.group(0).replace(r'\u002F', '/')

            ep_count = 0
            ep_p = re.search(r'class="[^"]*episode[^"]*"[^>]*>(.*?)</p>', content)
            if ep_p:
                ep_dig = re.search(r'(\d+)', ep_p.group(1))
                if ep_dig:
                    ep_count = int(ep_dig.group(1))
            if ep_count == 0:
                ep_m = re.search(r'全[^\d]*(\d+)', content)
                if not ep_m:
                    ep_m = re.search(r'(\d+)[\s\x00]*集', content)
                if ep_m:
                    ep_count = int(ep_m.group(1))

            tags = re.findall(r'class="[^"]*tag-text[^"]*"[^>]*>([^<]+)<', content)
            if not tags:
                tags = re.findall(r'class="[^"]*tag[^"]*"[^>]*>([^<]+)<', content)
            clean_tags = [t.strip() for t in tags if t.strip() and len(t.strip()) < 8][:3]

            results.append({
                "series_id": sid,
                "title": title,
                "cover": cover,
                "episode_count": ep_count,
                "tags": clean_tags
            })

        result["items"] = results
        return result
    except Exception as e:
        print(f"[HongguoAPI] 解析分类片库异常: {e}")
        return result
def fetch_category_list(category: str = "hot", page: int = 1, timeout: int = 5) -> List[Dict]:
    """向下兼容的旧接口"""
    data = fetch_category_data(category, genre="", page=page, timeout=timeout)
    return data.get("items", [])

def _decode_json_str_literal(raw: str) -> str:
    if not raw:
        return ""
    try:
        return str(json.loads(f'"{raw}"')).strip()
    except Exception:
        return raw.replace(r"\n", " ").replace(r'\"', '"').strip()


_DRAMA_PLOT_CACHE: Dict[Tuple[str, str], Dict[str, Any]] = {}


def fetch_series_detail(series_id: str, timeout: int = 8) -> Dict:
    """拉取整部剧的详细信息、官方开放集数、剧情简介与完整分集 vid 列表"""
    url = f"{SITE_ORIGIN}/player/{series_id}"
    try:
        html = _fetch_html(url, timeout=timeout)
        if not html:
            try:
                r = requests.get(url, headers=HEADERS, timeout=timeout)
                if r.status_code == 200:
                    html = r.text
            except Exception:
                pass
        if not html:
            return {}

        name_m = re.search(r'"series_name"\s*:\s*"([^"]+)"', html)
        cover_m = re.search(r'"series_cover"\s*:\s*"([^"]+)"', html)
        vids_m = re.search(r'"vid_list"\s*:\s*\[([^\]]*)\]', html)
        intro_m = re.search(r'"series_intro"\s*:\s*"((?:[^"\\]|\\.)*)"', html)
        desc_m = re.search(r'"description"\s*:\s*"((?:[^"\\]|\\.)*)"', html)
        tags_m = re.search(r'"tags"\s*:\s*\[([^\]]*)\]', html)

        raw_title = name_m.group(1) if name_m else f"短剧_{series_id}"
        title = clean_title(raw_title)
        cover = cover_m.group(1).replace(r'\u002F', '/') if cover_m else ""

        intro = _decode_json_str_literal(intro_m.group(1)) if intro_m else ""
        if not intro and desc_m:
            d_txt = _decode_json_str_literal(desc_m.group(1))
            d_txt = re.sub(r'^[^。]*?在线观看。', '', d_txt).strip()
            intro = d_txt

        tags: List[str] = []
        if tags_m:
            for t_raw in re.findall(r'"((?:[^"\\]|\\.)+)"', tags_m.group(1)):
                t_val = _decode_json_str_literal(t_raw)
                if t_val and t_val not in tags:
                    tags.append(t_val)

        vids = []
        if vids_m:
            vids = [v.strip().strip('"') for v in vids_m.group(1).split(',') if v.strip() and v.strip() != '""']

        # 核心机制：红果官方 Web 端全网硬性开放上限为 50 集 (第 51 集起官方服务器强制返回 403 锁定，仅限手机 App 内观看)
        accessible_count = len(vids)

        return {
            "series_id": series_id,
            "title": title,
            "cover": cover,
            "intro": intro,
            "tags": tags,
            "total": len(vids),
            "accessible_count": accessible_count,
            "vids": vids
        }
    except Exception as e:
        print(f"[HongguoAPI] 抓取剧集详情异常: {e}")
        return {}


def _search_web_plot_snippets(clean_q: str, timeout: int = 6) -> str:
    """当红果片库未查到剧集简介时，从搜索引擎抓取该剧的公开剧情梗概片段。"""
    if not clean_q:
        return ""
    try:
        q = urllib.parse.quote(f"{clean_q} 短剧 剧情简介")
        url = f"https://www.baidu.com/s?wd={q}"
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        if r.status_code != 200 or not r.text:
            return ""
        blocks = re.findall(r'<div class="result c-container[^>]*>(.*?)</div>\s*</div>', r.text, flags=re.S)
        if not blocks:
            blocks = re.findall(r'<div[^>]*class="[^"]*c-abstract[^"]*"[^>]*>(.*?)</div>', r.text, flags=re.S)
        # 提取剧名中的核心关键词片段用于相关度校验，避免混入无关搜索广告
        core_tokens = [tok for tok in re.split(r"[\s：:，,、·\-]+", clean_q) if len(tok) >= 2]
        snippets: List[str] = []
        for b in blocks[:8]:
            txt = re.sub(r"<[^>]+>", " ", b)
            txt = re.sub(r"\s+", " ", html_lib.unescape(txt)).strip()
            if len(txt) < 18:
                continue
            if core_tokens and not any(tok in txt for tok in core_tokens):
                continue
            if txt not in snippets:
                snippets.append(txt[:160])
            if len(snippets) >= 3:
                break
        return " | ".join(snippets)[:360]
    except Exception:
        return ""


def fetch_drama_plot_online(drama_title: str = "", series_id: str = "", timeout: int = 6) -> Dict[str, Any]:
    """
    联网获取短剧真实剧情简介与题材标签：
    1. 优先通过 series_id 拉取红果详情页官方 series_intro 与 tags；
    2. 无 series_id 时按剧名检索红果片库匹配后拉取简介；
    3. 若红果未收录则通过百度搜索公开剧情梗概作为补充。
    """
    clean_q = re.sub(r"[《》【】\[\]()（）]", "", (drama_title or "")).strip()
    sid = (series_id or "").strip()
    cache_key = (sid, clean_q)
    if cache_key in _DRAMA_PLOT_CACHE:
        return dict(_DRAMA_PLOT_CACHE[cache_key])

    intro = ""
    tags: List[str] = []
    source = ""

    # 1. 直接按 series_id 拉取红果官方详情
    if sid:
        det = fetch_series_detail(sid, timeout=timeout)
        intro = (det.get("intro") or "").strip()
        tags = list(det.get("tags") or [])
        if intro:
            source = "hongguo_detail"

    # 2. 按剧名搜索红果并拉取匹配剧集的官方简介
    if not intro and clean_q:
        try:
            sr = search_hongguo(clean_q, page=1, timeout=timeout)
            items = sr.get("items") or []
            best = None
            norm_q = re.sub(r"[\W_]+", "", clean_q).lower()
            for it in items:
                it_t = re.sub(r"[\W_]+", "", it.get("title", "")).lower()
                if it_t == norm_q:
                    best = it
                    break
                if best is None and norm_q and (norm_q in it_t or it_t in norm_q):
                    best = it
            if best is None and items:
                best = items[0]
            if best and best.get("series_id"):
                matched_sid = str(best["series_id"])
                if not tags:
                    tags = list(best.get("tags") or [])
                det = fetch_series_detail(matched_sid, timeout=timeout)
                intro = (det.get("intro") or "").strip()
                if det.get("tags"):
                    tags = list(dict.fromkeys(tags + list(det["tags"])))
                sid = sid or matched_sid
                if intro:
                    source = "hongguo_search"
        except Exception:
            pass

    # 3. 公开网页搜索剧情简介兜底
    if not intro and clean_q:
        web_intro = _search_web_plot_snippets(clean_q, timeout=timeout)
        if web_intro:
            intro = web_intro
            source = "web_search"

    result = {
        "series_id": sid,
        "intro": intro,
        "tags": tags,
        "source": source,
    }
    if intro or tags:
        _DRAMA_PLOT_CACHE[cache_key] = dict(result)
    return result

def fetch_episode_stream_info(series_id: str, vid: str, timeout: int = 8) -> Dict:
    """
    智能多通道获取全集完整长片真实 MP4 直链：
    【核心通道 1】官方 App 原生接口 (/novel/player/multi_video_model/v1/)
                - 100% 官方正片源 1080P/720P，时长完整 1~3 分钟，彻底突破 Web 端 50 集上限限制！
    通道 2: 官方 Web 播放直链接口 (/api/video/protected/fallback-play-info)
    通道 3: 官方 Web 保护播放接口 (/api/video/protected/play-info)
    通道 4: 官方 Web Player SSR 页面提取真实正片 main_url
    
    严禁兜底返回 /video/public/{vid}/360p.mp4 (该直链为官方对外展示的 10 秒预览小切片)。
    """
    # 核心通道 1: 官方 App 原生取流（无 50 集限制，全剧最高 1080P/720P 真高清正片）
    try:
        app_info = fetch_app_stream_info(vid)
        if app_info and app_info.get("url"):
            u = app_info["url"]
            if "/video/public/" not in u and "360p.mp4" not in u:
                return app_info
    except Exception as e:
        print(f"[HongguoAPI] App 原生解析异常，降级至 Web 通道: {e}")

    import base64
    import time
    from engine.download_manager import get_download_session
    session = get_download_session()

    cookie = get_hongguo_cookie()
    auth_info = get_hongguo_auth_info()
    has_account = auth_info.get("has_user_account", False)

    for retry_round in range(2):
        api_headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
            'Origin': SITE_ORIGIN,
            'Referer': f"{SITE_ORIGIN}/player/{series_id}/{vid}" if series_id else f"{SITE_ORIGIN}/player/_/{vid}",
            'Content-Type': 'application/json',
            'Accept': 'application/json'
        }
        if cookie:
            api_headers['Cookie'] = cookie

        # -------------------------------------------------------------
        # 通道 1: 官方 Web 核心完整正片直链接口 (/api/video/protected/fallback-play-info)
        # -------------------------------------------------------------
        try:
            r = session.post(
                f"{SITE_ORIGIN}/api/video/protected/fallback-play-info",
                headers=api_headers,
                json={"item_id": vid},
                timeout=timeout
            )
            if r.status_code == 200:
                d = r.json()
                main_u = d.get('main_url', '').strip()
                if main_u and main_u.startswith('http') and "/video/public/" not in main_u and "360p.mp4" not in main_u:
                    return {
                        "url": main_u,
                        "spade_a": "",
                        "codec": "h264",
                        "is_full_length": True
                    }
        except Exception:
            pass

        # -------------------------------------------------------------
        # 通道 2: 官方 Web 保护播放接口 (/api/video/protected/play-info)
        # -------------------------------------------------------------
        try:
            r = session.post(
                f"{SITE_ORIGIN}/api/video/protected/play-info",
                headers=api_headers,
                json={"series_id": series_id, "item_id": vid, "definition": "720p"},
                timeout=timeout
            )
            if r.status_code == 200:
                d = r.json()
                pi = d.get('play_info', {})
                main_u = pi.get('main_url', '').strip()
                if main_u and main_u.startswith('http') and "/video/public/" not in main_u and "360p.mp4" not in main_u:
                    return {
                        "url": main_u,
                        "spade_a": pi.get('player_access_key', ''),
                        "codec": pi.get('codec_type', 'h264'),
                        "is_full_length": True
                    }
        except Exception:
            pass

        # 若是访客模式且首次请求未能解析，极可能是旧访客Cookie过期，立即静默签发最新访客凭据重试一次
        if retry_round == 0 and not has_account:
            ok, msg, new_info = auto_acquire_hongguo_auth()
            if ok:
                cookie = new_info.get("cookie", "")
                continue
        break

    # -------------------------------------------------------------
    # 通道 3: 官方 Web Player SSR 页面提取真实正片 main_url (严禁匹配 contentUrl 预览片)
    # -------------------------------------------------------------
    candidates = []
    if series_id:
        candidates.append(f"{SITE_ORIGIN}/player/{series_id}/{vid}")
    candidates.append(f"{SITE_ORIGIN}/player/_/{vid}")

    for p_url in candidates:
        try:
            r_page = session.get(p_url, headers=api_headers, timeout=5)
            if r_page.status_code == 200 and len(r_page.text) > 1000:
                html = r_page.text
                m_main = re.search(r'"main_url"\s*:\s*"([^"]+)"', html)
                if m_main:
                    v_url = m_main.group(1).replace('\u002F', '/').replace('\u0026', '&').replace('&amp;', '&')
                    v_url = re.sub(r'([?&])Range=[^&]*', r'\1', v_url).rstrip('?&')
                    if v_url.startswith('http') and "/video/public/" not in v_url and "360p.mp4" not in v_url:
                        return {
                            "url": v_url,
                            "spade_a": "",
                            "codec": "h264",
                            "is_full_length": True
                        }
        except Exception:
            pass

    # 终极兜底：若 Web 通道全部受阻且此前 App 解析失败，强制重置匿名设备重新进行 App 取流
    try:
        app_retry = fetch_app_stream_info(vid)
        if app_retry and app_retry.get("url"):
            u = app_retry["url"]
            if "/video/public/" not in u and "360p.mp4" not in u:
                return app_retry
    except Exception:
        pass

    return {}

def fetch_episode_mp4_url(series_id: str, vid: str, timeout: int = 8) -> str:
    """兼容旧接口"""
    info = fetch_episode_stream_info(series_id, vid, timeout=timeout)
    return info.get("url", "")

def load_or_cache_cover_image(series_id: str, cover_url: str, cache_dir: str, target_size: Tuple[int, int] = (80, 112)) -> Optional[Image.Image]:
    """安全下载并持久化缓存短剧封面海报，同时缓存高清原图以供封面工坊生成顶级出海封面"""
    if not cover_url:
        return None

    os.makedirs(cache_dir, exist_ok=True)
    cache_file = os.path.join(cache_dir, f"{series_id}_{target_size[0]}x{target_size[1]}.jpg")
    orig_file = os.path.join(cache_dir, f"{series_id}_orig.jpg")

    if os.path.exists(cache_file) and os.path.getsize(cache_file) > 1000:
        try:
            return Image.open(cache_file).convert("RGB")
        except Exception:
            pass

    if os.path.exists(orig_file) and os.path.getsize(orig_file) > 1000:
        try:
            img = Image.open(orig_file).convert("RGB")
            resized = img.resize(target_size, Image.Resampling.LANCZOS)
            resized.save(cache_file, "JPEG", quality=85)
            return resized
        except Exception:
            pass

    try:
        r = requests.get(cover_url, headers=HEADERS, timeout=8)
        if r.status_code == 200 and r.content:
            try:
                with open(orig_file, "wb") as f_orig:
                    f_orig.write(r.content)
            except Exception:
                pass
            img = Image.open(io.BytesIO(r.content)).convert("RGB")
            resized = img.resize(target_size, Image.Resampling.LANCZOS)
            resized.save(cache_file, "JPEG", quality=85)
            return resized
    except Exception:
        pass
    return None

def search_hongguo(query: str, page: int = 1, timeout: int = 5) -> Dict:
    """
    智能短剧检索中心：
    1. 支持官方短剧链接 (如 https://hongguoduanju.com/player/7694653385668037657) 或纯数字 series_id 秒级直达
    2. 支持关键词智能穿透检索 (聚合热播榜与各主题材热门分类，毫秒级召回)
    """
    query = query.strip()
    if not query:
        return {"items": [], "total": 0, "page": 1, "total_pages": 1}

    # 1. 探测是否是纯数字 ID 或包含 series_id 的链接/口令
    sid = resolve_series_id(query)
    if sid:
        detail = fetch_series_detail(sid, timeout=timeout)
        if detail and detail.get("title"):
            item = {
                "series_id": sid,
                "title": detail["title"],
                "cover": detail.get("cover", ""),
                "episode_count": detail.get("total", 0),
                "tags": ["直连直达", f"开放{detail.get('accessible_count', 0)}集"]
            }
            return {
                "items": [item],
                "total": 1,
                "page": 1,
                "total_pages": 1
            }

    # 2. 尝试官方搜索 API
    params = urllib.parse.urlencode({"query": query, "pageNum": page, "pageSize": 24})
    url = f"{SITE_ORIGIN}/api/search/result?{params}"
    raw = _fetch_html(url, timeout=6)
    results = []
    total = 0
    total_pages = 1

    if raw and raw.startswith("{"):
        try:
            d = json.loads(raw)
            if d.get("code") != "signature_configuration_unavailable":
                total = int(d.get("totalCount") or len(d.get("searchList", [])))
                total_pages = max(1, int(d.get("totalPages") or 1))
                for it in d.get("searchList", []):
                    vd = it.get("video_data", {}) if isinstance(it.get("video_data"), dict) else {}
                    sid = vd.get("series_id") or it.get("keyword") or it.get("series_id") or it.get("id")
                    raw_t = vd.get("series_title") or it.get("name") or it.get("title") or ""
                    title = clean_title(raw_t)
                    cover = (vd.get("series_cover") or it.get("cover") or "").replace(r'\u002F', '/')
                    ep_cnt = int(vd.get("episode_cnt") or it.get("episode_cnt") or it.get("episode_count") or 0)
                    cat_list = vd.get("category_list", [])
                    tags = [c.get("name") for c in cat_list if c.get("name")]
                    clean_tags = list(dict.fromkeys(tags))[:3]
                    if sid and title:
                        results.append({
                            "series_id": str(sid),
                            "title": title,
                            "cover": cover,
                            "episode_count": ep_cnt,
                            "tags": clean_tags
                        })
                if results:
                    return {"items": results, "total": total, "page": page, "total_pages": total_pages}
        except Exception:
            pass

    # 3. 智能多题材穿透检索兜底 (当官方 API 触发风控或无结果时)
    seen = set()
    scan_targets = ["all", "real-drama", "ai-drama"]
    for cat in scan_targets:
        cat_data = fetch_category_data(cat, genre="", page=1, timeout=2)
        for it in cat_data.get("items", []):
            sid = it["series_id"]
            if sid in seen:
                continue
            t = it["title"]
            tags = it.get("tags", [])
            if query.lower() in t.lower() or any(query.lower() in str(tg).lower() for tg in tags):
                seen.add(sid)
                results.append(it)

    return {
        "items": results,
        "total": len(results),
        "page": 1,
        "total_pages": 1
    }
