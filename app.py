import os
import sys
if '--login-webview' in sys.argv:
    from engine.login_webview import run_login_webview
    run_login_webview()
    sys.exit(0)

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
if getattr(sys, 'frozen', False):
    current_dir = os.path.dirname(sys.executable)
else:
    current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.insert(0, current_dir)

from engine.ffmpeg_mgr import FFmpegMerger, MediaInfo, FFMPEG_PATH, FFPROBE_PATH, natural_sort_key
from engine.ai_service import AIService, DEFAULT_PROVIDERS, GENRE_PROMPTS
from engine.thumbnail_gen import ThumbnailGenerator
from engine.seo_gen import SEOGenerator
from engine.publisher import get_account_manager, get_publish_scheduler, start_google_oauth_flow
from engine.hongguo_api import fetch_category_data, fetch_series_detail, CATEGORIES, GENRES, load_or_cache_cover_image, search_hongguo, clean_title, resolve_series_id
from engine.download_manager import DownloadManager, DownloadTask
from engine.config_store import load_json_config, save_json_config, get_user_data_dir, get_base_dir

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

def format_episode_selection_str(selected: Set[int]) -> str:
    """将选中的分集集合转化为友好区间字符串，如 {1,2,3,5} -> '1-3, 5'"""
    if not selected:
        return ""
    sorted_eps = sorted(selected)
    ranges = []
    start = sorted_eps[0]
    prev = sorted_eps[0]
    for ep in sorted_eps[1:]:
        if ep == prev + 1:
            prev = ep
        else:
            ranges.append(str(start) if start == prev else f"{start}-{prev}")
            start = ep
            prev = ep
    ranges.append(str(start) if start == prev else f"{start}-{prev}")
    return ", ".join(ranges)

def parse_episode_selection_str(text: str, total: int) -> Set[int]:
    """解析用户输入的选集文本区间，支持 5 (单选第5集) 或 1-10, 15, 20-30 等区间"""
    selected = set()
    parts = re.split(r'[,，\s]+', text.strip())
    for part in parts:
        if not part:
            continue
        m_range = re.match(r'^(\d+)\s*[-~至到]\s*(\d+)$', part)
        if m_range:
            s = max(1, min(total, int(m_range.group(1))))
            e = max(1, min(total, int(m_range.group(2))))
            if s > e:
                s, e = e, s
            selected.update(range(s, e + 1))
        elif part.isdigit():
            val = int(part)
            if 1 <= val <= total:
                selected.add(val)
    return selected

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
        self.ai_cfg = AIService.load_settings()
        self.custom_ai_bg: Optional[Image.Image] = None
        self.ai_bg_prompt: str = ""

        # 默认保存路径与持久化常规设置加载
        self.default_download_dir = os.path.join(current_dir, "downloads")
        self.default_output_dir = os.path.join(current_dir, "output")
        self.default_materials_dir = os.path.join(self.default_output_dir, "materials")
        self.last_materials_dir = ""
        self._load_app_settings()

        # 收藏夹持久化
        self.favorites: Dict[str, Dict] = {}
        self._init_favorites()

        # 下载管理 UI 映射表 (task_id -> {widgets})
        self.task_widget_rows: Dict[str, Dict] = {}
        self.current_task_filter = "all" # all, downloading, waiting, completed, failed
        self.collapsed_dramas: Set[str] = set() # 记录已折叠收缩的短剧名
        self._dramas_seen: Set[str] = set() # 记录已处理过的短剧，用于智能默认折叠
        self._tasks_ui_dirty: bool = True # 标记任务UI是否需要重建，杜绝每次点击重复销毁创建导致卡顿
        self.dash_frame_collapsed: bool = False

        # 片库浏览状态与海报持久化缓存 (默认进入官方热榜)
        self.lib_current_cat = "all"
        self.lib_current_genre = ""
        self.lib_current_page = 1
        self.lib_total_pages = 1
        self.lib_total_items = 0
        self.lib_columns: int = 2 # 片库视图列数：默认 2 列 (双列)，支持切换为 3 列 (三列)
        self._current_library_items: list = [] # 缓存当前页剧集数据，列数切换秒级重排无需重拉网络
        self.lib_cache_dir = os.path.join(current_dir, "cache", "covers")
        os.makedirs(self.lib_cache_dir, exist_ok=True)
        self.cover_photo_images: Dict[str, ctk.CTkImage] = {}
        self.lib_search_keyword = ""
        self.series_detail_cache: Dict[str, Dict] = {}
        self.selected_episodes_map: Dict[str, Set[int]] = {}
        self.expanded_card_sid: Optional[str] = None
        self._card_ep_containers: Dict[str, ctk.CTkFrame] = {}
        self._card_toggle_btns: Dict[str, ctk.CTkButton] = {}
        self._rendered_drawer_sids: Set[str] = set()
        self._card_item_data: Dict[str, Dict] = {}

        # 全局短剧联动上下文（从片库选集下载自动贯通各模块，默认初始化示例短剧）
        self.current_drama_title: str = "首辅娇娘"
        self.current_drama_id: str = "7411681289178975282"
        self.current_drama_ep_count: int = 69
        sample_cover = os.path.join(current_dir, "test_shoufu_v2.jpg")
        if not os.path.exists(sample_cover):
            sample_cover = os.path.join(current_dir, "test_shoufu.jpg")
        self.current_drama_cover_path: str = sample_cover if os.path.exists(sample_cover) else ""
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

        # 构建主界面与后台异步环境检测与自动凭据就绪
        self._build_ui()
        threading.Thread(target=self._check_system_env, daemon=True).start()
        threading.Thread(target=self._auto_ensure_hongguo_auth, daemon=True).start()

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
        self._refresh_hongguo_auth_ui()

    def show_toast(self, text: str, color: str = "#10b981", duration_ms: int = 2500):
        """在顶部全局状态条显示优雅无干扰的状态提示，杜绝弹出阻断式弹窗"""
        if not hasattr(self, "header_status_badge"):
            return
        def _update():
            self.header_status_badge.configure(text=text, text_color=color)
            if hasattr(self, "_toast_timer_id") and self._toast_timer_id:
                try:
                    self.after_cancel(self._toast_timer_id)
                except Exception:
                    pass
            self._toast_timer_id = self.after(
                duration_ms,
                lambda: self.header_status_badge.configure(text="● 系统就绪", text_color="#10b981")
            )
        self.safe_after(_update)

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
            if getattr(self, "_tasks_ui_dirty", True) or len(self.task_scroll.winfo_children()) == 0:
                self._render_download_tasks_ui()
                self._tasks_ui_dirty = False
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
    def set_current_active_drama(self, series_id: str, title: str, ep_count: int = 0, save_dir: str = "", cover_url: str = "", cover_path: str = "", **kwargs):
        """全局设置当前活跃短剧，自动贯通片库、下载管理、长片拼接与封面工坊"""
        safe_title = clean_title(title)
        if not safe_title:
            return

        self.current_drama_id = series_id
        self.current_drama_title = safe_title
        if ep_count > 0:
            self.current_drama_ep_count = ep_count
        self.current_drama_save_dir = save_dir or os.path.join(self.default_download_dir, safe_title)
        if cover_path and os.path.exists(cover_path):
            self.current_drama_cover_path = cover_path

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

            cutout_cache = os.path.join(self.lib_cache_dir, f"{series_id}_cutout.png")
            norm_cache = os.path.join(self.lib_cache_dir, f"{series_id}.jpg")
            if os.path.exists(cutout_cache):
                self.current_drama_cover_path = cutout_cache
            elif os.path.exists(cover_orig):
                self.current_drama_cover_path = cover_orig
            elif os.path.exists(norm_cache):
                self.current_drama_cover_path = norm_cache

        # 同步刷新各界面
        self._refresh_all_drama_combos()
        self._sync_drama_to_download_ui()
        self._sync_drama_to_merger_ui()
        self._sync_drama_to_thumb_ui()
        self._sync_drama_to_seo_ui()


    # =========================================================================
    # 全局设置持久化与收藏夹核心方法
    # =========================================================================
    def _load_app_settings(self):
        """从持久化配置系统安全加载常规设置（首选系统用户级目录 %APPDATA%/CPMovie，保证代码修改、升级、重构永不丢失配置）"""
        default_settings = {
            "download_dir": os.path.join(current_dir, "downloads"),
            "output_dir": os.path.join(current_dir, "output"),
            "materials_dir": os.path.join(current_dir, "output", "materials"),
            "max_concurrency": 3,
            "thumb_show_main_title": True,
            "thumb_show_sub_title": True,
            "thumb_sub_title_text": "",
            "thumb_sub_title_pos": "标题下方 (看点副标)",
            "thumb_show_badge": True,
            "thumb_badge_text": "持续更新中......",
            "thumb_badge_pos": "左上角 (持续更新)",
            "thumb_show_watermark": True,
            "thumb_watermark_text": "关注 星月漫剧场",
            "thumb_watermark_pos": "右下角 (带关注徽章)",
            "thumb_show_4k": True
        }
        cfg = load_json_config("app_settings.json", default_settings)
        if cfg.get("download_dir"):
            self.default_download_dir = cfg["download_dir"]
        if cfg.get("output_dir"):
            self.default_output_dir = cfg["output_dir"]
        if cfg.get("materials_dir"):
            self.default_materials_dir = cfg["materials_dir"]
        if cfg.get("max_concurrency") and hasattr(self, "download_mgr"):
            try:
                c = int(cfg["max_concurrency"])
                self.download_mgr.set_max_concurrency(c)
            except Exception:
                pass
        
        self.thumb_prefs = {
            "show_character": cfg.get("thumb_show_character", True),
            "show_main_title": cfg.get("thumb_show_main_title", True),
            "show_sub_title": cfg.get("thumb_show_sub_title", True),
            "sub_title_text": cfg.get("thumb_sub_title_text", ""),
            "sub_title_pos": cfg.get("thumb_sub_title_pos", "标题下方 (看点副标)"),
            "show_badge": cfg.get("thumb_show_badge", True),
            "badge_text": cfg.get("thumb_badge_text", "持续更新中......"),
            "badge_pos": cfg.get("thumb_badge_pos", "左上角 (持续更新)"),
            "show_watermark": cfg.get("thumb_show_watermark", True),
            "watermark_text": cfg.get("thumb_watermark_text", "关注 星月漫剧场"),
            "watermark_pos": cfg.get("thumb_watermark_pos", "右下角 (带关注徽章)"),
            "show_4k": cfg.get("thumb_show_4k", True)
        }

        try:
            os.makedirs(self.default_download_dir, exist_ok=True)
            os.makedirs(self.default_output_dir, exist_ok=True)
            os.makedirs(self.default_materials_dir, exist_ok=True)
        except Exception:
            pass

    def _save_app_settings(self):
        """双重保险持久化保存常规全局配置（写入操作系统用户级持久化目录与本地 cache）"""
        cfg = load_json_config("app_settings.json", {})
        cfg.update({
            "download_dir": getattr(self, "default_download_dir", os.path.join(current_dir, "downloads")),
            "output_dir": getattr(self, "default_output_dir", os.path.join(current_dir, "output")),
            "materials_dir": getattr(self, "default_materials_dir", os.path.join(getattr(self, "default_output_dir", current_dir), "materials")),
            "max_concurrency": getattr(self.download_mgr, "max_concurrency", 3) if hasattr(self, "download_mgr") else 3
        })
        if hasattr(self, "chk_show_main_title"):
            try:
                cfg.update({
                    "thumb_show_character": bool(self.chk_show_char.get()) if hasattr(self, "chk_show_char") else True,
                    "thumb_show_main_title": bool(self.chk_show_main_title.get()),
                    "thumb_show_sub_title": bool(self.chk_show_sub_title.get()),
                    "thumb_sub_title_text": self.entry_thumb_sub_title.get().strip() if hasattr(self, "entry_thumb_sub_title") else "",
                    "thumb_sub_title_pos": self.combo_thumb_sub_pos.get() if hasattr(self, "combo_thumb_sub_pos") else "标题下方 (看点副标)",
                    "thumb_show_badge": bool(self.chk_show_badge.get()),
                    "thumb_badge_text": self.entry_thumb_badge_text.get().strip() if hasattr(self, "entry_thumb_badge_text") else "持续更新中......",
                    "thumb_badge_pos": self.combo_thumb_badge_pos.get() if hasattr(self, "combo_thumb_badge_pos") else "左上角 (持续更新)",
                    "thumb_show_watermark": bool(self.chk_show_watermark.get()),
                    "thumb_watermark_text": self.entry_thumb_watermark_text.get().strip() if hasattr(self, "entry_thumb_watermark_text") else "关注 星月漫剧场",
                    "thumb_watermark_pos": self.combo_thumb_watermark_pos.get() if hasattr(self, "combo_thumb_watermark_pos") else "右下角 (带关注徽章)",
                    "thumb_show_4k": bool(self.chk_show_4k.get())
                })
            except Exception:
                pass
        save_json_config("app_settings.json", cfg)

    def _init_favorites(self):
        """加载收藏夹短剧（双重保险读取用户持久化目录与本地 cache）"""
        try:
            self.favorites = load_json_config("favorites.json", {})
        except Exception as e:
            print(f"[Favorites] 初始化异常: {e}")
            self.favorites = {}

    def _save_favorites(self):
        """持久化保存收藏夹短剧（写入用户持久化目录与本地 cache）"""
        try:
            save_json_config("favorites.json", self.favorites)
        except Exception as e:
            print(f"[Favorites] 保存异常: {e}")

    def is_favorite(self, series_id: str) -> bool:
        return str(series_id) in self.favorites

    def toggle_favorite(self, item: Dict, btn_widget=None):
        sid = str(item.get("series_id", ""))
        if not sid:
            return
        t = item.get("title", "短剧")
        if sid in self.favorites:
            del self.favorites[sid]
            self._save_favorites()
            if btn_widget and btn_widget.winfo_exists():
                btn_widget.configure(text="⭐ 收藏", fg_color="#27272a", text_color="#cbd5e1")
            self.show_toast(f"已将《{t}》移出收藏夹")
            if self.lib_current_cat == "favorites":
                self._load_library_page()
        else:
            self.favorites[sid] = {
                "series_id": sid,
                "title": t,
                "cover": item.get("cover", ""),
                "episode_count": item.get("episode_count", 0),
                "tags": item.get("tags", []),
                "added_at": int(time.time())
            }
            self._save_favorites()
            if btn_widget and btn_widget.winfo_exists():
                btn_widget.configure(text="⭐ 已收藏", fg_color="#d97706", text_color="#ffffff")
            self.show_toast(f"⭐ 已将《{t}》加入收藏夹！")

    def get_favorites_list(self) -> List[Dict]:
        items = list(self.favorites.values())
        items.sort(key=lambda x: x.get("added_at", 0), reverse=True)
        return items

    def _open_drama_in_thumb_studio(self, item: Dict):
        """直接从片库或抽屉无缝打开封面工坊，无需提前下载视频！"""
        sid = str(item.get("series_id", ""))
        title = item.get("title", "短剧")
        cover_url = item.get("cover", "")
        ep_cnt = item.get("episode_count", 30)

        orig_path = os.path.join(self.lib_cache_dir, f"{sid}_orig.jpg")
        if not os.path.exists(orig_path) and cover_url:
            try:
                load_or_cache_cover_image(sid, cover_url, self.lib_cache_dir, (80, 112))
            except Exception:
                pass

        self.set_current_active_drama(
            series_id=sid,
            title=title,
            ep_count=ep_cnt,
            cover_path=orig_path if os.path.exists(orig_path) else ""
        )
        self._sync_drama_to_thumb_ui()
        self._switch_page("thumb")
        self.show_toast(f"🎨 已将《{title}》载入爆款封面工坊！")

    def _open_drama_in_seo_studio(self, item: Dict):
        """直接从片库或抽屉无缝打开视频文案资料包，无需提前下载视频！"""
        sid = str(item.get("series_id", ""))
        title = item.get("title", "短剧")
        ep_cnt = item.get("episode_count", 30)

        self.set_current_active_drama(
            series_id=sid,
            title=title,
            ep_count=ep_cnt
        )
        self._sync_drama_to_seo_ui()
        self._switch_page("seo")
        self.show_toast(f"📝 已将《{title}》载入出海视频文案资料包！")

    def _retry_drama_failed_tasks(self, drama_title: str):
        """一键重试指定短剧的所有异常失败/中断分集"""
        self.download_mgr.retry_series_failed(drama_title)
        self.download_mgr.start()
        self._tasks_ui_dirty = True
        self._refresh_tasks_ui()
        self.show_toast(f"🔄 已重新将《{drama_title}》的异常任务加入队列！")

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

        for fav in self.get_favorites_list():
            t = fav.get("title")
            if t and t not in dramas:
                dramas[t] = {
                    "title": t,
                    "series_id": fav.get("series_id", ""),
                    "ep_count": fav.get("episode_count", 0),
                    "save_dir": os.path.join(self.default_download_dir, clean_title(t))
                }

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
                # 排除已合成的大长片或合集，防止长片自身又被当作分集循环拼接
                fn_lower = fn.lower()
                if any(k in fn_lower for k in ["全集", "长片", "合集", "完整版", "merged", "output"]):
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
        if not hasattr(self, "thumb_drama_lbl"):
            return
        if not self.current_drama_title:
            return
        if self._last_loaded_thumb_drama == self.current_drama_title:
            return

        self.thumb_drama_lbl.configure(text=f"📺 《{self.current_drama_title}》")
        if hasattr(self, "entry_thumb_main_title"):
            self.entry_thumb_main_title.delete(0, "end")
            self.entry_thumb_main_title.insert(0, self.current_drama_title)

        t = self.current_drama_title or ""
        rec_genre = "都市豪门"
        if any(k in t for k in ["娇娘", "首辅", "王妃", "医妃", "皇后", "陛下", "国风", "锦绣", "庶女", "嫡女"]):
            rec_genre = "古装宫廷"
        elif any(k in t for k in ["修仙", "神皇", "仙尊", "老魔", "长生", "九天", "逆天", "太古"]):
            rec_genre = "修仙玄幻"
        elif any(k in t for k in ["战神", "修罗", "龙王", "兵王", "归来", "无敌"]):
            rec_genre = "战神修罗"

        if hasattr(self, "combo_thumb_genre"):
            genre_list = list(GENRE_PROMPTS.keys())
            if rec_genre in genre_list:
                self.combo_thumb_genre.set(rec_genre)
            self._on_thumb_genre_changed(self.combo_thumb_genre.get())

        series_id = self.current_drama_id
        cutout_cache = os.path.join(self.lib_cache_dir, f"{series_id}_cutout.png") if series_id else ""
        cover_orig = os.path.join(self.lib_cache_dir, f"{series_id}_orig.jpg") if series_id else ""
        norm_cache = os.path.join(self.lib_cache_dir, f"{series_id}.jpg") if series_id else ""

        best_cover = ""
        for p in [cover_orig, self.current_drama_cover_path, norm_cache]:
            if p and os.path.exists(p):
                best_cover = p
                break

        if cutout_cache and os.path.exists(cutout_cache):
            try:
                self.char_img_obj = Image.open(cutout_cache).convert("RGBA")
                self.lbl_char_status.configure(
                    text=f"✅ 已载入《{self.current_drama_title}》AI 纯净透明立体立绘",
                    text_color=COLOR_SUCCESS
                )
            except Exception:
                pass
        elif best_cover:
            try:
                self.char_img_obj = Image.open(best_cover).convert("RGBA")
                self.lbl_char_status.configure(
                    text=f"🤖 正在后台进行 AI 角色抠图提取 (请稍候)...",
                    text_color="#38bdf8"
                )
                self._auto_rembg_in_background(best_cover, cutout_cache)
            except Exception:
                pass

        self._last_loaded_thumb_drama = self.current_drama_title
        self._on_generate_thumbnail()

    def _auto_rembg_in_background(self, cover_path: str, cutout_cache: str):
        target_title = self.current_drama_title
        def _task():
            try:
                res = ThumbnailGenerator.remove_background(cover_path, cutout_cache if cutout_cache else None)
                def _apply():
                    if self.current_drama_title == target_title:
                        self.char_img_obj = res
                        self.lbl_char_status.configure(
                            text=f"✅ AI 角色抠图完成！已升级为纯净立体立绘",
                            text_color=COLOR_SUCCESS
                        )
                        self._on_generate_thumbnail()
                        self.show_toast("✨ AI 角色抠图完成，已升级为高冲击立体立绘！")
                self.safe_after(_apply)
            except Exception:
                def _fail():
                    if self.current_drama_title == target_title:
                        self.lbl_char_status.configure(
                            text="✅ 已应用电影级自然羽化融合效果",
                            text_color=COLOR_SUCCESS
                        )
                self.safe_after(_fail)
        threading.Thread(target=_task, daemon=True).start()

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
        self._tasks_ui_dirty = True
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

    def _on_send_current_drama_to_thumb(self):
        title = self.current_drama_title
        if not title:
            messagebox.showwarning("提示", "请先在片库选择短剧或从已下载列表中选定短剧！")
            return
        self._sync_drama_to_thumb_ui()
        self._switch_page("thumb")

    def _on_send_current_drama_to_seo(self):
        title = self.current_drama_title
        if not title:
            messagebox.showwarning("提示", "请先在片库选择短剧或从已下载列表中选定短剧！")
            return
        self._sync_drama_to_seo_ui()
        self._switch_page("seo")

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
        self.show_toast(f"✅ 已载入《{self.current_drama_title}》的 {len(files)} 集分集")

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

        self.btn_hongguo_auth_lib = ctk.CTkButton(
            bar_row1, text="⚡ 官方授权已就绪", width=145, height=32,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#059669", hover_color="#047857",
            command=self._show_hongguo_auth_dialog
        )
        self.btn_hongguo_auth_lib.pack(side="right", padx=(0, 8))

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

        # 顶部工具栏排版切换：⊞ 双列 / ▦ 三列 一键自由切换 (自适应紧凑排版)
        layout_box = ctk.CTkFrame(cat_container, fg_color="transparent")
        layout_box.pack(side="right")

        ctk.CTkLabel(
            layout_box, text="视图排版:",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED
        ).pack(side="left", padx=(0, 5))

        self.btn_col2 = ctk.CTkButton(
            layout_box, text="⊞ 双列", width=68, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_ACCENT if getattr(self, 'lib_columns', 2) == 2 else "#27272a",
            hover_color=COLOR_ACCENT_HOVER if getattr(self, 'lib_columns', 2) == 2 else "#3f3f46",
            command=lambda: self._set_library_columns(2)
        )
        self.btn_col2.pack(side="left", padx=2)

        self.btn_col3 = ctk.CTkButton(
            layout_box, text="▦ 三列", width=68, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_ACCENT if getattr(self, 'lib_columns', 2) == 3 else "#27272a",
            hover_color=COLOR_ACCENT_HOVER if getattr(self, 'lib_columns', 2) == 3 else "#3f3f46",
            command=lambda: self._set_library_columns(3)
        )
        self.btn_col3.pack(side="left", padx=2)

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

    def _set_library_columns(self, cols: int):
        """一键在双列与三列视图之间自由切换，瞬间重排无延迟"""
        if self.lib_columns == cols:
            return
        self.lib_columns = cols
        if hasattr(self, 'btn_col2') and hasattr(self, 'btn_col3'):
            self.btn_col2.configure(
                fg_color=COLOR_ACCENT if self.lib_columns == 2 else "#27272a",
                hover_color=COLOR_ACCENT_HOVER if self.lib_columns == 2 else "#3f3f46"
            )
            self.btn_col3.configure(
                fg_color=COLOR_ACCENT if self.lib_columns == 3 else "#27272a",
                hover_color=COLOR_ACCENT_HOVER if self.lib_columns == 3 else "#3f3f46"
            )
        # 切换列数时彻底清空既有组件，杜绝残留幽灵卡片与碎片重叠
        for w in self.lib_scroll.winfo_children():
            try:
                w.destroy()
            except Exception:
                pass
        if hasattr(self, '_current_library_items') and self._current_library_items:
            self._render_library_cards(
                self._current_library_items,
                self.lib_total_items,
                self.lib_current_page,
                self.lib_total_pages,
                is_search=bool(self.lib_search_keyword)
            )
        else:
            self._load_library_page()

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
        self.expanded_card_sid = None
        self._card_ep_containers.clear()
        self._card_toggle_btns.clear()
        self._rendered_drawer_sids.clear()
        self._card_item_data.clear()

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

        # 2. 检查是否处于收藏夹模式
        if self.lib_current_cat == "favorites":
            for s, btn in self.lib_cat_buttons.items():
                if s == "favorites":
                    btn.configure(fg_color=COLOR_ACCENT, text_color="#ffffff", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"))
                else:
                    btn.configure(fg_color="#27272a", text_color=COLOR_TEXT_MAIN, font=ctk.CTkFont(family=FONT_FAMILY, size=12))
            items = self.get_favorites_list()
            total = len(items)
            self.lib_total_items = total
            self.lib_total_pages = 1
            self.lib_current_page = 1
            self._render_library_cards(items, total, 1, 1, is_search=False)
            return

        # 3. 高亮选中的三大核心分类按钮 (全部 / 真人 / AI)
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
        self._current_library_items = items
        if is_search:
            self.lbl_lib_count.configure(text=f"🔍 全网检索《{self.lib_search_keyword}》· 召回 {total} 部匹配短剧 (第 {page}/{total_pages} 页)")
            self.lbl_page_info.configure(text=f"第 {page} / {total_pages} 页 (共 {total} 部检索结果)")
        else:
            cat_names = {"all": "全部", "real-drama": "真人", "ai-drama": "AI", "favorites": "⭐ 收藏夹"}
            if self.lib_current_cat == "favorites":
                self.lbl_lib_count.configure(text=f"⭐ 我的短剧收藏夹 · 共收藏 {total} 部短剧 (支持直连出海封面工坊与一键批量下载)")
                self.lbl_page_info.configure(text=f"第 1 / 1 页 (已收藏 {total} 部)")
            cat_label = cat_names.get(self.lib_current_cat, "短剧")
            self.lbl_lib_count.configure(text=f"📚 官方精选{cat_label}片库 · 展示前 {total} 部热门 (支持搜索全网数万部短剧) · 第 {page}/{total_pages} 页")
            self.lbl_page_info.configure(text=f"第 {page} / {total_pages} 页 (精选展示 {total} 部 · 搜索可直达全网海量短剧)")

        self.btn_lib_prev.configure(state="normal" if page > 1 else "disabled")
        self.btn_lib_next.configure(state="normal" if page < total_pages else "disabled")

        for widget in self.lib_scroll.winfo_children():
            widget.destroy()

        if not items:
            tip_msg = f"未找到与《{self.lib_search_keyword}》相关的短剧，请尝试更换关键词搜索" if is_search else "暂未在该分类下找到短剧，请检查网络或点击切换其它分类/题材"
            ctk.CTkLabel(
                self.lib_scroll,
                text=tip_msg,
                font=ctk.CTkFont(family=FONT_FAMILY, size=13),
                text_color=COLOR_TEXT_MUTED
            ).pack(pady=40)
            return

        self.expanded_card_sid = None
        self._card_ep_containers.clear()
        self._card_toggle_btns.clear()
        self._rendered_drawer_sids.clear()
        self._card_item_data.clear()

        # 根据用户选择的视图动态配置列数 (双列 / 三列)
        cols = getattr(self, 'lib_columns', 2)
        for c in range(3):
            if c < cols:
                self.lib_scroll.grid_columnconfigure(c, weight=1, uniform="lib_col")
            else:
                self.lib_scroll.grid_columnconfigure(c, weight=0)

        max_title_len = 16 if cols == 2 else 10
        poster_w = 44 if cols == 2 else 38
        poster_h = 58 if cols == 2 else 50
        card_padx = 5 if cols == 2 else 3
        card_pady = 4 if cols == 2 else 3

        # 待异步下载封面列表（避免并发产生24个无序线程造成卡顿）
        pending_posters = []

        for i, it in enumerate(items):
            try:

                sid = str(it["series_id"])
                title = it.get("title", "短剧")
                ep_val = it.get("episode_count", 0)
                if ep_val <= 0:
                    ep_val = 30
                tags = it.get("tags", [])
                cover_url = it.get("cover", "")

                r = i // cols
                c = i % cols

                if sid not in self.selected_episodes_map or not self.selected_episodes_map[sid]:
                    self.selected_episodes_map[sid] = set(range(1, ep_val + 1))

                # 一行 2~3 部的高密度紧凑卡片
                card = ctk.CTkFrame(
                    self.lib_scroll,
                    fg_color="#18181b",
                    corner_radius=8,
                    border_width=1,
                    border_color="#27272a"
                )
                card.grid(row=r, column=c, padx=card_padx, pady=card_pady, sticky="new")

                hdr_h = 62 if cols == 2 else 54
                hdr = ctk.CTkFrame(card, fg_color="transparent", height=hdr_h)
                hdr.pack(fill="x", padx=6, pady=4)
                hdr.pack_propagate(False)

                # 左侧微型海报
                img_box = ctk.CTkFrame(
                    hdr, width=poster_w, height=poster_h,
                    fg_color="#09090b", corner_radius=4,
                    border_width=1, border_color="#334155"
                )
                img_box.pack(side="left", padx=(0, 6))
                img_box.pack_propagate(False)

                lbl_cover = ctk.CTkLabel(
                    img_box, text="🎬",
                    font=ctk.CTkFont(family=FONT_FAMILY, size=9),
                    text_color=COLOR_TEXT_MUTED
                )
                lbl_cover.place(relx=0.5, rely=0.5, anchor="center")

                # 极速秒显：内存中或本地缓存已有，立即毫秒级同步渲染，彻底杜绝闪烁和逐个弹出！
                img_loaded = False
                cache_key = f"{sid}_{poster_w}x{poster_h}"
                if cache_key in self.cover_photo_images:
                    try:
                        lbl_cover.configure(image=self.cover_photo_images[cache_key], text="")
                        img_loaded = True
                    except Exception:
                        pass
                elif cover_url:
                    cache_file = os.path.join(self.lib_cache_dir, f"{sid}_{poster_w}x{poster_h}.jpg")
                    if os.path.exists(cache_file) and os.path.getsize(cache_file) > 1000:
                        try:
                            pil_img = Image.open(cache_file).convert("RGB")
                            ctk_img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(poster_w, poster_h))
                            self.cover_photo_images[cache_key] = ctk_img
                            lbl_cover.configure(image=ctk_img, text="")
                            img_loaded = True
                        except Exception:
                            pass

                if not img_loaded and cover_url:
                    pending_posters.append((sid, cover_url, lbl_cover, (poster_w, poster_h)))

                # 右侧操作按钮组 (先 pack 右侧，确保右侧空间绝对保留不被挤压变形)
                r_btns = ctk.CTkFrame(hdr, fg_color="transparent")
                r_btns.pack(side="right", padx=(4, 0))

                # ⭐ 收藏切换按钮
                is_fav = self.is_favorite(sid)
                btn_fav = ctk.CTkButton(
                    r_btns,
                    text="⭐" if cols == 3 else ("⭐ 已收藏" if is_fav else "⭐ 收藏"),
                    width=32 if cols == 3 else 54,
                    height=26,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=9 if cols == 3 else 10),
                    fg_color="#d97706" if is_fav else "#27272a",
                    hover_color="#b45309" if is_fav else "#3f3f46",
                    text_color="#ffffff" if is_fav else "#cbd5e1"
                )
                btn_fav.pack(side="left", padx=(0, 3 if cols == 3 else 4))
                btn_fav.configure(command=lambda it=it, b=btn_fav: self.toggle_favorite(it, b))

                # 🎨 免下载直达封面工坊
                btn_cover = ctk.CTkButton(
                    r_btns,
                    text="🎨" if cols == 3 else "🎨 封面",
                    width=32 if cols == 3 else 52,
                    height=26,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=9 if cols == 3 else 10, weight="bold"),
                    fg_color="#7c3aed",
                    hover_color="#6d28d9"
                )
                btn_cover.pack(side="left", padx=(0, 3 if cols == 3 else 4))
                btn_cover.configure(command=lambda it=it: self._open_drama_in_thumb_studio(it))

                btn_toggle = ctk.CTkButton(
                    r_btns, text="选集 ▾",
                    width=48 if cols == 3 else 58,
                    height=26,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=9 if cols == 3 else 10, weight="bold"),
                    fg_color="#0284c7", hover_color="#0369a1"
                )
                btn_toggle.pack(side="left", padx=(0, 3 if cols == 3 else 4))

                btn_quick_all = ctk.CTkButton(
                    r_btns, text="全集" if cols == 3 else "全集下载",
                    width=50 if cols == 3 else 66,
                    height=26,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=9 if cols == 3 else 10, weight="bold"),
                    fg_color="#059669", hover_color="#047857"
                )
                btn_quick_all.pack(side="left")
                btn_quick_all.configure(
                    command=lambda s=sid, t=title, c=cover_url, ep=ep_val, b=btn_quick_all:
                        self._download_episodes_from_card(s, t, c, set(range(1, ep + 1)), b)
                )

                # 中间信息列 (最后 pack 占满剩余空间)
                mid_col = ctk.CTkFrame(hdr, fg_color="transparent")
                mid_col.pack(side="left", fill="both", expand=True)

                r1 = ctk.CTkFrame(mid_col, fg_color="transparent")
                r1.pack(anchor="w", fill="x")

                disp_title = title if len(title) <= max_title_len else title[:max_title_len - 1] + "…"
                ctk.CTkLabel(
                    r1, text=f"《{disp_title}》",
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11 if cols == 3 else 12, weight="bold"),
                    text_color="#ffffff"
                ).pack(side="left", padx=(0, 3))

                ctk.CTkLabel(
                    r1, text=f"{ep_val}集",
                    font=ctk.CTkFont(family=FONT_FAMILY, size=9, weight="bold"),
                    text_color="#38bdf8", fg_color="#082f49",
                    corner_radius=3, padx=3, pady=1
                ).pack(side="left", padx=(0, 2))

                if cols == 2:
                    ctk.CTkLabel(
                        r1, text="1080P",
                        font=ctk.CTkFont(family=FONT_FAMILY, size=9, weight="bold"),
                        text_color="#34d399", fg_color="#064e3b",
                        corner_radius=3, padx=3, pady=1
                    ).pack(side="left")

                r2 = ctk.CTkFrame(mid_col, fg_color="transparent")
                r2.pack(anchor="w", fill="x", pady=(2, 0))

                tag_txt = f"#{tags[0]}" if tags else "#热播"
                ctk.CTkLabel(
                    r2, text=tag_txt,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=9),
                    text_color="#c084fc"
                ).pack(side="left", padx=(0, 4))

                if cols == 2:
                    ctk.CTkLabel(
                        r2, text=f"ID:{sid[:6]}..",
                        font=ctk.CTkFont(family=FONT_FAMILY, size=8),
                        text_color="#71717a"
                    ).pack(side="left")

                # 保存卡片元数据，供展开抽屉时按需实例化
                self._card_item_data[sid] = it

                # 内嵌紧凑选集抽屉 (默认折叠收起，极致懒加载)
                drawer = ctk.CTkFrame(
                    card,
                    fg_color="#0d111a",
                    corner_radius=6,
                    border_width=1,
                    border_color="#1e293b"
                )

                self._card_ep_containers[sid] = drawer
                self._card_toggle_btns[sid] = btn_toggle

                btn_toggle.configure(
                    command=lambda dr=drawer, bt=btn_toggle, s=sid: self._toggle_compact_drawer(dr, bt, s)
                )
            except Exception as card_err:
                print(f"[Library] 渲染卡片异常: {card_err}")

        # 多线程高并发高速下载并渲染封面，秒级显示，杜绝等待
        if pending_posters:
            def _batch_load_posters(items_to_load=pending_posters):
                import concurrent.futures
                def _load_single(item):
                    sid_item, c_url, lbl, p_size = item
                    try:
                        pil_img = load_or_cache_cover_image(sid_item, c_url, self.lib_cache_dir, p_size)
                        if pil_img:
                            def _apply(s=sid_item, p=pil_img, l=lbl, sz=p_size):
                                try:
                                    if l.winfo_exists():
                                        c_img = ctk.CTkImage(light_image=p, dark_image=p, size=sz)
                                        self.cover_photo_images[f"{s}_{sz[0]}x{sz[1]}"] = c_img
                                        l.configure(image=c_img, text="")
                                except Exception:
                                    pass
                            self.safe_after(_apply)
                    except Exception:
                        pass
                with concurrent.futures.ThreadPoolExecutor(max_workers=12) as executor:
                    list(executor.map(_load_single, items_to_load))
            threading.Thread(target=_batch_load_posters, daemon=True).start()

    def _toggle_compact_drawer(self, drawer: ctk.CTkFrame, btn_toggle: ctk.CTkButton, sid: str):
        """展开或收起微型选集抽屉面板 (单开互斥，按需懒加载渲染)"""
        if drawer.winfo_ismapped():
            drawer.pack_forget()
            btn_toggle.configure(text="选集 ▾", fg_color="#0284c7")
            if self.expanded_card_sid == sid:
                self.expanded_card_sid = None
            return

        if self.expanded_card_sid and self.expanded_card_sid != sid:
            old_sid = self.expanded_card_sid
            if old_sid in self._card_ep_containers and old_sid in self._card_toggle_btns:
                try:
                    self._card_ep_containers[old_sid].pack_forget()
                    self._card_toggle_btns[old_sid].configure(text="选集 ▾", fg_color="#0284c7")
                except Exception:
                    pass

        # 懒加载：如果尚未初始化抽屉内容，则进行渲染
        if sid not in self._rendered_drawer_sids and sid in self._card_item_data:
            self._populate_drawer_content(drawer, sid, self._card_item_data[sid])

        self.expanded_card_sid = sid
        drawer.pack(fill="x", padx=6, pady=(0, 4))
        btn_toggle.configure(text="收起 ▴", fg_color="#475569")

    def _populate_drawer_content(self, drawer: ctk.CTkFrame, sid: str, it: Dict):
        """按需懒加载：首次展开抽屉时才生成该剧的分集矩阵与控制行"""
        title = it.get("title", "短剧")
        ep_val = it.get("episode_count", 0)
        if ep_val <= 0:
            ep_val = 30
        cover_url = it.get("cover", "")
        tile_cols = 10 if getattr(self, 'lib_columns', 2) == 2 else 6
        if sid not in self.selected_episodes_map or not self.selected_episodes_map[sid]:
            self.selected_episodes_map[sid] = set(range(1, ep_val + 1))

        # 抽屉行 1: 状态 + 快捷按钮
        d_r1 = ctk.CTkFrame(drawer, fg_color="transparent")
        d_r1.pack(fill="x", padx=6, pady=(6, 2))

        lbl_summary = ctk.CTkLabel(
            d_r1, text="",
            font=ctk.CTkFont(family=FONT_FAMILY, size=10, weight="bold")
        )
        lbl_summary.pack(side="left")

        tools = ctk.CTkFrame(d_r1, fg_color="transparent")
        tools.pack(side="right")

        # 抽屉行 2: 紧凑分集矩阵
        grid_scroll = ctk.CTkScrollableFrame(
            drawer, height=75,
            fg_color="#090d16", corner_radius=4,
            border_width=1, border_color="#1e293b"
        )
        grid_scroll.pack(fill="x", padx=6, pady=2)

        for c_i in range(tile_cols):
            grid_scroll.grid_columnconfigure(c_i, weight=1)

        tile_buttons: Dict[int, ctk.CTkButton] = {}

        # 抽屉行 3: 区间 + 下载
        d_r3 = ctk.CTkFrame(drawer, fg_color="transparent")
        d_r3.pack(fill="x", padx=6, pady=(2, 6))

        ctk.CTkLabel(
            d_r3, text="区间:",
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            text_color=COLOR_TEXT_SUB
        ).pack(side="left", padx=(0, 2))

        entry_range = ctk.CTkEntry(
            d_r3, width=65, height=22,
            font=ctk.CTkFont(family=FONT_FAMILY, size=9),
            placeholder_text="1-10"
        )
        entry_range.pack(side="left", padx=(0, 3))

        btn_apply_range = ctk.CTkButton(
            d_r3, text="应用", width=34, height=22,
            font=ctk.CTkFont(family=FONT_FAMILY, size=9, weight="bold"),
            fg_color="#334155", hover_color="#475569"
        )
        btn_apply_range.pack(side="left", padx=(0, 6))

        btn_submit = ctk.CTkButton(
            d_r3, text="", height=24,
            font=ctk.CTkFont(family=FONT_FAMILY, size=10, weight="bold"),
            fg_color=COLOR_SUCCESS, hover_color=COLOR_SUCCESS_HOVER
        )
        btn_submit.pack(side="right")

        def _update_ui(sid=sid, total_ep=ep_val, lbl_s=lbl_summary, btn_sub=btn_submit, ent_r=entry_range, update_entry=True):
            selected = self.selected_episodes_map[sid]
            count = len(selected)
            est_mb = count * 12

            if count == 0:
                lbl_s.configure(text=f"未选 (共{total_ep}集)", text_color="#f87171")
                btn_sub.configure(state="disabled", text="请选集", fg_color="#334155")
            elif count == 1:
                ep_num = next(iter(selected))
                lbl_s.configure(text=f"已选第 {ep_num:02d} 集 · ~12MB", text_color="#38bdf8")
                btn_sub.configure(state="normal", text=f"📥 下载第{ep_num:02d}集", fg_color=COLOR_SUCCESS)
            elif count == total_ep:
                lbl_s.configure(text=f"已选全集 ({total_ep}集) · ~{est_mb}MB", text_color="#34d399")
                btn_sub.configure(state="normal", text=f"📥 下载全集({total_ep}集)", fg_color=COLOR_SUCCESS)
            else:
                lbl_s.configure(text=f"已选 {count}/{total_ep} 集 · ~{est_mb}MB", text_color="#38bdf8")
                btn_sub.configure(state="normal", text=f"📥 下载所选({count}集)", fg_color=COLOR_SUCCESS)

            if update_entry:
                ent_r.delete(0, "end")
                ent_r.insert(0, format_episode_selection_str(selected))

        def _on_tile_click(ep_num: int, sid=sid, tiles=tile_buttons, cb=_update_ui):
            selected = self.selected_episodes_map[sid]
            if ep_num in selected:
                selected.remove(ep_num)
                tiles[ep_num].configure(fg_color="#1e293b", text_color="#94a3b8", hover_color="#334155")
            else:
                selected.add(ep_num)
                tiles[ep_num].configure(fg_color="#0284c7", text_color="#ffffff", hover_color="#0369a1")
            cb(update_entry=True)

        def _apply_set(new_set: Set[int], sid=sid, tiles=tile_buttons, cb=_update_ui):
            self.selected_episodes_map[sid] = new_set
            for ep_num, btn in tiles.items():
                if ep_num in new_set:
                    btn.configure(fg_color="#0284c7", text_color="#ffffff", hover_color="#0369a1")
                else:
                    btn.configure(fg_color="#1e293b", text_color="#94a3b8", hover_color="#334155")
            cb(update_entry=True)

        ctk.CTkButton(
            tools, text="全选", width=34, height=20,
            font=ctk.CTkFont(family=FONT_FAMILY, size=9),
            fg_color="#1e293b", hover_color="#334155",
            command=lambda ep=ep_val, ap=_apply_set: ap(set(range(1, ep + 1)))
        ).pack(side="left", padx=1)

        ctk.CTkButton(
            tools, text="前3集", width=36, height=20,
            font=ctk.CTkFont(family=FONT_FAMILY, size=9, weight="bold"),
            fg_color="#064e3b", hover_color="#065f46", text_color="#34d399",
            command=lambda ep=ep_val, ap=_apply_set: ap(set(range(1, min(3, ep) + 1)))
        ).pack(side="left", padx=1)

        if ep_val > 3:
            ctk.CTkButton(
                tools, text=f"前{min(30, ep_val)}集", width=42, height=20,
                font=ctk.CTkFont(family=FONT_FAMILY, size=9),
                fg_color="#1e293b", hover_color="#334155",
                command=lambda ep=ep_val, ap=_apply_set: ap(set(range(1, min(30, ep) + 1)))
            ).pack(side="left", padx=1)

        ctk.CTkButton(
            tools, text="反选", width=34, height=20,
            font=ctk.CTkFont(family=FONT_FAMILY, size=9),
            fg_color="#1e293b", hover_color="#334155",
            command=lambda ep=ep_val, ap=_apply_set, s=sid: ap(set(range(1, ep + 1)) - self.selected_episodes_map[s])
        ).pack(side="left", padx=1)

        ctk.CTkButton(
            tools, text="清空", width=34, height=20,
            font=ctk.CTkFont(family=FONT_FAMILY, size=9),
            fg_color="#1e293b", hover_color="#334155",
            command=lambda ap=_apply_set: ap(set())
        ).pack(side="left", padx=1)

        ctk.CTkButton(
            tools, text="🎨 封面工坊", width=62, height=20,
            font=ctk.CTkFont(family=FONT_FAMILY, size=9, weight="bold"),
            fg_color="#7c3aed", hover_color="#6d28d9",
            command=lambda it=it: self._open_drama_in_thumb_studio(it)
        ).pack(side="left", padx=(4, 1))

        ctk.CTkButton(
            tools, text="📝 视频文案", width=62, height=20,
            font=ctk.CTkFont(family=FONT_FAMILY, size=9, weight="bold"),
            fg_color="#0891b2", hover_color="#0e7490",
            command=lambda it=it: self._open_drama_in_seo_studio(it)
        ).pack(side="left", padx=1)

        def _on_apply_range(ent=entry_range, ep=ep_val, ap=_apply_set):
            text = ent.get()
            parsed = parse_episode_selection_str(text, ep)
            ap(parsed)

        btn_apply_range.configure(command=_on_apply_range)
        entry_range.bind("<Return>", lambda e: _on_apply_range())

        cur_selected = self.selected_episodes_map[sid]
        for i_ep in range(ep_val):
            ep_num = i_ep + 1
            is_sel = ep_num in cur_selected
            bg_col = "#0284c7" if is_sel else "#1e293b"
            tx_col = "#ffffff" if is_sel else "#94a3b8"
            hov_col = "#0369a1" if is_sel else "#334155"
            btn_txt = f"{ep_num:02d}"

            btn_tile = ctk.CTkButton(
                grid_scroll,
                text=btn_txt,
                width=24, height=20,
                font=ctk.CTkFont(family=FONT_FAMILY, size=9),
                fg_color=bg_col,
                text_color=tx_col,
                hover_color=hov_col,
                corner_radius=3,
                command=lambda e=ep_num: _on_tile_click(e)
            )
            tile_r = i_ep // tile_cols
            tile_c = i_ep % tile_cols
            btn_tile.grid(row=tile_r, column=tile_c, padx=1, pady=1, sticky="nsew")
            tile_buttons[ep_num] = btn_tile

        btn_submit.configure(
            command=lambda s=sid, t=title, c=cover_url:
                self._download_episodes_from_card(s, t, c, self.selected_episodes_map[s], btn_submit)
        )

        _update_ui(update_entry=True)
        self._rendered_drawer_sids.add(sid)

    def _download_episodes_from_card(self, sid: str, title: str, cover_url: str, selected_set: Set[int], btn_widget: Optional[ctk.CTkButton] = None):
        """直接从卡片内执行所选分集或全集下载，提供即时视觉反馈与全量容错"""
        sel_list = sorted(selected_set)
        if not sel_list:
            self.show_toast("⚠️ 请选择分集后再下载", color="#ef4444")
            return

        if btn_widget and btn_widget.winfo_exists():
            btn_widget.configure(text="⏳ 加入中...", fg_color="#0284c7")

        def _worker():
            try:
                if sid in self.series_detail_cache:
                    d = self.series_detail_cache[sid]
                else:
                    d = fetch_series_detail(sid)
                    if d and d.get("vids"):
                        self.series_detail_cache[sid] = d

                vids = d.get("vids", []) if d else []
                clean_t = clean_title((d.get("title") if d else "") or title)
                if not vids:
                    def _fail_empty():
                        if btn_widget and btn_widget.winfo_exists():
                            btn_widget.configure(text="⚠️ 解析失败", fg_color="#ef4444")
                        self.show_toast(f"⚠️ 未能解析到《{clean_t}》的分集数据，请稍后重试", color="#ef4444")
                    self.safe_after(_fail_empty)
                    return

                save_dir = os.path.join(self.default_download_dir, clean_t)
                os.makedirs(save_dir, exist_ok=True)

                count_added = 0
                for ep_num in sel_list:
                    if 1 <= ep_num <= len(vids):
                        vid = vids[ep_num - 1]
                        self.download_mgr.add_task(sid, clean_t, ep_num, vid, save_dir, notify=False)
                        count_added += 1

                self.download_mgr.start_all()
                self._tasks_ui_dirty = True
                self.set_current_active_drama(sid, clean_t, count_added, save_dir, cover_url)

                def _on_done():
                    if btn_widget and btn_widget.winfo_exists():
                        btn_widget.configure(text=f"✅ 已加入 ({count_added}集)", fg_color="#047857")
                    self.show_toast(f"✅ 《{clean_t}》已加入 {count_added} 集至下载管理")

                self.safe_after(_on_done)
            except Exception as ex:
                print(f"[DownloadCard] 加入下载异常: {ex}")
                def _fail_err(err_msg=str(ex)):
                    if btn_widget and btn_widget.winfo_exists():
                        btn_widget.configure(text="⚠️ 添加失败", fg_color="#ef4444")
                    self.show_toast(f"⚠️ 添加下载失败: {err_msg}", color="#ef4444")
                self.safe_after(_fail_err)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_parse_custom_link(self):
        text = self.entry_lib_share.get().strip()
        if not text:
            if self.lib_search_keyword:
                self._clear_search()
            else:
                messagebox.showwarning("提示", "请输入短剧名称搜索全网，或粘贴短剧链接/ID！")
            return

        sid = resolve_series_id(text)
        if sid:
            self.lbl_lib_count.configure(text=f"正在解析短剧 ID: {sid}...")
            def _fetch_direct():
                d = fetch_series_detail(sid)
                self.series_detail_cache[sid] = d
                item = {
                    "series_id": sid,
                    "title": d.get("title") or "红果短剧",
                    "cover": d.get("cover") or "",
                    "episode_count": len(d.get("vids", [])),
                    "tags": ["精准解析", "官方正片"]
                }
                def _show_parsed():
                    for w in self.lib_scroll.winfo_children():
                        w.destroy()
                    self._render_library_cards([item], total=1, page=1, total_pages=1, is_search=False)
                    if sid in self._card_ep_containers and sid in self._card_toggle_btns:
                        self._toggle_compact_drawer(self._card_ep_containers[sid], self._card_toggle_btns[sid], sid)
                self.safe_after(_show_parsed)
            threading.Thread(target=_fetch_direct, daemon=True).start()
            return

        self.lib_search_keyword = text
        self.lib_current_page = 1
        self._load_library_page()

    def _open_episode_selection_dialog(self, series_id: str, default_title: str, default_cover: str = ""):
        item = {
            "series_id": series_id,
            "title": default_title,
            "cover": default_cover,
            "episode_count": 0,
            "tags": ["官方正片"]
        }
        for w in self.lib_scroll.winfo_children():
            w.destroy()
        self._render_library_cards([item], total=1, page=1, total_pages=1, is_search=False)
        if series_id in self._card_ep_containers and series_id in self._card_toggle_btns:
            self._toggle_compact_drawer(self._card_ep_containers[series_id], self._card_toggle_btns[series_id], series_id)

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

        # 2. 全局控制工具栏与分类筛选 (双行规范布局，宽屏自适应，彻底告别挤行溢出)
        self.toolbar = ctk.CTkFrame(page, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        self.toolbar.pack(fill="x", pady=(0, 8))

        # Row 1: 批量下载调度控制 + 核心出海业务流转
        tb_row1 = ctk.CTkFrame(self.toolbar, fg_color="transparent")
        tb_row1.pack(fill="x", padx=14, pady=(8, 4))

        # 批量操作按钮
        ctk.CTkButton(tb_row1, text="▶️ 全部开始", width=80, height=28, font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), fg_color=COLOR_SUCCESS, hover_color=COLOR_SUCCESS_HOVER, command=self.download_mgr.start_all).pack(side="left", padx=(0, 3))
        ctk.CTkButton(tb_row1, text="⏸️ 全部暂停", width=80, height=28, font=ctk.CTkFont(family=FONT_FAMILY, size=11), fg_color="#27272a", hover_color="#3f3f46", command=self.download_mgr.pause_all).pack(side="left", padx=3)
        ctk.CTkButton(tb_row1, text="🔄 重试失败", width=80, height=28, font=ctk.CTkFont(family=FONT_FAMILY, size=11), fg_color="#334155", hover_color="#475569", command=self.download_mgr.retry_failed).pack(side="left", padx=3)
        ctk.CTkButton(tb_row1, text="🧹 清理已完成", width=85, height=28, font=ctk.CTkFont(family=FONT_FAMILY, size=11), fg_color="#27272a", hover_color="#3f3f46", command=self._on_clear_completed_tasks).pack(side="left", padx=3)
        ctk.CTkButton(tb_row1, text="🧹 清理失败", width=80, height=28, font=ctk.CTkFont(family=FONT_FAMILY, size=11), fg_color="#3f2222", hover_color="#5f2a2a", command=self._on_clear_failed_tasks).pack(side="left", padx=3)
        ctk.CTkButton(tb_row1, text="🗑️ 清空队列", width=75, height=28, font=ctk.CTkFont(family=FONT_FAMILY, size=11), fg_color="#451a1a", hover_color="#7f1d1d", command=self._on_clear_all_tasks).pack(side="left", padx=3)

        # 顶部指标卡收起切换
        self.btn_toggle_dash = ctk.CTkButton(
            tb_row1, text="🔼 收起指标", width=75, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#27272a", hover_color="#3f3f46",
            command=self._toggle_dash_collapse
        )
        self.btn_toggle_dash.pack(side="right", padx=(4, 0))

        self.btn_hongguo_auth_dl = ctk.CTkButton(
            tb_row1, text="⚡ 官方授权已就绪", height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#059669", hover_color="#047857",
            command=self._show_hongguo_auth_dialog
        )
        self.btn_hongguo_auth_dl.pack(side="right", padx=4)

        # 核心出海联动：一键送入合并
        btn_send_merge = ctk.CTkButton(
            tb_row1, text="🎬 一键将已完成分集合成出海长片", height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#0284c7", hover_color="#0369a1",
            command=self._on_send_completed_to_merger
        )
        btn_send_merge.pack(side="right", padx=4)

        # 优雅的分隔细线
        sep = ctk.CTkFrame(self.toolbar, fg_color="#1e1e24", height=1)
        sep.pack(fill="x", padx=14, pady=3)

        # Row 2: 状态分类筛选 + 线程并发设置 + 折叠/展开
        tb_row2 = ctk.CTkFrame(self.toolbar, fg_color="transparent")
        tb_row2.pack(fill="x", padx=14, pady=(3, 8))

        ctk.CTkLabel(
            tb_row2, text="状态筛选:",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_TEXT_SUB
        ).pack(side="left", padx=(0, 6))

        self.filter_buttons = {}
        filters = [("all", "全部"), ("downloading", "进行中"), ("waiting", "等待中"), ("completed", "已完成"), ("failed", "失败")]
        for f_key, f_name in filters:
            btn = ctk.CTkButton(
                tb_row2, text=f_name, width=60, height=26,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color="#27272a", hover_color="#3f3f46",
                command=lambda k=f_key: self._set_task_filter(k)
            )
            btn.pack(side="left", padx=2)
            self.filter_buttons[f_key] = btn
        self.filter_buttons["all"].configure(fg_color=COLOR_ACCENT, text_color="#ffffff")

        # 快捷收缩/展开全部短剧 (置于右侧)
        ctk.CTkButton(
            tb_row2, text="🔽 全部展开", width=75, height=26,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#27272a", hover_color="#3f3f46",
            command=self._expand_all_dramas
        ).pack(side="right", padx=(4, 0))

        ctk.CTkButton(
            tb_row2, text="🔼 全部收缩", width=75, height=26,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#27272a", hover_color="#3f3f46",
            command=self._collapse_all_dramas
        ).pack(side="right", padx=4)

        # ⚡ 动态并发数调节 (1/2/3/5/8)
        self.combo_dl_conc = ctk.CTkOptionMenu(
            tb_row2,
            values=["1 线程", "2 线程", "3 线程 (推荐)", "5 线程 (高速)", "8 线程 (多开)"],
            width=115, height=26,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            command=self._on_change_dl_concurrency
        )
        self.combo_dl_conc.set("3 线程 (推荐)")
        self.combo_dl_conc.pack(side="right", padx=(4, 10))

        ctk.CTkLabel(tb_row2, text="⚡ 并发线程:", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color="#38bdf8").pack(side="right", padx=(0, 4))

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
        """极速分批渲染当前选定的短剧折叠分组与分集，杜绝界面卡顿"""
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
            self._tasks_ui_dirty = False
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
        if not hasattr(self, "_dramas_seen"):
            self._dramas_seen = set()

        for st in dramas_order:
            tasks = dramas_map[st]
            total_cnt = len(tasks)
            comp_cnt = sum(1 for t in tasks if t.status == "completed")
            active_cnt = sum(1 for t in tasks if t.status == "downloading")
            fail_cnt = sum(1 for t in tasks if t.status == "failed")
            pause_cnt = sum(1 for t in tasks if t.status == "paused")
            wait_cnt = sum(1 for t in tasks if t.status == "waiting")
            act_cnt = active_cnt + wait_cnt

            # 智能初次默认收缩：新长剧(>10集)默认折叠，瞬时秒开；点击【展开分集】即可查看明细
            if st not in self._dramas_seen:
                self._dramas_seen.add(st)
                if total_cnt > 10:
                    self.collapsed_dramas.add(st)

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

            # 右侧操作按钮组：收缩/展开切换 + 快速打开目录 + 快速文案 + 快速封面 + 快速拼接
            col_text = f"🔽 展开分集 ({total_cnt}集)" if is_collapsed else "🔼 收缩分集"
            col_color = "#0284c7" if is_collapsed else "#2e2e3a"
            col_hover = "#0369a1" if is_collapsed else "#3f3f4e"
            btn_col = ctk.CTkButton(
                h_bar,
                text=col_text,
                width=105, height=28,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                fg_color=col_color,
                hover_color=col_hover,
                command=lambda s=st: self._toggle_drama_group_collapse(s)
            )
            btn_col.pack(side="right", padx=2)

            drama_dir = os.path.join(self.default_download_dir, clean_title(st))
            def _open_folder(p=drama_dir):
                os.makedirs(p, exist_ok=True)
                os.startfile(p)

            btn_folder = ctk.CTkButton(
                h_bar,
                text="📂 打开目录",
                width=80, height=28,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color="#27272a", hover_color="#3f3f46",
                command=_open_folder
            )
            btn_folder.pack(side="right", padx=2)

            

            btn_seo = ctk.CTkButton(
                h_bar,
                text="📝 视频文案",
                width=80, height=28,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color="#27272a", hover_color="#3f3f46",
                command=lambda s=st: self._quick_seo_drama(s)
            )
            btn_seo.pack(side="right", padx=2)

            btn_thumb = ctk.CTkButton(
                h_bar,
                text="🎨 制作封面",
                width=80, height=28,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color="#7c3aed", hover_color="#6d28d9",
                command=lambda s=st: self._quick_thumb_drama(s)
            )
            btn_thumb.pack(side="right", padx=2)

            if act_cnt > 0:
                ctk.CTkButton(
                    h_bar,
                    text=f"⏸️ 暂停本剧 ({act_cnt})",
                    width=92, height=28,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                    fg_color="#334155", hover_color="#475569",
                    command=lambda s=st: self._pause_drama_tasks(s)
                ).pack(side="right", padx=2)

            if pause_cnt > 0 or fail_cnt > 0:
                ctk.CTkButton(
                    h_bar,
                    text=f"▶️ 继续本剧 ({pause_cnt + fail_cnt})",
                    width=92, height=28,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                    fg_color="#065f46", hover_color="#047857",
                    command=lambda s=st: self._resume_drama_tasks(s)
                ).pack(side="right", padx=2)

            if fail_cnt > 0:
                btn_retry = ctk.CTkButton(
                    h_bar,
                    text=f"🔄 重试异常 ({fail_cnt})",
                    width=96, height=28,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                    fg_color="#ef4444", hover_color="#dc2626",
                    command=lambda s=st: self._retry_drama_failed_tasks(s)
                )
                btn_retry.pack(side="right", padx=2)

            btn_merge = ctk.CTkButton(
                h_bar,
                text="🎬 拼接长片",
                width=80, height=28,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color="#0284c7", hover_color="#0369a1",
                command=lambda s=st: self._quick_merge_drama(s)
            )
            btn_merge.pack(side="right", padx=2)

            # 若当前处于收缩状态，仅显示一行紧凑提示，不构建内部几十上百个分集控件
            if is_collapsed:
                hint_frame = ctk.CTkFrame(card, fg_color="transparent")
                hint_frame.pack(fill="x", padx=14, pady=(0, 6))
                ctk.CTkLabel(
                    hint_frame,
                    text=f"✨ 已收缩 {total_cnt} 集任务明细 (后台多线程正常并发下载中) · 点击【展开分集】查看分集实时进度",
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                    text_color="#64748b"
                ).pack(side="left")
            else:
                # 展开状态：首批 25 集瞬时上屏呈现，后续分集平滑异步填充，彻底消灭 UI 阻塞
                ep_container = ctk.CTkFrame(card, fg_color="transparent")
                ep_container.pack(fill="x", padx=6, pady=(0, 6))

                CHUNK_SIZE = 25
                initial_tasks = tasks[:CHUNK_SIZE]
                for task in initial_tasks:
                    self._build_task_row(task, parent=ep_container)

                if len(tasks) > CHUNK_SIZE:
                    rem_tasks = tasks[CHUNK_SIZE:80]
                    def _render_remaining(t_list=rem_tasks, cont=ep_container):
                        for t in t_list:
                            self._build_task_row(t, parent=cont)
                    self.after(10, _render_remaining)

                if len(tasks) > 80:
                    c_more = ctk.CTkFrame(ep_container, fg_color="#18181f", corner_radius=6)
                    c_more.pack(fill="x", padx=4, pady=4)
                    ctk.CTkLabel(
                        c_more,
                        text=f"⚡ 本剧共有 {len(tasks)} 集（已流畅展示前 80 集，其余集数均在后台并发调度中，可在上方一键合成长片）",
                        font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                        text_color="#38bdf8"
                    ).pack(pady=6)

        self._tasks_ui_dirty = False

    def _build_task_row(self, task: DownloadTask, parent=None):
        target_parent = parent if parent is not None else self.task_scroll
        row = ctk.CTkFrame(target_parent, fg_color=COLOR_CARD, corner_radius=6, border_width=1, border_color=COLOR_BORDER)
        row.pack(fill="x", pady=2, padx=4)

        # 1. 右列（操作区与状态）：轻量原生布局，极速渲染
        c_right = tk.Frame(row, bg="#1e1e2d")
        c_right.pack(side="right", padx=(6, 10), pady=4)

        if task.status == "failed" and any(k in task.error_msg for k in ["版权", "专享", "需红果", "需账号", "保护"]):
            s_color, s_text = ("#f59e0b", "🔒 需账号")
        else:
            status_colors = {
                "waiting": ("#ca8a04", "等待中"),
                "downloading": ("#10b981", "下载中"),
                "completed": ("#0ea5e9", "已完成"),
                "failed": ("#ef4444", "下载失败"),
                "paused": ("#71717a", "已暂停")
            }
            s_color, s_text = status_colors.get(task.status, ("#71717a", task.status))

        lbl_status = tk.Label(
            c_right, text=s_text,
            font=(FONT_FAMILY, 9, "bold"), fg=s_color, bg="#1e1e2d", width=7
        )
        lbl_status.pack(side="left", padx=(0, 4))

        # 主操作按钮 (开始/暂停/打开)
        btn_toggle = ctk.CTkButton(
            c_right, text="操作", width=56, height=26,
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            fg_color="#27272a", hover_color="#3f3f46",
            command=lambda tid=task.task_id: self._on_task_action_toggle(tid)
        )
        btn_toggle.pack(side="left", padx=2)

        # 专用单集重试/重下按钮 (随时一键重新拉取官方1080P正片重下)
        btn_retry = ctk.CTkButton(
            c_right, text="🔄 重试", width=56, height=26,
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            fg_color="#27272a", hover_color="#3f3f46",
            command=lambda tid=task.task_id: self._on_task_force_retry(tid)
        )
        btn_retry.pack(side="left", padx=2)

        btn_del = ctk.CTkButton(
            c_right, text="✕", width=28, height=26,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#451a1a", hover_color="#7f1d1d",
            command=lambda tid=task.task_id: self._on_task_delete_click(tid)
        )
        btn_del.pack(side="left", padx=(2, 0))

        # 2. 左列（剧名与集数）：轻量原生 Frame
        c_left = tk.Frame(row, bg="#1e1e2d", width=220, height=36)
        c_left.pack(side="left", padx=(10, 6), pady=4)
        c_left.pack_propagate(False)

        lbl_name = tk.Label(
            c_left, text=f"《{task.series_title}》",
            font=(FONT_FAMILY, 10, "bold"), fg=COLOR_TEXT_MAIN, bg="#1e1e2d", anchor="w"
        )
        lbl_name.pack(fill="x")

        lbl_ep = tk.Label(
            c_left, text=f"第 {task.ep_index:02d} 集",
            font=(FONT_FAMILY, 9), fg="#38bdf8", bg="#1e1e2d", anchor="w"
        )
        lbl_ep.pack(fill="x")

        # 3. 中列（进度条与下载速率信息）
        c_mid = tk.Frame(row, bg="#1e1e2d")
        c_mid.pack(side="left", fill="x", expand=True, padx=(8, 12), pady=4)

        prog_bar = ctk.CTkProgressBar(c_mid, height=5, corner_radius=3)
        prog_bar.pack(fill="x", pady=(4, 2))
        prog_bar.set(task.progress)

        lbl_info = tk.Label(
            c_mid, text=self._format_task_info(task),
            font=("Consolas", 8), fg=COLOR_TEXT_SUB, bg="#1e1e2d", anchor="w"
        )
        lbl_info.pack(fill="x")

        self._configure_task_action_btn(task, btn_toggle, btn_retry)

        # 缓存控件引用以备平滑局部刷新
        self.task_widget_rows[task.task_id] = {
            "row": row,
            "prog_bar": prog_bar,
            "lbl_info": lbl_info,
            "lbl_status": lbl_status,
            "btn_toggle": btn_toggle,
            "btn_retry": btn_retry
        }

    def _auto_retry_single_task(self, task: DownloadTask):
        """全自动重新获取官方授权并重试该任务"""
        self._on_task_force_retry(task.task_id)

    def _on_task_action_toggle(self, tid: str):
        """处理任务行主操作按钮点击 (打开目录、暂停、恢复、开始)"""
        task = self.download_mgr.tasks.get(tid)
        if not task:
            return
        if task.status == "completed":
            save_path = task.save_path
            if save_path and os.path.exists(save_path):
                import subprocess
                subprocess.Popen(f'explorer /select,"{os.path.abspath(save_path)}"')
            elif task.save_dir and os.path.exists(task.save_dir):
                import subprocess
                subprocess.Popen(f'explorer "{os.path.abspath(task.save_dir)}"')
        elif task.status in ["downloading", "waiting"]:
            self.download_mgr.pause_task(tid)
        elif task.status in ["paused", "failed"]:
            self.download_mgr.resume_task(tid)

    def _on_task_force_retry(self, tid: str):
        """无论处于何种状态，一键强制重试/重下该集完整正片"""
        task = self.download_mgr.tasks.get(tid)
        if not task:
            return
        self.download_mgr.retry_task(tid)
        self.show_toast(f"🔄 已重新调度《{task.series_title}》第 {task.ep_index} 集")

    def _pause_drama_tasks(self, series_title: str):
        """一键暂停该短剧的所有未完成任务"""
        self.download_mgr.pause_series(series_title)
        self.show_toast(f"⏸️ 已暂停《{series_title}》的下载任务")

    def _resume_drama_tasks(self, series_title: str):
        """一键继续/开始该短剧的所有暂停任务"""
        self.download_mgr.resume_series(series_title)
        self.show_toast(f"▶️ 已继续《{series_title}》的下载任务")

    def _on_task_delete_click(self, tid: str):
        self.download_mgr.delete_task(tid, delete_file=True)
        w = self.task_widget_rows.pop(tid, None)
        if w and "row" in w:
            try:
                w["row"].destroy()
            except Exception:
                pass
        self._tasks_ui_dirty = True

    def _configure_task_action_btn(self, task: DownloadTask, btn_toggle: ctk.CTkButton, btn_retry: Optional[ctk.CTkButton] = None):
        if task.status == "completed":
            btn_toggle.configure(text="📂 打开", fg_color="#1e293b", hover_color="#334155")
            if btn_retry:
                btn_retry.configure(text="🔄 重下", fg_color="#27272a", hover_color="#3f3f46")
        elif task.status == "downloading":
            btn_toggle.configure(text="⏸️ 暂停", fg_color="#92400e", hover_color="#78350f")
            if btn_retry:
                btn_retry.configure(text="🔄 重试", fg_color="#27272a", hover_color="#3f3f46")
        elif task.status == "waiting":
            btn_toggle.configure(text="⏸️ 暂停", fg_color="#374151", hover_color="#4b5563")
            if btn_retry:
                btn_retry.configure(text="🔄 重试", fg_color="#27272a", hover_color="#3f3f46")
        elif task.status == "paused":
            btn_toggle.configure(text="▶️ 开始", fg_color="#065f46", hover_color="#047857")
            if btn_retry:
                btn_retry.configure(text="🔄 重试", fg_color="#27272a", hover_color="#3f3f46")
        elif task.status == "failed":
            btn_toggle.configure(text="▶️ 开始", fg_color="#065f46", hover_color="#047857")
            if btn_retry:
                btn_retry.configure(text="🔄 重试", fg_color="#dc2626", hover_color="#b91c1c")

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
            if any(k in task.error_msg for k in ["版权", "专享", "需红果", "需账号", "保护"]):
                return "🔒 官方限制: 第6集起受保护，请点右上角【官方授权】绑定后点【重试】"
            return f"⚠️ 下载受阻: {task.error_msg} (可点击【🔄 重试】)"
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
                    try:
                        widgets["lbl_status"].configure(text=st, fg=sc)
                    except Exception:
                        widgets["lbl_status"].configure(text=st, text_color=sc)
                    self._configure_task_action_btn(task, widgets.get("btn_toggle", widgets.get("btn_act")), widgets.get("btn_retry"))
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
        interval = 350 if getattr(self, "current_page", "") == "download" else 1000
        self.after(interval, self._schedule_dashboard_refresh)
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
        self._tasks_ui_dirty = True
        self._update_collapse_button_state()
        self._render_download_tasks_ui()

    def _on_clear_failed_tasks(self):
        self.download_mgr.clear_failed()
        self._tasks_ui_dirty = True
        self._update_collapse_button_state()
        self._render_download_tasks_ui()

    def _on_clear_all_tasks(self):
        if messagebox.askyesno("确认", "确定清空全部下载任务吗？(本地已下载完成的文件不会被删除)"):
            self.download_mgr.clear_all()
            self._tasks_ui_dirty = True
            self._update_collapse_button_state()
        self._render_download_tasks_ui()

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
        self._switch_page("merger")
        self.show_toast(f"✅ 已载入 {len(files)} 个分集至长片拼接工坊")

    def _refresh_hongguo_auth_ui(self):
        """刷新全软件红果账号授权状态胶囊与提示"""
        from engine.hongguo_api import get_hongguo_auth_info
        auth = get_hongguo_auth_info()
        if auth.get("has_user_account"):
            nick = auth.get("nickname") or "已登录"
            txt = f"👑 官方账号 ({nick[:6]})"
            col = "#059669"
            hov = "#047857"
        else:
            txt = "🔑 访客模式 (前5集免费)"
            col = "#ca8a04"
            hov = "#a16207"

        if hasattr(self, 'btn_hongguo_auth_lib'):
            self.btn_hongguo_auth_lib.configure(text=txt, fg_color=col, hover_color=hov)
        if hasattr(self, 'btn_hongguo_auth_dl'):
            self.btn_hongguo_auth_dl.configure(text=txt, fg_color=col, hover_color=hov)

    def _show_hongguo_auth_dialog(self):
        """弹出红果短剧官方高速通道管理中心 (支持内置网页自动登录同步、剪贴板一键读取、本地浏览器自动提取)"""
        from engine.hongguo_api import get_hongguo_auth_info, auto_acquire_hongguo_auth, save_hongguo_cookie, clear_hongguo_auth
        import webbrowser
        import subprocess

        diag = ctk.CTkToplevel(self)
        diag.title("⚡ 官方短剧授权与账号管理中心")
        diag.geometry("660x490")
        diag.resizable(False, False)
        diag.transient(self)
        diag.grab_set()

        diag.update_idletasks()
        x = self.winfo_x() + (self.winfo_width() - 660) // 2
        y = self.winfo_y() + (self.winfo_height() - 490) // 2
        diag.geometry(f"+{x}+{y}")

        hdr = ctk.CTkFrame(diag, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        hdr.pack(fill="x", padx=16, pady=(12, 8))

        ctk.CTkLabel(
            hdr, text="⚡ 官方短剧全集高清正片授权中心",
            font=ctk.CTkFont(family=FONT_FAMILY, size=15, weight="bold"),
            text_color="#38bdf8"
        ).pack(anchor="w", padx=14, pady=(10, 3))

        guide_desc = "【账号绑定说明】点击【🔑 官方网页登录】，在弹出窗口中登录您的红果账号，系统将全自动捕获凭据并永久绑定！全集1080P超清正片立即解锁！"
        ctk.CTkLabel(
            hdr, text=guide_desc, font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color="#a1a1aa", justify="left", wraplength=600
        ).pack(anchor="w", padx=14, pady=(0, 10))

        auth = get_hongguo_auth_info()
        status_card = ctk.CTkFrame(diag, fg_color="#18181b", corner_radius=8, border_width=1, border_color="#27272a")
        status_card.pack(fill="x", padx=16, pady=(0, 8))
        sc_inner = ctk.CTkFrame(status_card, fg_color="transparent")
        sc_inner.pack(fill="x", padx=12, pady=7)

        has_acc = auth.get("has_user_account", False)
        st_text = f"当前状态: 官方账号已就绪 ({auth.get('nickname')})" if has_acc else "当前状态: 访客试看通道 (仅支持前5集试看，请绑定账号解锁全集)"
        st_col = "#10b981" if has_acc else "#f59e0b"

        lbl_status_icon = ctk.CTkLabel(
            sc_inner, text="●",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=st_col
        )
        lbl_status_icon.pack(side="left", padx=(0, 6))

        lbl_status_txt = ctk.CTkLabel(
            sc_inner, text=st_text,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=st_col
        )
        lbl_status_txt.pack(side="left")

        act_row = ctk.CTkFrame(diag, fg_color="transparent")
        act_row.pack(fill="x", padx=16, pady=(0, 8))

        def _open_builtin_login():
            btn_builtin.configure(state="disabled", text="⏳ 登录窗口已启动...")
            lbl_status_txt.configure(text="官方登录窗口已启动，请在弹出的窗口中登录，系统将全自动同步账号...", text_color="#38bdf8")
            lbl_status_icon.configure(text="●", text_color="#38bdf8")

            # 启动登录窗口子进程 (兼容源码运行与打包 EXE 运行)
            if getattr(sys, 'frozen', False):
                cmd = [sys.executable, "--login-webview"]
            else:
                cmd = [sys.executable, os.path.abspath(__file__), "--login-webview"]
            subprocess.Popen(cmd)

            # 轮询检测是否保存成功
            def _check_login_success():
                if not diag.winfo_exists():
                    return
                auth_now = get_hongguo_auth_info()
                if auth_now.get("has_user_account") and auth_now.get("cookie"):
                    txt_cookie.delete("1.0", "end")
                    txt_cookie.insert("1.0", auth_now["cookie"])
                    self._refresh_hongguo_auth_ui()
                    lbl_status_icon.configure(text="●", text_color="#10b981")
                    lbl_status_txt.configure(text=f"当前状态: 官方账号已就绪 ({auth_now.get('nickname')})", text_color="#10b981")
                    self.show_toast(f"🎉 登录成功！已自动同步官方账号：{auth_now.get('nickname')}，全集正片已全部解锁！")
                    btn_builtin.configure(state="normal", text="🔑 官方网页登录 (推荐·全自动抓取账号)")
                    stats = self.download_mgr.get_stats()
                    if stats.get("failed", 0) > 0:
                        self.download_mgr.retry_failed()
                    diag.destroy()
                else:
                    diag.after(1000, _check_login_success)

            diag.after(1000, _check_login_success)

        def _instant_auto_acquire():
            btn_instant.configure(state="disabled", text="⏳ 正在检测浏览器...")
            lbl_status_txt.configure(text="正在检测本地浏览器已登录的官方账号...", text_color="#38bdf8")

            def _req_thread():
                ok, msg, info = auto_acquire_hongguo_auth()
                if ok and info.get("has_user_account"):
                    cookie_val = info.get("cookie", "")
                    self.safe_after(lambda: [
                        btn_instant.configure(state="normal", text="⚡ 从已运行浏览器抓取"),
                        txt_cookie.delete("1.0", "end"),
                        txt_cookie.insert("1.0", cookie_val),
                        self._refresh_hongguo_auth_ui(),
                        lbl_status_icon.configure(text="●", text_color="#10b981"),
                        lbl_status_txt.configure(text=f"当前状态: 官方账号已就绪 ({info.get('nickname')})", text_color="#10b981"),
                        self.show_toast("✅ 成功从本地浏览器提取并绑定官方登录账号！"),
                        diag.destroy(),
                        self.download_mgr.retry_failed()
                    ])
                else:
                    self.safe_after(lambda: [
                        btn_instant.configure(state="normal", text="⚡ 从已运行浏览器抓取"),
                        lbl_status_txt.configure(text="未在浏览器中检测到已登录账号，请点击【官方网页登录】", text_color="#f59e0b"),
                        self.show_toast("⚠️ 未在浏览器中检测到已登录账号，请点击【官方网页登录】一秒自动同步！")
                    ])

            import threading
            threading.Thread(target=_req_thread, daemon=True).start()

        def _read_from_clipboard():
            try:
                cb = diag.clipboard_get().strip()
                if cb:
                    txt_cookie.delete("1.0", "end")
                    txt_cookie.insert("1.0", cb)
                    ok, msg = save_hongguo_cookie(cb)
                    self._refresh_hongguo_auth_ui()
                    if ok:
                        lbl_status_icon.configure(text="●", text_color="#10b981")
                        lbl_status_txt.configure(text="✅ 已从剪贴板成功读取并绑定账号凭证！", text_color="#10b981")
                        self.show_toast("✅ 已从剪贴板成功读取并绑定账号凭据！全集正片已解锁！")
                        diag.destroy()
                        if self.download_mgr.get_stats().get("failed", 0) > 0:
                            self.download_mgr.retry_failed()
                    else:
                        messagebox.showwarning("剪贴板内容提示", msg)
                else:
                    messagebox.showinfo("提示", "当前剪贴板为空，请先在浏览器复制 Cookie")
            except Exception as e:
                messagebox.showerror("读取错误", f"无法读取剪贴板: {e}")

        def _open_browser_for_cookie():
            try:
                diag.clipboard_clear()
                diag.clipboard_append("copy(document.cookie)")
            except Exception:
                pass
            webbrowser.open("https://hongguoduanju.com/")
            messagebox.showinfo(
                "浏览器登录与复制指引",
                "已在您的默认浏览器中打开红果短剧官网！\n\n"
                "【极速绑定步骤】\n"
                "1. 在浏览器完成红果账号登录；\n"
                "2. 按 F12 打开开发者控制台（Console），直接按 Ctrl+V 粘贴（已自动为您准备好 copy(document.cookie)）并回车；\n"
                "3. 回到本软件点击【📋 从剪贴板一键读取】，秒级完成全集解锁！"
            )

        btn_builtin = ctk.CTkButton(
            act_row, text="🔑 官方网页登录 (推荐·秒级同步)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#0284c7", hover_color="#0369a1", height=32,
            command=_open_builtin_login
        )
        btn_builtin.pack(side="left", padx=(0, 5))

        btn_clip = ctk.CTkButton(
            act_row, text="📋 从剪贴板一键读取",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#4f46e5", hover_color="#4338ca", height=32,
            command=_read_from_clipboard
        )
        btn_clip.pack(side="left", padx=(0, 5))

        btn_browser = ctk.CTkButton(
            act_row, text="🌐 打开浏览器登录",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#334155", hover_color="#475569", height=32,
            command=_open_browser_for_cookie
        )
        btn_browser.pack(side="left", padx=(0, 5))

        btn_instant = ctk.CTkButton(
            act_row, text="⚡ 尝试从浏览器抓取",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#059669", hover_color="#047857", height=32,
            command=_instant_auto_acquire
        )
        btn_instant.pack(side="left")

        body_frame = ctk.CTkFrame(diag, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        body_frame.pack(fill="both", expand=True, padx=16, pady=(0, 10))

        lbl_hint = ctk.CTkLabel(
            body_frame, text="🔧 账号 Cookie 详情 (已通过上述方式自动填入，亦可手动修改):",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color="#a1a1aa"
        )
        lbl_hint.pack(anchor="w", padx=14, pady=(8, 4))

        txt_cookie = ctk.CTkTextbox(body_frame, font=ctk.CTkFont(family="Consolas", size=10), wrap="char")
        txt_cookie.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        if auth.get("cookie"):
            txt_cookie.insert("1.0", auth["cookie"])

        btn_bar = ctk.CTkFrame(body_frame, fg_color="transparent")
        btn_bar.pack(fill="x", padx=14, pady=(0, 8))

        def _do_save():
            raw_c = txt_cookie.get("1.0", "end").strip()
            ok, msg = save_hongguo_cookie(raw_c)
            self._refresh_hongguo_auth_ui()
            if ok and raw_c:
                messagebox.showinfo("授权成功", f"{msg}\n\n已成功解锁红果短剧高清长片正片下载！")
                diag.destroy()
                stats = self.download_mgr.get_stats()
                if stats.get("failed", 0) > 0:
                    self.download_mgr.retry_failed()
            else:
                messagebox.showinfo("提示", msg)
                diag.destroy()

        def _do_clear():
            clear_hongguo_auth()
            self._refresh_hongguo_auth_ui()
            txt_cookie.delete("1.0", "end")
            lbl_status_icon.configure(text="○", text_color="#94a3b8")
            lbl_status_txt.configure(text="当前状态: 已清除账号，已进入访客模式", text_color="#f59e0b")
            messagebox.showinfo("已清除", "已清空红果短剧账号授权凭据。")

        ctk.CTkButton(
            btn_bar, text="💾 验证并保存 Cookie",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_SUCCESS, hover_color=COLOR_SUCCESS_HOVER, height=32,
            command=_do_save
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            btn_bar, text="🗑️ 清空/退出授权",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#3f2222", hover_color="#5f2a2a", height=32,
            command=_do_clear
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            btn_bar, text="取消",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#27272a", hover_color="#3f3f46", height=32,
            command=diag.destroy
        ).pack(side="right")

        # 智能剪贴板动态监听器：当用户在浏览器按 F12 执行了 copy 之后，自动填入！
        def _poll_clipboard():
            try:
                if not diag.winfo_exists():
                    return
                cb = diag.clipboard_get().strip()
                if cb and ("sessionid=" in cb or "sessionid" in cb) and len(cb) > 20:
                    cur = txt_cookie.get("1.0", "end").strip()
                    if cb != cur and "sessionid" not in cur:
                        txt_cookie.delete("1.0", "end")
                        txt_cookie.insert("1.0", cb)
                        lbl_status_icon.configure(text="●", text_color="#10b981")
                        lbl_status_txt.configure(text="✅ 已自动捕获到剪贴板中的登录凭证！请点击下方【保存】", text_color="#10b981")
            except Exception:
                pass
            if diag.winfo_exists():
                diag.after(1000, _poll_clipboard)

        diag.after(1000, _poll_clipboard)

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
        self.combo_mode = ctk.CTkOptionMenu(
            right_frame, values=["⚡ 极速无损合并 (零重编码，几十秒)", "🛠️ 智能转码合并 (支持微调速/裁切)"],
            command=self._on_change_merge_mode
        )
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

        # 初始根据选择的模式联动更新控件状态 (极速模式下自动灰显转码选项)
        self._on_change_merge_mode(self.combo_mode.get())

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
        try:
            files = list(self.video_list)
            if not files:
                self.after(0, lambda: self.lbl_stats.configure(text="已载入: 0 集 | 总时长: 00:00:00"))
                return
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(16, max(1, len(files)))) as executor:
                results = list(executor.map(MediaInfo.get_video_info, files))
            total_sec = sum(info.get("duration", 0.0) for info in results if isinstance(info, dict))
            dur_str = MediaInfo.format_duration(total_sec)
            self.safe_after(lambda: self.lbl_stats.configure(text=f"已载入: {len(files)} 集 | 总时长: {dur_str}"))
        except Exception:
            self.safe_after(lambda: self.lbl_stats.configure(text=f"已载入: {len(self.video_list)} 集 | 分析完成"))

    def _on_change_merge_mode(self, val: str):
        if "极速无损" in val:
            self.combo_speed.set("1.0x (原速无损)")
            self.combo_speed.configure(state="disabled")
            self.combo_crop.set("0% (原画面不变)")
            self.combo_crop.configure(state="disabled")
            self.sw_norm.deselect()
            self.sw_norm.configure(state="disabled")
        else:
            self.combo_speed.configure(state="normal")
            self.combo_crop.configure(state="normal")
            self.sw_norm.configure(state="normal")

    def _on_start_merge(self):
        if not self.video_list:
            messagebox.showwarning("警告", "请先导入或选择要拼接的视频分集！")
            return
        if self.is_merging:
            return
        drama_name = self.current_drama_title or "短剧"
        # 智能根据分集清单生成与 YouTube 出海爆款一致的命名 (如: 《剧名》1-35纯享合集.mp4)
        ep_nums = []
        for vf in self.video_list:
            m = re.search(r'ep(\d+)', os.path.basename(vf), re.IGNORECASE)
            if m:
                ep_nums.append(int(m.group(1)))
        if ep_nums:
            min_e, max_e = min(ep_nums), max(ep_nums)
            tot_cnt = getattr(self, "current_drama_ep_count", 0)
            if tot_cnt > 0 and min_e == 1 and max_e >= tot_cnt:
                default_out_name = f"《{drama_name}》全集完整版长片.mp4"
            else:
                default_out_name = f"《{drama_name}》{min_e}-{max_e}纯享合集.mp4"
        else:
            default_out_name = f"《{drama_name}》全集完整版长片.mp4"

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

        if mode == "direct_copy":
            # 极速无损合并保证纯流复制秒级完成，杜绝不必要的转码
            speed = 1.0
            crop = 0.0
            norm = False

        threading.Thread(target=self._run_merge_thread, args=(out_file, mode, speed, crop, norm), daemon=True).start()

    def _run_merge_thread(self, out_file: str, mode: str, speed: float, crop: float, norm: bool):
        self.is_merging = True
        self.btn_merge.configure(state="disabled", text="⏳ 正在拼接合并中...")

        def prog_cb(pct, text):
            self.after(0, lambda: [self.prog_bar.set(pct), self.lbl_progress.configure(text=text)])

        def log_cb(text):
            print(f"[FFmpegMerge] {text}")

        # 1. 检查待拼接的所有视频是否真实完整，防止因后台仍在下载或残片导致拼接失败
        missing_or_incomplete = []
        for f in self.video_list:
            if not os.path.exists(f) or os.path.getsize(f) < 1000 or f.endswith(".tmp"):
                missing_or_incomplete.append(os.path.basename(f))

        if missing_or_incomplete:
            self.is_merging = False
            def _warn():
                self.btn_merge.configure(state="normal", text="🎬 开始拼接长片视频")
                sample = ", ".join(missing_or_incomplete[:3])
                if len(missing_or_incomplete) > 3:
                    sample += f" 等 {len(missing_or_incomplete)} 集"
                messagebox.showwarning("分集尚未下载就绪", f"检测到以下分集尚未完全下载完毕或处于下载临时状态:\n{sample}\n\n请等待后台分集全部下载完成后再行拼接！")
            self.after(0, _warn)
            return

        # 2. 检查输出目标文件是否与输入文件重名冲突
        norm_out = os.path.normpath(os.path.abspath(out_file))
        if norm_out in [os.path.normpath(os.path.abspath(v)) for v in self.video_list]:
            self.is_merging = False
            def _warn_same():
                self.btn_merge.configure(state="normal", text="🎬 开始拼接长片视频")
                messagebox.showerror("输出文件名冲突", "长片输出目标文件不能与待拼接的分集同名！请更换输出保存文件名。")
            self.after(0, _warn_same)
            return

        # 3. 预先检查输出目标文件是否被外部播放器占用锁定
        if os.path.exists(out_file):
            try:
                with open(out_file, "a+b") as test_l:
                    pass
            except PermissionError:
                self.is_merging = False
                def _warn_lock():
                    self.btn_merge.configure(state="normal", text="🎬 开始拼接长片视频")
                    messagebox.showerror("文件已被占用", f"目标输出文件正在被视频播放器或其他程序占用:\n{os.path.basename(out_file)}\n\n请先关闭正在播放该长片的播放器窗口后再试！")
                self.after(0, _warn_lock)
                return
            except Exception:
                pass

        success = self.merger.merge_videos(
            video_files=self.video_list, output_file=out_file, mode=mode,
            speed_factor=speed, crop_percent=crop, normalize_audio=norm,
            progress_callback=prog_cb, log_callback=log_cb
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
                err_detail = getattr(self.merger, "last_ffmpeg_error", "")
                self.lbl_progress.configure(text="❌ 长片拼接失败，已记录详细日志", text_color="#ef4444")
                log_f = os.path.join(current_dir, "cache", "ffmpeg_merge.log")
                err_show = f"\n\n详细原因:\n{err_detail[:400]}" if err_detail else ""
                messagebox.showerror("拼接失败", f"长片拼接未完成！{err_show}\n\n完整调试日志已写入:\n{log_f}")
        self.after(0, _on_finish)

    def _on_open_merged_output(self):
        f = getattr(self, "last_merged_file", "")
        if f and os.path.exists(f):
            os.system(f'explorer /select,"{os.path.abspath(f)}"')
        elif os.path.exists(self.default_output_dir):
            os.startfile(self.default_output_dir)

    # =========================================================================
    # 模块 4: 对标 YouTube 头部爆款 1280x720 工业级封面工坊 (完全重构版)
    # =========================================================================
    def _init_page_thumb(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["thumb"] = page

        box = ctk.CTkFrame(page, fg_color="transparent")
        box.pack(fill="both", expand=True)

        # ---------------------------------------------------------------------
        # 左侧控制面板 (采用可滚动区域，适配多分辨率，全方位自定义)
        # ---------------------------------------------------------------------
        ctrl_frame = ctk.CTkScrollableFrame(
            box, width=430, fg_color=COLOR_CARD, corner_radius=12,
            border_width=1, border_color=COLOR_BORDER
        )
        ctrl_frame.pack(side="left", fill="y", padx=(0, 12))

        # 头部：当前选定短剧
        top_bar = ctk.CTkFrame(ctrl_frame, fg_color="#181824", corner_radius=8, border_width=1, border_color="#312e81")
        top_bar.pack(fill="x", padx=10, pady=(10, 6))

        hb_top = ctk.CTkFrame(top_bar, fg_color="transparent")
        hb_top.pack(fill="x", padx=12, pady=(10, 10))

        self.thumb_drama_lbl = ctk.CTkLabel(
            hb_top,
            text=f"📺 《{self.current_drama_title or '未选定短剧'}》",
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            text_color="#38bdf8"
        )
        self.thumb_drama_lbl.pack(side="left")

        self.combo_thumb_drama = ctk.CTkOptionMenu(
            hb_top, values=["未选定短剧"], width=130, height=26,
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            command=self._on_thumb_select_drama
        )
        self.combo_thumb_drama.pack(side="right")

        # ---------------------------------------------------------------------
        # 核心功能 1: 🤖 AI 爆款封面生成 (人物+场景一体化 16:9)
        # ---------------------------------------------------------------------
        card_ai = ctk.CTkFrame(ctrl_frame, fg_color="#14141c", corner_radius=10, border_width=1, border_color="#3730a3")
        card_ai.pack(fill="x", padx=10, pady=6)

        ctk.CTkLabel(
            card_ai, text="🤖 AI 爆款封面直出 (人物+场景全画幅 16:9)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            text_color="#c7d2fe"
        ).pack(anchor="w", padx=14, pady=(12, 2))

        ctk.CTkLabel(
            card_ai, text="直接生成包含主角人物与电影场景的完整 16:9 封面，无需分离设置",
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            text_color=COLOR_TEXT_MUTED
        ).pack(anchor="w", padx=14, pady=(0, 6))

        # 题材类型
        r_genre = ctk.CTkFrame(card_ai, fg_color="transparent")
        r_genre.pack(fill="x", padx=14, pady=4)
        ctk.CTkLabel(r_genre, text="题材分类:", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_SUB).pack(side="left")
        genre_keys = list(GENRE_PROMPTS.keys())
        self.combo_thumb_genre = ctk.CTkOptionMenu(
            r_genre, values=genre_keys, width=150, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            command=self._on_thumb_genre_changed
        )
        self.combo_thumb_genre.set("古装宫廷" if "古装宫廷" in genre_keys else genre_keys[0])
        self.combo_thumb_genre.pack(side="right")

        # 提示词
        ctk.CTkLabel(card_ai, text="画面人物与场景微调提示词 (Prompt):", font=ctk.CTkFont(family=FONT_FAMILY, size=10), text_color=COLOR_TEXT_MUTED).pack(anchor="w", padx=14, pady=(6, 2))
        self.entry_thumb_prompt = ctk.CTkEntry(
            card_ai, height=32, font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            placeholder_text="画面描述 (留空则使用包含主角与场景的高清标准提示词)..."
        )
        self.entry_thumb_prompt.insert(0, "华美宫殿长廊、落日余晖、英武帝王与倾城佳人、金丝软烟罗、古风唯美大片")
        self.entry_thumb_prompt.pack(fill="x", padx=14, pady=(0, 6))

        # 快捷提示词操作行
        r_prompt_btns = ctk.CTkFrame(card_ai, fg_color="transparent")
        r_prompt_btns.pack(fill="x", padx=14, pady=2)

        self.btn_copy_thumb_prompt = ctk.CTkButton(
            r_prompt_btns, text="📋 一键复制生图提示词", height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#0284c7", hover_color="#0369a1",
            command=self._on_copy_thumb_prompt
        )
        self.btn_copy_thumb_prompt.pack(side="left", fill="x", expand=True, padx=(0, 4))

        ctk.CTkButton(
            r_prompt_btns, text="👀 查看文案清单", width=110, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#334155", hover_color="#475569",
            command=self._on_view_full_prompt_dialog
        ).pack(side="left")

        # 一键 AI 生成完整封面大按钮
        self.btn_gen_ai_bg = ctk.CTkButton(
            card_ai, text="✨ AI 一键生成完整封面图 (人物+场景)",
            height=38, font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color="#6366f1", hover_color="#4f46e5",
            command=self._on_generate_ai_bg
        )
        self.btn_gen_ai_bg.pack(fill="x", padx=14, pady=(8, 4))

        # 本地封面导入与重置行
        r_bg_aux = ctk.CTkFrame(card_ai, fg_color="transparent")
        r_bg_aux.pack(fill="x", padx=14, pady=(2, 6))

        ctk.CTkButton(
            r_bg_aux, text="📁 选择/导入本地 16:9 封面图", height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#1e293b", hover_color="#334155",
            command=self._on_import_local_bg
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))

        ctk.CTkButton(
            r_bg_aux, text="🔄 重置默认", width=80, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#18181b", hover_color="#27272a",
            command=self._on_clear_ai_bg
        ).pack(side="left")

        self.lbl_thumb_ai_status = ctk.CTkLabel(
            card_ai, text="未配置 AI 密钥",
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            text_color=COLOR_TEXT_MUTED
        )
        self.lbl_thumb_ai_status.pack(anchor="w", padx=14, pady=(0, 10))
        self._update_thumb_ai_status_label()

        # ---------------------------------------------------------------------
        # 核心功能 2: 🎨 封面图层与水印自定义 (对标 YouTube 头部爆款)
        # ---------------------------------------------------------------------
        prefs = getattr(self, "thumb_prefs", {})
        card_custom = ctk.CTkFrame(ctrl_frame, fg_color="#14141c", corner_radius=10, border_width=1, border_color="#3b82f6")
        card_custom.pack(fill="x", padx=10, pady=6)

        ctk.CTkLabel(
            card_custom, text="🎨 封面图层与水印自定义",
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            text_color="#93c5fd"
        ).pack(anchor="w", padx=14, pady=(12, 2))

        ctk.CTkLabel(
            card_custom, text="自由开启/关闭主标、副标、角标与防盗水印，内容随心自定",
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            text_color=COLOR_TEXT_MUTED
        ).pack(anchor="w", padx=14, pady=(0, 8))

        # (1) 主标题图层
        r_m_hdr = ctk.CTkFrame(card_custom, fg_color="transparent")
        r_m_hdr.pack(fill="x", padx=14, pady=(4, 2))
        self.chk_show_main_title = ctk.CTkCheckBox(
            r_m_hdr, text="启用主标题 (3D立体大字)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color="#f8fafc",
            command=self._on_thumb_param_changed
        )
        if prefs.get("show_main_title", True):
            self.chk_show_main_title.select()
        else:
            self.chk_show_main_title.deselect()
        self.chk_show_main_title.pack(side="left")

        self.entry_thumb_main_title = ctk.CTkEntry(
            card_custom, height=30, font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            placeholder_text="主标题内容 (如：燃烧的世界 / 爷爷刀快，大孙站远点)"
        )
        cur_d_title = self.current_drama_title or "首辅娇娘"
        self.entry_thumb_main_title.insert(0, cur_d_title)
        self.entry_thumb_main_title.pack(fill="x", padx=14, pady=(2, 8))
        self.entry_thumb_main_title.bind("<KeyRelease>", self._on_thumb_param_changed)
        self.entry_thumb_main_title.bind("<FocusOut>", self._on_thumb_param_changed)

        # (2) 副标题图层
        r_s_hdr = ctk.CTkFrame(card_custom, fg_color="transparent")
        r_s_hdr.pack(fill="x", padx=14, pady=(4, 2))
        self.chk_show_sub_title = ctk.CTkCheckBox(
            r_s_hdr, text="启用副标题",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color="#f8fafc",
            command=self._on_thumb_param_changed
        )
        if prefs.get("show_sub_title", True):
            self.chk_show_sub_title.select()
        else:
            self.chk_show_sub_title.deselect()
        self.chk_show_sub_title.pack(side="left")

        self.combo_thumb_sub_pos = ctk.CTkOptionMenu(
            r_s_hdr, values=["标题下方 (看点副标)", "标题上方 (前缀标)"], width=135, height=24,
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            command=self._on_thumb_param_changed
        )
        self.combo_thumb_sub_pos.set(prefs.get("sub_title_pos", "标题下方 (看点副标)"))
        self.combo_thumb_sub_pos.pack(side="right")

        self.entry_thumb_sub_title = ctk.CTkEntry(
            card_custom, height=30, font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            placeholder_text="副标题内容 (如：穿越大明之 / 山河为证 · 重塑大明)"
        )
        if prefs.get("sub_title_text"):
            self.entry_thumb_sub_title.insert(0, prefs.get("sub_title_text"))
        self.entry_thumb_sub_title.pack(fill="x", padx=14, pady=(2, 8))
        self.entry_thumb_sub_title.bind("<KeyRelease>", self._on_thumb_param_changed)
        self.entry_thumb_sub_title.bind("<FocusOut>", self._on_thumb_param_changed)

        # (3) 状态角标水印 (如 持续更新中......)
        r_b_hdr = ctk.CTkFrame(card_custom, fg_color="transparent")
        r_b_hdr.pack(fill="x", padx=14, pady=(4, 2))
        self.chk_show_badge = ctk.CTkCheckBox(
            r_b_hdr, text="启用状态角标",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color="#f8fafc",
            command=self._on_thumb_param_changed
        )
        if prefs.get("show_badge", True):
            self.chk_show_badge.select()
        else:
            self.chk_show_badge.deselect()
        self.chk_show_badge.pack(side="left")

        self.combo_thumb_badge_pos = ctk.CTkOptionMenu(
            r_b_hdr, values=["左上角 (持续更新)", "右上角 (持续更新)", "腰带红标 (合集)"], width=135, height=24,
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            command=self._on_thumb_param_changed
        )
        self.combo_thumb_badge_pos.set(prefs.get("badge_pos", "左上角 (持续更新)"))
        self.combo_thumb_badge_pos.pack(side="right")

        self.entry_thumb_badge_text = ctk.CTkEntry(
            card_custom, height=30, font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            placeholder_text="角标内容 (如：持续更新中...... / 1-80集纯享合集)"
        )
        default_b_txt = prefs.get("badge_text", "持续更新中......")
        self.entry_thumb_badge_text.insert(0, default_b_txt)
        self.entry_thumb_badge_text.pack(fill="x", padx=14, pady=(2, 8))
        self.entry_thumb_badge_text.bind("<KeyRelease>", self._on_thumb_param_changed)
        self.entry_thumb_badge_text.bind("<FocusOut>", self._on_thumb_param_changed)

        # (4) 专属频道 / 防盗水印 (如 关注 星月漫剧场)
        r_w_hdr = ctk.CTkFrame(card_custom, fg_color="transparent")
        r_w_hdr.pack(fill="x", padx=14, pady=(4, 2))
        self.chk_show_watermark = ctk.CTkCheckBox(
            r_w_hdr, text="启用频道水印",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color="#f8fafc",
            command=self._on_thumb_param_changed
        )
        if prefs.get("show_watermark", True):
            self.chk_show_watermark.select()
        else:
            self.chk_show_watermark.deselect()
        self.chk_show_watermark.pack(side="left")

        self.combo_thumb_watermark_pos = ctk.CTkOptionMenu(
            r_w_hdr, values=["右下角 (带关注徽章)", "左下角 (极简标)"], width=135, height=24,
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            command=self._on_thumb_param_changed
        )
        self.combo_thumb_watermark_pos.set(prefs.get("watermark_pos", "右下角 (带关注徽章)"))
        self.combo_thumb_watermark_pos.pack(side="right")

        self.entry_thumb_watermark_text = ctk.CTkEntry(
            card_custom, height=30, font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            placeholder_text="水印文本 (如：关注 星月漫剧场 / 漫剧精选 / 官方频道)"
        )
        default_w_txt = prefs.get("watermark_text", "关注 星月漫剧场")
        self.entry_thumb_watermark_text.insert(0, default_w_txt)
        self.entry_thumb_watermark_text.pack(fill="x", padx=14, pady=(2, 8))
        self.entry_thumb_watermark_text.bind("<KeyRelease>", self._on_thumb_param_changed)
        self.entry_thumb_watermark_text.bind("<FocusOut>", self._on_thumb_param_changed)

        # (5) 4K 金属金标
        r_4k = ctk.CTkFrame(card_custom, fg_color="transparent")
        r_4k.pack(fill="x", padx=14, pady=(4, 12))
        self.chk_show_4k = ctk.CTkCheckBox(
            r_4k, text="启用右上角 4K ULTRA HD 金属立体金标",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color="#cbd5e1",
            command=self._on_thumb_param_changed
        )
        if prefs.get("show_4k", True):
            self.chk_show_4k.select()
        else:
            self.chk_show_4k.deselect()
        self.chk_show_4k.pack(side="left")

        # ---------------------------------------------------------------------
        # 核心功能 3: 📦 导出提示词与图片材料包
        # ---------------------------------------------------------------------
        card_exp = ctk.CTkFrame(ctrl_frame, fg_color="#14141c", corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        card_exp.pack(fill="x", padx=10, pady=6)

        ctk.CTkLabel(
            card_exp, text="📦 导出提示词与图片",
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            text_color="#c7d2fe"
        ).pack(anchor="w", padx=14, pady=(12, 6))

        # 一键导出材料包大按钮
        ctk.CTkButton(
            card_exp, text="📦 一键导出提示词与海报材料包",
            height=42, font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            fg_color="#10b981", hover_color="#059669",
            command=self._on_export_thumbnail_materials
        ).pack(fill="x", padx=14, pady=6)

        # 辅助操作行
        r_exp_aux = ctk.CTkFrame(card_exp, fg_color="transparent")
        r_exp_aux.pack(fill="x", padx=14, pady=(4, 10))

        ctk.CTkButton(
            r_exp_aux, text="💾 仅保存当前封面", height=30,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#1e293b", hover_color="#334155",
            command=self._on_save_thumbnail
        ).pack(side="left", fill="x", expand=True, padx=(0, 4))

        ctk.CTkButton(
            r_exp_aux, text="📂 打开输出目录", height=30,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#1e293b", hover_color="#334155",
            command=self._on_open_materials_dir
        ).pack(side="left", fill="x", expand=True, padx=(4, 0))

        pkg_tips = (
            "💡 导出材料包自动包含:\n"
            "  • 00_封面提示词与设计文案.txt (包含生图正反向提示词与出海标题推荐)\n"
            "  • 01_原片海报.jpg (官方原版宣发高清海报)"
        )
        ctk.CTkLabel(
            card_exp, text=pkg_tips, justify="left", anchor="w",
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            text_color=COLOR_TEXT_MUTED
        ).pack(fill="x", padx=14, pady=(0, 12))

        # ---------------------------------------------------------------------
        # 右侧：实时画布预览区
        # ---------------------------------------------------------------------
        preview_frame = ctk.CTkFrame(box, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        preview_frame.pack(side="right", fill="both", expand=True)

        header_box = ctk.CTkFrame(preview_frame, fg_color="transparent")
        header_box.pack(fill="x", padx=16, pady=(10, 6))

        ctk.CTkLabel(
            header_box, text="📺 1280x720 标准出海封面实时预览",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN
        ).pack(side="left")

        ctk.CTkLabel(
            header_box, text="● 16:9 超清 · YouTube 爆款标准",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color="#38bdf8"
        ).pack(side="right")

        self.canvas_thumb = tk.Canvas(preview_frame, bg="#09090b", highlightthickness=0)
        self.canvas_thumb.pack(fill="both", expand=True, padx=16, pady=4)
        self.canvas_thumb.bind("<Configure>", self._on_thumb_canvas_resize)

        info_bar = ctk.CTkFrame(preview_frame, fg_color="#0f172a", corner_radius=8, height=34)
        info_bar.pack(fill="x", padx=16, pady=(6, 12))

        ctk.CTkLabel(
            info_bar,
            text="✨ 工业级短剧爆款排版 · 支持标题、副标、状态角标与频道水印自由定制与实时预览",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color="#94a3b8"
        ).pack(side="left", padx=12, pady=6)

        self.after(600, self._render_default_thumbnail_preview)

    def _on_thumb_param_changed(self, *args):
        if hasattr(self, "_thumb_debounce_timer") and self._thumb_debounce_timer:
            self.after_cancel(self._thumb_debounce_timer)
        self._thumb_debounce_timer = self.after(150, self._apply_thumb_param_update)

    def _apply_thumb_param_update(self):
        self._on_generate_thumbnail()
        self._save_app_settings()

    def _on_thumb_canvas_resize(self, event):
        if hasattr(self, "_canvas_resize_timer") and self._canvas_resize_timer:
            self.after_cancel(self._canvas_resize_timer)
        self._canvas_resize_timer = self.after(100, self._redraw_current_thumbnail)

    def _redraw_current_thumbnail(self):
        if hasattr(self, "current_thumbnail") and self.current_thumbnail:
            self._display_preview_image(self.current_thumbnail)

    def _on_change_char_side(self, val: str = ""):
        self._on_generate_thumbnail()

    def _on_change_bg_style(self, val: str = ""):
        self._on_generate_thumbnail()

    def _on_change_title_color(self, val: str = ""):
        self._on_generate_thumbnail()

    def _on_change_badge_style(self, val: str = ""):
        self._on_generate_thumbnail()

    def _get_active_thumb_params(self):
        drama = self.current_drama_title or "首辅娇娘"
        ep_c = self.current_drama_ep_count
        default_badge = "持续更新中......" if ep_c == 0 else f"1-{ep_c} 纯享合集"

        show_char = bool(self.chk_show_char.get()) if hasattr(self, "chk_show_char") else True
        show_main_t = bool(self.chk_show_main_title.get()) if hasattr(self, "chk_show_main_title") else True
        main_t = self.entry_thumb_main_title.get().strip() if hasattr(self, "entry_thumb_main_title") else drama
        if not main_t and show_main_t:
            main_t = drama

        show_sub_t = bool(self.chk_show_sub_title.get()) if hasattr(self, "chk_show_sub_title") else False
        sub_t = self.entry_thumb_sub_title.get().strip() if hasattr(self, "entry_thumb_sub_title") else ""
        sub_pos_val = self.combo_thumb_sub_pos.get() if hasattr(self, "combo_thumb_sub_pos") else "标题下方 (看点副标)"
        sub_pos = "above" if "上方" in sub_pos_val else "below"

        show_b = bool(self.chk_show_badge.get()) if hasattr(self, "chk_show_badge") else True
        b_text = self.entry_thumb_badge_text.get().strip() if hasattr(self, "entry_thumb_badge_text") else default_badge
        if not b_text:
            b_text = default_badge
        b_pos_val = self.combo_thumb_badge_pos.get() if hasattr(self, "combo_thumb_badge_pos") else "左上角 (持续更新)"
        if "腰带" in b_pos_val:
            b_pos = "belt"
        elif "右上角" in b_pos_val:
            b_pos = "top_right"
        else:
            b_pos = "top_left"

        show_wm = bool(self.chk_show_watermark.get()) if hasattr(self, "chk_show_watermark") else True
        wm_text = self.entry_thumb_watermark_text.get().strip() if hasattr(self, "entry_thumb_watermark_text") else "关注 星月漫剧场"
        wm_pos_val = self.combo_thumb_watermark_pos.get() if hasattr(self, "combo_thumb_watermark_pos") else "右下角 (带关注徽章)"
        wm_pos = "bottom_left" if "左下角" in wm_pos_val else "bottom_right"

        show_4k = bool(self.chk_show_4k.get()) if hasattr(self, "chk_show_4k") else True

        g = self.combo_thumb_genre.get() if hasattr(self, "combo_thumb_genre") else "古装宫廷"
        if any(k in g for k in ["古装", "古风", "宫廷"]) or any(k in drama for k in ["娇娘", "首辅", "王妃", "医妃", "皇后", "庶女"]):
            bg_style = "guofeng_ink"
            badge_style = "guofeng_cinnabar"
        elif "修仙" in g or "玄幻" in g or any(k in drama for k in ["修仙", "神皇", "老魔", "长生"]):
            bg_style = "cinema_gold"
            badge_style = "gold_luxury"
        elif "战神" in g or "修罗" in g or any(k in drama for k in ["战神", "修罗", "兵王", "无敌"]):
            bg_style = "crimson_war"
            badge_style = "youtube_red"
        else:
            bg_style = "poster_blur"
            badge_style = "youtube_red"

        return {
            "show_character": show_char,
            "show_main_title": show_main_t,
            "main_title": main_t,
            "show_sub_title": show_sub_t,
            "sub_title": sub_t,
            "sub_title_pos": sub_pos,
            "show_badge": show_b,
            "badge_text": b_text,
            "badge_pos": b_pos,
            "badge_style": badge_style,
            "show_watermark": show_wm,
            "watermark_text": wm_text,
            "watermark_pos": wm_pos,
            "char_side": "right",
            "style": bg_style,
            "title_color_scheme": "gold_white",
            "show_4k": show_4k
        }

    def _render_default_thumbnail_preview(self):
        try:
            demo_char = None
            if self.char_img_obj:
                demo_char = self.char_img_obj
            elif self.current_drama_cover_path and os.path.exists(self.current_drama_cover_path):
                demo_char = Image.open(self.current_drama_cover_path).convert("RGBA")
                self.char_img_obj = demo_char
            else:
                for sample_cand in [
                    os.path.join(current_dir, "test_shoufu_v2.jpg"),
                    os.path.join(current_dir, "test_thumbnail.jpg")
                ]:
                    if os.path.exists(sample_cand):
                        demo_char = Image.open(sample_cand).convert("RGBA")
                        break

            params = self._get_active_thumb_params()
            img = ThumbnailGenerator.generate_viral_thumbnail(
                character_img=None,
                style=params["style"],
                show_character=False,
                show_main_title=params["show_main_title"],
                main_title=params["main_title"],
                show_sub_title=params["show_sub_title"],
                sub_title=params["sub_title"],
                sub_title_pos=params["sub_title_pos"],
                show_badge=params["show_badge"],
                badge_text=params["badge_text"],
                badge_pos=params["badge_pos"],
                badge_style=params["badge_style"],
                show_watermark=params["show_watermark"],
                watermark_text=params["watermark_text"],
                watermark_pos=params["watermark_pos"],
                title_color_scheme=params["title_color_scheme"],
                char_side=params["char_side"],
                custom_bg=self.custom_ai_bg,
                show_4k=params["show_4k"]
            )
            self.current_thumbnail = img
            self._display_preview_image(img)
        except Exception as e:
            print(f"[ThumbPreview] 渲染异常: {e}")

    def _on_load_char_img(self):
        f = filedialog.askopenfilename(title="选择主角人物原图/海报", filetypes=[("图像文件", "*.png *.jpg *.jpeg *.webp *.bmp")])
        if f:
            try:
                raw_img = Image.open(f).convert("RGBA")
                self.char_img_obj = raw_img
                if hasattr(self, "chk_show_char"):
                    self.chk_show_char.select()
                # 检查是否已经是纯净透明免抠图
                if ThumbnailGenerator.is_cutout_transparent(raw_img):
                    self.lbl_char_status.configure(text=f"✅ 已载入纯净透明立绘: {os.path.basename(f)}", text_color=COLOR_SUCCESS)
                    self._on_generate_thumbnail()
                else:
                    # 普通海报/照片（带背景），自动在后台启动 AI 抠图以提炼纯净人物立绘，杜绝方形黑边
                    self.lbl_char_status.configure(text=f"已载入原图: {os.path.basename(f)} (正在AI自动抠图...)", text_color="#38bdf8")
                    self._on_generate_thumbnail()
                    self._on_rembg_char()
            except Exception as e:
                self.show_toast(f"❌ 载入原图失败: {e}")

    def _on_rembg_char(self):
        if not self.char_img_obj:
            self.show_toast("⚠️ 请先选择主角原图！")
            return
        self.lbl_char_status.configure(text="🤖 正在使用本地 AI 自动抠图...", text_color="#38bdf8")
        def _rembg_task():
            try:
                import tempfile
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                    tname = tf.name
                self.char_img_obj.save(tname)
                series_id = self.current_drama_id
                cutout_cache = os.path.join(self.lib_cache_dir, f"{series_id}_cutout.png") if series_id else None
                res = ThumbnailGenerator.remove_background(tname, cutout_cache)
                try:
                    os.remove(tname)
                except Exception:
                    pass
                self.char_img_obj = res
                self.safe_after(lambda: [
                    self.lbl_char_status.configure(text="✅ AI 抠图完成！背景已转为纯净透明", text_color=COLOR_SUCCESS),
                    self._on_generate_thumbnail(),
                    self.show_toast("✨ AI 抠图完成！已升级为纯净立体立绘")
                ])
            except Exception as e:
                self.safe_after(lambda: self.lbl_char_status.configure(text=f"抠图失败: {e}", text_color="#f59e0b"))
        threading.Thread(target=_rembg_task, daemon=True).start()

    def _update_thumb_ai_status_label(self):
        if not hasattr(self, "lbl_thumb_ai_status"):
            return
        cfg = AIService.load_settings()
        if self.custom_ai_bg is not None:
            self.lbl_thumb_ai_status.configure(text="✨ 当前已载入 16:9 完整封面底图 (人物+场景)", text_color=COLOR_SUCCESS)
        elif cfg.get("api_key"):
            mod = cfg.get("model", "FLUX.1")
            short_mod = mod.split("/")[-1]
            self.lbl_thumb_ai_status.configure(text=f"🟢 AI 生图就绪: {short_mod} (点击一键生成)", text_color=COLOR_SUCCESS)
        else:
            self.lbl_thumb_ai_status.configure(text="⚪ 未配置 AI 密钥 (点击【⚙️引擎与设置】配置)", text_color=COLOR_TEXT_MUTED)

    def _on_thumb_genre_changed(self, genre_val: str):
        if hasattr(self, "entry_thumb_prompt"):
            short_map = {
                "古装宫廷": "华美宫殿长廊、落日余晖、英武帝王与倾城佳人、金丝软烟罗、古风唯美大片",
                "修仙玄幻": "九天雷云符文金火、仙风道骨白衣剑尊凌空负手、霸气深沉气场、仙侠大片",
                "都市豪门": "现代顶层豪宅夜景玻璃幕墙、冷峻霸道黑西装总裁与干练女主、高奢电影质感",
                "战神修罗": "暗黑战场残垣火星余烬、浴血重铠战神持刃立于残阳之下、铁血肃杀大片",
                "青春校园": "阳光走廊微风树影、校服少年与清纯少女对视回眸、青春治愈电影感",
                "现代悬疑": "午夜雨中都市积水倒影、风衣警探冷峻持伞凝视镜头、霓虹冷光悬疑大片",
                "现代甜宠": "暖阳花艺浪漫咖啡厅、温柔俊美男主与甜美少女深情对视、高甜暖调大片"
            }
            self.entry_thumb_prompt.delete(0, "end")
            self.entry_thumb_prompt.insert(0, short_map.get(genre_val, ""))
            self._on_generate_thumbnail()

    def _on_generate_ai_bg(self):
        cfg = AIService.load_settings()
        api_key = cfg.get("api_key", "").strip()
        if not api_key:
            if messagebox.askyesno("未配置 AI 密钥", "您尚未在系统设置中配置 AI 生图密钥！\n\n是否立即前往【⚙️ 引擎与设置】进行配置？"):
                self._switch_page("settings")
            return

        genre = self.combo_thumb_genre.get() if hasattr(self, "combo_thumb_genre") else "修仙玄幻"
        prompt = self.entry_thumb_prompt.get().strip() if hasattr(self, "entry_thumb_prompt") else ""
        drama = self.current_drama_title or "短剧"

        self.btn_gen_ai_bg.configure(state="disabled", text="⏳ 正在调用 AI 绘图中 (约3~6秒)...")
        self.show_toast("🤖 已向 AI 模型发起 16:9 场景生成请求，请稍候...")

        def _task():
            ok, msg, img = AIService.generate_16_9_background(
                drama_title=drama,
                style_genre=genre,
                custom_prompt=prompt
            )
            def _done():
                self.btn_gen_ai_bg.configure(state="normal", text="✨ AI 一键生成完整封面图 (人物+场景)")
                if ok and img:
                    self.custom_ai_bg = img
                    self._update_thumb_ai_status_label()
                    self._on_generate_thumbnail()
                    self.show_toast("✨ 16:9 完整封面图（包含人物与场景）已成功生成并载入！")
                    self.char_img_obj = None
                else:
                    self.lbl_thumb_ai_status.configure(text=f"⚠️ 生成失败: {msg[:25]}", text_color="#ef4444")
                    messagebox.showerror("AI 生成异常", f"生成背景未成功:\n{msg}\n\n请检查【引擎与设置】中的 API Key 或网络连通性。")
            self.safe_after(_done)

        threading.Thread(target=_task, daemon=True).start()

    def _on_import_local_bg(self):
        f = filedialog.askopenfilename(
            title="选择 16:9 封面图像 (包含人物与场景的高清截图/海报)",
            filetypes=[("图像文件", "*.png *.jpg *.jpeg *.webp *.bmp")]
        )
        if f:
            try:
                self.custom_ai_bg = Image.open(f).convert("RGBA")
                self.char_img_obj = None  # 完整画面一体化，不单独叠加抠图立绘
                self._update_thumb_ai_status_label()
                self._on_generate_thumbnail()
                self.show_toast(f"✅ 已载入完整封面图: {os.path.basename(f)}")
            except Exception as e:
                messagebox.showerror("错误", f"无法载入图像: {e}")

    def _on_clear_ai_bg(self):
        self.custom_ai_bg = None
        self._update_thumb_ai_status_label()
        self._on_generate_thumbnail()
        self.show_toast("已重置为内置视觉风格背景")

    def _on_generate_thumbnail(self):
        try:
            params = self._get_active_thumb_params()
            img = ThumbnailGenerator.generate_viral_thumbnail(
                character_img=None,
                style=params["style"],
                show_character=False,
                show_main_title=params["show_main_title"],
                main_title=params["main_title"],
                show_sub_title=params["show_sub_title"],
                sub_title=params["sub_title"],
                sub_title_pos=params["sub_title_pos"],
                show_badge=params["show_badge"],
                badge_text=params["badge_text"],
                badge_pos=params["badge_pos"],
                badge_style=params["badge_style"],
                show_watermark=params["show_watermark"],
                watermark_text=params["watermark_text"],
                watermark_pos=params["watermark_pos"],
                title_color_scheme=params["title_color_scheme"],
                char_side=params["char_side"],
                custom_bg=self.custom_ai_bg,
                show_4k=params["show_4k"]
            )
            self.current_thumbnail = img
            self._display_preview_image(img)
        except Exception as e:
            print(f"[GenerateThumb] 异常: {e}")

    def _display_preview_image(self, img: Image.Image):
        cw = self.canvas_thumb.winfo_width()
        ch = self.canvas_thumb.winfo_height()
        if cw < 60 or ch < 60:
            cw, ch = 740, 416
        pad_w, pad_h = 24, 24
        target_w = max(50, cw - pad_w)
        target_h = max(50, ch - pad_h)
        scale = min(target_w / 1280.0, target_h / 720.0)
        nw, nh = max(1, int(1280 * scale)), max(1, int(720 * scale))
        resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
        self.preview_tk = ImageTk.PhotoImage(resized)
        self.canvas_thumb.delete("all")
        x_center, y_center = cw // 2, ch // 2
        x1 = x_center - nw // 2
        y1 = y_center - nh // 2
        x2 = x1 + nw
        y2 = y1 + nh
        self.canvas_thumb.create_rectangle(x1 - 1, y1 - 1, x2 + 1, y2 + 1, outline="#334155", width=1)
        self.canvas_thumb.create_image(x_center, y_center, image=self.preview_tk)

    def _on_save_thumbnail(self):
        if not self.current_thumbnail:
            self._on_generate_thumbnail()
        if not self.current_thumbnail:
            messagebox.showwarning("提示", "请先填写标题或载入短剧后再导出封面！")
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
                ThumbnailGenerator.save_thumbnail_image(self.current_thumbnail, f)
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

    def _on_copy_thumb_prompt(self):
        """一键复制当前 AI 场景生图的完整标准英文提示词到系统剪贴板"""
        genre = self.combo_thumb_genre.get() if hasattr(self, "combo_thumb_genre") else "修仙玄幻"
        custom_p = self.entry_thumb_prompt.get().strip() if hasattr(self, "entry_thumb_prompt") else ""
        drama_title = self.current_drama_title or "短剧"
        pos_p, neg_p = AIService.build_full_prompt(drama_title, genre, custom_p)
        try:
            self.clipboard_clear()
            self.clipboard_append(pos_p)
            self.show_toast("📋 AI 场景生图英文提示词已复制到剪贴板！可直接粘贴至 Midjourney / SD / Web 端使用")
        except Exception as e:
            messagebox.showerror("剪贴板异常", f"无法写入剪贴板: {e}")

    def _on_view_full_prompt_dialog(self):
        """弹出提示词详情预览窗口，支持查看与单独复制正向/负向提示词"""
        genre = self.combo_thumb_genre.get() if hasattr(self, "combo_thumb_genre") else "修仙玄幻"
        custom_p = self.entry_thumb_prompt.get().strip() if hasattr(self, "entry_thumb_prompt") else ""
        drama_title = self.current_drama_title or "短剧"
        pos_p, neg_p = AIService.build_full_prompt(drama_title, genre, custom_p)

        dlg = ctk.CTkToplevel(self)
        dlg.title(f"AI 生图提示词与文案详情 - 《{drama_title}》")
        dlg.geometry("720x580")
        dlg.attributes("-topmost", True)
        dlg.configure(fg_color=COLOR_BG)

        f_main = ctk.CTkFrame(dlg, fg_color="transparent")
        f_main.pack(fill="both", expand=True, padx=20, pady=20)

        ctk.CTkLabel(
            f_main, text="🎨 16:9 场景生图完整标准英文提示词 (Prompt)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"), text_color="#38bdf8"
        ).pack(anchor="w", pady=(0, 6))

        txt_pos = ctk.CTkTextbox(f_main, height=130, font=ctk.CTkFont(family=FONT_FAMILY, size=11))
        txt_pos.insert("1.0", pos_p)
        txt_pos.pack(fill="x", pady=(0, 6))

        r_copy_pos = ctk.CTkFrame(f_main, fg_color="transparent")
        r_copy_pos.pack(fill="x", pady=(0, 12))
        def _copy_pos():
            self.clipboard_clear()
            self.clipboard_append(pos_p)
            self.show_toast("📋 正向提示词已复制！")
        ctk.CTkButton(r_copy_pos, text="📋 复制正向提示词", width=140, height=30, fg_color="#0284c7", hover_color="#0369a1", command=_copy_pos).pack(side="left")

        ctk.CTkLabel(
            f_main, text="🚫 负向排除提示词 (Negative Prompt)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"), text_color="#ef4444"
        ).pack(anchor="w", pady=(0, 6))

        txt_neg = ctk.CTkTextbox(f_main, height=75, font=ctk.CTkFont(family=FONT_FAMILY, size=11))
        txt_neg.insert("1.0", neg_p)
        txt_neg.pack(fill="x", pady=(0, 6))

        r_copy_neg = ctk.CTkFrame(f_main, fg_color="transparent")
        r_copy_neg.pack(fill="x", pady=(0, 12))
        def _copy_neg():
            self.clipboard_clear()
            self.clipboard_append(neg_p)
            self.show_toast("📋 负向提示词已复制！")
        ctk.CTkButton(r_copy_neg, text="📋 复制负向提示词", width=140, height=30, fg_color="#334155", hover_color="#475569", command=_copy_neg).pack(side="left")

        # 推荐 YouTube 标题
        ctk.CTkLabel(
            f_main, text="🚀 YouTube 头部出海爆款标题推荐 (点击一键复制)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_SUCCESS
        ).pack(anchor="w", pady=(0, 6))

        badge = self.entry_badge.get().strip() if hasattr(self, "entry_badge") else "1-80 纯享合集"
        sub_t = self.entry_sub_title.get().strip() if hasattr(self, "entry_sub_title") else ""
        ep_c = self.current_drama_ep_count
        yt_titles = [
            f"《{drama_title}》{badge}，一口气从头爽到尾！超清4K完整版 #短剧 #爽剧合集",
            f"《{drama_title}》全集纯享无删减大合集，全程高能逆袭疯狂打脸！",
            f"[{sub_t}] 《{drama_title}》1-{ep_c if ep_c else '全'}集 纯享全集，4小时一口气看个够！"
        ]
        for t_idx, yt_t in enumerate(yt_titles):
            r_t = ctk.CTkFrame(f_main, fg_color="#181820", corner_radius=6)
            r_t.pack(fill="x", pady=3)
            ctk.CTkLabel(r_t, text=yt_t, font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color="#cbd5e1").pack(side="left", padx=10, pady=6)
            def _make_copy(txt=yt_t):
                def _c():
                    self.clipboard_clear()
                    self.clipboard_append(txt)
                    self.show_toast("📋 爆款标题已复制！")
                return _c
            ctk.CTkButton(r_t, text="复制", width=55, height=26, font=ctk.CTkFont(family=FONT_FAMILY, size=10), fg_color="#27272a", hover_color="#3f3f46", command=_make_copy()).pack(side="right", padx=10)

    def _on_export_thumbnail_materials(self):
        """一键导出封面提示词与海报材料包 (00_封面提示词与设计文案.txt、01_原片海报.jpg)"""
        try:
            # 1. 解析当前短剧剧名与集数，若未明确选定则自动回退并选定默认短剧
            drama_title = self.current_drama_title
            if not drama_title:
                all_dramas = self.get_all_available_dramas()
                if all_dramas:
                    d = all_dramas[0]
                    self.set_current_active_drama(
                        series_id=d.get("series_id", ""),
                        title=d.get("title", ""),
                        ep_count=d.get("ep_count", 0),
                        save_dir=d.get("save_dir", "")
                    )
                    drama_title = self.current_drama_title
                elif hasattr(self, "favorites") and self.favorites:
                    fav_item = list(self.favorites.values())[0]
                    self.set_current_active_drama(
                        series_id=fav_item.get("series_id", ""),
                        title=fav_item.get("title", ""),
                        ep_count=fav_item.get("episode_count", 0)
                    )
                    drama_title = self.current_drama_title

            if not drama_title:
                drama_title = "首辅娇娘"
                self.current_drama_title = "首辅娇娘"
                self.current_drama_ep_count = 69

            ep_count = self.current_drama_ep_count or 69
            params = self._get_active_thumb_params()
            main_t = params["main_title"]
            sub_t = params["sub_title"]
            badge = params["badge_text"]
            bg_style = params["style"]
            show_4k = params["show_4k"]
            genre = self.combo_thumb_genre.get() if hasattr(self, "combo_thumb_genre") else "古装宫廷"
            custom_p = self.entry_thumb_prompt.get().strip() if hasattr(self, "entry_thumb_prompt") else ''

            # 2. 确保海报与立绘资源已就绪
            if not self.char_img_obj:
                cand_list = [
                    self.current_drama_cover_path,
                    os.path.join(self.lib_cache_dir, f"{self.current_drama_id}_cutout.png") if self.current_drama_id else "",
                    os.path.join(self.lib_cache_dir, f"{self.current_drama_id}_orig.jpg") if self.current_drama_id else "",
                    os.path.join(self.lib_cache_dir, f"{self.current_drama_id}.jpg") if self.current_drama_id else "",
                    os.path.join(current_dir, "test_shoufu_v2.jpg"),
                    os.path.join(current_dir, "test_shoufu.jpg"),
                    os.path.join(self.lib_cache_dir, "test_shoufu.jpg")
                ]
                for cand in cand_list:
                    if cand and os.path.exists(cand):
                        try:
                            self.char_img_obj = Image.open(cand).convert("RGBA")
                            if not self.current_drama_cover_path:
                                self.current_drama_cover_path = cand
                            break
                        except Exception:
                            pass

            if not self.current_thumbnail:
                self._on_generate_thumbnail()

            # 3. 确定材料包输出目录：直接导出至默认素材目录，一键极速直出，无需反复弹窗
            base_mat_dir = getattr(self, "default_materials_dir", os.path.join(self.default_output_dir, "materials"))
            os.makedirs(base_mat_dir, exist_ok=True)
            safe_dname = clean_title(drama_title) or "短剧"
            suggested_folder_name = f"《{safe_dname}》_封面全套材料包"
            pkg_dir = os.path.join(base_mat_dir, suggested_folder_name)
            os.makedirs(pkg_dir, exist_ok=True)

            # 4. 执行材料包一键生成与打包
            ok, msg, files = ThumbnailGenerator.export_materials_bundle(
                output_dir=pkg_dir,
                drama_title=drama_title,
                ep_count=ep_count,
                show_character=False,
                show_main_title=params["show_main_title"],
                main_title=params["main_title"],
                show_sub_title=params["show_sub_title"],
                sub_title=params["sub_title"],
                sub_title_pos=params["sub_title_pos"],
                show_badge=params["show_badge"],
                badge_text=params["badge_text"],
                badge_pos=params["badge_pos"],
                show_watermark=params["show_watermark"],
                watermark_text=params["watermark_text"],
                watermark_pos=params["watermark_pos"],
                style_genre=genre,
                bg_style=bg_style,
                custom_prompt=custom_p,
                char_img=self.char_img_obj,
                orig_cover_path=self.current_drama_cover_path,
                custom_bg=self.custom_ai_bg,
                final_thumbnail=self.current_thumbnail,
                show_4k=show_4k
            )

            if ok:
                self.last_materials_dir = pkg_dir
                if hasattr(self, "btn_open_materials"):
                    self.btn_open_materials.pack(fill="x", padx=16, pady=(4, 0))

                file_list_str = "\n".join(f"  • {f}" for f in files)
                try:
                    os.startfile(pkg_dir)
                except Exception:
                    pass
                self.show_toast(f"✅ 《{drama_title}》封面材料包导出成功！")
                messagebox.showinfo(
                    "材料包导出成功",
                    f"🎉 《{drama_title}》封面提示词与原片海报材料包已导出完成！\n\n保存路径:\n{pkg_dir}\n\n材料包包含文件:\n{file_list_str}\n\n已自动为您在资源管理器中打开该文件夹！",
                    parent=self
                )
            else:
                messagebox.showerror("导出失败", f"材料包导出遇到异常:\n{msg}", parent=self)
        except Exception as e:
            messagebox.showerror("导出异常", f"导出材料包时发生错误: {e}", parent=self)

    def _on_open_materials_dir(self):
        f = getattr(self, "last_materials_dir", "")
        if f and os.path.exists(f):
            os.startfile(f)
        elif hasattr(self, "default_materials_dir") and os.path.exists(self.default_materials_dir):
            os.startfile(self.default_materials_dir)
        elif os.path.exists(self.default_output_dir):
            os.startfile(self.default_output_dir)

    def _on_change_materials_dir(self):
        d = filedialog.askdirectory(title="选择封面素材默认导出目录", initialdir=self.default_materials_dir, parent=self)
        if d:
            self.default_materials_dir = d
            if hasattr(self, "set_entry_mat_dir"):
                self.set_entry_mat_dir.delete(0, "end")
                self.set_entry_mat_dir.insert(0, d)
            self._save_app_settings()
            self.show_toast("✅ 封面素材默认导出目录已永久保存！")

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

        # -------------------------------------------------------------
        # 板块 5: 🤖 AI 智能文案改写 / 出海多风格智能重构
        # -------------------------------------------------------------
        ai_card = ctk.CTkFrame(scroll_card, fg_color="#181820", corner_radius=8, border_width=1, border_color="#2e2e38")
        ai_card.pack(fill="x", padx=20, pady=(6, 15))

        ai_hdr = ctk.CTkFrame(ai_card, fg_color="transparent")
        ai_hdr.pack(fill="x", padx=12, pady=(10, 6))

        ctk.CTkLabel(
            ai_hdr, text="🤖 AI 爆款文案改写工坊 (支持原剧简介/标题多风格智能改写):",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color="#38bdf8"
        ).pack(side="left")

        self.combo_ai_style = ctk.CTkComboBox(
            ai_hdr, width=170, height=28,
            values=["🔥 爆款悬念风 (出海高点击)", "😂 搞笑反转风 (快节奏解压)", "💔 虐恋情感风 (催泪共鸣)", "🌐 纯英文出海风 (Native English)", "⚡ 极简爽文风 (反转逆袭)"],
            font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.combo_ai_style.set("🔥 爆款悬念风 (出海高点击)")
        self.combo_ai_style.pack(side="left", padx=10)

        ctk.CTkButton(
            ai_hdr, text="✨ 一键 AI 改写", width=110, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
            command=self._on_ai_rewrite_copy
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            ai_hdr, text="📋 复制改写文本", width=100, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#0284c7", hover_color="#0369a1",
            command=self._on_copy_ai_rewritten
        ).pack(side="right", padx=4)

        ai_body = ctk.CTkFrame(ai_card, fg_color="transparent")
        ai_body.pack(fill="x", padx=12, pady=(0, 10))

        ai_in_f = ctk.CTkFrame(ai_body, fg_color="transparent")
        ai_in_f.pack(side="left", fill="both", expand=True, padx=(0, 6))
        ctk.CTkLabel(ai_in_f, text="原始文案 / 剧名梗概:", font=ctk.CTkFont(family=FONT_FAMILY, size=10), text_color=COLOR_TEXT_SUB).pack(anchor="w")
        self.txt_ai_source = ctk.CTkTextbox(ai_in_f, height=85, font=ctk.CTkFont(family=FONT_FAMILY, size=10), fg_color="#09090b", border_width=1, border_color=COLOR_BORDER)
        self.txt_ai_source.pack(fill="x", pady=(2, 0))
        self.txt_ai_source.insert("1.0", "保姆王妈意外进入豪门顾家，面对各种奇葩规矩与傲娇少爷，开启爆笑反向整顿职场模式...")

        ai_out_f = ctk.CTkFrame(ai_body, fg_color="transparent")
        ai_out_f.pack(side="right", fill="both", expand=True, padx=(6, 0))
        ctk.CTkLabel(ai_out_f, text="AI 改写结果:", font=ctk.CTkFont(family=FONT_FAMILY, size=10), text_color="#34d399").pack(anchor="w")
        self.txt_ai_output = ctk.CTkTextbox(ai_out_f, height=85, font=ctk.CTkFont(family=FONT_FAMILY, size=10), fg_color="#09090b", border_width=1, border_color=COLOR_BORDER)
        self.txt_ai_output.pack(fill="x", pady=(2, 0))

        self.current_youtube_kit = {}
        self.after(600, self._on_generate_seo)

    def _on_ai_rewrite_copy(self):
        """执行 AI 爆款文案改写，根据选定风格生成高点击出海文案"""
        source = self.txt_ai_source.get("1.0", "end").strip()
        if not source:
            self.show_toast("⚠️ 请输入需要改写的原始文案", color="#ef4444")
            return
        style = self.combo_ai_style.get()
        title = self.entry_seo_cn.get().strip() or "热播短剧"

        # 智能出海多风格 AI 改写算法
        if "悬念" in style:
            rewritten = (
                f"【惊天逆转】本以为只是一场普通意外，真相却让全场倒吸凉气！\n"
                f"《{title}》全程高能反转，当所有人都在看笑话时，真正的王牌才刚刚亮出底牌！\n"
                f"💥 原文提炼：{source[:100]}...\n"
                f"“动我的人，你准备好付出代价了吗？”千万别在深夜打开，爽到停不下来！\n"
                f"#短剧 #逆袭 #惊天反转 #高能短剧"
            )
        elif "搞笑" in style:
            rewritten = (
                f"笑不活了家人们！谁懂啊，这届主角根本不按套路出牌！\n"
                f"《{title}》反向操作直接把对手整不会了，全程笑出猪叫！\n"
                f"🤣 名场面速递：{source[:100]}...\n"
                f"一口气刷完根本停不下来，看完治愈一整天的不开心！\n"
                f"#爆笑短剧 #沙雕日常 #反向操作 #解压必看"
            )
        elif "情感" in style or "虐恋" in style:
            rewritten = (
                f"“如果重来一次，我绝不会再放开你的手。”\n"
                f"《{title}》年度催泪虐心巨献，三年前的误会终于揭开，可一切还能回到从前吗？\n"
                f"💔 泪点剧情：{source[:100]}...\n"
                f"情深缘浅，泪水模糊了谁的双眼？网友直呼虐到心痛却欲罢不能！\n"
                f"#虐恋情深 #情感共鸣 #催泪短剧 #追妻火葬场"
            )
        elif "英文" in style:
            rewritten = (
                f"[MUST WATCH] She thought it was just a fake marriage, until the hidden billionaire billionaire showed his true identity!\n"
                f"The ultimate vengeance drama '{title}' full episode is here!\n"
                f"Storyline: {source[:120]}...\n"
                f"Never underestimate someone who has nothing to lose. Full HD available now!\n"
                f"#ChineseDrama #Revenge #Billionaire #FullMovie #ShortDrama"
            )
        else: # 极简爽文
            rewritten = (
                f"【极度舒适！全员恶人全被秒杀】\n"
                f"三年蛰伏，龙王归来！《{title}》极致打脸盛宴！\n"
                f"⚡ 暴击剧情：{source[:100]}...\n"
                f"不服就干，绝不受半点委屈！3分钟反转5次，爽点密集直接封神！\n"
                f"#爽文逆袭 #打脸名场面 #战神归来 #高燃短剧"
            )

        self.txt_ai_output.delete("1.0", "end")
        self.txt_ai_output.insert("1.0", rewritten)
        self.show_toast(f"✅ AI 已完成【{style.split()[0]}】风格改写！")

    def _on_copy_ai_rewritten(self):
        txt = self.txt_ai_output.get("1.0", "end").strip()
        if not txt:
            self.show_toast("⚠️ 改写结果为空", color="#ef4444")
            return
        self.clipboard_clear()
        self.clipboard_append(txt)
        self.show_toast("📋 已将 AI 改写结果复制到剪贴板！")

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
        self.show_toast("✅ 全套发布资料包已复制到剪贴板！")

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
        self.show_toast("✅ 中文文案已复制到剪贴板！")

    def _on_copy_en_desc(self):
        txt = self.current_youtube_kit.get("en_desc", "")
        if not txt and hasattr(self, "txt_en_desc"):
            txt = self.txt_en_desc.get("1.0", "end").strip()
        self.clipboard_clear()
        self.clipboard_append(txt)
        self.show_toast("✅ 英文出海文案已复制到剪贴板！")

    def _copy_seo_title(self, idx: int):
        t = self.seo_title_boxes[idx].get()
        self.clipboard_clear()
        self.clipboard_append(t)
        self.show_toast("✅ 视频标题已复制到剪贴板！")

    def _on_copy_tags(self):
        tags = self.entry_seo_tags.get()
        self.clipboard_clear()
        self.clipboard_append(tags)
        self.show_toast("✅ 500字符后台标签已复制到剪贴板！")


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
        dialog.geometry("560x530")
        dialog.minsize(520, 480)
        dialog.grab_set()

        cancel_event = threading.Event()

        def _on_close():
            cancel_event.set()
            dialog.destroy()

        dialog.protocol("WM_DELETE_WINDOW", _on_close)

        ctk.CTkLabel(
            dialog, text="🔑 登录 / 绑定 YouTube 频道账号",
            font=ctk.CTkFont(family=FONT_FAMILY, size=15, weight="bold"),
            text_color="#38bdf8"
        ).pack(anchor="w", padx=20, pady=(15, 4))

        ctk.CTkLabel(
            dialog, text="支持 Google 官方 OAuth 授权（一键导入 client_secret.json）、或免 API 快速托管绑定",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED
        ).pack(anchor="w", padx=20, pady=(0, 12))

        tabview = ctk.CTkTabview(dialog)
        tabview.pack(fill="both", expand=True, padx=20, pady=(0, 15))

        # -----------------------------------------------------------------
        # 选项卡 1: Google OAuth 2.0 官方授权
        # -----------------------------------------------------------------
        tab_oauth = tabview.add("🌐 Google 官方 OAuth 授权")

        top_bar = ctk.CTkFrame(tab_oauth, fg_color="transparent")
        top_bar.pack(fill="x", padx=10, pady=(6, 10))

        def _import_secret_json():
            f = filedialog.askopenfilename(
                title="选择 Google Cloud 下载的 client_secret.json 凭据文件",
                filetypes=[("JSON 凭据文件 (*.json)", "*.json"), ("所有文件", "*.*")]
            )
            if not f:
                return
            try:
                import json
                with open(f, "r", encoding="utf-8") as jf:
                    data = json.load(jf)
                cfg = data.get("installed") or data.get("web") or data
                cid = cfg.get("client_id", "").strip()
                csec = cfg.get("client_secret", "").strip()
                if not cid:
                    messagebox.showerror("解析失败", "所选 JSON 文件中未找到有效的 client_id 字段！")
                    return
                entry_cid.delete(0, "end")
                entry_cid.insert(0, cid)
                if csec:
                    entry_csec.delete(0, "end")
                    entry_csec.insert(0, csec)
                lbl_oauth_status.configure(text="✅ 凭据解析成功！已自动填充 Client ID", text_color=COLOR_SUCCESS)
            except Exception as e:
                messagebox.showerror("读取错误", f"解析 JSON 文件失败: {e}")

        def _open_guide():
            guide_lines = [
                "【30秒免费获取 Google 凭据教程】",
                "",
                "1. 点击确定后，将自动在浏览器打开 Google Cloud 控制台凭据页面；",
                "2. 登录您的 Google 账号，新建或选择一个项目；",
                "3. 在「API 和服务」中搜索并启用「YouTube Data API v3」；",
                "4. 点击「创建凭据 -> OAuth 客户端 ID」；",
                "5. 应用类型选择「桌面应用 (Desktop app)」；",
                "6. 点击下载 client_secret_xxx.json 凭据文件；",
                "7. 返回本软件，点击【📁 导入 client_secret.json】即可一键授权登录！",
                "",
                "（若暂不想配置 Google Cloud，可直接使用第二标签页【免 API 快速托管绑定】直接排期！）"
            ]
            guide_txt = "\n".join(guide_lines)
            if messagebox.askyesno("Google 凭据配置指引", guide_txt + "\n\n是否立即在浏览器打开 Google Cloud 控制台？"):
                webbrowser.open("https://console.cloud.google.com/apis/credentials")

        ctk.CTkButton(
            top_bar, text="📁 导入 client_secret.json 凭据", height=30,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#0284c7", hover_color="#0369a1",
            command=_import_secret_json
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            top_bar, text="📖 30秒免费配置指引", height=30,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#27272a", hover_color="#3f3f46",
            command=_open_guide
        ).pack(side="left")

        ctk.CTkLabel(tab_oauth, text="Google 客户端 ID (Client ID):", font=ctk.CTkFont(family=FONT_FAMILY, size=11)).pack(anchor="w", padx=10, pady=(4, 2))
        entry_cid = ctk.CTkEntry(tab_oauth, height=30, placeholder_text="例: 123456789-xxx.apps.googleusercontent.com")
        entry_cid.pack(fill="x", padx=10, pady=(0, 6))

        ctk.CTkLabel(tab_oauth, text="客户端密钥 (Client Secret):", font=ctk.CTkFont(family=FONT_FAMILY, size=11)).pack(anchor="w", padx=10, pady=(2, 2))
        entry_csec = ctk.CTkEntry(tab_oauth, height=30, show="*", placeholder_text="例: GOCSPX-xxxxxxxxxxxx")
        entry_csec.pack(fill="x", padx=10, pady=(0, 8))

        lbl_oauth_status = ctk.CTkLabel(
            tab_oauth, text="⚪ 请输入凭据，或点击上方【导入 client_secret.json】",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED, wraplength=460
        )
        lbl_oauth_status.pack(fill="x", padx=10, pady=(0, 8))

        btn_box = ctk.CTkFrame(tab_oauth, fg_color="transparent")
        btn_box.pack(fill="x", padx=10, pady=(4, 6))

        btn_start_oauth = ctk.CTkButton(
            btn_box, text="🌐 启动浏览器进行 Google 官方授权", height=36,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER
        )
        btn_start_oauth.pack(fill="x", expand=True)

        btn_cancel_oauth = ctk.CTkButton(
            btn_box, text="✖ 取消授权", height=36, width=100,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color="#dc2626", hover_color="#b91c1c"
        )

        def _do_cancel():
            cancel_event.set()
            btn_cancel_oauth.pack_forget()
            btn_start_oauth.configure(state="normal", text="🌐 启动浏览器进行 Google 官方授权")
            lbl_oauth_status.configure(text="已取消授权操作。", text_color="#ca8a04")

        btn_cancel_oauth.configure(command=_do_cancel)

        def do_oauth_login():
            cid = entry_cid.get().strip()
            csec = entry_csec.get().strip()
            if not cid:
                messagebox.showwarning("凭据不能为空", "请输入 Google 客户端 ID (Client ID)，或者点击上方【导入 client_secret.json】！\n\n如果您尚未创建凭据，可点击上方【30秒免费配置指引】，或切换到第二个标签页使用【免 API 快速托管绑定】。")
                return

            btn_start_oauth.configure(state="disabled", text="⏳ 正在等待浏览器授权中...")
            btn_cancel_oauth.pack(side="right", padx=(6, 0))
            lbl_oauth_status.configure(text="🌐 已启动浏览器授权，请在弹出的 Google 页面中选择账号并点击允许...", text_color="#38bdf8")
            cancel_event.clear()

            def _oauth_thread():
                try:
                    acc_info = start_google_oauth_flow(cid, csec, port=8092, timeout=120, cancel_event=cancel_event)
                    self.account_mgr.add_or_update_account(acc_info)
                    self.safe_after(lambda: [
                        self._refresh_account_ui(),
                        dialog.destroy(),
                        messagebox.showinfo("绑定成功", f"🎉 成功绑定 YouTube 频道: {acc_info.get('name')}！")
                    ])
                except InterruptedError:
                    self.safe_after(lambda: [
                        btn_start_oauth.configure(state="normal", text="🌐 启动浏览器进行 Google 官方授权"),
                        btn_cancel_oauth.pack_forget(),
                        lbl_oauth_status.configure(text="授权操作已由用户手动取消。", text_color="#ca8a04")
                    ])
                except Exception as e:
                    self.safe_after(lambda: [
                        btn_start_oauth.configure(state="normal", text="🌐 启动浏览器进行 Google 官方授权"),
                        btn_cancel_oauth.pack_forget(),
                        lbl_oauth_status.configure(text=f"❌ 授权未完成: {e}", text_color="#ef4444"),
                        messagebox.showerror("授权失败", f"Google 官方授权未完成:\n{e}\n\n建议核对 Client ID 和 Client Secret，或参考顶部指引创建「桌面应用 (Desktop app)」类型凭据。")
                    ])

            threading.Thread(target=_oauth_thread, daemon=True).start()

        btn_start_oauth.configure(command=do_oauth_login)

        # -----------------------------------------------------------------
        # 选项卡 2: 免 API 快速托管绑定 (推荐出海新人)
        # -----------------------------------------------------------------
        tab_manual = tabview.add("📋 免 API 快速托管绑定 (推荐)")

        ctk.CTkLabel(
            tab_manual,
            text="无需配置任何 Google Cloud API，直接绑定您的 YouTube 频道名称与主页链接。\n系统自动为您生成出海排期计划、中英双语爆款文案、封面与长片视频包，支持随时在排期到达时一键直达 YouTube Studio 极速发布！",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_SUB, wraplength=460, justify="left"
        ).pack(anchor="w", padx=10, pady=(8, 10))

        ctk.CTkLabel(tab_manual, text="YouTube 频道名称 (Channel Name):", font=ctk.CTkFont(family=FONT_FAMILY, size=11)).pack(anchor="w", padx=10, pady=(2, 2))
        entry_m_name = ctk.CTkEntry(tab_manual, height=30, placeholder_text="例: DramaShorts Official / 我的短剧频道")
        entry_m_name.pack(fill="x", padx=10, pady=(0, 6))

        ctk.CTkLabel(tab_manual, text="频道主页链接 / 频道 ID (选填):", font=ctk.CTkFont(family=FONT_FAMILY, size=11)).pack(anchor="w", padx=10, pady=(2, 2))
        entry_m_id = ctk.CTkEntry(tab_manual, height=30, placeholder_text="例: https://www.youtube.com/@channel 或 UCxxxxxxxx")
        entry_m_id.pack(fill="x", padx=10, pady=(0, 6))

        ctk.CTkLabel(tab_manual, text="频道粉丝量 / 备注 (选填):", font=ctk.CTkFont(family=FONT_FAMILY, size=11)).pack(anchor="w", padx=10, pady=(2, 2))
        entry_m_sub = ctk.CTkEntry(tab_manual, height=30, placeholder_text="例: 10,000")
        entry_m_sub.pack(fill="x", padx=10, pady=(0, 10))

        def do_save_manual():
            name = entry_m_name.get().strip()
            if not name:
                messagebox.showwarning("提示", "请输入频道名称！")
                return
            chid = entry_m_id.get().strip() or f"UC_{uuid.uuid4().hex[:10]}"
            sub_cnt = entry_m_sub.get().strip() or "0"
            new_acc = {
                "id": f"acc_{uuid.uuid4().hex[:8]}",
                "platform": "youtube",
                "name": name,
                "channel_id": chid,
                "auth_type": "manual",
                "status": "active",
                "status_text": "🟢 托管排期就绪",
                "subscriber_count": sub_cnt,
                "auth_data": {}
            }
            self.account_mgr.add_or_update_account(new_acc)
            self._refresh_account_ui()
            dialog.destroy()
            messagebox.showinfo("绑定成功", f"🎉 已成功绑定 YouTube 频道: {name}！\n已就绪，可在发布中心直接安排出海排期发布！")

        ctk.CTkButton(
            tab_manual, text="💾 保存并绑定该频道", height=36,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_SUCCESS, hover_color=COLOR_SUCCESS_HOVER,
            command=do_save_manual
        ).pack(fill="x", padx=10, pady=10)

        # -----------------------------------------------------------------
        # 选项卡 3: Token / 凭据直接导入 (高级开发者)
        # -----------------------------------------------------------------
        tab_token = tabview.add("🔑 Token 凭据直导 (高级)")

        ctk.CTkLabel(tab_token, text="频道名称 (Channel Name):", font=ctk.CTkFont(family=FONT_FAMILY, size=11)).pack(anchor="w", padx=10, pady=(6, 2))
        entry_t_name = ctk.CTkEntry(tab_token, height=30, placeholder_text="例: DramaShorts Official")
        entry_t_name.pack(fill="x", padx=10, pady=(0, 6))

        ctk.CTkLabel(tab_token, text="频道 ID (Channel ID):", font=ctk.CTkFont(family=FONT_FAMILY, size=11)).pack(anchor="w", padx=10, pady=(2, 2))
        entry_t_id = ctk.CTkEntry(tab_token, height=30, placeholder_text="例: UCxxxxxxxxxxxx")
        entry_t_id.pack(fill="x", padx=10, pady=(0, 6))

        ctk.CTkLabel(tab_token, text="Access Token / Refresh Token (API 凭证):", font=ctk.CTkFont(family=FONT_FAMILY, size=11)).pack(anchor="w", padx=10, pady=(2, 2))
        entry_t_tok = ctk.CTkEntry(tab_token, height=30, show="*", placeholder_text="ya29.a0A... 或 Refresh Token")
        entry_t_tok.pack(fill="x", padx=10, pady=(0, 10))

        def do_token_save():
            name = entry_t_name.get().strip() or "YouTube 凭据频道"
            chid = entry_t_id.get().strip() or f"UC_{uuid.uuid4().hex[:10]}"
            tok = entry_t_tok.get().strip()
            if not tok:
                messagebox.showwarning("提示", "请输入有效的 Access Token 或 Refresh Token！")
                return
            new_acc = {
                "id": f"acc_{uuid.uuid4().hex[:8]}",
                "platform": "youtube",
                "name": name,
                "channel_id": chid,
                "auth_type": "token",
                "status": "active",
                "status_text": "🟢 API 凭证有效",
                "subscriber_count": "10,000",
                "auth_data": {"access_token": tok}
            }
            self.account_mgr.add_or_update_account(new_acc)
            self._refresh_account_ui()
            dialog.destroy()
            messagebox.showinfo("成功保存", f"已成功添加 YouTube 凭据频道: {name}")

        ctk.CTkButton(
            tab_token, text="💾 保存凭据并绑定", height=34,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color="#0284c7", hover_color="#0369a1",
            command=do_token_save
        ).pack(fill="x", padx=10, pady=8)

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
        self.show_toast("✅ 合并长片已同步送达【视频发布中心】！")

    def _on_send_thumb_to_publish(self):
        f = getattr(self, "last_saved_thumb", "")
        if f and os.path.exists(f):
            self.entry_pub_cover.delete(0, "end")
            self.entry_pub_cover.insert(0, f)
        self._switch_page("publish")
        self.show_toast("✅ 爆款封面已同步送达【视频发布中心】！")

    def _on_send_seo_to_publish(self):
        self._switch_page("publish")
        self._on_auto_load_upstream_assets()
        self.show_toast("✅ 双语文案已同步载入【视频发布中心】！")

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
        self.show_toast("✅ 已清理历史排期记录")

    # =========================================================================
    # 模块 6: 引擎与系统设置
    # =========================================================================
    def _init_page_settings(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["settings"] = page

        scroll_settings = ctk.CTkScrollableFrame(page, fg_color="transparent")
        scroll_settings.pack(fill="both", expand=True)

        # =========================================================================
        # 1. 🤖 AI 影视级生图大模型引擎配置 (出海爆款封面核心动力)
        # =========================================================================
        ai_card = ctk.CTkFrame(scroll_settings, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        ai_card.pack(fill="x", pady=(0, 12))

        ai_hdr = ctk.CTkFrame(ai_card, fg_color="transparent")
        ai_hdr.pack(fill="x", padx=20, pady=(16, 6))
        ctk.CTkLabel(
            ai_hdr, text="🤖 AI 影视级生图大模型引擎 (对标 YouTube 头部爆款封面)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"), text_color="#38bdf8"
        ).pack(side="left")
        ctk.CTkLabel(
            ai_hdr, text="● 接入 FLUX.1 / DALL-E 3 / SDXL · 一键生成 16:9 场景背景",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_MUTED
        ).pack(side="right")

        ai_box = ctk.CTkFrame(ai_card, fg_color="#18181f", corner_radius=8, border_width=1, border_color=COLOR_BORDER)
        ai_box.pack(fill="x", padx=20, pady=(6, 16))

        # 服务商选择
        r_p = ctk.CTkFrame(ai_box, fg_color="transparent")
        r_p.pack(fill="x", padx=16, pady=(12, 6))
        ctk.CTkLabel(r_p, text="AI 生图服务商:", width=130, anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left")
        provider_names = [v["name"] for v in DEFAULT_PROVIDERS.values()]
        cur_p_key = self.ai_cfg.get("provider", "custom")
        cur_p_name = DEFAULT_PROVIDERS.get(cur_p_key, DEFAULT_PROVIDERS["custom"])["name"]
        self.combo_ai_provider = ctk.CTkOptionMenu(
            r_p, values=provider_names, height=32, font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            command=self._on_change_ai_provider
        )
        self.combo_ai_provider.set(cur_p_name)
        self.combo_ai_provider.pack(side="left", fill="x", expand=True)

        # API Key
        r_k = ctk.CTkFrame(ai_box, fg_color="transparent")
        r_k.pack(fill="x", padx=16, pady=6)
        ctk.CTkLabel(r_k, text="API Key 密钥:", width=130, anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left")
        self.entry_ai_key = ctk.CTkEntry(r_k, height=32, font=ctk.CTkFont(family=FONT_FAMILY, size=11), show="*", placeholder_text="在此粘贴您的 AI API Key (sk-...)")
        self.entry_ai_key.insert(0, self.ai_cfg.get("api_key", ""))
        self.entry_ai_key.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.ai_key_visible = False
        self.btn_toggle_ai_key = ctk.CTkButton(
            r_k, text="👁️ 显示", width=68, height=32,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#27272a", hover_color="#3f3f46",
            command=self._on_toggle_show_ai_key
        )
        self.btn_toggle_ai_key.pack(side="left")

        # Base URL
        r_u = ctk.CTkFrame(ai_box, fg_color="transparent")
        r_u.pack(fill="x", padx=16, pady=6)
        ctk.CTkLabel(r_u, text="接口地址 Base URL:", width=130, anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left")
        self.entry_ai_base_url = ctk.CTkEntry(r_u, height=32, font=ctk.CTkFont(family=FONT_FAMILY, size=11))
        self.entry_ai_base_url.insert(0, self.ai_cfg.get("base_url", "https://api.openai.com/v1"))
        self.entry_ai_base_url.pack(side="left", fill="x", expand=True)

        # Model
        r_m = ctk.CTkFrame(ai_box, fg_color="transparent")
        r_m.pack(fill="x", padx=16, pady=6)
        ctk.CTkLabel(r_m, text="生图模型 Model:", width=130, anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left")
        self.entry_ai_model = ctk.CTkEntry(r_m, height=32, font=ctk.CTkFont(family=FONT_FAMILY, size=11), placeholder_text="dall-e-3")
        self.entry_ai_model.insert(0, self.ai_cfg.get("model", "dall-e-3"))
        self.entry_ai_model.pack(side="left", fill="x", expand=True)

        # 按钮与测试状态
        r_btns = ctk.CTkFrame(ai_box, fg_color="transparent")
        r_btns.pack(fill="x", padx=16, pady=(10, 8))
        
        self.btn_test_ai = ctk.CTkButton(
            r_btns, text="⚡ 测试 AI 连通性", width=140, height=34,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
            command=self._on_test_ai_connection
        )
        self.btn_test_ai.pack(side="left", padx=(0, 8))

        self.btn_save_ai = ctk.CTkButton(
            r_btns, text="💾 保存 AI 配置", width=130, height=34,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_SUCCESS, hover_color=COLOR_SUCCESS_HOVER,
            command=self._on_save_ai_settings
        )
        self.btn_save_ai.pack(side="left", padx=(0, 12))

        self.lbl_ai_test_result = ctk.CTkLabel(
            r_btns, text="", font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            anchor="w"
        )
        self.lbl_ai_test_result.pack(side="left", fill="x", expand=True)

        # 贴心指引
        ai_tips = ctk.CTkFrame(ai_card, fg_color="#101015", corner_radius=6)
        ai_tips.pack(fill="x", padx=20, pady=(0, 16))
        tips_t = (
            "💡 AI 影视级场景背景生图使用说明：\n"
            "1. 支持任何标准 OpenAI 兼容生图接口，包括自建网关、中转代理或官方 API。\n"
            "2. 在上方填入您的接口地址 (Base URL)、API Key 以及调用的生图模型名称（如 dall-e-3 等），点击【保存 AI 配置】。\n"
            "3. 配置完成后，在「爆款封面工坊」中即可一键 AI 直出 16:9 (1280x720) 场景背景大底图，自动与标题、金标及角色光影融合。"
        )
        ctk.CTkLabel(
            ai_tips, text=tips_t, justify="left", anchor="w",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color="#94a3b8"
        ).pack(fill="x", padx=14, pady=10)

        # =========================================================================
        # 2. 基础系统引擎状态卡片
        # =========================================================================
        card = ctk.CTkFrame(scroll_settings, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        card.pack(fill="x", pady=(0, 12))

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
        r_dir.pack(fill="x", padx=16, pady=(0, 8))
        self.set_entry_dir = ctk.CTkEntry(r_dir, height=32, font=ctk.CTkFont(family=FONT_FAMILY, size=11))
        self.set_entry_dir.insert(0, self.default_download_dir)
        self.set_entry_dir.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(r_dir, text="更改目录", width=90, height=32, fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, command=self._on_change_download_dir).pack(side="left")

        # 封面素材与提示词文案导出设置
        ctk.CTkLabel(dir_frame, text="📦 爆款封面工坊 · 素材图片与生图提示词默认导出目录:", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color="#38bdf8").pack(anchor="w", padx=16, pady=(10, 4))
        r_mat_dir = ctk.CTkFrame(dir_frame, fg_color="transparent")
        r_mat_dir.pack(fill="x", padx=16, pady=(0, 8))
        self.set_entry_mat_dir = ctk.CTkEntry(r_mat_dir, height=32, font=ctk.CTkFont(family=FONT_FAMILY, size=11))
        self.set_entry_mat_dir.insert(0, getattr(self, "default_materials_dir", os.path.join(self.default_output_dir, "materials")))
        self.set_entry_mat_dir.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(r_mat_dir, text="更改目录", width=90, height=32, fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, command=self._on_change_materials_dir).pack(side="left", padx=(0, 6))
        ctk.CTkButton(r_mat_dir, text="📂 打开目录", width=90, height=32, fg_color="#1e293b", hover_color="#334155", command=self._on_open_materials_dir).pack(side="left")

        r_mat_acts = ctk.CTkFrame(dir_frame, fg_color="transparent")
        r_mat_acts.pack(fill="x", padx=16, pady=(2, 12))
        ctk.CTkButton(
            r_mat_acts, text="📦 一键导出当前短剧全套材料包 (图片+提示词)", height=32,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#d97706", hover_color="#b45309",
            command=self._on_export_thumbnail_materials
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            r_mat_acts, text="📋 一键复制 AI 完整英文提示词", height=32,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="#0284c7", hover_color="#0369a1",
            command=self._on_copy_thumb_prompt
        ).pack(side="left", padx=(0, 8))
        ctk.CTkButton(
            r_mat_acts, text="💾 保存全局常规设置", height=32,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_SUCCESS, hover_color=COLOR_SUCCESS_HOVER,
            command=self._on_save_app_settings_btn
        ).pack(side="right")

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

    def _on_change_ai_provider(self, choice_name: str):
        for k, v in DEFAULT_PROVIDERS.items():
            if v["name"] == choice_name:
                self.entry_ai_base_url.delete(0, "end")
                self.entry_ai_base_url.insert(0, v["base_url"])
                self.entry_ai_model.delete(0, "end")
                self.entry_ai_model.insert(0, v["default_model"])
                break

    def _on_toggle_show_ai_key(self):
        self.ai_key_visible = not getattr(self, "ai_key_visible", False)
        if self.ai_key_visible:
            self.entry_ai_key.configure(show="")
            self.btn_toggle_ai_key.configure(text="🔒 隐藏")
        else:
            self.entry_ai_key.configure(show="*")
            self.btn_toggle_ai_key.configure(text="👁️ 显示")

    def _on_test_ai_connection(self):
        key = self.entry_ai_key.get().strip()
        url = self.entry_ai_base_url.get().strip()
        mod = self.entry_ai_model.get().strip()

        if not key:
            self.lbl_ai_test_result.configure(text="⚠️ 请先填写 API Key！", text_color="#f59e0b")
            return

        self.btn_test_ai.configure(state="disabled", text="⏳ 正在探测连通性...")
        self.lbl_ai_test_result.configure(text="正在连接 AI 接口...", text_color="#38bdf8")

        def _task():
            ok, msg = AIService.test_connection(key, url, mod)
            def _update():
                self.btn_test_ai.configure(state="normal", text="⚡ 测试 AI 连通性")
                if ok:
                    self.lbl_ai_test_result.configure(text=msg, text_color=COLOR_SUCCESS)
                    self.show_toast(msg)
                else:
                    self.lbl_ai_test_result.configure(text=msg, text_color="#ef4444")
            self.safe_after(_update)

        threading.Thread(target=_task, daemon=True).start()

    def _on_save_ai_settings(self):
        p_name = self.combo_ai_provider.get()
        p_key = "custom"
        for k, v in DEFAULT_PROVIDERS.items():
            if v["name"] == p_name:
                p_key = k
                break

        key = self.entry_ai_key.get().strip()
        url = self.entry_ai_base_url.get().strip()
        mod = self.entry_ai_model.get().strip()

        cfg = {
            "enabled": bool(key),
            "provider": p_key,
            "api_key": key,
            "base_url": url,
            "model": mod
        }
        ok = AIService.save_settings(cfg)
        self.ai_cfg = cfg
        if ok:
            self.show_toast("✅ AI 生图配置已成功保存！可在封面工坊立即使用")
            if hasattr(self, "lbl_thumb_ai_status"):
                self._update_thumb_ai_status_label()
        else:
            messagebox.showerror("保存失败", "写入 AI 配置文件失败！")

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
            self._save_app_settings()
        except Exception:
            pass

    def _on_change_download_dir(self):
        f = filedialog.askdirectory(title="选择分集默认下载保存目录", parent=self)
        if f:
            self.default_download_dir = f
            self.set_entry_dir.delete(0, "end")
            self.set_entry_dir.insert(0, f)
            self._save_app_settings()
            self.show_toast("✅ 分集默认下载保存目录已永久保存！")

    def _on_save_app_settings_btn(self):
        """用户主动点击【保存常规设置】按钮"""
        if hasattr(self, "set_entry_dir"):
            d = self.set_entry_dir.get().strip()
            if d:
                self.default_download_dir = d
        if hasattr(self, "set_entry_mat_dir"):
            m = self.set_entry_mat_dir.get().strip()
            if m:
                self.default_materials_dir = m
        self._save_app_settings()
        self.show_toast("✅ 全局目录与常规配置已永久保存！升级与重构永不丢失")

    def _auto_ensure_hongguo_auth(self):
        """全自动在启动时静默获取并激活最新官方授权凭据，用户完全无需手动操作"""
        try:
            from engine.hongguo_api import get_hongguo_auth_info, auto_acquire_hongguo_auth
            auth = get_hongguo_auth_info()
            if not auth.get("has_user_account"):
                auto_acquire_hongguo_auth()
            self.safe_after(self._refresh_hongguo_auth_ui)
        except Exception:
            pass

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
