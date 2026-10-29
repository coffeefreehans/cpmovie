import os
import re
import json
import urllib.parse
import subprocess
import requests
import io
from PIL import Image
from typing import List, Dict, Optional, Tuple

SITE_ORIGIN = "https://hongguoduanju.com"

# 官方 App 核心协议网关与原生参数 (突破 3 集限制与 10 秒试看限制，获取全剧 1080p/720p 完整正片)
APP_API_DOMAINS = [
    "https://api5-normal-sinfonlineb.fqnovel.com",
    "https://api5-normal-lq.fqnovel.com"
]

APP_COMMON_QUERY = {
    "klink_egdi": "AAI29o4dI-eMiO73_SRSbZ_0By1v3fUSriNeu8-L951MoXhWT88pzj5B",
    "iid": "3788260546453235",
    "device_id": "538083340353620",
    "aid": "8662",
    "app_name": "novelread",
    "version_code": "71532",
    "version_name": "7.1.5.32",
    "device_platform": "android",
    "os": "android",
}

APP_HEADERS = {
    "User-Agent": "com.phoenix.read/71532 (Linux; U; Android 9; SM-N9860; Build/PQ3A.190705.10241111;tt-ok/3.12.13.20)",
    "Accept": "application/json; charset=utf-8",
    "Content-Type": "application/json; charset=utf-8",
}
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
    'Referer': 'https://hongguoduanju.com/',
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8'
}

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

def fetch_series_detail(series_id: str, timeout: int = 8) -> Dict:
    """拉取整部剧的详细信息、官方开放集数与完整分集 vid 列表"""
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
        access_m = re.search(r'"accessible_episode_cnt"\s*:\s*(\d+)', html)

        raw_title = name_m.group(1) if name_m else f"短剧_{series_id}"
        title = clean_title(raw_title)
        cover = cover_m.group(1).replace(r'\u002F', '/') if cover_m else ""

        vids = []
        if vids_m:
            vids = [v.strip().strip('"') for v in vids_m.group(1).split(',') if v.strip() and v.strip() != '""']

        accessible_count = len(vids)

        return {
            "series_id": series_id,
            "title": title,
            "cover": cover,
            "total": len(vids),
            "accessible_count": accessible_count,
            "vids": vids
        }
    except Exception as e:
        print(f"[HongguoAPI] 抓取剧集详情异常: {e}")
        return {}

def fetch_episode_stream_info(series_id: str, vid: str, timeout: int = 8) -> Dict:
    """
    拉取全集正片高清 MP4 播放直链与 CENC 解密密钥参数：
    1. 优先直接调用官方 App 原生视频模型接口（获取全剧 100% 完整长片正片，支持 720p/1080p 高清）
    2. 获取对应的 spade_a CENC 加密标识，供下载后自动无损解密
    3. 返回 {'url': dec_u, 'spade_a': spade_a, 'codec': codec}
    """
    import base64
    import time
    from engine.download_manager import get_download_session
    session = get_download_session()

    body = {
        "biz_param": {
            "detail_page_version": 0,
            "device_level": 3,
            "disable_digg_stat": False,
            "need_all_video_definition": True,
            "need_mp4_align": False,
            "use_os_player": False,
            "use_server_dns": False,
            "video_platform": 1024,
        },
        "dr_scene": "preload",
        "mixed_video_id_map": { "1004": [vid] }
    }

    for domain in APP_API_DOMAINS:
        url = f"{domain}/novel/player/multi_video_model/v1"
        q = dict(APP_COMMON_QUERY)
        q["_rticket"] = str(int(time.time() * 1000))
        try:
            r = session.post(url, params=q, json=body, headers=APP_HEADERS, timeout=timeout)
            if r.status_code == 200 and r.content:
                d = r.json()
                item = d.get('data', {}).get(vid, {})
                vm_raw = item.get('video_model')
                if vm_raw:
                    vm = json.loads(vm_raw) if isinstance(vm_raw, str) else vm_raw
                    vl = vm.get('video_list', {})
                    if isinstance(vl, dict):
                        streams = list(vl.values())
                    elif isinstance(vl, list):
                        streams = vl
                    else:
                        streams = []

                    # 优先挑选最高分辨率与最大尺寸的流 (720p/1080p 原画)
                    streams.sort(key=lambda s: int(s.get('size', 0) or s.get('real_bitrate', 0) or s.get('bitrate', 0)), reverse=True)
                    for s in streams:
                        raw_u = s.get('main_url')
                        if raw_u:
                            try:
                                if raw_u.startswith('http'):
                                    dec_u = raw_u
                                else:
                                    dec_u = base64.b64decode(raw_u).decode('utf-8')
                                if dec_u.startswith('http'):
                                    spade_a = s.get('spade_a', '')
                                    codec = s.get('codec_type', '')
                                    return {
                                        "url": dec_u,
                                        "spade_a": spade_a,
                                        "codec": codec
                                    }
                            except Exception:
                                pass
        except Exception:
            pass

    return {}

def fetch_episode_mp4_url(series_id: str, vid: str, timeout: int = 8) -> str:
    """兼容旧接口"""
    info = fetch_episode_stream_info(series_id, vid, timeout=timeout)
    return info.get("url", "")

def load_or_cache_cover_image(series_id: str, cover_url: str, cache_dir: str, target_size: Tuple[int, int] = (68, 96)) -> Optional[Image.Image]:
    """安全下载并持久化缓存短剧封面海报"""
    if not cover_url:
        return None

    os.makedirs(cache_dir, exist_ok=True)
    cache_file = os.path.join(cache_dir, f"{series_id}.jpg")

    if os.path.exists(cache_file) and os.path.getsize(cache_file) > 1000:
        try:
            return Image.open(cache_file).convert("RGB")
        except Exception:
            pass

    try:
        r = requests.get(cover_url, headers=HEADERS, timeout=8)
        if r.status_code == 200 and r.content:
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
    raw = _fetch_html(url, timeout=3)
    results = []
    total = 0
    total_pages = 1

    if raw and raw.startswith("{"):
        try:
            d = json.loads(raw)
            if d.get("code") != "signature_configuration_unavailable":
                total = int(d.get("totalCount") or 0)
                total_pages = max(1, int(d.get("totalPages") or 1))
                for it in d.get("searchList", []):
                    vd = it.get("video_data", {})
                    sid = vd.get("series_id") or it.get("keyword")
                    raw_t = vd.get("series_title") or it.get("name", "")
                    title = clean_title(raw_t)
                    cover = vd.get("series_cover", "").replace(r'\u002F', '/')
                    ep_cnt = vd.get("episode_cnt", 0)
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
