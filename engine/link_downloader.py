import os
import sys
import re
import time
import json
import urllib.request
import subprocess
from typing import List, Dict, Optional, Callable

from engine.ffmpeg_mgr import natural_sort_key

class LinkDownloader:
    """
    负责解析分享链接并下载剧集视频
    支持：
    1. 网页直链 / M3U8
    2. 抖音 / 快手短剧合集 (基于内置 yt-dlp)
    3. 红果短剧 / 番茄小说分享口令智能提取
    """

    @staticmethod
    def parse_input_text(text: str) -> Dict:
        """分析用户粘贴的内容，提取 URL 和元数据"""
        text = text.strip()
        result = {
            "title": "",
            "url": "",
            "series_id": "",
            "item_id": "",
            "platform": "unknown"
        }

        # 提取剧名
        title_m = re.search(r"[【《](.*?)[】》]", text)
        if title_m:
            result["title"] = title_m.group(1).strip()

        # 提取 URL
        url_m = re.search(r"https?://[^\s\"'<>]+", text)
        if url_m:
            url = url_m.group(0).rstrip(".,;!，。；")
            result["url"] = url

            if "fanqie" in url or "hongguo" in url or "snssdk.com" in url or "fqnovel" in url:
                result["platform"] = "hongguo"
                sid = re.search(r"series_id=(\d+)", url)
                if sid:
                    result["series_id"] = sid.group(1)
                iid = re.search(r"item_id=(\d+)", url)
                if iid:
                    result["item_id"] = iid.group(1)
            elif "douyin" in url:
                result["platform"] = "douyin"
            elif "kuaishou" in url:
                result["platform"] = "kuaishou"
            elif ".m3u8" in url:
                result["platform"] = "m3u8"
            elif ".mp4" in url:
                result["platform"] = "direct_mp4"
            else:
                result["platform"] = "web_stream"

        if not result["title"]:
            if result["series_id"]:
                result["title"] = f"红果短剧_{result['series_id']}"
            else:
                result["title"] = "精彩短剧合集"

        return result

    @staticmethod
    def download_url(
        url: str,
        output_dir: str,
        drama_title: str = "",
        progress_cb: Optional[Callable[[float, str], None]] = None,
        log_cb: Optional[Callable[[str], None]] = None
    ) -> List[str]:
        """
        根据解析出的 URL 下载所有分集视频
        返回下载成功的本地视频文件路径列表
        """
        def log(msg: str):
            if log_cb:
                log_cb(msg)

        def prog(p: float, msg: str):
            if progress_cb:
                progress_cb(p, msg)

        os.makedirs(output_dir, exist_ok=True)
        log(f"📥 准备从链接下载视频: {url}")

        downloaded_files = []

        # 1. 尝试使用 yt-dlp 进行下载（适用于抖音、快手、或各大支持平台的合集）
        try:
            import yt_dlp

            out_template = os.path.join(output_dir, "%(playlist_index|01)02d_%(title)s.%(ext)s")
            if not ("playlist" in url or "series" in url or "合集" in url):
                out_template = os.path.join(output_dir, "%(autonumber|01)02d_%(title)s.%(ext)s")

            ydl_opts = {
                'outtmpl': out_template,
                'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
                'quiet': True,
                'no_warnings': True,
                'ignoreerrors': True,
            }

            def ytdl_hook(d):
                if d['status'] == 'downloading':
                    total = d.get('total_bytes') or d.get('total_bytes_estimate') or 1
                    downloaded = d.get('downloaded_bytes', 0)
                    pct = downloaded / total
                    prog(min(pct, 0.95), f"正在下载分集: {d.get('filename', '')} ({int(pct*100)}%)")
                elif d['status'] == 'finished':
                    log(f"✅ 下载完成分集: {os.path.basename(d.get('filename', ''))}")

            ydl_opts['progress_hooks'] = [ytdl_hook]

            log("🚀 启动网络下载引擎...")
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])

        except Exception as e:
            log(f"ℹ️ yt-dlp 下载引擎提示: {e}")

        # 扫描 output_dir 下所有有效视频文件
        valid_exts = {".mp4", ".mkv", ".mov", ".ts", ".flv"}
        for f in os.listdir(output_dir):
            if os.path.splitext(f)[1].lower() in valid_exts:
                downloaded_files.append(os.path.join(output_dir, f))

        downloaded_files.sort(key=natural_sort_key)
        return downloaded_files
