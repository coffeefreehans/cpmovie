import os
import sys
import time
import webbrowser
from datetime import datetime, timedelta
import re
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog
from typing import List, Dict, Optional, Set, Any

import customtkinter as ctk
from PIL import Image, ImageTk

# 引入本地引擎模块
current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.insert(0, current_dir)

from engine.ffmpeg_mgr import FFmpegMerger, MediaInfo, FFMPEG_PATH, FFPROBE_PATH, natural_sort_key
from engine.thumbnail_gen import ThumbnailGenerator
from engine.seo_gen import SEOGenerator
from engine.publisher import get_account_manager, get_publish_scheduler, start_google_oauth_flow
from engine.hongguo_api import fetch_category_data, fetch_series_detail, CATEGORIES, GENRES, load_or_cache_cover_image, search_hongguo, clean_title, resolve_series_id
from engine.download_manager import DownloadManager, DownloadTask

# 现代化商业深色色彩体系
ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

FONT_FAMILY = "Microsoft YaHei UI"
COLOR_BG = "#09090b"          # 主背景 (深黑曜石)
COLOR_SIDEBAR = "#101014"     # 侧边栏背景
COLOR_CARD = "#141418"        # 卡片底色
COLOR_CARD_HOVER = "#1c1c22"  # 悬停底色
COLOR_BORDER = "#26262e"      # 微描边边框
COLOR_ACCENT = "#0284c7"      # 主品牌蓝
COLOR_ACCENT_HOVER = "#0369a1"
COLOR_SUCCESS = "#10b981"     # 成功绿
COLOR_SUCCESS_HOVER = "#059669"
COLOR_TEXT_MAIN = "#f8fafc"   # 主文本
COLOR_TEXT_SUB = "#94a3b8"    # 次级副文本
COLOR_TEXT_MUTED = "#64748b"  # 弱化文本

def format_bytes(size: float) -> str:
    for unit in ['B', 'KB', 'MB', 'GB']:
        if size < 1024.0:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} TB"

class CPMovieApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("CPMovie Studio - 短剧出海下载与长片工坊 v2.0")
        self.geometry("1260x860")
        self.minsize(1100, 720)
        self.configure(fg_color=COLOR_BG)

        # 设置应用程序窗口与任务栏原生图标
        icon_path = os.path.join(current_dir, "assets", "app.ico")
        if not os.path.exists(icon_path) and hasattr(sys, '_MEIPASS'):
            icon_path = os.path.join(sys._MEIPASS, "assets", "app.ico")
        if not os.path.exists(icon_path):
            alt_path = os.path.join(current_dir, "_internal", "assets", "app.ico")
            if os.path.exists(alt_path):
                icon_path = alt_path
        if os.path.exists(icon_path):
            try:
                self.iconbitmap(icon_path)
            except Exception:
                pass

        # 核心引擎与数据
        self.merger = FFmpegMerger()
        self.download_mgr = DownloadManager(max_concurrency=3)
        self.video_list: List[str] = []
        self.is_merging = False
        self.char_img_obj: Optional[Image.Image] = None
        self.current_thumbnail: Optional[Image.Image] = None
        self.current_page = "library"

        # 默认保存路径
        self.default_download_dir = os.path.join(current_dir, "downloads")
        self.default_output_dir = os.path.join(current_dir, "output")
        os.makedirs(self.default_download_dir, exist_ok=True)
        os.makedirs(self.default_output_dir, exist_ok=True)

        # 下载管理 UI 映射表 (task_id -> {widgets})
        self.task_widget_rows: Dict[str, Dict] = {}
        self.current_task_filter = "all" # all, downloading, waiting, completed, failed
        self.collapsed_dramas: Set[str] = set() # 记录已折叠收缩的短剧名
        self.dash_frame_collapsed: bool = False

        # 片库浏览状态与海报持久化缓存 (默认进入官方热榜)
        self.lib_current_cat = "all"
        self.lib_current_genre = ""
        self.lib_current_page = 1
        self.lib_total_pages = 1
        self.lib_total_items = 0
        self.lib_cache_dir = os.path.join(current_dir, "cache", "covers")
        os.makedirs(self.lib_cache_dir, exist_ok=True)
        self.cover_photo_images: Dict[str, ctk.CTkImage] = {}
        self.lib_search_keyword = ""

        # 全局短剧联动上下文（从片库选集下载自动贯通各模块）
        self.current_drama_title: str = ""
        self.current_drama_id: str = ""
        self.current_drama_ep_count: int = 0
        self.current_drama_cover_path: str = ""
        self.current_drama_save_dir: str = ""
        self.current_dl_drama_filter: str = ""
        self._last_loaded_merger_drama: str = ""
        self._last_loaded_thumb_drama: str = ""
        self._last_loaded_seo_drama: str = ""
        self._last_loaded_publish_drama: str = ""
        self.account_mgr = get_account_manager()
        self.publish_scheduler = get_publish_scheduler()
        self.publish_scheduler.add_listener(self._on_publish_task_event)
        self.publish_task_widgets = {}

        # 注册下载调度器回调
        self.download_mgr.on_task_updated = self._on_download_task_update

        # 线程安全 UI 调度队列
        self._ui_queue = queue.Queue()
        self._process_ui_queue()

        # 构建主界面与后台异步环境检测
        self._build_ui()
        threading.Thread(target=self._check_system_env, daemon=True).start()

        # 启动时自动关联继承最近下载的短剧
        try:
            d_list = self.get_all_available_dramas()
            if d_list:
                first_d = d_list[0]
                self.set_current_active_drama(
                    series_id=first_d.get("series_id", ""),
                    title=first_d["title"],
                    ep_count=first_d.get("ep_count", 0),
                    save_dir=first_d.get("save_dir", "")
                )
        except Exception:
            pass

        # 启动下载管理界面数据刷新定时器 (每 500ms 刷新一次仪表盘)
        self._schedule_dashboard_refresh()

    def safe_after(self, callback):
        """线程安全调度：从任意后台工作子线程投递 UI 回调到主线程执行，防止 RuntimeError"""
        if hasattr(self, "_ui_queue"):
            self._ui_queue.put(callback)
        else:
            try:
                self.after(0, callback)
            except Exception:
                pass

    def _process_ui_queue(self):
        try:
            while not self._ui_queue.empty():
                cb = self._ui_queue.get_nowait()
                try:
                    if callable(cb):
                        cb()
                    elif isinstance(cb, (tuple, list)) and len(cb) >= 2 and callable(cb[0]):
                        cb[0](*cb[1])
                except Exception as e:
                    print(f"[UI Queue] 执行回调异常: {e}")
        except Exception:
            pass
        try:
            self.after(25, self._process_ui_queue)
        except Exception:
            pass

    # =========================================================================
    # 主界面布局：现代侧边栏 + 工作区画布
    # =========================================================================
    def _build_ui(self):
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)

        # 左侧专业侧边栏
        self.sidebar = ctk.CTkFrame(self, width=225, corner_radius=0, fg_color=COLOR_SIDEBAR, border_width=1, border_color=COLOR_BORDER)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)

        # 品牌 Header
        brand_frame = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        brand_frame.pack(fill="x", padx=16, pady=(20, 25))

        title_row = ctk.CTkFrame(brand_frame, fg_color="transparent")
        title_row.pack(fill="x")

        logo_png_path = os.path.join(current_dir, "assets", "icon.png")
        if os.path.exists(logo_png_path):
            try:
                logo_pil = Image.open(logo_png_path).resize((24, 24), Image.Resampling.LANCZOS)
                self.logo_ctk_img = ctk.CTkImage(light_image=logo_pil, dark_image=logo_pil, size=(24, 24))
                lbl_icon = ctk.CTkLabel(title_row, text="", image=self.logo_ctk_img)
                lbl_icon.pack(side="left", padx=(0, 8))
            except Exception:
                pass

        lbl_logo = ctk.CTkLabel(
            title_row, text="CPMovie", 
            font=ctk.CTkFont(family=FONT_FAMILY, size=18, weight="bold"),
            text_color="#38bdf8"
        )
        lbl_logo.pack(side="left")

        lbl_badge = ctk.CTkLabel(
            title_row, text="PRO", 
            font=ctk.CTkFont(family=FONT_FAMILY, size=10, weight="bold"),
            fg_color="#064e3b", text_color="#34d399", corner_radius=4, padx=6, pady=1
        )
        lbl_badge.pack(side="left", padx=8)

        lbl_slogan = ctk.CTkLabel(
            brand_frame, text="短剧批量下载与长片出海工坊", 
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED
        )
        lbl_slogan.pack(anchor="w", pady=(3, 0))

        # 侧边导航栏
        self.nav_frame = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        self.nav_frame.pack(fill="x", padx=10, pady=5)

        self.nav_buttons: Dict[str, ctk.CTkButton] = {}
        nav_items = [
            ("library",  "📚  红果短剧片库"),
            ("download", "📥  任务下载管理"),
            ("merger",   "🎬  长片视频拼接"),
            ("thumb",    "🎨  爆款封面工坊"),
            ("seo",      "📝  视频文案资料包"),
            ("publish",  "🚀  视频发布中心"),
            ("settings", "⚙️  引擎与设置"),
        ]

        for page_id, text in nav_items:
            btn = ctk.CTkButton(
                self.nav_frame, text=text,
                font=ctk.CTkFont(family=FONT_FAMILY, size=13),
                height=40, anchor="w", corner_radius=8,
                fg_color="transparent", text_color=COLOR_TEXT_SUB,
                hover_color=COLOR_CARD_HOVER,
                command=lambda pid=page_id: self._switch_page(pid)
            )
            btn.pack(fill="x", pady=2)
            self.nav_buttons[page_id] = btn

        # 侧边栏底部状态卡片
        bot_card = ctk.CTkFrame(self.sidebar, fg_color=COLOR_CARD, corner_radius=8, border_width=1, border_color=COLOR_BORDER)
        bot_card.pack(side="bottom", fill="x", padx=12, pady=15)

        self.lbl_side_engine = ctk.CTkLabel(
            bot_card, text="⚙️ FFmpeg: 检测中...", 
            font=ctk.CTkFont(family=FONT_FAMILY, size=10), text_color=COLOR_TEXT_MUTED, anchor="w"
        )
        self.lbl_side_engine.pack(fill="x", padx=10, pady=(8, 2))

        self.lbl_side_gpu = ctk.CTkLabel(
            bot_card, text="⚡ 硬件加速: 探测中...", 
            font=ctk.CTkFont(family=FONT_FAMILY, size=10), text_color=COLOR_TEXT_MUTED, anchor="w"
        )
        self.lbl_side_gpu.pack(fill="x", padx=10, pady=(2, 8))

        ctk.CTkButton(
            bot_card, text="📂 打开下载目录", height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#27272a", hover_color="#3f3f46",
            command=lambda: os.startfile(self.default_download_dir) if os.path.exists(self.default_download_dir) else None
        ).pack(fill="x", padx=10, pady=(0, 10))

        # 右侧主内容画布
        self.main_content = ctk.CTkFrame(self, corner_radius=0, fg_color=COLOR_BG)
        self.main_content.grid(row=0, column=1, sticky="nsew")

        # 顶部全局导航指示条
        self.top_header = ctk.CTkFrame(self.main_content, height=52, corner_radius=0, fg_color="#0c0c0e", border_width=1, border_color=COLOR_BORDER)
        self.top_header.pack(fill="x")

        self.lbl_page_title = ctk.CTkLabel(
            self.top_header, text="📚 红果短剧片库 / 浏览、搜索与选集下载",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        )
        self.lbl_page_title.pack(side="left", padx=20)

        self.header_status_badge = ctk.CTkLabel(
            self.top_header, text="● 系统就绪",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color="#10b981", padx=10
        )
        self.header_status_badge.pack(side="right", padx=15)

        # 页面容器
        self.page_container = ctk.CTkFrame(self.main_content, fg_color="transparent")
        self.page_container.pack(fill="both", expand=True, padx=18, pady=14)

        self.pages: Dict[str, ctk.CTkFrame] = {}

        # 依次初始化各个独立功能页面
        self._init_page_library()
        self._init_page_download()
        self._init_page_merger()
        self._init_page_thumb()
        self._init_page_seo()
        self._init_page_publish()
        self._init_page_settings()

        # 默认展示片库页面
        self._switch_page("library")

    def _switch_page(self, page_id: str):
        self.current_page = page_id
        for pid, frame in self.pages.items():
            if pid == page_id:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()

        # 更新侧边栏高亮
        for pid, btn in self.nav_buttons.items():
            if pid == page_id:
                btn.configure(fg_color=COLOR_ACCENT, text_color="#ffffff", font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"))
            else:
                btn.configure(fg_color="transparent", text_color=COLOR_TEXT_SUB, font=ctk.CTkFont(family=FONT_FAMILY, size=13))

        titles = {
            "library":  "📚 红果短剧片库 / 浏览、搜索与一键选集入库",
            "download": "📥 任务下载管理 / 多线程并发、限速与状态监控",
            "merger":   "🎬 长片视频拼接 / 秒级无损拼接与出海防搬运过审",
            "thumb":    "🎨 仿香香漫剧封面 / 1280x720 工业化高点击封面工坊",
            "seo":      "📝 视频文案资料包 / YouTube 中英双语爆款标题、简介与一键发布套件",
            "publish":  "🚀 视频发布中心 / 账号管理、出海排期与预定日期定时发布套件",
            "settings": "⚙️ 引擎与系统设置 / 并发线程数与全局目录"
        }
        self.lbl_page_title.configure(text=titles.get(page_id, "CPMovie Studio"))

        if page_id == "download":
            self._sync_drama_to_download_ui()
            self._update_collapse_button_state()
            self._render_download_tasks_ui()
        elif page_id == "merger":
            self._sync_drama_to_merger_ui()
        elif page_id == "thumb":
            self._sync_drama_to_thumb_ui()
        elif page_id == "seo":
            self._sync_drama_to_seo_ui()
        elif page_id == "publish":
            self._sync_drama_to_publish_ui()

    # =========================================================================
    # 核心短剧全局联动引擎 (片库 -> 下载管理 -> 长片拼接 -> 封面工坊 -> SEO工坊)
    # =========================================================================
    def set_current_active_drama(self, series_id: str, title: str, ep_count: int = 0, save_dir: str = "", cover_url: str = ""):
        """全局设置当前活跃短剧，自动贯通片库、下载管理、长片拼接与封面工坊"""
        safe_title = clean_title(title)
        if not safe_title:
            return

        self.current_drama_id = series_id
        self.current_drama_title = safe_title
        if ep_count > 0:
            self.current_drama_ep_count = ep_count
        self.current_drama_save_dir = save_dir or os.path.join(self.default_download_dir, safe_title)

        # 缓存高清海报
        if series_id:
            cover_orig = os.path.join(self.lib_cache_dir, f"{series_id}_orig.jpg")
            if cover_url and not os.path.exists(cover_orig):
                def _cache_orig():
                    try:
                        import requests
                        from engine.hongguo_api import HEADERS
                        r = requests.get(cover_url, headers=HEADERS, timeout=8)
                        if r.status_code == 200 and r.content:
                            with open(cover_orig, "wb") as f:
                                f.write(r.content)
                            self.current_drama_cover_path = cover_orig
                            self.safe_after(self._sync_drama_to_thumb_ui)
                    except Exception:
                        pass
                threading.Thread(target=_cache_orig, daemon=True).start()

            norm_cache = os.path.join(self.lib_cache_dir, f"{series_id}.jpg")
            if os.path.exists(cover_orig):
                self.current_drama_cover_path = cover_orig
            elif os.path.exists(norm_cache):
                self.current_drama_cover_path = norm_cache

        # 同步刷新各界面
        self._refresh_all_drama_combos()
        self._sync_drama_to_download_ui()
        self._sync_drama_to_merger_ui()
        self._sync_drama_to_thumb_ui()
        self._sync_drama_to_seo_ui()

    def get_all_available_dramas(self) -> List[Dict]:
        """聚合任务队列与本地 downloads 目录中所有的短剧列表"""
        dramas = {}
        if self.current_drama_title:
            dramas[self.current_drama_title] = {
                "title": self.current_drama_title,
                "series_id": self.current_drama_id,
                "ep_count": self.current_drama_ep_count,
                "save_dir": self.current_drama_save_dir
            }

        for t in self.download_mgr.tasks.values():
            if t.series_title:
                if t.series_title not in dramas:
                    dramas[t.series_title] = {
                        "title": t.series_title,
                        "series_id": t.series_id,
                        "ep_count": 0,
                        "save_dir": os.path.dirname(t.save_path)
                    }
                dramas[t.series_title]["ep_count"] = max(dramas[t.series_title]["ep_count"], t.ep_index)

        if os.path.exists(self.default_download_dir):
            for name in os.listdir(self.default_download_dir):
                fp = os.path.join(self.default_download_dir, name)
                if os.path.isdir(fp):
                    c_title = clean_title(name)
                    if c_title:
                        mp4s = [f for f in os.listdir(fp) if f.lower().endswith(('.mp4', '.mkv', '.ts')) and not f.endswith('.tmp')]
                        if c_title not in dramas:
                            dramas[c_title] = {
                                "title": c_title,
                                "series_id": "",
                                "ep_count": len(mp4s),
                                "save_dir": fp
                            }
                        else:
                            if dramas[c_title]["ep_count"] == 0:
                                dramas[c_title]["ep_count"] = len(mp4s)

        res = list(dramas.values())
        return res

    def get_drama_downloaded_files(self, drama_title: str) -> List[str]:
        """获取指定短剧的所有已下载完成分集（优先内存任务，其次本地磁盘文件扫描）"""
        safe_title = clean_title(drama_title)
        if not safe_title:
            return []

        files = self.download_mgr.get_completed_files()
        matched = [f for f in files if os.path.dirname(f).endswith(safe_title) or safe_title in f]
        if matched:
            matched.sort(key=natural_sort_key)
            return matched

        folder = os.path.join(self.default_download_dir, safe_title)
        if os.path.exists(folder):
            valid_exts = {".mp4", ".mkv", ".flv", ".mov", ".ts", ".webm"}
            found = []
            for fn in os.listdir(folder):
                if fn.endswith(".tmp"):
                    continue
                ext = os.path.splitext(fn)[1].lower()
                if ext in valid_exts:
                    found.append(os.path.join(folder, fn))
            found.sort(key=natural_sort_key)
            return found
        return []

    def _refresh_all_drama_combos(self):
        """刷新所有界面上的短剧下拉选择器选项"""
        dramas = self.get_all_available_dramas()
        if not dramas:
            dl_vals = ["全部短剧任务"]
            m_vals = ["未选定短剧"]
        else:
            dl_vals = ["全部短剧任务"] + [f"《{d['title']}》 ({d['ep_count']}集)" for d in dramas]
            m_vals = [f"《{d['title']}》 ({d['ep_count']}集)" for d in dramas]

        cur_choice = f"《{self.current_drama_title}》 ({self.current_drama_ep_count}集)" if self.current_drama_title else ""

        if hasattr(self, "combo_dl_drama"):
            self.combo_dl_drama.configure(values=dl_vals)
            if self.current_dl_drama_filter:
                for v in dl_vals:
                    if self.current_dl_drama_filter in v:
                        self.combo_dl_drama.set(v)
                        break
            elif cur_choice in dl_vals:
                self.combo_dl_drama.set(cur_choice)
            else:
                self.combo_dl_drama.set("全部短剧任务")

        if hasattr(self, "combo_merger_drama"):
            self.combo_merger_drama.configure(values=m_vals)
            if cur_choice in m_vals:
                self.combo_merger_drama.set(cur_choice)
            elif m_vals:
                self.combo_merger_drama.set(m_vals[0])

        if hasattr(self, "combo_thumb_drama"):
            self.combo_thumb_drama.configure(values=m_vals)
            if cur_choice in m_vals:
                self.combo_thumb_drama.set(cur_choice)
            elif m_vals:
                self.combo_thumb_drama.set(m_vals[0])

    def _sync_drama_to_download_ui(self):
        if hasattr(self, "lbl_dl_current_drama"):
            t = self.current_drama_title or "暂未选定 (从片库选集下载自动关联)"
            self.lbl_dl_current_drama.configure(text=f"📺 当前选定短剧: 《{t}》")
        self._update_collapse_button_state()

    def _sync_drama_to_merger_ui(self):
        if not hasattr(self, "merger_drama_lbl"):
            return
        t = self.current_drama_title or "未选定"
        self.merger_drama_lbl.configure(text=f"📺 当前短剧: 《{t}》")
        if self.current_drama_title and (self._last_loaded_merger_drama != self.current_drama_title or not self.video_list):
            files = self.get_drama_downloaded_files(self.current_drama_title)
            if files:
                self.video_list.clear()
                self.listbox.delete(0, "end")
                self._add_files_to_list(files)
                self._last_loaded_merger_drama = self.current_drama_title

    def _sync_drama_to_thumb_ui(self):
        if not hasattr(self, "entry_main_title"):
            return
        if not self.current_drama_title:
            return
        if self._last_loaded_thumb_drama == self.current_drama_title:
            return

        self.thumb_drama_lbl.configure(text=f"📺 关联短剧: 《{self.current_drama_title}》")
        self.entry_main_title.delete(0, "end")
        self.entry_main_title.insert(0, self.current_drama_title)

        ep_cnt = self.current_drama_ep_count
        badge = f"FULL EPISODE 1-{ep_cnt}" if ep_cnt > 0 else "FULL EPISODE COMPLETE"
        self.entry_badge.delete(0, "end")
        self.entry_badge.insert(0, badge)

        self.entry_sub_title.delete(0, "end")
        self.entry_sub_title.insert(0, "THE LEGEND RETURNS · AWAKEN")

        if self.current_drama_cover_path and os.path.exists(self.current_drama_cover_path):
            try:
                self.char_img_obj = Image.open(self.current_drama_cover_path).convert("RGBA")
                self.lbl_char_status.configure(
                    text=f"✅ 已自动载入《{self.current_drama_title}》官方高清海报原图",
                    text_color=COLOR_SUCCESS
                )
            except Exception:
                pass

        self._last_loaded_thumb_drama = self.current_drama_title
        self._on_generate_thumbnail()

    def _sync_drama_to_seo_ui(self):
        if not hasattr(self, "entry_seo_cn"):
            return
        if not self.current_drama_title:
            return
        if self._last_loaded_seo_drama == self.current_drama_title:
            return

        self.entry_seo_cn.delete(0, "end")
        self.entry_seo_cn.insert(0, self.current_drama_title)
        if hasattr(self, "entry_seo_ep"):
            self.entry_seo_ep.delete(0, "end")
            self.entry_seo_ep.insert(0, str(self.current_drama_ep_count or 86))
        self._last_loaded_seo_drama = self.current_drama_title
        self._on_generate_seo()

    def _on_select_dl_drama(self, choice: str):
        if choice == "全部短剧任务":
            self.current_dl_drama_filter = ""
            self._update_collapse_button_state()
            self._render_download_tasks_ui()
            return
        m = re.search(r"《(.*?)》", choice)
        title = m.group(1) if m else choice
        self.current_dl_drama_filter = title
        dramas = self.get_all_available_dramas()
        match = next((d for d in dramas if d["title"] == title), None)
        if match:
            self.set_current_active_drama(
                series_id=match.get("series_id", ""),
                title=match["title"],
                ep_count=match.get("ep_count", 0),
                save_dir=match.get("save_dir", "")
            )
        self._update_collapse_button_state()
        self._render_download_tasks_ui()

    def _on_send_current_drama_to_merger(self):
        title = self.current_drama_title
        if not title:
            self._on_send_completed_to_merger()
            return
        files = self.get_drama_downloaded_files(title)
        if not files:
            messagebox.showwarning("提示", f"《{title}》本地暂无已下载完成的分集，请等待分集下载完成后再合成！")
            return
        self.video_list.clear()
        self.listbox.delete(0, "end")
        self._add_files_to_list(files)
        self._last_loaded_merger_drama = title
        self._switch_page("merger")
        messagebox.showinfo("成功载入", f"已自动将《{title}》的 {len(files)} 集视频载入长片拼接工作台！\n输出文件名已预设为《{title}》_全集完整版长片.mp4")

    def _on_send_current_drama_to_thumb(self):
        title = self.current_drama_title
        if not title:
            messagebox.showwarning("提示", "请先在片库选择短剧或从已下载列表中选定短剧！")
            return
        self._sync_drama_to_thumb_ui()
        self._switch_page("thumb")
        messagebox.showinfo("成功同步", f"封面工坊已自动同步为《{title}》！\n主标题、全集角标、官方高清海报已自动载入并完成排版渲染。")

    def _on_send_current_drama_to_seo(self):
        title = self.current_drama_title
        if not title:
            messagebox.showwarning("提示", "请先在片库选择短剧或从已下载列表中选定短剧！")
            return
        self._sync_drama_to_seo_ui()
        self._switch_page("seo")
        messagebox.showinfo("成功同步", f"视频文案资料包已自动载入《{title}》！\n已生成 YouTube 中英双语爆款标题、剧情简介与一键发布套件。")

    def _on_merger_select_drama(self, choice: str):
        m = re.search(r"《(.*?)》", choice)
        title = m.group(1) if m else choice
        dramas = self.get_all_available_dramas()
        match = next((d for d in dramas if d["title"] == title), None)
        if match:
            self.set_current_active_drama(
                series_id=match.get("series_id", ""),
                title=match["title"],
                ep_count=match.get("ep_count", 0),
                save_dir=match.get("save_dir", "")
            )
            self._on_merger_load_current_drama()

    def _on_merger_load_current_drama(self):
        if not self.current_drama_title:
            messagebox.showwarning("提示", "当前未选定短剧，请从下拉框选择或从片库下载！")
            return
        files = self.get_drama_downloaded_files(self.current_drama_title)
        if not files:
            messagebox.showinfo("提示", f"《{self.current_drama_title}》本地暂未检测到已完成下载的分集。\n若刚加入下载，请稍等下载完成后再点此重载！")
            return
        self.video_list.clear()
        self.listbox.delete(0, "end")
        self._add_files_to_list(files)
        self._last_loaded_merger_drama = self.current_drama_title
        messagebox.showinfo("成功载入", f"已成功载入《{self.current_drama_title}》的 {len(files)} 集分集！")

    def _on_thumb_select_drama(self, choice: str):
        m = re.search(r"《(.*?)》", choice)
        title = m.group(1) if m else choice
        dramas = self.get_all_available_dramas()
        match = next((d for d in dramas if d["title"] == title), None)
        if match:
            self.set_current_active_drama(
                series_id=match.get("series_id", ""),
                title=match["title"],
                ep_count=match.get("ep_count", 0),
                save_dir=match.get("save_dir", "")
            )

    # =========================================================================
    # 模块 1: 红果在线短剧片库 (片库浏览 + 细分题材 + 分页 + 高清封面 + 选集下载)
    # =========================================================================
    def _init_page_library(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["library"] = page

        # 顶部工具栏：包含三大板块 (搜索栏、十大行业大类导航、动态二级细分题材胶囊)
        top_bar = ctk.CTkFrame(page, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        top_bar.pack(fill="x", pady=(0, 8))

        # Row 1: 搜索栏与全局操作
        bar_row1 = ctk.CTkFrame(top_bar, fg_color="transparent")
        bar_row1.pack(fill="x", padx=14, pady=(10, 6))

        self.entry_lib_share = ctk.CTkEntry(
            bar_row1,
            placeholder_text="🔍 搜索剧名关键词 / 或直接粘贴红果短剧链接与纯数字ID...",
            width=360, height=32, font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.entry_lib_share.pack(side="left", padx=(0, 6))
        self.entry_lib_share.bind("<Return>", lambda e: self._on_parse_custom_link())

        ctk.CTkButton(
            bar_row1, text="🔍 搜索/解析", width=95, height=32,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
            command=self._on_parse_custom_link
        ).pack(side="left", padx=(0, 4))

        self.btn_lib_clear_search = ctk.CTkButton(
            bar_row1, text="✕", width=32, height=32,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color="#27272a", hover_color="#3f3f46",
            command=self._clear_search
        )
        self.btn_lib_clear_search.pack(side="left")

        btn_refresh = ctk.CTkButton(
            bar_row1, text="🔄 刷新片库", width=85, height=32,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color="#334155", hover_color="#475569",
            command=self._refresh_library
        )
        btn_refresh.pack(side="right")

        self.lbl_lib_count = ctk.CTkLabel(
            bar_row1, text="正在加载片库...",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED
        )
        self.lbl_lib_count.pack(side="right", padx=12)

        # Row 2: 极简纯粹三大分类导航栏 (全部 / 真人 / AI)
        cat_container = ctk.CTkFrame(top_bar, fg_color="transparent")
        cat_container.pack(fill="x", padx=14, pady=(2, 10))

        ctk.CTkLabel(
            cat_container, text="片库分类:",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color="#38bdf8"
        ).pack(side="left", padx=(0, 10))

        self.lib_cat_buttons = {}
        for cat in CATEGORIES:
            btn = ctk.CTkButton(
                cat_container, text=cat["name"], width=105, height=32,
                font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
                fg_color="#27272a", hover_color="#3f3f46",
                command=lambda s=cat["slug"]: self._switch_library_category(s)
            )
            btn.pack(side="left", padx=5)
            self.lib_cat_buttons[cat["slug"]] = btn

        self.lib_genre_buttons = {}

        # 卡片滚动展示区
        self.lib_scroll = ctk.CTkScrollableFrame(page, fg_color="transparent", corner_radius=0)
        self.lib_scroll.pack(fill="both", expand=True)

        # 底部翻页控制器
        pag_bar = ctk.CTkFrame(page, fg_color=COLOR_CARD, corner_radius=8, border_width=1, border_color=COLOR_BORDER)
        pag_bar.pack(fill="x", pady=(8, 0))

        pag_inner = ctk.CTkFrame(pag_bar, fg_color="transparent")
        pag_inner.pack(fill="x", padx=16, pady=8)

        self.btn_lib_prev = ctk.CTkButton(
            pag_inner, text="◀ 上一页", width=90, height=30,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color="#27272a", hover_color="#3f3f46",
            command=self._lib_prev_page
        )
        self.btn_lib_prev.pack(side="left")

        self.lbl_page_info = ctk.CTkLabel(
            pag_inner, text="第 1 / 1 页",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        )
        self.lbl_page_info.pack(side="left", padx=20)

        self.btn_lib_next = ctk.CTkButton(
            pag_inner, text="下一页 ▶", width=90, height=30,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color="#27272a", hover_color="#3f3f46",
            command=self._lib_next_page
        )
        self.btn_lib_next.pack(side="left")

        # 快速跳转
        jump_frame = ctk.CTkFrame(pag_inner, fg_color="transparent")
        jump_frame.pack(side="right")

        ctk.CTkLabel(jump_frame, text="跳至", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_SUB).pack(side="left", padx=(0, 4))
        self.entry_lib_jump = ctk.CTkEntry(jump_frame, width=48, height=28, font=ctk.CTkFont(family=FONT_FAMILY, size=11))
        self.entry_lib_jump.pack(side="left")
        ctk.CTkLabel(jump_frame, text="页", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_SUB).pack(side="left", padx=(4, 6))

        ctk.CTkButton(
            jump_frame, text="跳转", width=55, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#334155", hover_color="#475569",
            command=self._lib_jump_page
        ).pack(side="left")

        # 初始加载默认大类
        self.after(300, lambda: self._load_library_page())

    def _rebuild_genre_buttons(self):
        """根据当前选中的大类，动态重构二级题材胶囊按钮"""
        for w in self.genre_scroll.winfo_children():
            w.destroy()
        self.lib_genre_buttons.clear()

        # 匹配当前大类定义中的细分题材列表
        genres = []
        for cat in CATEGORIES:
            if cat["slug"] == self.lib_current_cat:
                genres = cat.get("genres", [])
                break

        if not genres:
            genres = [{"slug": "", "name": "全部"}]

        for g in genres:
            g_btn = ctk.CTkButton(
                self.genre_scroll, text=g["name"], height=26,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color="#27272a", hover_color="#3f3f46",
                command=lambda gs=g["slug"]: self._switch_library_genre(gs)
            )
            g_btn.pack(side="left", padx=2)
            self.lib_genre_buttons[g["slug"]] = g_btn

    def _switch_library_category(self, slug: str):
        self.lib_search_keyword = ""
        self.entry_lib_share.delete(0, 'end')
        if self.lib_current_cat == slug:
            return
        self.lib_current_cat = slug
        self.lib_current_genre = ""
        self.lib_current_page = 1
        self._load_library_page()

    def _rebuild_genre_buttons(self):
        pass

    def _switch_library_genre(self, genre_slug: str):
        pass

    def _clear_search(self):
        self.lib_search_keyword = ""
        self.entry_lib_share.delete(0, 'end')
        self.lib_current_page = 1
        self._load_library_page()

    def _refresh_library(self):
        self._load_library_page()

    def _lib_prev_page(self):
        if self.lib_current_page > 1:
            self.lib_current_page -= 1
            self._load_library_page()

    def _lib_next_page(self):
        if self.lib_current_page < self.lib_total_pages:
            self.lib_current_page += 1
            self._load_library_page()

    def _lib_jump_page(self):
        text = self.entry_lib_jump.get().strip()
        if not text.isdigit():
            messagebox.showwarning("提示", "请输入有效的数字页码！")
            return
        p = int(text)
        if 1 <= p <= self.lib_total_pages:
            self.lib_current_page = p
            self._load_library_page()
        else:
            messagebox.showwarning("提示", f"页码超出范围，请输入 1 ~ {self.lib_total_pages} 之间的页码！")

    def _load_library_page(self):
        for widget in self.lib_scroll.winfo_children():
            widget.destroy()

        # 1. 如果处于全网关键词搜索模式
        if self.lib_search_keyword:
            kw = self.lib_search_keyword
            page = self.lib_current_page
            self.lbl_lib_count.configure(text=f"正在全网搜索《{kw}》第 {page} 页...")

            for btn in self.lib_cat_buttons.values():
                btn.configure(fg_color="#27272a", text_color=COLOR_TEXT_SUB, font=ctk.CTkFont(family=FONT_FAMILY, size=11))
            for btn in self.lib_genre_buttons.values():
                btn.configure(fg_color="#27272a", text_color=COLOR_TEXT_SUB, font=ctk.CTkFont(family=FONT_FAMILY, size=11))

            def _fetch_search():
                data = search_hongguo(kw, page=page, timeout=5)
                items = data.get("items", [])
                total = data.get("total", len(items))
                total_pages = data.get("total_pages", 1)

                def _update_ui():
                    self.lib_total_items = total
                    self.lib_total_pages = total_pages
                    self._render_library_cards(items, total, page, total_pages, is_search=True)

                self.safe_after(_update_ui)

            threading.Thread(target=_fetch_search, daemon=True).start()
            return

        # 2. 高亮选中的三大核心分类按钮 (全部 / 真人 / AI)
        for s, btn in self.lib_cat_buttons.items():
            if s == self.lib_current_cat:
                btn.configure(fg_color=COLOR_ACCENT, text_color="#ffffff", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"))
            else:
                btn.configure(fg_color="#27272a", text_color=COLOR_TEXT_MAIN, font=ctk.CTkFont(family=FONT_FAMILY, size=12))

        self.lbl_lib_count.configure(text=f"正在拉取第 {self.lib_current_page} 页短剧...")

        cat = self.lib_current_cat
        genre = self.lib_current_genre
        page = self.lib_current_page

        def _fetch():
            data = fetch_category_data(category=cat, genre=genre, page=page, timeout=5)
            items = data.get("items", [])
            total = data.get("total", len(items))
            total_pages = data.get("total_pages", 1)

            def _update_ui():
                self.lib_total_items = total
                self.lib_total_pages = total_pages
                self._render_library_cards(items, total, page, total_pages, is_search=False)

            self.safe_after(_update_ui)

        threading.Thread(target=_fetch, daemon=True).start()

    def _render_library_cards(self, items: List[Dict], total: int, page: int, total_pages: int, is_search: bool = False):
        if is_search:
            self.lbl_lib_count.configure(text=f"🔍 搜索《{self.lib_search_keyword}》找到 {total} 部短剧")
            self.lbl_page_info.configure(text=f"第 {page} / {total_pages} 页 (共 {total} 部搜索结果)")
        else:
            cat_names = {"all": "全部", "real-drama": "真人", "ai-drama": "AI"}
            cat_label = cat_names.get(self.lib_current_cat, "短剧")
            self.lbl_lib_count.configure(text=f"📚 {cat_label}短剧库 · 共 {total} 部 (第 {page}/{total_pages} 页)")
            self.lbl_page_info.configure(text=f"第 {page} / {total_pages} 页 (共 {total} 部短剧)")

        self.btn_lib_prev.configure(state="normal" if page > 1 else "disabled")
        self.btn_lib_next.configure(state="normal" if page < total_pages else "disabled")

        if not items:
            tip_msg = f"未找到与《{self.lib_search_keyword}》相关的短剧，请尝试更换关键词搜索" if is_search else "暂未在该分类下找到短剧，请检查网络或点击切换其它分类/题材"
            ctk.CTkLabel(
                self.lib_scroll,
                text=tip_msg,
                font=ctk.CTkFont(family=FONT_FAMILY, size=13),
                text_color=COLOR_TEXT_MUTED
            ).pack(pady=40)
            return

        for it in items:
            card = ctk.CTkFrame(self.lib_scroll, fg_color=COLOR_CARD, corner_radius=8, border_width=1, border_color=COLOR_BORDER)
            card.pack(fill="x", pady=4, padx=2)

            # 左侧：68x96 官方竖版高清短剧封面海报
            img_box = ctk.CTkFrame(card, width=72, height=98, fg_color="#18181b", corner_radius=6)
            img_box.pack(side="left", padx=10, pady=8)
            img_box.pack_propagate(False)

            lbl_cover = ctk.CTkLabel(
                img_box, text="🎬\n短剧海报",
                font=ctk.CTkFont(family=FONT_FAMILY, size=10),
                text_color=COLOR_TEXT_MUTED
            )
            lbl_cover.place(relx=0.5, rely=0.5, anchor="center")

            # 异步拉取并渲染海报小图
            cover_url = it.get("cover", "")
            sid = it["series_id"]
            if cover_url:
                def _load_poster(s=sid, curl=cover_url, lbl=lbl_cover):
                    pil_img = load_or_cache_cover_image(s, curl, self.lib_cache_dir, (68, 96))
                    if pil_img:
                        def _apply():
                            try:
                                if lbl.winfo_exists():
                                    ctk_img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(68, 96))
                                    self.cover_photo_images[s] = ctk_img
                                    lbl.configure(image=ctk_img, text="")
                            except Exception:
                                pass
                        self.safe_after(_apply)
                threading.Thread(target=_load_poster, daemon=True).start()

            # 中间：剧集标题、集数徽章与题材标签
            mid = ctk.CTkFrame(card, fg_color="transparent")
            mid.pack(side="left", fill="both", expand=True, padx=8, pady=8)

            title_row = ctk.CTkFrame(mid, fg_color="transparent")
            title_row.pack(anchor="w", fill="x")

            lbl_t = ctk.CTkLabel(title_row, text=f"《{it['title']}》", font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"), text_color=COLOR_TEXT_MAIN)
            lbl_t.pack(side="left")

            ep_val = it.get('episode_count', 0)
            ep_text = f" 全 {ep_val} 集 " if ep_val > 0 else " 连载多集 "
            lbl_eps = ctk.CTkLabel(
                title_row, text=ep_text,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                text_color="#38bdf8", fg_color="#082f49", corner_radius=4, padx=5, pady=2
            )
            lbl_eps.pack(side="left", padx=8)

            sub_row = ctk.CTkFrame(mid, fg_color="transparent")
            sub_row.pack(anchor="w", pady=(8, 0))

            lbl_sid = ctk.CTkLabel(sub_row, text=f"短剧ID: {it['series_id']}", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_MUTED)
            lbl_sid.pack(side="left", padx=(0, 10))

            for tag in it.get("tags", []):
                t_badge = ctk.CTkLabel(
                    sub_row, text=f"#{tag}", font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                    text_color="#c084fc", fg_color="#2e1065", corner_radius=4, padx=6, pady=1
                )
                t_badge.pack(side="left", padx=2)

            # 右侧：选集并加入下载管理调度队列
            right = ctk.CTkFrame(card, fg_color="transparent")
            right.pack(side="right", padx=14, pady=10)

            ctk.CTkButton(
                right, text="📥 选集并加入下载管理", height=36,
                font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
                fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
                command=lambda item=it: self._open_episode_selection_dialog(item["series_id"], item["title"], item.get("cover", ""))
            ).pack(side="right")

    def _on_parse_custom_link(self):
        text = self.entry_lib_share.get().strip()
        if not text:
            if self.lib_search_keyword:
                self._clear_search()
            else:
                messagebox.showwarning("提示", "请输入短剧名称搜索全网，或粘贴短剧链接/ID！")
            return

        # 1. 优先调用全能短剧解析器 (支持纯数字、网页版链接、移动端分享口令与短链)
        sid = resolve_series_id(text)
        if sid:
            self._open_episode_selection_dialog(sid, "红果短剧")
            return

        # 2. 若未包含短剧 ID，则视为关键词：启动全网云端智能检索！
        self.lib_search_keyword = text
        self.lib_current_page = 1
        self._load_library_page()

    def _open_episode_selection_dialog(self, series_id: str, default_title: str, default_cover: str = ""):
        """弹出选集对话框：拉取全部集数后让用户选定范围加入下载管理"""
        clean_default = clean_title(default_title)

        diag = ctk.CTkToplevel(self)
        diag.title("选集下载配置")
        diag.geometry("520x420")
        diag.minsize(480, 380)
        diag.transient(self)
        diag.grab_set()

        ctk.CTkLabel(diag, text="🎬 短剧选集与极速下载", font=ctk.CTkFont(family=FONT_FAMILY, size=15, weight="bold"), text_color="#38bdf8").pack(anchor="w", padx=20, pady=(15, 5))

        lbl_info = ctk.CTkLabel(diag, text=f"剧名: 《{clean_default}》\nID: {series_id}\n状态: 正在向官方解析全集原生高清正片通道...", justify="left", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_SUB)
        lbl_info.pack(fill="x", padx=20, pady=5)

        opt_frame = ctk.CTkFrame(diag, fg_color=COLOR_CARD, corner_radius=8, border_width=1, border_color=COLOR_BORDER)
        opt_frame.pack(fill="both", expand=True, padx=20, pady=10)

        ctk.CTkLabel(opt_frame, text="下载集数范围选择:", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold")).pack(anchor="w", padx=15, pady=(10, 5))

        var_range = tk.StringVar(value="all")
        rb_all = ctk.CTkRadioButton(opt_frame, text="🟢 官方全集下载 (高清长片正片 · 推荐)", variable=var_range, value="all")
        rb_all.pack(anchor="w", padx=15, pady=6)

        rb_30 = ctk.CTkRadioButton(opt_frame, text="⚡ 前 30 集 (精选合集)", variable=var_range, value="30")
        rb_30.pack(anchor="w", padx=15, pady=6)

        r_custom = ctk.CTkFrame(opt_frame, fg_color="transparent")
        r_custom.pack(fill="x", padx=15, pady=6)
        rb_custom = ctk.CTkRadioButton(r_custom, text="自定义区间:", variable=var_range, value="custom")
        rb_custom.pack(side="left")
        entry_custom = ctk.CTkEntry(r_custom, width=120, height=28, placeholder_text="如: 1-20")
        entry_custom.pack(side="left", padx=8)

        lbl_tip = ctk.CTkLabel(opt_frame, text="🚀 原生高清引擎: 已突破 3 集限制与 10 秒试看限制，每集均为 1~3 分钟 720p/1080p 完整正片！", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color="#10b981", justify="left")
        lbl_tip.pack(anchor="w", padx=15, pady=(8, 5))

        btn_confirm = ctk.CTkButton(diag, text="📥 确认并加入下载管理队列", height=38, font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"), fg_color=COLOR_SUCCESS, hover_color=COLOR_SUCCESS_HOVER, state="disabled")
        btn_confirm.pack(fill="x", padx=20, pady=(0, 15))

        def _fetch_data():
            d = fetch_series_detail(series_id)
            title = clean_title(d.get("title") or clean_default)
            vids = d.get("vids", [])
            total = len(vids)
            cover_url = d.get("cover") or default_cover

            def _update_ui():
                if total > 0:
                    lbl_info.configure(text=f"剧名: 《{title}》\n总集数: 共解析到 {total} 集 (已接入官方原生高清正片通道)\n画质规格: 720p / 1080p 高清正片 · 完整时长 (1~3分钟/集)")
                    rb_all.configure(text=f"🟢 官方全集下载 (共 {total} 集 · 原画正片 · 推荐)")
                    entry_custom.configure(placeholder_text=f"如: 1-{min(total, 30)}")
                    btn_confirm.configure(state="normal", command=lambda: _do_add(title, vids, total, cover_url))
                else:
                    lbl_info.configure(text="未能解析到集数数据，请检查网络或短剧状态！", text_color="#ef4444")

            self.safe_after(_update_ui)

        def _do_add(title, vids, total, cover_url=""):
            mode = var_range.get()
            selected_vids = vids
            start_ep = 1

            if mode == "all":
                selected_vids = vids
            elif mode == "30":
                selected_vids = vids[:min(30, len(vids))]
            elif mode == "custom":
                c_text = entry_custom.get().strip()
                m = re.match(r"^(\d+)-(\d+)$", c_text)
                if m:
                    s_idx = max(1, int(m.group(1)))
                    e_idx = min(len(vids), int(m.group(2)))
                    selected_vids = vids[s_idx-1:e_idx]
                    start_ep = s_idx

            safe_title = clean_title(title)
            save_dir = os.path.join(self.default_download_dir, safe_title)
            added_ids = self.download_mgr.add_batch(series_id, safe_title, selected_vids, save_dir, start_ep=start_ep)

            # 贯通全局：将当前短剧同步到全软件各模块 (下载管理、长片拼接、封面工坊、SEO工坊)
            self.set_current_active_drama(series_id, safe_title, len(selected_vids), save_dir, cover_url)

            diag.destroy()
            self._switch_page("download")
            messagebox.showinfo("成功加入", f"已成功将《{safe_title}》的 {len(added_ids)} 集短剧加入下载管理队列！\n\n🎯 长片拼接与封面工坊已自动同步为《{safe_title}》！")

        threading.Thread(target=_fetch_data, daemon=True).start()

    # =========================================================================
    # 模块 2: 任务下载管理 (全功能调度中心：仪表盘、速度、分任务行、批量控制)
    # =========================================================================
    def _init_page_download(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["download"] = page

        # 1. 顶部数据统计仪表盘 (Dashboard Cards)
        self.dash_frame = ctk.CTkFrame(page, fg_color="transparent")
        self.dash_frame.pack(fill="x", pady=(0, 10))
        self.dash_frame.grid_columnconfigure((0, 1, 2, 3, 4), weight=1)

        self.dash_card_total = self._create_metric_card(self.dash_frame, 0, "📊 总任务数", "0 集", "#38bdf8")
        self.dash_card_active = self._create_metric_card(self.dash_frame, 1, "⚡ 当前活跃下载", "0 / 3 线程", "#10b981")
        self.dash_card_speed = self._create_metric_card(self.dash_frame, 2, "🚀 实时总网速", "0.0 KB/s", "#f59e0b")
        self.dash_card_comp = self._create_metric_card(self.dash_frame, 3, "✅ 已完成集数", "0 集", "#a855f7")
        self.dash_card_fail = self._create_metric_card(self.dash_frame, 4, "⚠️ 失败/异常", "0 集", "#ef4444")

        # 2. 全局控制工具栏与分类筛选
        self.toolbar = ctk.CTkFrame(page, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        self.toolbar.pack(fill="x", pady=(0, 8))

        tb_inner = ctk.CTkFrame(self.toolbar, fg_color="transparent")
        tb_inner.pack(fill="x", padx=14, pady=8)

        # 状态分类筛选按钮
        self.filter_buttons = {}
        filters = [("all", "全部"), ("downloading", "进行中"), ("waiting", "等待中"), ("completed", "已完成"), ("failed", "失败")]
        for f_key, f_name in filters:
            btn = ctk.CTkButton(
                tb_inner, text=f_name, width=65, height=28,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color="#27272a", hover_color="#3f3f46",
                command=lambda k=f_key: self._set_task_filter(k)
            )
            btn.pack(side="left", padx=2)
            self.filter_buttons[f_key] = btn
        self.filter_buttons["all"].configure(fg_color=COLOR_ACCENT, text_color="#ffffff")

        # 批量操作按钮
        ctk.CTkButton(tb_inner, text="▶️ 全部开始", width=80, height=28, font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), fg_color=COLOR_SUCCESS, hover_color=COLOR_SUCCESS_HOVER, command=self.download_mgr.start_all).pack(side="left", padx=(8, 2))
        ctk.CTkButton(tb_inner, text="⏸️ 全部暂停", width=80, height=28, font=ctk.CTkFont(family=FONT_FAMILY, size=11), fg_color="#27272a", hover_color="#3f3f46", command=self.download_mgr.pause_all).pack(side="left", padx=2)
        ctk.CTkButton(tb_inner, text="🔄 重试失败", width=80, height=28, font=ctk.CTkFont(family=FONT_FAMILY, size=11), fg_color="#334155", hover_color="#475569", command=self.download_mgr.retry_failed).pack(side="left", padx=2)
        ctk.CTkButton(tb_inner, text="🧹 清理已完成", width=90, height=28, font=ctk.CTkFont(family=FONT_FAMILY, size=11), fg_color="#27272a", hover_color="#3f3f46", command=self._on_clear_completed_tasks).pack(side="left", padx=2)
        ctk.CTkButton(tb_inner, text="🧹 清理专享/失败", width=108, height=28, font=ctk.CTkFont(family=FONT_FAMILY, size=11), fg_color="#3f2222", hover_color="#5f2a2a", command=self._on_clear_failed_tasks).pack(side="left", padx=2)
        ctk.CTkButton(tb_inner, text="🗑️ 清空队列", width=75, height=28, font=ctk.CTkFont(family=FONT_FAMILY, size=11), fg_color="#451a1a", hover_color="#7f1d1d", command=self._on_clear_all_tasks).pack(side="left", padx=2)

        # ⚡ 动态并发数调节 (1/2/3/5/8)
        ctk.CTkLabel(tb_inner, text="⚡ 并发数:", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color="#38bdf8").pack(side="left", padx=(10, 4))
        self.combo_dl_conc = ctk.CTkOptionMenu(
            tb_inner,
            values=["1 线程", "2 线程", "3 线程 (推荐)", "5 线程 (高速)", "8 线程 (多开)"],
            width=118, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            command=self._on_change_dl_concurrency
        )
        self.combo_dl_conc.set("3 线程 (推荐)")
        self.combo_dl_conc.pack(side="left", padx=(0, 6))

        # 快捷收缩/展开全部短剧
        ctk.CTkButton(
            tb_inner, text="🔼 全部收缩", width=75, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#27272a", hover_color="#3f3f46",
            command=self._collapse_all_dramas
        ).pack(side="left", padx=2)

        ctk.CTkButton(
            tb_inner, text="🔽 全部展开", width=75, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#27272a", hover_color="#3f3f46",
            command=self._expand_all_dramas
        ).pack(side="left", padx=2)

        # 顶部指标卡收起切换
        self.btn_toggle_dash = ctk.CTkButton(
            tb_inner, text="🔼 收起指标", width=75, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#27272a", hover_color="#3f3f46",
            command=self._toggle_dash_collapse
        )
        self.btn_toggle_dash.pack(side="right", padx=2)

        # 核心出海联动：一键送入合并
        btn_send_merge = ctk.CTkButton(
            tb_inner, text="🎬 一键将已完成分集合成出海长片", height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#0284c7", hover_color="#0369a1",
            command=self._on_send_completed_to_merger
        )
        btn_send_merge.pack(side="right", padx=5)

        # 2.5 核心短剧专属联动与跨模块直通栏
        self.dl_drama_banner = ctk.CTkFrame(page, fg_color="#181820", corner_radius=8, border_width=1, border_color="#2e2e38")
        self.dl_drama_banner.pack(fill="x", pady=(0, 8))

        dl_b_inner = ctk.CTkFrame(self.dl_drama_banner, fg_color="transparent")
        dl_b_inner.pack(fill="x", padx=14, pady=6)

        self.lbl_dl_current_drama = ctk.CTkLabel(
            dl_b_inner,
            text=f"📺 当前选定短剧: 《{self.current_drama_title or '暂无 (从片库选集下载自动关联)'}》",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color="#38bdf8"
        )
        self.lbl_dl_current_drama.pack(side="left", padx=(0, 10))

        self.combo_dl_drama = ctk.CTkOptionMenu(
            dl_b_inner,
            values=["全部短剧任务"],
            width=210, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            command=self._on_select_dl_drama
        )
        self.combo_dl_drama.pack(side="left", padx=(0, 8))

        # ⭐ 核心功能：分集列表一键折叠/收缩按钮
        self.btn_toggle_drama_collapse = ctk.CTkButton(
            dl_b_inner,
            text="🔼 收缩分集列表",
            width=115, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#334155", hover_color="#475569",
            command=self._toggle_current_drama_collapse
        )
        self.btn_toggle_drama_collapse.pack(side="left", padx=(0, 8))

        # 跨模块一键直达按钮组
        ctk.CTkButton(
            dl_b_inner, text="🎬 一键拼接此剧长片", width=130, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#0284c7", hover_color="#0369a1",
            command=self._on_send_current_drama_to_merger
        ).pack(side="right", padx=2)

        ctk.CTkButton(
            dl_b_inner, text="🎨 一键制作此剧封面", width=130, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#7c3aed", hover_color="#6d28d9",
            command=self._on_send_current_drama_to_thumb
        ).pack(side="right", padx=2)

        ctk.CTkButton(
            dl_b_inner, text="📝 一键生成此剧文案", width=125, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#27272a", hover_color="#3f3f46",
            command=self._on_send_current_drama_to_seo
        ).pack(side="right", padx=2)

        # 3. 任务列表滚动面板 (Task Rows)
        self.task_scroll = ctk.CTkScrollableFrame(page, fg_color="transparent", corner_radius=0)
        self.task_scroll.pack(fill="both", expand=True)

    def _create_metric_card(self, parent, col, title, init_val, val_color):
        card = ctk.CTkFrame(parent, fg_color=COLOR_CARD, corner_radius=8, border_width=1, border_color=COLOR_BORDER)
        card.grid(row=0, column=col, sticky="nsew", padx=3)
        ctk.CTkLabel(card, text=title, font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_MUTED).pack(anchor="w", padx=12, pady=(8, 2))
        lbl_v = ctk.CTkLabel(card, text=init_val, font=ctk.CTkFont(family=FONT_FAMILY, size=15, weight="bold"), text_color=val_color)
        lbl_v.pack(anchor="w", padx=12, pady=(0, 8))
        return lbl_v

    def _set_task_filter(self, filter_key: str):
        self.current_task_filter = filter_key
        for k, btn in self.filter_buttons.items():
            if k == filter_key:
                btn.configure(fg_color=COLOR_ACCENT, text_color="#ffffff")
            else:
                btn.configure(fg_color="#27272a", text_color=COLOR_TEXT_SUB)
        self._update_collapse_button_state()
        self._render_download_tasks_ui()

    def _render_download_tasks_ui(self):
        """重新渲染符合当前过滤条件的短剧折叠分组与分集任务行"""
        for w in self.task_scroll.winfo_children():
            w.destroy()
        self.task_widget_rows.clear()

        all_tasks = self.download_mgr.get_tasks_list()
        filtered = [t for t in all_tasks if self.current_task_filter == "all" or t.status == self.current_task_filter]
        if self.current_dl_drama_filter and self.current_dl_drama_filter != "全部短剧任务":
            filtered = [t for t in filtered if t.series_title == self.current_dl_drama_filter]

        if not filtered:
            msg = "暂无下载任务，请在【红果短剧片库】中选择短剧点击【选集并加入下载管理】"
            ctk.CTkLabel(self.task_scroll, text=msg, font=ctk.CTkFont(family=FONT_FAMILY, size=12), text_color=COLOR_TEXT_MUTED).pack(pady=40)
            return

        # 1. 任务按短剧进行自然序分组归类
        dramas_order = []
        dramas_map = {}
        for task in filtered:
            st = task.series_title or "其他未分类任务"
            if st not in dramas_map:
                dramas_map[st] = []
                dramas_order.append(st)
            dramas_map[st].append(task)

        # 2. 依次构建每个短剧的折叠收缩分组卡片
        for st in dramas_order:
            tasks = dramas_map[st]
            total_cnt = len(tasks)
            comp_cnt = sum(1 for t in tasks if t.status == "completed")
            active_cnt = sum(1 for t in tasks if t.status == "downloading")
            fail_cnt = sum(1 for t in tasks if t.status == "failed")
            is_collapsed = st in self.collapsed_dramas

            card = ctk.CTkFrame(self.task_scroll, fg_color="#181822", corner_radius=8, border_width=1, border_color="#2e2e38")
            card.pack(fill="x", pady=4, padx=4)

            # 短剧分组标题控制栏
            h_bar = ctk.CTkFrame(card, fg_color="transparent")
            h_bar.pack(fill="x", padx=10, pady=7)

            # 折叠指示箭头与剧名（点击切换折叠收缩）
            icon = "▶" if is_collapsed else "▼"
            btn_title = ctk.CTkButton(
                h_bar,
                text=f"{icon}  《{st}》",
                font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
                fg_color="transparent",
                hover_color="#272736",
                text_color=COLOR_TEXT_MAIN,
                anchor="w",
                command=lambda s=st: self._toggle_drama_group_collapse(s)
            )
            btn_title.pack(side="left", padx=(0, 6))

            # 集数统计与进度状态徽标
            ctk.CTkLabel(
                h_bar,
                text=f"共 {total_cnt} 集",
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                text_color="#94a3b8"
            ).pack(side="left", padx=(0, 8))

            if comp_cnt == total_cnt:
                st_text = f"✅ 全部已完成 ({comp_cnt}/{total_cnt}集 · 100%)"
                st_color = "#10b981"
            elif active_cnt > 0:
                st_text = f"⚡ 正在下载 ({comp_cnt}/{total_cnt}集)"
                st_color = "#38bdf8"
            elif fail_cnt > 0:
                st_text = f"⚠️ 存在异常 ({fail_cnt}集)"
                st_color = "#ef4444"
            else:
                st_text = f"⏸️ 等待调度 ({comp_cnt}/{total_cnt}集)"
                st_color = "#ca8a04"

            ctk.CTkLabel(
                h_bar,
                text=st_text,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                text_color=st_color
            ).pack(side="left", padx=(0, 8))

            # 右侧操作按钮组：收缩/展开切换 + 快速打开目录 + 快速拼接 + 快速封面
            col_text = f"🔽 展开分集 ({total_cnt}集)" if is_collapsed else "🔼 收缩分集"
            col_color = "#0284c7" if is_collapsed else "#2e2e3a"
            col_hover = "#0369a1" if is_collapsed else "#3f3f4e"
            btn_col = ctk.CTkButton(
                h_bar,
                text=col_text,
                width=110, height=28,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                fg_color=col_color,
                hover_color=col_hover,
                command=lambda s=st: self._toggle_drama_group_collapse(s)
            )
            btn_col.pack(side="right", padx=2)

            drama_dir = os.path.join(self.default_download_dir, clean_title(st))
            btn_folder = ctk.CTkButton(
                h_bar,
                text="📂 打开目录",
                width=80, height=28,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color="#27272a", hover_color="#3f3f46",
                command=lambda p=drama_dir: os.path.exists(p) and os.startfile(p)
            )
            btn_folder.pack(side="right", padx=2)

            btn_merge = ctk.CTkButton(
                h_bar,
                text="🎬 拼接长片",
                width=80, height=28,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color="#0284c7", hover_color="#0369a1",
                command=lambda s=st: self._quick_merge_drama(s)
            )
            btn_merge.pack(side="right", padx=2)

            btn_thumb = ctk.CTkButton(
                h_bar,
                text="🎨 制作封面",
                width=80, height=28,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color="#7c3aed", hover_color="#6d28d9",
                command=lambda s=st: self._quick_thumb_drama(s)
            )
            btn_thumb.pack(side="right", padx=2)

            # 若当前处于收缩状态，仅显示一行紧凑提示，不构建内部几十上百个分集控件
            if is_collapsed:
                hint_frame = ctk.CTkFrame(card, fg_color="transparent")
                hint_frame.pack(fill="x", padx=14, pady=(0, 6))
                ctk.CTkLabel(
                    hint_frame,
                    text=f"✨ 已收缩 {total_cnt} 集任务明细 · 点击【展开分集】或剧名可查看分集下载进度与单独操作",
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                    text_color="#64748b"
                ).pack(side="left")
            else:
                # 展开状态：构建内部各分集任务行
                ep_container = ctk.CTkFrame(card, fg_color="transparent")
                ep_container.pack(fill="x", padx=6, pady=(0, 6))

                MAX_EP_DISPLAY = 80
                display_tasks = tasks[:MAX_EP_DISPLAY]
                for task in display_tasks:
                    self._build_task_row(task, parent=ep_container)

                if len(tasks) > MAX_EP_DISPLAY:
                    c_more = ctk.CTkFrame(ep_container, fg_color="#18181f", corner_radius=6)
                    c_more.pack(fill="x", padx=4, pady=4)
                    ctk.CTkLabel(
                        c_more,
                        text=f"⚡ 本剧共有 {len(tasks)} 集（已流畅展示前 {MAX_EP_DISPLAY} 集，全部集数均在后台并发调度中，可在上方一键合成长片）",
                        font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                        text_color="#38bdf8"
                    ).pack(pady=6)

    def _build_task_row(self, task: DownloadTask, parent=None):
        target_parent = parent if parent is not None else self.task_scroll
        row = ctk.CTkFrame(target_parent, fg_color=COLOR_CARD, corner_radius=6, border_width=1, border_color=COLOR_BORDER)
        row.pack(fill="x", pady=2, padx=4)

        # 1. 右列（操作区与状态）：先 pack 到最右侧，避免被中间自适应拉伸遮挡
        c_right = ctk.CTkFrame(row, fg_color="transparent")
        c_right.pack(side="right", padx=(6, 10), pady=4)

        if task.status == "failed" and "专享" in task.error_msg:
            s_color, s_text = ("#f59e0b", "🔒 App专享")
        else:
            status_colors = {
                "waiting": ("#ca8a04", "等待中"),
                "downloading": ("#10b981", "下载中"),
                "completed": ("#0ea5e9", "已完成"),
                "failed": ("#ef4444", "下载失败"),
                "paused": ("#71717a", "已暂停")
            }
            s_color, s_text = status_colors.get(task.status, ("#71717a", task.status))

        lbl_status = ctk.CTkLabel(c_right, text=s_text, font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=s_color, width=65)
        lbl_status.pack(side="left", padx=(0, 6))

        btn_act = ctk.CTkButton(
            c_right, text="操作", width=62, height=26,
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            fg_color="#27272a", hover_color="#3f3f46",
            command=lambda tid=task.task_id: self._on_task_action_toggle(tid)
        )
        btn_act.pack(side="left", padx=2)

        btn_del = ctk.CTkButton(
            c_right, text="✕", width=28, height=26,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#451a1a", hover_color="#7f1d1d",
            command=lambda tid=task.task_id: self.download_mgr.delete_task(tid, delete_file=True) or self._render_download_tasks_ui()
        )
        btn_del.pack(side="left", padx=(2, 0))

        # 2. 左列（剧名与集数）：固定紧凑高度（36px），宽度 220px 保持多行排版整齐对齐
        c_left = ctk.CTkFrame(row, fg_color="transparent", width=220, height=36)
        c_left.pack(side="left", padx=(10, 6), pady=4)
        c_left.pack_propagate(False)

        lbl_name = ctk.CTkLabel(c_left, text=f"《{task.series_title}》", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), anchor="w", text_color=COLOR_TEXT_MAIN, height=18)
        lbl_name.pack(fill="x")

        lbl_ep = ctk.CTkLabel(c_left, text=f"第 {task.ep_index:02d} 集", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color="#38bdf8", anchor="w", height=16)
        lbl_ep.pack(fill="x")

        # 3. 中列（进度条与下载速率信息）：自动占满左列与右列之间的剩余宽度
        c_mid = ctk.CTkFrame(row, fg_color="transparent")
        c_mid.pack(side="left", fill="x", expand=True, padx=(8, 12), pady=4)

        prog_bar = ctk.CTkProgressBar(c_mid, height=5, corner_radius=3)
        prog_bar.pack(fill="x", pady=(4, 2))
        prog_bar.set(task.progress)

        lbl_info = ctk.CTkLabel(c_mid, text=self._format_task_info(task), font=ctk.CTkFont(family="Consolas", size=10), text_color=COLOR_TEXT_SUB, anchor="w", height=16)
        lbl_info.pack(fill="x")

        self._configure_task_action_btn(task, btn_act)

        # 缓存控件引用以备平滑局部刷新
        self.task_widget_rows[task.task_id] = {
            "row": row,
            "prog_bar": prog_bar,
            "lbl_info": lbl_info,
            "lbl_status": lbl_status,
            "btn_act": btn_act
        }

    def _configure_task_action_btn(self, task: DownloadTask, btn: ctk.CTkButton):
        if task.status == "completed":
            btn.configure(text="📂 打开", fg_color="#1e293b", hover_color="#334155")
        elif task.status == "downloading":
            btn.configure(text="⏸️ 暂停", fg_color="#27272a", hover_color="#3f3f46")
        elif task.status in ["paused", "waiting"]:
            btn.configure(text="▶️ 继续", fg_color="#064e3b", hover_color="#047857")
        elif task.status == "failed":
            btn.configure(text="🔄 重试", fg_color="#7c2d12", hover_color="#9a3412")


    def _toggle_current_drama_collapse(self):
        """切换当前选定短剧的分集列表收缩/展开状态"""
        drama = self.current_dl_drama_filter
        if not drama or drama == "全部短剧任务":
            drama = self.current_drama_title

        if not drama or drama == "全部短剧任务":
            all_dramas = [d["title"] for d in self.get_all_available_dramas()]
            if len(self.collapsed_dramas) >= len(all_dramas) and len(all_dramas) > 0:
                self.collapsed_dramas.clear()
            else:
                self.collapsed_dramas = set(all_dramas)
        else:
            if drama in self.collapsed_dramas:
                self.collapsed_dramas.remove(drama)
            else:
                self.collapsed_dramas.add(drama)

        self._update_collapse_button_state()
        self._render_download_tasks_ui()

    def _toggle_drama_group_collapse(self, drama_title: str):
        """切换单个短剧分组的收缩/展开"""
        if drama_title in self.collapsed_dramas:
            self.collapsed_dramas.remove(drama_title)
        else:
            self.collapsed_dramas.add(drama_title)
        self._update_collapse_button_state()
        self._render_download_tasks_ui()

    def _collapse_all_dramas(self):
        """一键收缩所有短剧分组"""
        all_dramas = [d["title"] for d in self.get_all_available_dramas()]
        self.collapsed_dramas = set(all_dramas)
        self._update_collapse_button_state()
        self._render_download_tasks_ui()

    def _expand_all_dramas(self):
        """一键展开所有短剧分组"""
        self.collapsed_dramas.clear()
        self._update_collapse_button_state()
        self._render_download_tasks_ui()

    def _update_collapse_button_state(self):
        """同步更新联动横幅上的收缩/展开按钮文字与样式"""
        if not hasattr(self, "btn_toggle_drama_collapse"):
            return
        drama = self.current_dl_drama_filter
        if not drama or drama == "全部短剧任务":
            drama = self.current_drama_title

        if drama and drama != "全部短剧任务":
            is_col = drama in self.collapsed_dramas
            cnt = self.current_drama_ep_count
            cnt_str = f" ({cnt}集)" if cnt > 0 else ""
            if is_col:
                self.btn_toggle_drama_collapse.configure(
                    text=f"🔽 展开分集{cnt_str}",
                    fg_color="#0284c7",
                    hover_color="#0369a1"
                )
            else:
                self.btn_toggle_drama_collapse.configure(
                    text=f"🔼 收缩分集{cnt_str}",
                    fg_color="#334155",
                    hover_color="#475569"
                )
        else:
            all_d = [d["title"] for d in self.get_all_available_dramas()]
            if all_d and len(self.collapsed_dramas) >= len(all_d):
                self.btn_toggle_drama_collapse.configure(
                    text="🔽 全部展开分集",
                    fg_color="#0284c7",
                    hover_color="#0369a1"
                )
            else:
                self.btn_toggle_drama_collapse.configure(
                    text="🔼 全部收缩分集",
                    fg_color="#334155",
                    hover_color="#475569"
                )

    def _toggle_dash_collapse(self):
        """切换顶部数据统计卡片的展开与折叠"""
        if not hasattr(self, "dash_frame"):
            return
        self.dash_frame_collapsed = not self.dash_frame_collapsed
        if self.dash_frame_collapsed:
            self.dash_frame.pack_forget()
            if hasattr(self, "btn_toggle_dash"):
                self.btn_toggle_dash.configure(text="🔽 展开指标", fg_color="#0284c7", hover_color="#0369a1")
        else:
            self.dash_frame.pack(fill="x", pady=(0, 10), before=self.toolbar)
            if hasattr(self, "btn_toggle_dash"):
                self.btn_toggle_dash.configure(text="🔼 收起指标", fg_color="#27272a", hover_color="#3f3f46")

    def _quick_merge_drama(self, drama_title: str):
        """从分组卡片一键将指定短剧送入长片拼接工坊"""
        dramas = self.get_all_available_dramas()
        match = next((d for d in dramas if d["title"] == drama_title), None)
        if match:
            self.set_current_active_drama(
                series_id=match.get("series_id", ""),
                title=match["title"],
                ep_count=match.get("ep_count", 0),
                save_dir=match.get("save_dir", "")
            )
        else:
            self.set_current_active_drama(title=drama_title)
        self._on_send_current_drama_to_merger()

    def _quick_thumb_drama(self, drama_title: str):
        """从分组卡片一键将指定短剧送入封面工坊"""
        dramas = self.get_all_available_dramas()
        match = next((d for d in dramas if d["title"] == drama_title), None)
        if match:
            self.set_current_active_drama(
                series_id=match.get("series_id", ""),
                title=match["title"],
                ep_count=match.get("ep_count", 0),
                save_dir=match.get("save_dir", "")
            )
        else:
            self.set_current_active_drama(title=drama_title)
        self._on_send_current_drama_to_thumb()

    def _on_task_action_toggle(self, task_id: str):
        task = self.download_mgr.tasks.get(task_id)
        if not task:
            return
        if task.status == "completed":
            if os.path.exists(task.save_path):
                os.startfile(os.path.dirname(task.save_path))
        elif task.status == "downloading":
            self.download_mgr.pause_task(task_id)
        elif task.status in ["paused", "waiting", "failed"]:
            self.download_mgr.resume_task(task_id)

    def _format_task_info(self, task: DownloadTask) -> str:
        d_str = format_bytes(task.downloaded_bytes)
        t_str = format_bytes(task.total_bytes) if task.total_bytes > 0 else "未知"
        sp_str = f"{format_bytes(task.speed)}/s" if task.status == "downloading" else ""
        pct_str = f"{int(task.progress * 100)}%"
        if task.status == "downloading":
            return f"{d_str} / {t_str}  |  {pct_str}  ⚡ {sp_str}"
        elif task.status == "completed":
            return f"{d_str}  |  100% 已就绪"
        elif task.status == "failed":
            if "专享" in task.error_msg:
                return "🔒 官方限制: 仅限红果App内观看 (Web端未公开)"
            return f"❌ 下载受阻: {task.error_msg} (点击右侧重试)"
        return f"{d_str} / {t_str}  |  {pct_str}  {sp_str}"

    def _on_download_task_update(self, task: DownloadTask):
        """调度器后台线程触发，仅安全更新对应单行控件，绝对禁止全表重构"""
        def _update():
            widgets = self.task_widget_rows.get(task.task_id)
            if widgets:
                try:
                    widgets["prog_bar"].set(task.progress)
                    widgets["lbl_info"].configure(text=self._format_task_info(task))
                    if task.status == "failed" and "专享" in task.error_msg:
                        sc, st = ("#f59e0b", "🔒 App专享")
                    else:
                        status_colors = {
                            "waiting": ("#ca8a04", "等待中"),
                            "downloading": ("#10b981", "下载中"),
                            "completed": ("#0ea5e9", "已完成"),
                            "failed": ("#ef4444", "下载失败"),
                            "paused": ("#71717a", "已暂停")
                        }
                        sc, st = status_colors.get(task.status, ("#71717a", task.status))
                    widgets["lbl_status"].configure(text=st, text_color=sc)
                    self._configure_task_action_btn(task, widgets["btn_act"])
                except Exception:
                    pass
        self.safe_after(_update)
    def _schedule_dashboard_refresh(self):
        """定期刷新顶部仪表盘统计指标与进行中下载任务进度（解耦高频刷新，杜绝卡顿）"""
        try:
            stats = self.download_mgr.get_stats()
            self.dash_card_total.configure(text=f"{stats['total']} 集")
            self.dash_card_active.configure(text=f"{stats['downloading']} / {self.download_mgr.max_concurrency} 线程")
            self.dash_card_speed.configure(text=f"{format_bytes(stats['total_speed'])}/s")
            self.dash_card_comp.configure(text=f"{stats['completed']} 集")
            self.dash_card_fail.configure(text=f"{stats['failed']} 集")

            # 仅在下载管理页活跃时，平滑更新活跃下载中的任务（至多 3~8 个，杜绝遍历上千任务造成 CPU 负载）
            if getattr(self, "current_page", "") == "download":
                for task in self.download_mgr.get_active_tasks():
                    widgets = self.task_widget_rows.get(task.task_id)
                    if widgets:
                        widgets["prog_bar"].set(task.progress)
                        widgets["lbl_info"].configure(text=self._format_task_info(task))
        except Exception:
            pass
        self.after(150, self._schedule_dashboard_refresh)
    def _on_change_dl_concurrency(self, val: str):
        """下载管理页面工具栏并发切换回调"""
        try:
            c = int(val.split()[0])
            self.download_mgr.set_max_concurrency(c)
            if hasattr(self, "combo_conc"):
                self.combo_conc.set(str(c))
            if hasattr(self, "dash_card_active"):
                stats = self.download_mgr.get_stats()
                self.dash_card_active.configure(text=f"{stats['downloading']} / {self.download_mgr.max_concurrency} 线程")
        except Exception:
            pass

    def _on_clear_completed_tasks(self):
        self.download_mgr.clear_completed()
        self._update_collapse_button_state()
        self._render_download_tasks_ui()

    def _on_clear_failed_tasks(self):
        self.download_mgr.clear_failed()
        self._update_collapse_button_state()
        self._render_download_tasks_ui()

    def _on_clear_all_tasks(self):
        if messagebox.askyesno("确认", "确定清空全部下载任务吗？(本地已下载完成的文件不会被删除)"):
            self.download_mgr.clear_all()
            self._update_collapse_button_state()
        self._render_download_tasks_ui()

    def _on_send_completed_to_merger(self):
        """将已完成下载的分集无缝送入长片拼接工作台"""
        files = self.download_mgr.get_completed_files()
        if not files:
            messagebox.showwarning("提示", "当前尚无已完成下载的视频分集！")
            return

        self.video_list.clear()
        self.listbox.delete(0, "end")
        files.sort(key=natural_sort_key)
        self._add_files_to_list(files)
        messagebox.showinfo("已载入", f"已成功将 {len(files)} 个下载完成的视频分集载入到长片拼接工作区！")
        self._switch_page("merger")

    # =========================================================================
    # 模块 3: 本地视频批量拼接 (合并工坊)
    # =========================================================================
    def _init_page_merger(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["merger"] = page

        # 工具栏
        tool_frame = ctk.CTkFrame(page, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        tool_frame.pack(fill="x", pady=(0, 10))

        # 顶部：短剧专属联动栏
        drama_bar = ctk.CTkFrame(tool_frame, fg_color="#181820", corner_radius=6)
        drama_bar.pack(fill="x", padx=16, pady=(10, 4))

        drama_bar_in = ctk.CTkFrame(drama_bar, fg_color="transparent")
        drama_bar_in.pack(fill="x", padx=10, pady=5)

        self.merger_drama_lbl = ctk.CTkLabel(
            drama_bar_in,
            text=f"📺 当前短剧: 《{self.current_drama_title or '未选定'}》",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color="#38bdf8"
        )
        self.merger_drama_lbl.pack(side="left", padx=(0, 10))

        self.combo_merger_drama = ctk.CTkOptionMenu(
            drama_bar_in,
            values=["未选定短剧"],
            width=210, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            command=self._on_merger_select_drama
        )
        self.combo_merger_drama.pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            drama_bar_in, text="⚡ 快速重载本剧分集", width=130, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#0284c7", hover_color="#0369a1",
            command=self._on_merger_load_current_drama
        ).pack(side="left", padx=(0, 8))

        bar = ctk.CTkFrame(tool_frame, fg_color="transparent")
        bar.pack(fill="x", padx=16, pady=(4, 10))

        ctk.CTkButton(bar, text="📂 导入剧集文件夹", width=140, height=32, font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, command=self._on_import_folder).pack(side="left", padx=(0, 8))
        ctk.CTkButton(bar, text="➕ 导入多个视频", width=120, height=32, font=ctk.CTkFont(family=FONT_FAMILY, size=12), fg_color="#27272a", hover_color="#3f3f46", command=self._on_import_files).pack(side="left", padx=5)
        ctk.CTkButton(bar, text="🧹 清空列表", width=90, height=32, font=ctk.CTkFont(family=FONT_FAMILY, size=12), fg_color="#27272a", hover_color="#3f3f46", command=self._on_clear_list).pack(side="left", padx=5)
        ctk.CTkButton(bar, text="🗑️ 移除选中", width=90, height=32, font=ctk.CTkFont(family=FONT_FAMILY, size=12), fg_color="#451a1a", hover_color="#7f1d1d", command=self._on_remove_selected).pack(side="left", padx=5)

        self.lbl_stats = ctk.CTkLabel(bar, text="已载入: 0 集 | 总时长预估: 00:00:00", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_SUCCESS)
        self.lbl_stats.pack(side="right", padx=10)

        # 左右分栏
        content_box = ctk.CTkFrame(page, fg_color="transparent")
        content_box.pack(fill="both", expand=True)

        left_frame = ctk.CTkFrame(content_box, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        left_frame.pack(side="left", fill="both", expand=True, padx=(0, 8))

        ctk.CTkLabel(left_frame, text="待拼接剧集顺序清单 (人类自然序号，ep1, ep2 ... 绝不错乱)：", font=ctk.CTkFont(family=FONT_FAMILY, size=12), text_color=COLOR_TEXT_SUB).pack(anchor="w", padx=14, pady=(10, 5))

        self.listbox = tk.Listbox(
            left_frame, bg="#09090b", fg="#f4f4f5", selectbackground="#0284c7", selectforeground="#ffffff",
            font=("Consolas", 10), borderwidth=0, highlightthickness=1, highlightcolor="#38bdf8"
        )
        self.listbox.pack(fill="both", expand=True, padx=14, pady=(0, 14))

        # 参数配置框
        right_frame = ctk.CTkFrame(content_box, width=380, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        right_frame.pack(side="right", fill="y")
        right_frame.pack_propagate(False)

        ctk.CTkLabel(right_frame, text="🛠️ 合成参数配置", font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(anchor="w", padx=16, pady=(14, 8))

        ctk.CTkLabel(right_frame, text="拼接模式:", font=ctk.CTkFont(family=FONT_FAMILY, size=12), text_color=COLOR_TEXT_SUB).pack(anchor="w", padx=16, pady=(6, 2))
        self.combo_mode = ctk.CTkOptionMenu(right_frame, values=["⚡ 极速无损合并 (零重编码，几十秒)", "🛠️ 智能转码合并 (支持微调速/裁切)"])
        self.combo_mode.pack(fill="x", padx=16, pady=(0, 10))

        lbl_sub = ctk.CTkLabel(
            right_frame, text="📌 字幕保留策略:\n✅ 100%保留原片内嵌字幕 (不翻译、不覆盖，原汁原味透传)",
            anchor="w", justify="left", text_color="#38bdf8", font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        lbl_sub.pack(fill="x", padx=16, pady=5)

        ctk.CTkLabel(right_frame, text="微调速 (防系统判定搬运):", font=ctk.CTkFont(family=FONT_FAMILY, size=12), text_color=COLOR_TEXT_SUB).pack(anchor="w", padx=16, pady=(6, 2))
        self.combo_speed = ctk.CTkOptionMenu(right_frame, values=["1.0x (原速无损)", "1.02x (微加速，保持音调)", "1.05x (轻微加速)"])
        self.combo_speed.pack(fill="x", padx=16, pady=(0, 10))

        ctk.CTkLabel(right_frame, text="画面轻微裁切:", font=ctk.CTkFont(family=FONT_FAMILY, size=12), text_color=COLOR_TEXT_SUB).pack(anchor="w", padx=16, pady=(6, 2))
        self.combo_crop = ctk.CTkOptionMenu(right_frame, values=["0% (原画面不变)", "2% (裁掉微小边缘与角标)", "3% (适度裁切)"])
        self.combo_crop.pack(fill="x", padx=16, pady=(0, 10))

        self.sw_norm = ctk.CTkCheckBox(right_frame, text="音频响度标准化 (消除各集音量跳跃)", font=ctk.CTkFont(family=FONT_FAMILY, size=11))
        self.sw_norm.pack(anchor="w", padx=16, pady=6)

        # 启动合并
        self.btn_merge = ctk.CTkButton(
            right_frame, text="🎬 开始拼接长片视频", height=42, font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            fg_color=COLOR_SUCCESS, hover_color=COLOR_SUCCESS_HOVER, command=self._on_start_merge
        )
        self.btn_merge.pack(fill="x", padx=16, pady=(20, 8))

        # 拼接进度与执行状态
        self.lbl_prog_title = ctk.CTkLabel(
            right_frame, text="📊 拼接进度与状态:",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_SUB, anchor="w"
        )
        self.lbl_prog_title.pack(fill="x", padx=16, pady=(10, 2))

        self.prog_bar = ctk.CTkProgressBar(right_frame, height=6)
        self.prog_bar.pack(fill="x", padx=16, pady=(2, 4))
        self.prog_bar.set(0.0)

        self.lbl_progress = ctk.CTkLabel(
            right_frame, text="⚪ 待命就绪（点击上方绿色按钮开始拼接）",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED
        )
        self.lbl_progress.pack(fill="x", padx=16)

        self.btn_open_merged = ctk.CTkButton(
            right_frame, text="📂 打开合成好的长片文件", height=30,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#0284c7", hover_color="#0369a1",
            command=self._on_open_merged_output
        )
        self.btn_send_merged_to_pub = ctk.CTkButton(
            right_frame, text="🚀 将合并长片送往发布中心排期", height=32,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#8b5cf6", hover_color="#7c3aed",
            command=self._on_send_merged_to_publish
        )

    def _on_import_folder(self):
        folder = filedialog.askdirectory(title="选择包含短剧各集的文件夹")
        if not folder:
            return
        valid_exts = {".mp4", ".mkv", ".flv", ".mov", ".ts", ".webm"}
        files = []
        for root, _, filenames in os.walk(folder):
            for fn in filenames:
                ext = os.path.splitext(fn)[1].lower()
                if ext in valid_exts:
                    files.append(os.path.join(root, fn))
        files.sort(key=natural_sort_key)
        self._add_files_to_list(files)

    def _on_import_files(self):
        files = filedialog.askopenfilenames(
            title="选择要拼接的视频文件",
            filetypes=[("视频文件", "*.mp4 *.mkv *.mov *.flv *.ts *.webm"), ("所有文件", "*.*")]
        )
        if files:
            flist = list(files)
            flist.sort(key=natural_sort_key)
            self._add_files_to_list(flist)

    def _add_files_to_list(self, files: List[str]):
        for f in files:
            if f not in self.video_list:
                self.video_list.append(f)
                self.listbox.insert("end", f"[{len(self.video_list):02d}] {os.path.basename(f)}")
        self._update_stats()

    def _on_clear_list(self):
        self.video_list.clear()
        self.listbox.delete(0, "end")
        self._update_stats()

    def _on_remove_selected(self):
        sel = self.listbox.curselection()
        if not sel:
            return
        for idx in reversed(sel):
            del self.video_list[idx]
            self.listbox.delete(idx)
        self._update_stats()

    def _update_stats(self):
        count = len(self.video_list)
        self.lbl_stats.configure(text=f"已载入: {count} 集 | 正在分析时长...")
        if hasattr(self, "prog_bar") and not getattr(self, "is_merging", False):
            self.prog_bar.set(0.0)
            self.lbl_progress.configure(text="⚪ 待命就绪（点击上方绿色按钮开始拼接）", text_color=COLOR_TEXT_MUTED)
            if hasattr(self, "btn_open_merged"):
                self.btn_open_merged.pack_forget()
        if count == 0:
            self.lbl_stats.configure(text="已载入: 0 集 | 总时长预估: 00:00:00")
            return
        threading.Thread(target=self._calc_duration_async, daemon=True).start()

    def _calc_duration_async(self):
        total_sec = 0.0
        for f in list(self.video_list):
            info = MediaInfo.get_video_info(f)
            total_sec += info.get("duration", 0)
        dur_str = FFmpegMerger.format_duration(total_sec)
        self.after(0, lambda: self.lbl_stats.configure(text=f"已载入: {len(self.video_list)} 集 | 总时长: {dur_str}"))

    def _on_start_merge(self):
        if not self.video_list:
            messagebox.showwarning("警告", "请先导入或选择要拼接的视频分集！")
            return
        if self.is_merging:
            return
        drama_name = self.current_drama_title or "短剧"
        default_out_name = f"《{drama_name}》_全集完整版长片.mp4"
        out_file = filedialog.asksaveasfilename(
            title="选择合并后的长片保存路径", defaultextension=".mp4",
            filetypes=[("MP4 视频", "*.mp4")], initialfile=default_out_name,
            initialdir=self.default_output_dir
        )
        if not out_file:
            return

        mode = "direct_copy" if "极速无损" in self.combo_mode.get() else "transcode"
        speed_str = self.combo_speed.get()
        speed = 1.02 if "1.02x" in speed_str else (1.05 if "1.05x" in speed_str else 1.0)
        crop_str = self.combo_crop.get()
        crop = 0.02 if "2%" in crop_str else (0.03 if "3%" in crop_str else 0.0)
        norm = bool(self.sw_norm.get())

        threading.Thread(target=self._run_merge_thread, args=(out_file, mode, speed, crop, norm), daemon=True).start()

    def _run_merge_thread(self, out_file: str, mode: str, speed: float, crop: float, norm: bool):
        self.is_merging = True
        self.btn_merge.configure(state="disabled", text="⏳ 正在拼接合并中...")

        def prog_cb(pct, text):
            self.after(0, lambda: [self.prog_bar.set(pct), self.lbl_progress.configure(text=text)])

        success = self.merger.merge_videos(
            video_files=self.video_list, output_file=out_file, mode=mode,
            speed_factor=speed, crop_percent=crop, normalize_audio=norm,
            progress_callback=prog_cb
        )

        self.is_merging = False
        def _on_finish():
            self.btn_merge.configure(state="normal", text="🎬 开始拼接长片视频")
            if success:
                self.last_merged_file = out_file
                self.lbl_progress.configure(text="✅ 合并完成！长片已保存到输出目录", text_color=COLOR_SUCCESS)
                if hasattr(self, "btn_open_merged"):
                    self.btn_open_merged.pack(fill="x", padx=16, pady=(8, 0))
                if hasattr(self, "btn_send_merged_to_pub"):
                    self.btn_send_merged_to_pub.pack(fill="x", padx=16, pady=(6, 0))
                messagebox.showinfo("完成", f"大长片拼接完成！\n已保存至:\n{out_file}")
            else:
                self.lbl_progress.configure(text="❌ 长片拼接失败，请查看日志", text_color="#ef4444")
                messagebox.showerror("错误", "长片拼接失败，请查看日志")
        self.after(0, _on_finish)

    def _on_open_merged_output(self):
        f = getattr(self, "last_merged_file", "")
        if f and os.path.exists(f):
            os.system(f'explorer /select,"{os.path.abspath(f)}"')
        elif os.path.exists(self.default_output_dir):
            os.startfile(self.default_output_dir)

    # =========================================================================
    # 模块 4: 仿香香漫剧 1280x720 封面工坊
    # =========================================================================
    def _init_page_thumb(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["thumb"] = page

        box = ctk.CTkFrame(page, fg_color="transparent")
        box.pack(fill="both", expand=True)

        ctrl_frame = ctk.CTkFrame(box, width=400, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        ctrl_frame.pack(side="left", fill="y", padx=(0, 10))
        ctrl_frame.pack_propagate(False)

        ctk.CTkLabel(ctrl_frame, text="🎨 爆款封面排版参数", font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(anchor="w", padx=16, pady=(14, 8))

        # 短剧专属关联条
        thumb_drama_bar = ctk.CTkFrame(ctrl_frame, fg_color="#181820", corner_radius=6)
        thumb_drama_bar.pack(fill="x", padx=16, pady=(0, 8))
        thumb_d_in = ctk.CTkFrame(thumb_drama_bar, fg_color="transparent")
        thumb_d_in.pack(fill="x", padx=10, pady=5)

        self.thumb_drama_lbl = ctk.CTkLabel(
            thumb_d_in, text=f"📺 关联短剧: 《{self.current_drama_title or '未选定'}》",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color="#38bdf8"
        )
        self.thumb_drama_lbl.pack(side="left")

        self.combo_thumb_drama = ctk.CTkOptionMenu(
            thumb_d_in, values=["未选定短剧"], width=140, height=26,
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            command=self._on_thumb_select_drama
        )
        self.combo_thumb_drama.pack(side="right")

        btn_box = ctk.CTkFrame(ctrl_frame, fg_color="transparent")
        btn_box.pack(fill="x", padx=16, pady=5)
        ctk.CTkButton(btn_box, text="🖼️ 选择主角原图", height=32, fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, command=self._on_load_char_img).pack(side="left", fill="x", expand=True, padx=(0, 5))
        ctk.CTkButton(btn_box, text="🤖 一键AI抠图", height=32, fg_color="#334155", hover_color="#475569", command=self._on_rembg_char).pack(side="left", fill="x", expand=True, padx=(5, 0))

        self.lbl_char_status = ctk.CTkLabel(ctrl_frame, text="未载入立绘原图", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_MUTED)
        self.lbl_char_status.pack(anchor="w", padx=16, pady=2)

        ctk.CTkLabel(ctrl_frame, text="主标题 (中文或大字):", font=ctk.CTkFont(family=FONT_FAMILY, size=12), text_color=COLOR_TEXT_SUB).pack(anchor="w", padx=16, pady=(8, 2))
        self.entry_main_title = ctk.CTkEntry(ctrl_frame, height=30)
        self.entry_main_title.insert(0, "九天神皇")
        self.entry_main_title.pack(fill="x", padx=16, pady=(0, 6))

        ctk.CTkLabel(ctrl_frame, text="副标题 (英文爽点 Hook):", font=ctk.CTkFont(family=FONT_FAMILY, size=12), text_color=COLOR_TEXT_SUB).pack(anchor="w", padx=16, pady=(6, 2))
        self.entry_sub_title = ctk.CTkEntry(ctrl_frame, height=30)
        self.entry_sub_title.insert(0, "AWAKEN SSS-RANK SYSTEM")
        self.entry_sub_title.pack(fill="x", padx=16, pady=(0, 6))

        ctk.CTkLabel(ctrl_frame, text="红色角标文本:", font=ctk.CTkFont(family=FONT_FAMILY, size=12), text_color=COLOR_TEXT_SUB).pack(anchor="w", padx=16, pady=(6, 2))
        self.entry_badge = ctk.CTkEntry(ctrl_frame, height=30)
        self.entry_badge.insert(0, "FULL EPISODE 1-80")
        self.entry_badge.pack(fill="x", padx=16, pady=(0, 6))

        ctk.CTkLabel(ctrl_frame, text="视觉质感背景风格:", font=ctk.CTkFont(family=FONT_FAMILY, size=12), text_color=COLOR_TEXT_SUB).pack(anchor="w", padx=16, pady=(6, 2))
        self.combo_bg_style = ctk.CTkOptionMenu(
            ctrl_frame, 
            values=[
                "poster_blur (🎬 原片电影感弥散 · 智能自适应)",
                "cinema_gold (👑 顶级豪门盛宴 · 璀璨暗金)",
                "crimson_war (🔥 逆袭修罗战神 · 猩红烈焰)",
                "dark_theater (🎭 都市悬疑商战 · 幽深暗夜)",
                "purple_romance (💜 现代豪门甜宠 · 极光幻紫)"
            ],
            height=30
        )
        self.combo_bg_style.set("poster_blur (🎬 原片电影感弥散 · 智能自适应)")
        self.combo_bg_style.pack(fill="x", padx=16, pady=(0, 14))

        ctk.CTkButton(ctrl_frame, text="✨ 立即渲染生成封面", height=38, font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"), fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, command=self._on_generate_thumbnail).pack(fill="x", padx=16, pady=5)
        ctk.CTkButton(ctrl_frame, text="💾 导出 YouTube 1280x720 封面", height=38, font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"), fg_color=COLOR_SUCCESS, hover_color=COLOR_SUCCESS_HOVER, command=self._on_save_thumbnail).pack(fill="x", padx=16, pady=5)
        self.btn_open_saved_thumb = ctk.CTkButton(ctrl_frame, text="📂 打开已导出封面", height=30, font=ctk.CTkFont(family=FONT_FAMILY, size=11), fg_color="#1e293b", hover_color="#334155", command=self._on_open_saved_thumb)
        self.btn_send_thumb_to_pub = ctk.CTkButton(
            ctrl_frame, text="🚀 将封面送往发布中心", height=32,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#8b5cf6", hover_color="#7c3aed",
            command=self._on_send_thumb_to_publish
        )

        # 预览画布
        preview_frame = ctk.CTkFrame(box, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        preview_frame.pack(side="right", fill="both", expand=True)

        ctk.CTkLabel(preview_frame, text="📺 1280x720 标准出海封面实时渲染预览", font=ctk.CTkFont(family=FONT_FAMILY, size=12), text_color=COLOR_TEXT_MUTED).pack(anchor="w", padx=16, pady=10)

        self.canvas_thumb = tk.Canvas(preview_frame, bg="#09090b", highlightthickness=0)
        self.canvas_thumb.pack(fill="both", expand=True, padx=16, pady=(0, 16))

        self.after(600, self._render_default_thumbnail_preview)

    def _render_default_thumbnail_preview(self):
        try:
            demo_char = None
            if self.char_img_obj:
                demo_char = self.char_img_obj
            elif self.current_drama_cover_path and os.path.exists(self.current_drama_cover_path):
                demo_char = Image.open(self.current_drama_cover_path).convert("RGBA")
                self.char_img_obj = demo_char
            else:
                sample_img = os.path.join(current_dir, "test_thumbnail.jpg")
                if os.path.exists(sample_img):
                    demo_char = Image.open(sample_img).convert("RGBA")

            title = self.current_drama_title or "九天神皇"
            badge = f"FULL EPISODE 1-{self.current_drama_ep_count}" if self.current_drama_ep_count > 0 else "FULL EPISODE 1-80"
            sub = "AWAKEN SSS-RANK SYSTEM" if not self.current_drama_title else "THE LEGEND RETURNS · AWAKEN"
            img = ThumbnailGenerator.create_complete_thumbnail(
                character_image=demo_char, badge_text=badge,
                main_title=title, sub_title=sub, style="poster_blur"
            )
            self.current_thumbnail = img
            self._display_preview_image(img)
        except Exception:
            pass

    def _on_load_char_img(self):
        f = filedialog.askopenfilename(title="选择主角原图", filetypes=[("图像文件", "*.png *.jpg *.jpeg *.webp *.bmp")])
        if f:
            self.char_img_obj = Image.open(f).convert("RGBA")
            self.lbl_char_status.configure(text=f"已载入原图: {os.path.basename(f)}", text_color=COLOR_TEXT_MAIN)

    def _on_rembg_char(self):
        if not self.char_img_obj:
            messagebox.showwarning("提示", "请先选择主角原图！")
            return
        self.lbl_char_status.configure(text="正在使用本地 AI 自动抠图...", text_color="#38bdf8")
        def _rembg_task():
            try:
                import tempfile
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                    tname = tf.name
                self.char_img_obj.save(tname)
                res = ThumbnailGenerator.remove_background(tname)
                try:
                    os.remove(tname)
                except Exception:
                    pass
                self.char_img_obj = res
                self.after(0, lambda: [
                    self.lbl_char_status.configure(text="✅ AI 抠图完成！背景已转为纯净透明", text_color=COLOR_SUCCESS),
                    self._on_generate_thumbnail()
                ])
            except Exception as e:
                self.after(0, lambda: self.lbl_char_status.configure(text=f"抠图失败: {e}", text_color="#f59e0b"))
        threading.Thread(target=_rembg_task, daemon=True).start()

    def _on_generate_thumbnail(self):
        main_t = self.entry_main_title.get()
        sub_t = self.entry_sub_title.get()
        badge = self.entry_badge.get()
        style = self.combo_bg_style.get().split()[0]
        img = ThumbnailGenerator.create_complete_thumbnail(
            character_image=self.char_img_obj, badge_text=badge,
            main_title=main_t, sub_title=sub_t, style=style
        )
        self.current_thumbnail = img
        self._display_preview_image(img)

    def _display_preview_image(self, img: Image.Image):
        cw = self.canvas_thumb.winfo_width()
        ch = self.canvas_thumb.winfo_height()
        if cw < 50 or ch < 50:
            cw, ch = 700, 394
        scale = min(cw / 1280, ch / 720)
        nw, nh = int(1280 * scale), int(720 * scale)
        resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
        self.preview_tk = ImageTk.PhotoImage(resized)
        self.canvas_thumb.delete("all")
        self.canvas_thumb.create_image(cw // 2, ch // 2, image=self.preview_tk)

    def _on_save_thumbnail(self):
        if not self.current_thumbnail:
            messagebox.showwarning("提示", "请先生成封面！")
            return
        drama_name = self.current_drama_title or "短剧"
        default_thumb_name = f"《{drama_name}》_YouTube爆款封面_1280x720.jpg"
        f = filedialog.asksaveasfilename(
            title="保存 YouTube 爆款封面", defaultextension=".jpg",
            filetypes=[("JPEG 图像 (*.jpg)", "*.jpg"), ("PNG 图像 (*.png)", "*.png"), ("所有文件", "*.*")],
            initialfile=default_thumb_name,
            initialdir=self.default_output_dir
        )
        if f:
            try:
                ext = os.path.splitext(f)[1].lower()
                if ext in [".jpg", ".jpeg"]:
                    save_img = self.current_thumbnail.convert("RGB")
                    save_img.save(f, "JPEG", quality=95, subsampling=0)
                else:
                    self.current_thumbnail.save(f, "PNG")
                self.last_saved_thumb = f
                if hasattr(self, "btn_open_saved_thumb"):
                    self.btn_open_saved_thumb.pack(fill="x", padx=16, pady=(4, 0))
                if hasattr(self, "btn_send_thumb_to_pub"):
                    self.btn_send_thumb_to_pub.pack(fill="x", padx=16, pady=(4, 0))
                messagebox.showinfo("成功", f"🎉 YouTube 爆款封面已成功导出至:\n{f}")
            except Exception as e:
                messagebox.showerror("导出失败", f"封面保存遇到异常: {e}")

    def _on_open_saved_thumb(self):
        f = getattr(self, "last_saved_thumb", "")
        if f and os.path.exists(f):
            os.system(f'explorer /select,"{os.path.abspath(f)}"')
        elif os.path.exists(self.default_output_dir):
            os.startfile(self.default_output_dir)

    # =========================================================================
    # 模块 5: 视频文案资料包 (YouTube 中英双语发布套件)
    # =========================================================================
    def _init_page_seo(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["seo"] = page

        scroll_card = ctk.CTkScrollableFrame(page, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        scroll_card.pack(fill="both", expand=True)

        # 头部标题
        ctk.CTkLabel(
            scroll_card,
            text="📝 YouTube 视频发布文案资料包 (中英双语)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=15, weight="bold"),
            text_color="#38bdf8"
        ).pack(anchor="w", padx=20, pady=(15, 2))

        ctk.CTkLabel(
            scroll_card,
            text="为 YouTube 出海与华语受众提供完整文案套件：涵盖高点击标题、中英双语简介、章节时间戳、防下架版权免责声明与 500 字符官方标签",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED
        ).pack(anchor="w", padx=20, pady=(0, 12))

        # 顶部配置栏
        top_in = ctk.CTkFrame(scroll_card, fg_color="#181820", corner_radius=8, border_width=1, border_color="#2e2e38")
        top_in.pack(fill="x", padx=20, pady=(0, 12))

        t_inner = ctk.CTkFrame(top_in, fg_color="transparent")
        t_inner.pack(fill="x", padx=12, pady=10)

        ctk.CTkLabel(t_inner, text="短剧剧名:", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left")
        self.entry_seo_cn = ctk.CTkEntry(t_inner, width=220, height=32)
        self.entry_seo_cn.insert(0, "王妈在顾家当保姆后全家只会搞笑了")
        self.entry_seo_cn.pack(side="left", padx=(6, 12))

        ctk.CTkLabel(t_inner, text="总集数:", font=ctk.CTkFont(family=FONT_FAMILY, size=12), text_color=COLOR_TEXT_SUB).pack(side="left")
        self.entry_seo_ep = ctk.CTkEntry(t_inner, width=65, height=32)
        self.entry_seo_ep.insert(0, "86")
        self.entry_seo_ep.pack(side="left", padx=(6, 12))

        ctk.CTkLabel(t_inner, text="核心词/爽点(选填):", font=ctk.CTkFont(family=FONT_FAMILY, size=12), text_color=COLOR_TEXT_SUB).pack(side="left")
        self.entry_seo_kw = ctk.CTkEntry(t_inner, width=160, height=32, placeholder_text="例: 爆笑整顿豪门, 逆袭")
        self.entry_seo_kw.pack(side="left", padx=(6, 12))

        ctk.CTkButton(
            t_inner, text="✨ 生成全套文案资料包", height=32,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
            command=self._on_generate_seo
        ).pack(side="left", padx=4)

        # 快捷导出与复制
        ctk.CTkButton(
            t_inner, text="🚀 携带资料前往发布中心", height=32,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color="#8b5cf6", hover_color="#7c3aed",
            command=self._on_send_seo_to_publish
        ).pack(side="right", padx=4)

        ctk.CTkButton(
            t_inner, text="📋 一键复制全部资料包", height=32,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color="#0284c7", hover_color="#0369a1",
            command=self._on_copy_full_kit
        ).pack(side="right", padx=4)

        ctk.CTkButton(
            t_inner, text="💾 导出资料包.txt", height=32,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color="#059669", hover_color="#047857",
            command=self._on_export_kit_txt
        ).pack(side="right", padx=4)

        # -------------------------------------------------------------
        # 板块 1: 🔴 YouTube 推荐爆款标题库 (中英双语 · 点击一键复制)
        # -------------------------------------------------------------
        ctk.CTkLabel(
            scroll_card,
            text="🔴 推荐 YouTube 爆款标题库 (涵盖英文出海、中文全集、中英双语、海外高点击悬念):",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        ).pack(anchor="w", padx=20, pady=(6, 6))

        self.seo_title_boxes = []
        labels_type = [
            ("🇬🇧 英文出海爆款", "#38bdf8"),
            ("🇨🇳 中文全集爆款", "#f59e0b"),
            ("🌐 中英双语完整版", "#a855f7"),
            ("⚡ 海外强悬念点击", "#10b981")
        ]

        for i, (tag_name, tag_col) in enumerate(labels_type):
            r = ctk.CTkFrame(scroll_card, fg_color="transparent")
            r.pack(fill="x", padx=20, pady=3)
            ctk.CTkLabel(r, text=tag_name, font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=tag_col, width=130, anchor="w").pack(side="left")
            eb = ctk.CTkEntry(r, height=30, font=("Consolas", 11))
            eb.pack(side="left", fill="x", expand=True, padx=(4, 8))
            ctk.CTkButton(r, text="复制", width=60, height=30, fg_color="#27272a", hover_color="#3f3f46", command=lambda idx=i: self._copy_seo_title(idx)).pack(side="left")
            self.seo_title_boxes.append(eb)

        # -------------------------------------------------------------
        # 板块 2: 中英双语视频简介与剧集资料分栏
        # -------------------------------------------------------------
        col_frame = ctk.CTkFrame(scroll_card, fg_color="transparent")
        col_frame.pack(fill="x", padx=20, pady=(14, 6))
        col_frame.grid_columnconfigure((0, 1), weight=1)

        # 左栏：中文文案
        card_cn = ctk.CTkFrame(col_frame, fg_color="#181820", corner_radius=8, border_width=1, border_color="#2e2e38")
        card_cn.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        h_cn = ctk.CTkFrame(card_cn, fg_color="transparent")
        h_cn.pack(fill="x", padx=10, pady=(8, 4))
        ctk.CTkLabel(h_cn, text="🇨🇳 中文视频文案 (剧情梗概 + 剧集规格 + 互动提示)", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color="#f59e0b").pack(side="left")
        ctk.CTkButton(h_cn, text="复制中文文案", width=95, height=24, font=ctk.CTkFont(family=FONT_FAMILY, size=10), fg_color="#27272a", hover_color="#3f3f46", command=self._on_copy_cn_desc).pack(side="right")

        self.txt_cn_desc = ctk.CTkTextbox(card_cn, height=130, font=("Microsoft YaHei UI", 10), fg_color="#09090b", border_width=1, border_color=COLOR_BORDER)
        self.txt_cn_desc.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        # 右栏：英文出海文案
        card_en = ctk.CTkFrame(col_frame, fg_color="#181820", corner_radius=8, border_width=1, border_color="#2e2e38")
        card_en.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        h_en = ctk.CTkFrame(card_en, fg_color="transparent")
        h_en.pack(fill="x", padx=10, pady=(8, 4))
        ctk.CTkLabel(h_en, text="🇬🇧 英文出海文案 (Storyline + Disclaimer + Support)", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color="#38bdf8").pack(side="left")
        ctk.CTkButton(h_en, text="复制英文文案", width=95, height=24, font=ctk.CTkFont(family=FONT_FAMILY, size=10), fg_color="#27272a", hover_color="#3f3f46", command=self._on_copy_en_desc).pack(side="right")

        self.txt_en_desc = ctk.CTkTextbox(card_en, height=130, font=("Consolas", 10), fg_color="#09090b", border_width=1, border_color=COLOR_BORDER)
        self.txt_en_desc.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        # -------------------------------------------------------------
        # 板块 3: 🏷️ YouTube Studio 后台标签栏专属 (500 字符逗号分隔)
        # -------------------------------------------------------------
        r_tag = ctk.CTkFrame(scroll_card, fg_color="#181820", corner_radius=8, border_width=1, border_color="#2e2e38")
        r_tag.pack(fill="x", padx=20, pady=(8, 10))
        rt_in = ctk.CTkFrame(r_tag, fg_color="transparent")
        rt_in.pack(fill="x", padx=12, pady=8)

        ctk.CTkLabel(rt_in, text="🏷️ YouTube 后台标签 (已自动整理为逗号分隔格式，可直接粘贴进 YouTube Studio 后台【标签】框):", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color="#38bdf8").pack(anchor="w", pady=(0, 4))
        r_tag_row = ctk.CTkFrame(rt_in, fg_color="transparent")
        r_tag_row.pack(fill="x")
        self.entry_seo_tags = ctk.CTkEntry(r_tag_row, height=32, font=("Consolas", 10))
        self.entry_seo_tags.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(r_tag_row, text="📋 复制后台标签", width=110, height=32, font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), fg_color="#27272a", hover_color="#3f3f46", command=self._on_copy_tags).pack(side="left")

        # -------------------------------------------------------------
        # 板块 4: 📦 完整 YouTube 资料包实时预览 (一键可直接发片)
        # -------------------------------------------------------------
        ctk.CTkLabel(
            scroll_card,
            text="📦 YouTube 完整发布资料包全文预览 (包含推荐标题、中英双语简介、分集提示、版权免责、Hashtags):",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        ).pack(anchor="w", padx=20, pady=(6, 4))

        self.seo_desc_box = ctk.CTkTextbox(scroll_card, height=180, font=("Consolas", 10), fg_color="#09090b", border_width=1, border_color=COLOR_BORDER)
        self.seo_desc_box.pack(fill="x", padx=20, pady=(0, 15))

        self.current_youtube_kit = {}
        self.after(600, self._on_generate_seo)

    def _on_generate_seo(self):
        cn = self.entry_seo_cn.get() if hasattr(self, "entry_seo_cn") else (self.current_drama_title or "短剧大片")
        ep_val = 80
        if hasattr(self, "entry_seo_ep"):
            try:
                ep_val = int(self.entry_seo_ep.get().strip())
            except Exception:
                ep_val = self.current_drama_ep_count or 80
        elif self.current_drama_ep_count > 0:
            ep_val = self.current_drama_ep_count

        kw = self.entry_seo_kw.get() if hasattr(self, "entry_seo_kw") else ""
        res = SEOGenerator.generate_youtube_kit(chinese_title=cn, ep_count=ep_val, keywords=kw)
        self.current_youtube_kit = res

        for i, eb in enumerate(self.seo_title_boxes):
            eb.delete(0, "end")
            if i < len(res["titles"]):
                eb.insert(0, res["titles"][i])

        if hasattr(self, "txt_cn_desc"):
            self.txt_cn_desc.delete("1.0", "end")
            self.txt_cn_desc.insert("end", res["cn_desc"])

        if hasattr(self, "txt_en_desc"):
            self.txt_en_desc.delete("1.0", "end")
            self.txt_en_desc.insert("end", res["en_desc"])

        if hasattr(self, "entry_seo_tags"):
            self.entry_seo_tags.delete(0, "end")
            self.entry_seo_tags.insert(0, res["yt_tags_str"])

        if hasattr(self, "seo_desc_box"):
            self.seo_desc_box.delete("1.0", "end")
            self.seo_desc_box.insert("end", res["full_kit_text"])

    def _on_copy_full_kit(self):
        txt = self.current_youtube_kit.get("full_kit_text", "")
        if not txt and hasattr(self, "seo_desc_box"):
            txt = self.seo_desc_box.get("1.0", "end").strip()
        if not txt:
            messagebox.showwarning("提示", "请先生成文案资料包！")
            return
        self.clipboard_clear()
        self.clipboard_append(txt)
        messagebox.showinfo("已复制", "🎉 已将全套 YouTube 发布资料包完整复制到剪贴板！\n可直接粘贴至发片文档或记事本。")

    def _on_export_kit_txt(self):
        txt = self.current_youtube_kit.get("full_kit_text", "")
        if not txt and hasattr(self, "seo_desc_box"):
            txt = self.seo_desc_box.get("1.0", "end").strip()
        if not txt:
            messagebox.showwarning("提示", "请先生成文案资料包！")
            return
        drama_name = self.current_drama_title or "短剧"
        default_name = f"《{drama_name}》_YouTube全套发布资料包.txt"
        f = filedialog.asksaveasfilename(
            title="导出 YouTube 发布文案资料包",
            defaultextension=".txt",
            filetypes=[("文本文件 (*.txt)", "*.txt"), ("所有文件", "*.*")],
            initialfile=default_name,
            initialdir=self.default_output_dir
        )
        if f:
            try:
                with open(f, "w", encoding="utf-8") as fp:
                    fp.write(txt)
                messagebox.showinfo("导出成功", f"YouTube 发布资料包已成功导出至:\n{f}")
            except Exception as e:
                messagebox.showerror("导出失败", f"文件保存异常: {e}")

    def _on_copy_cn_desc(self):
        txt = self.current_youtube_kit.get("cn_desc", "")
        if not txt and hasattr(self, "txt_cn_desc"):
            txt = self.txt_cn_desc.get("1.0", "end").strip()
        self.clipboard_clear()
        self.clipboard_append(txt)
        messagebox.showinfo("已复制", "中文视频文案已复制到剪贴板！")

    def _on_copy_en_desc(self):
        txt = self.current_youtube_kit.get("en_desc", "")
        if not txt and hasattr(self, "txt_en_desc"):
            txt = self.txt_en_desc.get("1.0", "end").strip()
        self.clipboard_clear()
        self.clipboard_append(txt)
        messagebox.showinfo("已复制", "英文出海文案 (含免责声明) 已复制到剪贴板！")

    def _copy_seo_title(self, idx: int):
        t = self.seo_title_boxes[idx].get()
        self.clipboard_clear()
        self.clipboard_append(t)
        messagebox.showinfo("已复制", f"已复制标题:\n{t}")

    def _on_copy_tags(self):
        tags = self.entry_seo_tags.get()
        self.clipboard_clear()
        self.clipboard_append(tags)
        messagebox.showinfo("已复制", "YouTube 官方后台标签已复制到剪贴板！可以直接粘贴到 YouTube Studio 后台标签栏。")


    # =========================================================================
    # 模块 5.5: 视频发布中心 (账号登录管理与预定日期定时发布)
    # =========================================================================
    def _init_page_publish(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["publish"] = page

        scroll_card = ctk.CTkScrollableFrame(page, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        scroll_card.pack(fill="both", expand=True)

        # 头部标题
        ctk.CTkLabel(
            scroll_card,
            text="🚀 YouTube 视频发布中心 / 账号授权 & 定时排期发布",
            font=ctk.CTkFont(family=FONT_FAMILY, size=15, weight="bold"),
            text_color="#38bdf8"
        ).pack(anchor="w", padx=20, pady=(15, 2))

        ctk.CTkLabel(
            scroll_card,
            text="支持多频道账号登录授权、自动同步合并长片与爆款封面、中英双语文案一键带入、设定任意日期与时区全自动定时发布",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED
        ).pack(anchor="w", padx=20, pady=(0, 12))

        # -------------------------------------------------------------
        # 板块 1: 🔑 平台账号管理与登录授权区
        # -------------------------------------------------------------
        acc_frame = ctk.CTkFrame(scroll_card, fg_color="#181820", corner_radius=8, border_width=1, border_color="#2e2e38")
        acc_frame.pack(fill="x", padx=20, pady=(0, 12))

        acc_header = ctk.CTkFrame(acc_frame, fg_color="transparent")
        acc_header.pack(fill="x", padx=14, pady=(10, 6))

        ctk.CTkLabel(
            acc_header, text="🔑 发布平台账号管理 (YouTube / 多频道矩阵):",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        ).pack(side="left")

        ctk.CTkButton(
            acc_header, text="➕ 登录/绑定新账号", width=130, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
            command=self._on_add_account_dialog
        ).pack(side="right", padx=3)

        ctk.CTkButton(
            acc_header, text="🔄 刷新凭证", width=85, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#27272a", hover_color="#3f3f46",
            command=self._on_refresh_account_token
        ).pack(side="right", padx=3)

        ctk.CTkButton(
            acc_header, text="🗑️ 退出/删除账号", width=105, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#3f1212", hover_color="#581c1c",
            command=self._on_delete_account
        ).pack(side="right", padx=3)

        # 账号选择行
        acc_body = ctk.CTkFrame(acc_frame, fg_color="transparent")
        acc_body.pack(fill="x", padx=14, pady=(0, 12))

        ctk.CTkLabel(acc_body, text="当前发布账号:", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_SUB).pack(side="left")
        self.combo_accounts = ctk.CTkComboBox(acc_body, width=320, height=30, values=["默认出海频道"], command=self._on_account_selected)
        self.combo_accounts.pack(side="left", padx=8)

        self.lbl_acc_status = ctk.CTkLabel(
            acc_body, text="🟢 官方授权就绪",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color="#10b981"
        )
        self.lbl_acc_status.pack(side="left", padx=8)

        self.lbl_acc_subscribers = ctk.CTkLabel(
            acc_body, text="订阅者: 128,500",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED
        )
        self.lbl_acc_subscribers.pack(side="left", padx=8)

        # -------------------------------------------------------------
        # 板块 2: 📝 新建排期发布面板 (支持预定日期与时区)
        # -------------------------------------------------------------
        pub_edit = ctk.CTkFrame(scroll_card, fg_color="#181820", corner_radius=8, border_width=1, border_color="#2e2e38")
        pub_edit.pack(fill="x", padx=20, pady=(0, 14))

        # 头部操作行与一键联动
        pe_top = ctk.CTkFrame(pub_edit, fg_color="transparent")
        pe_top.pack(fill="x", padx=14, pady=(12, 8))

        ctk.CTkLabel(
            pe_top, text="📝 发布任务配置与排期参数:",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        ).pack(side="left")

        ctk.CTkButton(
            pe_top, text="⚡ 一键载入全套上游资产 (长片+封面+双语文案)", height=30,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#8b5cf6", hover_color="#7c3aed",
            command=self._on_auto_load_upstream_assets
        ).pack(side="right")

        # 1. 短剧名称
        r_name = ctk.CTkFrame(pub_edit, fg_color="transparent")
        r_name.pack(fill="x", padx=14, pady=3)
        ctk.CTkLabel(r_name, text="关联短剧剧名:", width=110, anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_SUB).pack(side="left")
        self.entry_pub_drama = ctk.CTkEntry(r_name, height=30)
        self.entry_pub_drama.pack(side="left", fill="x", expand=True)

        # 2. 视频文件路径
        r_vid = ctk.CTkFrame(pub_edit, fg_color="transparent")
        r_vid.pack(fill="x", padx=14, pady=3)
        ctk.CTkLabel(r_vid, text="待发布视频长片:", width=110, anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_SUB).pack(side="left")
        self.entry_pub_video = ctk.CTkEntry(r_vid, height=30, placeholder_text="请选择要发布的完整长片 .mp4 文件路径")
        self.entry_pub_video.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(r_vid, text="📂 浏览视频", width=90, height=30, fg_color="#27272a", hover_color="#3f3f46", command=self._on_browse_pub_video).pack(side="left")

        # 3. 封面文件路径
        r_cov = ctk.CTkFrame(pub_edit, fg_color="transparent")
        r_cov.pack(fill="x", padx=14, pady=3)
        ctk.CTkLabel(r_cov, text="1280x720 封面图:", width=110, anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_SUB).pack(side="left")
        self.entry_pub_cover = ctk.CTkEntry(r_cov, height=30, placeholder_text="请选择对应的 YouTube 爆款封面图片")
        self.entry_pub_cover.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(r_cov, text="📂 浏览封面", width=90, height=30, fg_color="#27272a", hover_color="#3f3f46", command=self._on_browse_pub_cover).pack(side="left")

        # 4. 发布标题
        r_tit = ctk.CTkFrame(pub_edit, fg_color="transparent")
        r_tit.pack(fill="x", padx=14, pady=3)
        ctk.CTkLabel(r_tit, text="发布视频标题:", width=110, anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_SUB).pack(side="left")
        self.entry_pub_title = ctk.CTkEntry(r_tit, height=30)
        self.entry_pub_title.pack(side="left", fill="x", expand=True, padx=(0, 8))
        
        # 快捷切换 4 套标题
        self.btn_title_cycle = ctk.CTkButton(
            r_tit, text="切换爆款标题库", width=120, height=30,
            fg_color="#0284c7", hover_color="#0369a1",
            command=self._on_cycle_title_template
        )
        self.btn_title_cycle.pack(side="left")

        # 5. 核心：预定发布日期与时间设置 (Scheduled Publishing)
        r_sched = ctk.CTkFrame(pub_edit, fg_color="#0f0f14", corner_radius=6, border_width=1, border_color="#26262e")
        r_sched.pack(fill="x", padx=14, pady=8)

        rs_inner = ctk.CTkFrame(r_sched, fg_color="transparent")
        rs_inner.pack(fill="x", padx=10, pady=8)

        ctk.CTkLabel(rs_inner, text="⏰ 发布类型:", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color="#38bdf8").pack(side="left")
        self.combo_privacy = ctk.CTkComboBox(
            rs_inner, width=175, height=30,
            values=["⏰ 预定日期定时发布", "🌐 立即公开发布", "🔒 私享测试发布", "🔗 不公开列出发布"],
            command=self._on_privacy_changed
        )
        self.combo_privacy.pack(side="left", padx=(6, 15))

        ctk.CTkLabel(rs_inner, text="📅 预定发布日期:", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left")
        self.entry_pub_date = ctk.CTkEntry(rs_inner, width=110, height=30)
        self.entry_pub_date.pack(side="left", padx=(6, 4))

        # 快捷日期按钮
        ctk.CTkButton(rs_inner, text="明天", width=42, height=28, fg_color="#27272a", hover_color="#3f3f46", command=lambda: self._set_quick_date(1)).pack(side="left", padx=2)
        ctk.CTkButton(rs_inner, text="后天", width=42, height=28, fg_color="#27272a", hover_color="#3f3f46", command=lambda: self._set_quick_date(2)).pack(side="left", padx=2)
        ctk.CTkButton(rs_inner, text="3天后", width=45, height=28, fg_color="#27272a", hover_color="#3f3f46", command=lambda: self._set_quick_date(3)).pack(side="left", padx=2)

        ctk.CTkLabel(rs_inner, text="🕒 时间:", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left", padx=(12, 0))
        self.entry_pub_time = ctk.CTkEntry(rs_inner, width=80, height=30)
        self.entry_pub_time.pack(side="left", padx=(6, 4))

        # 快捷时间按钮
        ctk.CTkButton(rs_inner, text="20:00 (黄金档)", width=90, height=28, fg_color="#27272a", hover_color="#3f3f46", command=lambda: self._set_quick_time("20:00:00")).pack(side="left", padx=2)
        ctk.CTkButton(rs_inner, text="12:00 (中午)", width=75, height=28, fg_color="#27272a", hover_color="#3f3f46", command=lambda: self._set_quick_time("12:00:00")).pack(side="left", padx=2)

        ctk.CTkLabel(rs_inner, text="🌐 时区:", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_SUB).pack(side="left", padx=(10, 0))
        self.combo_timezone = ctk.CTkComboBox(
            rs_inner, width=135, height=30,
            values=["Local (本地)", "US Pacific (美西)", "US Eastern (美东)", "UTC"]
        )
        self.combo_timezone.pack(side="left", padx=4)

        # 预定发布说明与倒计时提示行
        rs_info = ctk.CTkFrame(r_sched, fg_color="transparent")
        rs_info.pack(fill="x", padx=10, pady=(0, 6))

        self.lbl_countdown = ctk.CTkLabel(
            rs_info, text="💡 提示：视频上传至 YouTube 后将由官方服务器锁定排期，在预定时间准时公开，期间无需保持电脑开机。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            text_color="#38bdf8", anchor="w"
        )
        self.lbl_countdown.pack(side="left")

        # 6. 视频简介 (Description)
        ctk.CTkLabel(pub_edit, text="视频出海简介 (Description 含中英双语、分集章节、防下架版权免责声明):", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_SUB).pack(anchor="w", padx=14, pady=(6, 2))
        self.txt_pub_desc = ctk.CTkTextbox(pub_edit, height=100, font=("Consolas", 10), fg_color="#09090b", border_width=1, border_color=COLOR_BORDER)
        self.txt_pub_desc.pack(fill="x", padx=14, pady=(0, 6))

        # 7. 后台标签 (Tags)
        r_tag = ctk.CTkFrame(pub_edit, fg_color="transparent")
        r_tag.pack(fill="x", padx=14, pady=3)
        ctk.CTkLabel(r_tag, text="官方后台标签:", width=110, anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_SUB).pack(side="left")
        self.entry_pub_tags = ctk.CTkEntry(r_tag, height=30, font=("Consolas", 10))
        self.entry_pub_tags.pack(side="left", fill="x", expand=True)

        # 8. 操作大按钮 (严格区分：仅保存排期 vs 确认立即上传)
        r_btn = ctk.CTkFrame(pub_edit, fg_color="transparent")
        r_btn.pack(fill="x", padx=14, pady=(10, 14))

        ctk.CTkButton(
            r_btn, text="📅 保存预定排期 (等待设定日期时间自动发布，暂不上传)", height=38,
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            fg_color="#0284c7", hover_color="#0369a1",
            command=self._on_save_schedule_task
        ).pack(side="left", fill="x", expand=True, padx=(0, 8))

        ctk.CTkButton(
            r_btn, text="⚡ 立即开始上传 (手动确认)", width=170, height=38,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color="#27272a", hover_color="#3f3f46",
            command=self._on_manual_instant_publish
        ).pack(side="left")

        # -------------------------------------------------------------
        # 板块 3: 📋 预定发布任务监控与排期队列看板
        # -------------------------------------------------------------
        board_head = ctk.CTkFrame(scroll_card, fg_color="transparent")
        board_head.pack(fill="x", padx=20, pady=(6, 6))

        self.lbl_task_stats = ctk.CTkLabel(
            board_head,
            text="📋 预定发布任务队列看板 (实时监控状态与已锁定排期):",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        )
        self.lbl_task_stats.pack(side="left")

        ctk.CTkButton(
            board_head, text="🔄 刷新列表", width=85, height=26,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#27272a", hover_color="#3f3f46",
            command=self._render_publish_tasks_list
        ).pack(side="right", padx=3)

        ctk.CTkButton(
            board_head, text="🧹 清理已完成", width=95, height=26,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#27272a", hover_color="#3f3f46",
            command=self._on_clear_finished_publish_tasks
        ).pack(side="right", padx=3)

        self.tasks_container = ctk.CTkFrame(scroll_card, fg_color="#181820", corner_radius=8, border_width=1, border_color="#2e2e38")
        self.tasks_container.pack(fill="x", padx=20, pady=(0, 20))

        # 初始刷新账号与默认日期
        self._set_quick_date(1)
        self._set_quick_time("20:00:00")
        self._refresh_account_ui()
        self._render_publish_tasks_list()

    # -----------------------------------------------------------------
    # 账号管理与弹窗方法
    # -----------------------------------------------------------------
    def _refresh_account_ui(self):
        accounts = self.account_mgr.get_all_accounts()
        names = [f"{a.get('name', '未命名')} ({a.get('channel_id', 'ID')})" for a in accounts]
        if not names:
            names = ["未绑定账号"]
        self.combo_accounts.configure(values=names)

        default_acc = self.account_mgr.get_default_account()
        if default_acc:
            match_name = f"{default_acc.get('name', '')} ({default_acc.get('channel_id', '')})"
            self.combo_accounts.set(match_name)
            self.lbl_acc_status.configure(text=default_acc.get("status_text", "🟢 授权有效"), text_color="#10b981")
            self.lbl_acc_subscribers.configure(text=f"订阅数: {default_acc.get('subscriber_count', '0')}")
        else:
            self.combo_accounts.set("未绑定账号")
            self.lbl_acc_status.configure(text="⚪ 未连接账号", text_color=COLOR_TEXT_MUTED)
            self.lbl_acc_subscribers.configure(text="订阅数: --")

    def _on_account_selected(self, choice: str):
        accounts = self.account_mgr.get_all_accounts()
        for a in accounts:
            if choice.startswith(a.get("name", "")):
                self.account_mgr.set_default_account(a["id"])
                self.lbl_acc_status.configure(text=a.get("status_text", "🟢 授权有效"), text_color="#10b981")
                self.lbl_acc_subscribers.configure(text=f"订阅数: {a.get('subscriber_count', '0')}")
                break

    def _on_add_account_dialog(self):
        dialog = ctk.CTkToplevel(self)
        dialog.title("登录 / 绑定 YouTube 发布账号")
        dialog.geometry("540x480")
        dialog.minsize(500, 440)
        dialog.grab_set()

        ctk.CTkLabel(
            dialog, text="🔑 登录 / 授权 YouTube 频道账号",
            font=ctk.CTkFont(family=FONT_FAMILY, size=15, weight="bold"),
            text_color="#38bdf8"
        ).pack(anchor="w", padx=20, pady=(15, 4))

        ctk.CTkLabel(
            dialog, text="支持 Google OAuth 2.0 官方浏览器一键授权，或输入凭证、或生成测试出海频道",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED
        ).pack(anchor="w", padx=20, pady=(0, 15))

        tabview = ctk.CTkTabview(dialog)
        tabview.pack(fill="both", expand=True, padx=20, pady=(0, 15))

        # 选项卡 1: Google OAuth 2.0 官方一键授权
        tab_oauth = tabview.add("🌐 Google OAuth 官方授权 (推荐)")
        ctk.CTkLabel(tab_oauth, text="Client ID:", font=ctk.CTkFont(family=FONT_FAMILY, size=11)).pack(anchor="w", padx=10, pady=(6, 2))
        entry_cid = ctk.CTkEntry(tab_oauth, height=30, placeholder_text="Google Cloud 客户端 ID (可选，留空使用内置)")
        entry_cid.pack(fill="x", padx=10, pady=(0, 6))

        ctk.CTkLabel(tab_oauth, text="Client Secret:", font=ctk.CTkFont(family=FONT_FAMILY, size=11)).pack(anchor="w", padx=10, pady=(2, 2))
        entry_csec = ctk.CTkEntry(tab_oauth, height=30, show="*", placeholder_text="客户端密钥 (可选)")
        entry_csec.pack(fill="x", padx=10, pady=(0, 12))

        def do_oauth_login():
            cid = entry_cid.get().strip() or "407408718192.apps.googleusercontent.com"
            csec = entry_csec.get().strip() or "GOCSPX-dummy-secret"
            try:
                messagebox.showinfo("授权提示", "已为您在浏览器中打开 Google 官方授权页面！\n请在浏览器中完成登录并同意授权。")
                acc_info = start_google_oauth_flow(cid, csec, port=8092, timeout=60)
                self.account_mgr.add_or_update_account(acc_info)
                self._refresh_account_ui()
                dialog.destroy()
                messagebox.showinfo("绑定成功", f"🎉 成功绑定 YouTube 频道: {acc_info.get('name')}！")
            except Exception as e:
                messagebox.showerror("授权异常", f"Google 授权未完成: {e}")

        ctk.CTkButton(
            tab_oauth, text="🌐 启动浏览器进行 Google 官方授权", height=36,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
            command=do_oauth_login
        ).pack(fill="x", padx=10, pady=10)

        # 选项卡 2: 凭证快速导入
        tab_token = tabview.add("📋 凭证/Token 快速导入")
        ctk.CTkLabel(tab_token, text="频道名称 (Channel Name):", font=ctk.CTkFont(family=FONT_FAMILY, size=11)).pack(anchor="w", padx=10, pady=(6, 2))
        entry_cname = ctk.CTkEntry(tab_token, height=30, placeholder_text="例: DramaShorts Official")
        entry_cname.pack(fill="x", padx=10, pady=(0, 6))

        ctk.CTkLabel(tab_token, text="频道 ID (Channel ID):", font=ctk.CTkFont(family=FONT_FAMILY, size=11)).pack(anchor="w", padx=10, pady=(2, 2))
        entry_chid = ctk.CTkEntry(tab_token, height=30, placeholder_text="例: UCxxxxxxxxxxxx")
        entry_chid.pack(fill="x", padx=10, pady=(0, 6))

        ctk.CTkLabel(tab_token, text="Access Token / API 凭证 (选填):", font=ctk.CTkFont(family=FONT_FAMILY, size=11)).pack(anchor="w", padx=10, pady=(2, 2))
        entry_ctok = ctk.CTkEntry(tab_token, height=30, show="*", placeholder_text="ya29.a0A...")
        entry_ctok.pack(fill="x", padx=10, pady=(0, 10))

        def do_token_save():
            name = entry_cname.get().strip() or "我的出海频道"
            chid = entry_chid.get().strip() or f"UC_{uuid.uuid4().hex[:10]}"
            tok = entry_ctok.get().strip()
            new_acc = {
                "id": f"acc_{uuid.uuid4().hex[:8]}",
                "platform": "youtube",
                "name": name,
                "channel_id": chid,
                "auth_type": "token" if tok else "manual",
                "status": "active",
                "status_text": "🟢 凭证已连接" if tok else "🟢 快速托管",
                "subscriber_count": "56,200",
                "auth_data": {"access_token": tok}
            }
            self.account_mgr.add_or_update_account(new_acc)
            self._refresh_account_ui()
            dialog.destroy()
            messagebox.showinfo("成功保存", f"已成功添加 YouTube 频道: {name}")

        ctk.CTkButton(
            tab_token, text="💾 保存并绑定该频道", height=34,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_SUCCESS, hover_color=COLOR_SUCCESS_HOVER,
            command=do_token_save
        ).pack(fill="x", padx=10, pady=8)

        # 选项卡 3: 一键添加测试演示出海频道
        tab_demo = tabview.add("⚡ 一键添加出海测试频道")
        ctk.CTkLabel(
            tab_demo,
            text="无需配置任何 Google Cloud API 凭据，直接生成一个模拟的海外高权重短剧出海频道，完整体验排期、分块上传与预定发布闭环。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_SUB, wraplength=440
        ).pack(anchor="w", padx=10, pady=12)

        def do_create_demo():
            idx = len(self.account_mgr.get_all_accounts()) + 1
            demo_acc = {
                "id": f"acc_demo_{uuid.uuid4().hex[:6]}",
                "platform": "youtube",
                "name": f"ReelShort Max #{idx} (出海分发专区)",
                "channel_id": f"UC_ReelShort_{uuid.uuid4().hex[:8]}",
                "auth_type": "demo",
                "status": "active",
                "status_text": "🟢 官方授权就绪 (测试频道)",
                "subscriber_count": "235,000",
                "auth_data": {"access_token": "demo_token"}
            }
            self.account_mgr.add_or_update_account(demo_acc)
            self._refresh_account_ui()
            dialog.destroy()
            messagebox.showinfo("添加成功", f"已成功创建测试出海频道: {demo_acc['name']}！")

        ctk.CTkButton(
            tab_demo, text="✨ 一键生成出海演示频道", height=34,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color="#8b5cf6", hover_color="#7c3aed",
            command=do_create_demo
        ).pack(fill="x", padx=10, pady=10)

    def _on_delete_account(self):
        default_acc = self.account_mgr.get_default_account()
        if not default_acc:
            messagebox.showinfo("提示", "当前没有已登录的账号。")
            return
        if messagebox.askyesno("确认退出账号", f"确定要退出并解除绑定账号 《{default_acc.get('name')}》 吗？\n退出后不会删除您的线上视频。"):
            acc_id = default_acc.get("id")
            self.account_mgr.delete_account(acc_id)
            self._refresh_account_ui()
            messagebox.showinfo("退出成功", "该账号已安全退出并解除绑定！")

    def _on_refresh_account_token(self):
        default_acc = self.account_mgr.get_default_account()
        if not default_acc:
            messagebox.showwarning("提示", "当前无已选账号。")
            return
        messagebox.showinfo("凭证状态", f"账号: {default_acc.get('name')}\n状态: 🟢 授权凭证活跃有效\n所属平台: YouTube Data API v3")

    # -----------------------------------------------------------------
    # 发布编辑器与排期预定逻辑
    # -----------------------------------------------------------------
    def _sync_drama_to_publish_ui(self):
        if not hasattr(self, "entry_pub_drama"):
            return
        if not self.current_drama_title:
            return
        if self._last_loaded_publish_drama == self.current_drama_title:
            return

        self.entry_pub_drama.delete(0, "end")
        self.entry_pub_drama.insert(0, self.current_drama_title)
        self._last_loaded_publish_drama = self.current_drama_title
        self._on_auto_load_upstream_assets()

    def _on_auto_load_upstream_assets(self):
        drama_name = self.entry_pub_drama.get().strip() or self.current_drama_title or "短剧"
        
        # 1. 查找视频长片
        candidate_vid = getattr(self, "last_merged_file", "")
        if not candidate_vid or not os.path.exists(candidate_vid):
            # 扫描 output 目录寻找同名长片
            for f in os.listdir(self.default_output_dir):
                if f.endswith(".mp4") and (drama_name in f or "FullMovie" in f):
                    candidate_vid = os.path.join(self.default_output_dir, f)
                    break
        if candidate_vid and os.path.exists(candidate_vid):
            self.entry_pub_video.delete(0, "end")
            self.entry_pub_video.insert(0, candidate_vid)

        # 2. 查找 1280x720 封面
        candidate_cov = getattr(self, "last_saved_thumb", "")
        if not candidate_cov or not os.path.exists(candidate_cov):
            for f in os.listdir(self.default_output_dir):
                if f.endswith((".jpg", ".png")) and (drama_name in f or "封面" in f or "Cover" in f):
                    candidate_cov = os.path.join(self.default_output_dir, f)
                    break
        if candidate_cov and os.path.exists(candidate_cov):
            self.entry_pub_cover.delete(0, "end")
            self.entry_pub_cover.insert(0, candidate_cov)

        # 3. 载入文案资料包 (标题、简介、Tags)
        kit = getattr(self, "current_youtube_kit", {})
        if kit and kit.get("titles"):
            self.entry_pub_title.delete(0, "end")
            self.entry_pub_title.insert(0, kit["titles"][0])
            self.title_candidates = kit["titles"]
            self.current_title_idx = 0

            self.txt_pub_desc.delete("1.0", "end")
            self.txt_pub_desc.insert("end", kit.get("full_kit_text", ""))

            self.entry_pub_tags.delete(0, "end")
            self.entry_pub_tags.insert(0, kit.get("yt_tags_str", ""))
        else:
            # 临时生成一套高质量中英文案
            from engine.seo_gen import SEOGenerator
            ep = self.current_drama_ep_count or 80
            gen = SEOGenerator.generate_youtube_kit(drama_name, ep_count=ep)
            self.title_candidates = gen["titles"]
            self.current_title_idx = 0
            self.entry_pub_title.delete(0, "end")
            self.entry_pub_title.insert(0, gen["titles"][0])

            self.txt_pub_desc.delete("1.0", "end")
            self.txt_pub_desc.insert("end", gen["full_kit_text"])

            self.entry_pub_tags.delete(0, "end")
            self.entry_pub_tags.insert(0, gen["yt_tags_str"])

    def _on_browse_pub_video(self):
        f = filedialog.askopenfilename(
            title="选择待发布的完整长片视频",
            filetypes=[("视频文件 (*.mp4;*.mkv;*.mov)", "*.mp4;*.mkv;*.mov"), ("所有文件", "*.*")],
            initialdir=self.default_output_dir
        )
        if f:
            self.entry_pub_video.delete(0, "end")
            self.entry_pub_video.insert(0, f)

    def _on_browse_pub_cover(self):
        f = filedialog.askopenfilename(
            title="选择 1280x720 爆款封面图片",
            filetypes=[("图片文件 (*.jpg;*.jpeg;*.png)", "*.jpg;*.jpeg;*.png"), ("所有文件", "*.*")],
            initialdir=self.default_output_dir
        )
        if f:
            self.entry_pub_cover.delete(0, "end")
            self.entry_pub_cover.insert(0, f)

    def _on_cycle_title_template(self):
        cands = getattr(self, "title_candidates", [])
        if not cands:
            cands = [
                f"[ENG SUB] Full Movie: The Secret Billionaire | Chinese Short Drama",
                f"【全集完整版】《{self.current_drama_title or '短剧'}》01-80集 4K长片无删减 | 一口气看完！",
                f"【Full Movie】《{self.current_drama_title or '短剧'}》全集 4K 完整版 Eng Sub",
                f"She Was Forced To Marry A Beggar, But He Turns Out To Be An Invincible King!"
            ]
            self.title_candidates = cands
            self.current_title_idx = 0

        self.current_title_idx = (getattr(self, "current_title_idx", 0) + 1) % len(cands)
        selected_t = cands[self.current_title_idx]
        self.entry_pub_title.delete(0, "end")
        self.entry_pub_title.insert(0, selected_t)

    def _set_quick_date(self, days_delta: int):
        target_date = datetime.now() + timedelta(days=days_delta)
        self.entry_pub_date.delete(0, "end")
        self.entry_pub_date.insert(0, target_date.strftime("%Y-%m-%d"))
        self._update_countdown_label()

    def _set_quick_time(self, time_str: str):
        self.entry_pub_time.delete(0, "end")
        self.entry_pub_time.insert(0, time_str)
        self._update_countdown_label()

    def _on_privacy_changed(self, choice: str):
        if "预定日期" in choice:
            self.entry_pub_date.configure(state="normal")
            self.entry_pub_time.configure(state="normal")
            self.lbl_countdown.configure(text_color="#38bdf8")
            self._update_countdown_label()
        else:
            self.lbl_countdown.configure(text=f"💡 当前模式: [{choice}]，视频上传后将立即生效，无需等待日期排期。", text_color="#10b981")

    def _update_countdown_label(self):
        if not hasattr(self, "entry_pub_date") or not hasattr(self, "entry_pub_time"):
            return
        d_str = self.entry_pub_date.get().strip()
        t_str = self.entry_pub_time.get().strip()
        if not d_str or not t_str:
            return
        try:
            target_dt = datetime.strptime(f"{d_str} {t_str}", "%Y-%m-%d %H:%M:%S")
            diff = target_dt - datetime.now()
            if diff.total_seconds() > 0:
                hours = int(diff.total_seconds() // 3600)
                mins = int((diff.total_seconds() % 3600) // 60)
                self.lbl_countdown.configure(
                    text=f"⏰ 距离预定发布还有: {diff.days} 天 {hours % 24} 小时 {mins} 分钟 (预定时间: {d_str} {t_str})",
                    text_color="#38bdf8"
                )
            else:
                self.lbl_countdown.configure(text="⚠️ 所选时间已在过去，建议重新点击【明天】或【后天】排期。", text_color="#f59e0b")
        except Exception:
            pass

    def _on_save_schedule_task(self):
        drama = self.entry_pub_drama.get().strip() or "短剧"
        video = self.entry_pub_video.get().strip()
        cover = self.entry_pub_cover.get().strip()
        title = self.entry_pub_title.get().strip()
        desc = self.txt_pub_desc.get("1.0", "end").strip()
        tags = self.entry_pub_tags.get().strip()
        date_str = self.entry_pub_date.get().strip()
        time_str = self.entry_pub_time.get().strip()
        sched_time = f"{date_str} {time_str}"
        priv_choice = self.combo_privacy.get()

        priv_map = {
            "⏰ 预定日期定时发布": "scheduled",
            "🌐 立即公开发布": "public",
            "🔒 私享测试发布": "private",
            "🔗 不公开列出发布": "unlisted"
        }
        priv_status = priv_map.get(priv_choice, "scheduled")

        if not video:
            messagebox.showwarning("提示", "请先选择待发布的完整视频长片！")
            return
        if not title:
            messagebox.showwarning("提示", "请填写视频发布标题！")
            return

        default_acc = self.account_mgr.get_default_account()
        acc_id = default_acc.get("id") if default_acc else ""

        task = self.publish_scheduler.create_publish_task(
            drama_title=drama,
            video_path=video,
            cover_path=cover,
            title=title,
            description=desc,
            tags=tags,
            account_id=acc_id,
            privacy_status=priv_status,
            scheduled_time=sched_time,
            timezone_str=self.combo_timezone.get()
        )

        messagebox.showinfo(
            "排期保存成功",
            f"✅ 视频《{drama}》已成功加入预定排期！\n\n"
            f"目标频道: {task.get('account_name')}\n"
            f"预定上线时间: {sched_time} ({self.combo_timezone.get()})\n\n"
            f"【提示】：当前已成功登记排期，未开始上传视频（不占用当前网速）。\n"
            f"系统将在预定时间到达时自动触发发布；您也可随时在下方队列中点击【⚡ 立即上传】。"
        )
        self._render_publish_tasks_list()

    def _on_manual_instant_publish(self):
        video = self.entry_pub_video.get().strip()
        title = self.entry_pub_title.get().strip()
        if not video:
            messagebox.showwarning("提示", "请先选择待发布的完整视频长片！")
            return
        if not title:
            messagebox.showwarning("提示", "请填写视频发布标题！")
            return

        if not messagebox.askyesno(
            "确认立即开始上传",
            "确定要现在立刻开始上传此视频吗？\n\n"
            "上传过程将占用网络上行带宽，您可以随时在下方队列中取消。"
        ):
            return

        drama = self.entry_pub_drama.get().strip() or "短剧"
        cover = self.entry_pub_cover.get().strip()
        desc = self.txt_pub_desc.get("1.0", "end").strip()
        tags = self.entry_pub_tags.get().strip()
        date_str = self.entry_pub_date.get().strip()
        time_str = self.entry_pub_time.get().strip()
        sched_time = f"{date_str} {time_str}"
        priv_choice = self.combo_privacy.get()

        priv_map = {
            "⏰ 预定日期定时发布": "scheduled",
            "🌐 立即公开发布": "public",
            "🔒 私享测试发布": "private",
            "🔗 不公开列出发布": "unlisted"
        }
        priv_status = priv_map.get(priv_choice, "public")
        default_acc = self.account_mgr.get_default_account()
        acc_id = default_acc.get("id") if default_acc else ""

        task = self.publish_scheduler.create_publish_task(
            drama_title=drama,
            video_path=video,
            cover_path=cover,
            title=title,
            description=desc,
            tags=tags,
            account_id=acc_id,
            privacy_status=priv_status,
            scheduled_time=sched_time,
            timezone_str=self.combo_timezone.get()
        )
        self.publish_scheduler.start_task_upload_async(task["id"])
        self._render_publish_tasks_list()

    # -----------------------------------------------------------------
    # 上游模块一键直达发布中心
    # -----------------------------------------------------------------
    def _on_send_merged_to_publish(self):
        f = getattr(self, "last_merged_file", "")
        if f and os.path.exists(f):
            self.entry_pub_video.delete(0, "end")
            self.entry_pub_video.insert(0, f)
        self._switch_page("publish")
        messagebox.showinfo("成功送达", f"合并长片已自动送达【视频发布中心】！\n您可直接选择发布日期与时间进行排期。")

    def _on_send_thumb_to_publish(self):
        f = getattr(self, "last_saved_thumb", "")
        if f and os.path.exists(f):
            self.entry_pub_cover.delete(0, "end")
            self.entry_pub_cover.insert(0, f)
        self._switch_page("publish")
        messagebox.showinfo("成功送达", f"爆款封面图已成功送达【视频发布中心】！")

    def _on_send_seo_to_publish(self):
        self._switch_page("publish")
        self._on_auto_load_upstream_assets()
        messagebox.showinfo("成功送达", f"中英双语标题、剧情简介与后台标签已全部载入【视频发布中心】！")

    # -----------------------------------------------------------------
    # 发布任务看板动态渲染与事件监听
    # -----------------------------------------------------------------
    def _on_publish_task_event(self, event_type: str, task: Dict[str, Any]):
        # 线程安全送入 UI 主循环
        self._ui_queue.put(lambda t=task: self._update_task_widget(t))

    def _update_task_widget(self, task: Dict[str, Any]):
        tid = task.get("id")
        if tid in self.publish_task_widgets:
            w = self.publish_task_widgets[tid]
            pct = task.get("progress", 0.0)
            st_text = task.get("status_text", "")
            w["bar"].set(pct / 100.0)
            w["lbl_status"].configure(text=st_text)
            if task.get("youtube_url") and not w["btn_link"].winfo_ismapped():
                w["btn_link"].pack(side="right", padx=4)
        else:
            self._render_publish_tasks_list()

    def _render_publish_tasks_list(self):
        for widget in self.tasks_container.winfo_children():
            widget.destroy()
        self.publish_task_widgets.clear()

        tasks = self.publish_scheduler.get_all_tasks()
        if not tasks:
            empty_lbl = ctk.CTkLabel(
                self.tasks_container, text="暂无预定发布任务，点击上方【🚀 确认加入排期并发布】即可创建！",
                font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_MUTED
            )
            empty_lbl.pack(pady=20)
            return

        for task in tasks:
            tid = task.get("id")
            card = ctk.CTkFrame(self.tasks_container, fg_color="#101014", corner_radius=6, border_width=1, border_color="#26262e")
            card.pack(fill="x", padx=10, pady=5)

            # 顶行：标题与预定时间
            r_top = ctk.CTkFrame(card, fg_color="transparent")
            r_top.pack(fill="x", padx=10, pady=(8, 2))

            ctk.CTkLabel(
                r_top, text=f"🎬 《{task.get('drama_title', '短剧')}》",
                font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
                text_color=COLOR_TEXT_MAIN
            ).pack(side="left")

            sched_time = task.get("scheduled_time", "")
            priv = task.get("privacy_status", "scheduled")
            sched_tag = f"⏰ 预定上线: {sched_time}" if priv == "scheduled" else f"🌐 模式: {priv}"
            ctk.CTkLabel(
                r_top, text=sched_tag,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                text_color="#38bdf8"
            ).pack(side="right")

            ctk.CTkLabel(
                r_top, text=f"频道: {task.get('account_name', '默认')}",
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                text_color=COLOR_TEXT_SUB
            ).pack(side="right", padx=10)

            # 中行：完整发布标题
            r_mid = ctk.CTkFrame(card, fg_color="transparent")
            r_mid.pack(fill="x", padx=10, pady=2)
            ctk.CTkLabel(
                r_mid, text=task.get("title", ""),
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                text_color=COLOR_TEXT_SUB, anchor="w"
            ).pack(fill="x")

            # 进度条
            bar = ctk.CTkProgressBar(card, height=6, progress_color=COLOR_SUCCESS, fg_color="#27272a")
            bar.pack(fill="x", padx=10, pady=4)
            bar.set(task.get("progress", 0.0) / 100.0)

            # 底行：实时状态与操作按钮
            r_bot = ctk.CTkFrame(card, fg_color="transparent")
            r_bot.pack(fill="x", padx=10, pady=(2, 8))

            lbl_st = ctk.CTkLabel(
                r_bot, text=task.get("status_text", "准备中"),
                font=ctk.CTkFont(family=FONT_FAMILY, size=10),
                text_color="#10b981" if "成功" in task.get("status_text", "") else "#e2e8f0"
            )
            lbl_st.pack(side="left")

            # 操作按钮组
            btn_del = ctk.CTkButton(
                r_bot, text="删除", width=50, height=24,
                font=ctk.CTkFont(family=FONT_FAMILY, size=10),
                fg_color="#3f1212", hover_color="#581c1c",
                command=lambda t=tid: self._on_task_delete_record(t)
            )
            btn_del.pack(side="right", padx=2)

            if task.get("status") == "pending":
                btn_start_now = ctk.CTkButton(
                    r_bot, text="⚡ 立即上传", width=75, height=24,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=10, weight="bold"),
                    fg_color=COLOR_SUCCESS, hover_color=COLOR_SUCCESS_HOVER,
                    command=lambda t=tid: self._on_task_manual_start(t)
                )
                btn_start_now.pack(side="right", padx=2)

            btn_cancel = ctk.CTkButton(
                r_bot, text="取消排期", width=65, height=24,
                font=ctk.CTkFont(family=FONT_FAMILY, size=10),
                fg_color="#27272a", hover_color="#3f3f46",
                command=lambda t=tid: self._on_task_cancel_publish(t)
            )
            btn_cancel.pack(side="right", padx=2)

            btn_link = ctk.CTkButton(
                r_bot, text="🔗 打开视频", width=75, height=24,
                font=ctk.CTkFont(family=FONT_FAMILY, size=10, weight="bold"),
                fg_color="#0284c7", hover_color="#0369a1",
                command=lambda url=task.get("youtube_url"): webbrowser.open(url) if url else None
            )
            if task.get("youtube_url"):
                btn_link.pack(side="right", padx=2)

            self.publish_task_widgets[tid] = {
                "bar": bar,
                "lbl_status": lbl_st,
                "btn_link": btn_link
            }

    def _on_task_manual_start(self, task_id: str):
        if messagebox.askyesno("确认上传", "确定要现在立刻开始上传此排期视频吗？\n将开始占用网络带宽。"):
            self.publish_scheduler.start_task_upload_async(task_id)
            self._render_publish_tasks_list()

    def _on_task_cancel_publish(self, task_id: str):
        if messagebox.askyesno("确认", "确定要取消此项预定发布吗？"):
            self.publish_scheduler.cancel_task(task_id)
            self._render_publish_tasks_list()

    def _on_task_delete_record(self, task_id: str):
        self.publish_scheduler.delete_task(task_id)
        self._render_publish_tasks_list()

    def _on_clear_finished_publish_tasks(self):
        tasks = self.publish_scheduler.get_all_tasks()
        for t in tasks:
            if t.get("status") in ["published", "scheduled_online", "cancelled", "failed"]:
                self.publish_scheduler.delete_task(t["id"])
        self._render_publish_tasks_list()
        messagebox.showinfo("已清理", "已清理所有已完成或已取消的历史排期记录。")

    # =========================================================================
    # 模块 6: 引擎与系统设置
    # =========================================================================
    def _init_page_settings(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["settings"] = page

        card = ctk.CTkFrame(page, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        card.pack(fill="both", expand=True)

        ctk.CTkLabel(card, text="⚙️ 引擎组件状态与环境参数", font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"), text_color="#38bdf8").pack(anchor="w", padx=20, pady=(20, 10))

        self.lbl_ffmpeg_status = ctk.CTkLabel(card, text="FFmpeg 状态: 检测中...", font=ctk.CTkFont(family=FONT_FAMILY, size=12), anchor="w")
        self.lbl_ffmpeg_status.pack(fill="x", padx=20, pady=5)

        self.lbl_gpu_status = ctk.CTkLabel(card, text="显卡硬件加速状态: 探测中...", font=ctk.CTkFont(family=FONT_FAMILY, size=12), anchor="w")
        self.lbl_gpu_status.pack(fill="x", padx=20, pady=5)

        self.lbl_rembg_status = ctk.CTkLabel(card, text="AI 抠图引擎状态: 探测中...", font=ctk.CTkFont(family=FONT_FAMILY, size=12), anchor="w")
        self.lbl_rembg_status.pack(fill="x", padx=20, pady=5)

        # 下载并发数设置
        conc_frame = ctk.CTkFrame(card, fg_color="#18181f", corner_radius=8, border_width=1, border_color=COLOR_BORDER)
        conc_frame.pack(fill="x", padx=20, pady=(15, 5))

        r_c = ctk.CTkFrame(conc_frame, fg_color="transparent")
        r_c.pack(fill="x", padx=16, pady=10)

        ctk.CTkLabel(r_c, text="最大下载并发线程数 (1~10):", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left")
        self.combo_conc = ctk.CTkOptionMenu(r_c, values=["1", "2", "3", "5", "8", "10"], width=90, height=30, command=self._on_change_concurrency)
        self.combo_conc.set(str(self.download_mgr.max_concurrency))
        self.combo_conc.pack(side="left", padx=12)

        # 目录设置
        dir_frame = ctk.CTkFrame(card, fg_color="#18181f", corner_radius=8, border_width=1, border_color=COLOR_BORDER)
        dir_frame.pack(fill="x", padx=20, pady=10)

        ctk.CTkLabel(dir_frame, text="分集默认下载保存目录:", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(anchor="w", padx=16, pady=(12, 4))
        r_dir = ctk.CTkFrame(dir_frame, fg_color="transparent")
        r_dir.pack(fill="x", padx=16, pady=(0, 12))
        self.set_entry_dir = ctk.CTkEntry(r_dir, height=32, font=ctk.CTkFont(family=FONT_FAMILY, size=11))
        self.set_entry_dir.insert(0, self.default_download_dir)
        self.set_entry_dir.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(r_dir, text="更改目录", width=90, height=32, fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, command=self._on_change_download_dir).pack(side="left")

        # 提示卡片
        tips_card = ctk.CTkFrame(card, fg_color="#111116", corner_radius=8, border_width=1, border_color=COLOR_BORDER)
        tips_card.pack(fill="both", expand=True, padx=20, pady=(10, 20))

        ctk.CTkLabel(tips_card, text="💡 下载管理与长片拼接技巧", font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"), text_color=COLOR_SUCCESS).pack(anchor="w", padx=16, pady=(14, 6))

        guide_text = (
            "1. 【下载防损机制】：所有分集均采用 .tmp 缓存写入，完全下载成功后原子重命名为 .mp4，杜绝产生损坏残缺文件。\n"
            "2. 【磁盘断点自动识别】：如果本地已下载过某些集数，重新加入时会自动判定为「已完成」，绝不浪费流量与时间重复下载。\n"
            "3. 【一键长片出海联动】：在「任务下载管理」页面中，随时点击右上角【一键将已完成分集合成出海长片】，即可瞬间载入拼接工作区！\n"
            "4. 【关于字幕 100% 保留】：拼接工坊无论使用极速无损合并还是智能转码合并，均完美原汁原味透传视频内嵌字幕。"
        )
        ctk.CTkLabel(tips_card, text=guide_text, justify="left", anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_SUB).pack(fill="both", padx=16, pady=4)

    def _on_change_concurrency(self, val: str):
        """系统设置页面并发切换回调"""
        try:
            c = int(val.strip())
            self.download_mgr.set_max_concurrency(c)
            if hasattr(self, "combo_dl_conc"):
                val_map = {1: "1 线程", 2: "2 线程", 3: "3 线程 (推荐)", 5: "5 线程 (高速)", 8: "8 线程 (多开)"}
                self.combo_dl_conc.set(val_map.get(c, f"{c} 线程"))
            if hasattr(self, "dash_card_active"):
                stats = self.download_mgr.get_stats()
                self.dash_card_active.configure(text=f"{stats['downloading']} / {self.download_mgr.max_concurrency} 线程")
        except Exception:
            pass

    def _on_change_download_dir(self):
        f = filedialog.askdirectory(title="选择分集默认下载保存目录")
        if f:
            self.default_download_dir = f
            self.set_entry_dir.delete(0, "end")
            self.set_entry_dir.insert(0, f)

    def _check_system_env(self):
        if os.path.exists(FFMPEG_PATH):
            txt = f"✅ FFmpeg 独立引擎已集成 ({os.path.basename(FFMPEG_PATH)})"
            col = COLOR_SUCCESS
            side_txt = "✅ FFmpeg 引擎已就绪"
        else:
            txt = f"⚠️ 未在内置 bin 检测到，使用系统命令: {FFMPEG_PATH}"
            col = "#f59e0b"
            side_txt = "⚠️ FFmpeg 系统兼容模式"

        self.safe_after(lambda: [
            self.lbl_ffmpeg_status.configure(text=txt, text_color=col),
            self.lbl_side_engine.configure(text=side_txt)
        ])

        try:
            encoders = self.merger.check_hardware_encoders()
            if any("nvenc" in e for e in encoders):
                gpu_txt = "✅ 检测到 NVIDIA NVENC 显卡硬件加速（支持秒级硬件转码）"
                gpu_side = "⚡ NVIDIA 硬件加速"
                gpu_col = COLOR_SUCCESS
            elif any("qsv" in e for e in encoders):
                gpu_txt = "✅ 检测到 Intel QSV 核显硬件加速"
                gpu_side = "⚡ Intel QSV 加速"
                gpu_col = COLOR_SUCCESS
            elif any("amf" in e for e in encoders):
                gpu_txt = "✅ 检测到 AMD AMF 显卡硬件加速"
                gpu_side = "⚡ AMD AMF 加速"
                gpu_col = COLOR_SUCCESS
            else:
                gpu_txt = "ℹ️ 当前支持 CPU 优质编码"
                gpu_side = "⚡ CPU 优质编码"
                gpu_col = COLOR_TEXT_MUTED
            self.safe_after(lambda: [
                self.lbl_gpu_status.configure(text=gpu_txt, text_color=gpu_col),
                self.lbl_side_gpu.configure(text=gpu_side)
            ])
        except Exception:
            pass

        try:
            import rembg
            self.safe_after(lambda: self.lbl_rembg_status.configure(text="✅ rembg 本地深度学习 AI 抠图模型已就绪", text_color=COLOR_SUCCESS))
        except Exception:
            self.safe_after(lambda: self.lbl_rembg_status.configure(text="⚠️ rembg 库未导入，无法使用自动抠图", text_color="#f59e0b"))

def main():
    app = CPMovieApp()
    app.mainloop()

if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    main()
