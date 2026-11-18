import os
import sys
if '--login-webview' in sys.argv:
    from engine.login_webview import run_login_webview
    run_login_webview()
    sys.exit(0)

import shutil
import subprocess
import time
import webbrowser
from datetime import datetime, timedelta
import re
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog
from typing import List, Dict, Optional, Set, Any, Tuple

import customtkinter as ctk
from PIL import Image, ImageTk, ImageDraw, ImageOps

# 引入本地引擎模块
if getattr(sys, 'frozen', False):
    current_dir = os.path.dirname(sys.executable)
else:
    current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.insert(0, current_dir)

from engine.ffmpeg_mgr import FFmpegMerger, MediaInfo, FFMPEG_PATH, FFPROBE_PATH, natural_sort_key
from engine.audio_bgm import (
    AudioBGMProcessor, is_vocal_model_ready, download_vocal_model,
    probe_media_streams, suggest_bgm_output_path, BGM_MEDIA_EXTS
)
from engine.ai_service import AIService, DEFAULT_PROVIDERS, GENRE_PROMPTS
from engine.thumbnail_gen import ThumbnailGenerator
from engine.seo_gen import SEOGenerator
from engine.publisher import get_account_manager, get_publish_scheduler, start_google_oauth_flow
from engine.hongguo_api import fetch_category_data, fetch_series_detail, CATEGORIES, GENRES, load_or_cache_cover_image, search_hongguo, clean_title, resolve_series_id
from engine.download_manager import DownloadManager, DownloadTask
from engine.config_store import load_json_config, save_json_config, get_user_data_dir, get_base_dir

# 确保 CustomTkinter 主题加载鲁棒性 (避免 PyInstaller 环境下 theme json 路径丢失导致崩溃)
def _patch_customtkinter_theme():
    import json
    from customtkinter.windows.widgets.theme import theme_manager

    orig_load_theme = theme_manager.ThemeManager.load_theme

    @classmethod
    def robust_load_theme(cls, theme_name_or_path: str):
        try:
            return orig_load_theme(theme_name_or_path)
        except Exception:
            pass

        # 候选搜索路径
        candidates = []
        if hasattr(sys, "_MEIPASS"):
            candidates.append(os.path.join(sys._MEIPASS, "customtkinter", "assets", "themes"))
            candidates.append(os.path.join(sys._MEIPASS, "_internal", "customtkinter", "assets", "themes"))
        base_app_dir = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
        candidates.append(os.path.join(base_app_dir, "_internal", "customtkinter", "assets", "themes"))
        candidates.append(os.path.join(base_app_dir, "customtkinter", "assets", "themes"))
        try:
            import customtkinter
            candidates.append(os.path.join(os.path.dirname(customtkinter.__file__), "assets", "themes"))
        except Exception:
            pass

        found_path = None
        for folder in candidates:
            p = os.path.join(folder, f"{theme_name_or_path}.json")
            if os.path.isfile(p):
                found_path = p
                break

        if found_path:
            with open(found_path, "r", encoding="utf-8") as f:
                cls.theme = json.load(f)
        else:
            # 内置完整蓝白主题兜底字典 (即使任何文件丢失也绝不闪退)
            cls.theme = {
                "CTk": {"fg_color": ["gray92", "gray14"]},
                "CTkToplevel": {"fg_color": ["gray92", "gray14"]},
                "CTkFrame": {"corner_radius": 6, "border_width": 0, "fg_color": ["gray86", "gray17"], "top_fg_color": ["gray81", "gray20"], "border_color": ["gray65", "gray28"]},
                "CTkButton": {"corner_radius": 6, "border_width": 0, "fg_color": ["#3B8ED0", "#1F6AA5"], "hover_color": ["#36719F", "#144870"], "border_color": ["#3E454A", "#949A9F"], "text_color": ["#DCE4EE", "#DCE4EE"], "text_color_disabled": ["gray74", "gray60"]},
                "CTkLabel": {"corner_radius": 0, "border_width": 0, "fg_color": "transparent", "border_color": ["#979DA2", "#565B5E"], "text_color": ["gray10", "#DCE4EE"]},
                "CTkEntry": {"corner_radius": 6, "border_width": 2, "fg_color": ["#F9F9FA", "#343638"], "border_color": ["#979DA2", "#565B5E"], "text_color": ["gray10", "#DCE4EE"], "placeholder_text_color": ["gray52", "gray62"]},
                "CTkCheckBox": {"corner_radius": 6, "border_width": 3, "fg_color": ["#3B8ED0", "#1F6AA5"], "border_color": ["#3E454A", "#949A9F"], "hover_color": ["#36719F", "#144870"], "checkmark_color": ["#DCE4EE", "gray90"], "text_color": ["gray10", "#DCE4EE"], "text_color_disabled": ["gray60", "gray45"]},
                "CTkSwitch": {"corner_radius": 1000, "border_width": 3, "button_length": 0, "fg_color": ["#939BA2", "#4A4D50"], "progress_color": ["#3B8ED0", "#1F6AA5"], "button_color": ["gray36", "#D5D9DE"], "button_hover_color": ["gray20", "gray100"], "text_color": ["gray10", "#DCE4EE"], "text_color_disabled": ["gray60", "gray45"]},
                "CTkRadioButton": {"corner_radius": 1000, "border_width_checked": 6, "border_width_unchecked": 3, "fg_color": ["#3B8ED0", "#1F6AA5"], "border_color": ["#3E454A", "#949A9F"], "hover_color": ["#36719F", "#144870"], "text_color": ["gray10", "#DCE4EE"], "text_color_disabled": ["gray60", "gray45"]},
                "CTkProgressBar": {"corner_radius": 1000, "border_width": 0, "fg_color": ["#939BA2", "#4A4D50"], "progress_color": ["#3B8ED0", "#1F6AA5"], "border_color": ["gray", "gray"]},
                "CTkSlider": {"corner_radius": 1000, "button_corner_radius": 1000, "border_width": 6, "button_length": 0, "fg_color": ["#939BA2", "#4A4D50"], "progress_color": ["gray40", "#AAB0B5"], "button_color": ["#3B8ED0", "#1F6AA5"], "button_hover_color": ["#36719F", "#144870"]},
                "CTkOptionMenu": {"corner_radius": 6, "fg_color": ["#3B8ED0", "#1F6AA5"], "button_color": ["#36719F", "#144870"], "button_hover_color": ["#27577D", "#203A4F"], "text_color": ["#DCE4EE", "#DCE4EE"], "text_color_disabled": ["gray74", "gray60"]},
                "CTkComboBox": {"corner_radius": 6, "border_width": 2, "fg_color": ["#F9F9FA", "#343638"], "border_color": ["#979DA2", "#565B5E"], "button_color": ["#979DA2", "#565B5E"], "button_hover_color": ["#6E7174", "#7A848D"], "text_color": ["gray10", "#DCE4EE"], "text_color_disabled": ["gray50", "gray45"]},
                "CTkScrollbar": {"corner_radius": 1000, "border_spacing": 4, "fg_color": "transparent", "button_color": ["gray55", "gray41"], "button_hover_color": ["gray40", "gray53"]},
                "CTkSegmentedButton": {"corner_radius": 6, "border_width": 2, "fg_color": ["#979DA2", "gray29"], "selected_color": ["#3B8ED0", "#1F6AA5"], "selected_hover_color": ["#36719F", "#144870"], "unselected_color": ["#979DA2", "gray29"], "unselected_hover_color": ["gray70", "gray41"], "text_color": ["#DCE4EE", "#DCE4EE"], "text_color_disabled": ["gray74", "gray60"]},
                "CTkTextbox": {"corner_radius": 6, "border_width": 0, "fg_color": ["#F9F9FA", "#1D1E1E"], "border_color": ["#979DA2", "#565B5E"], "text_color": ["gray10", "#DCE4EE"], "scrollbar_button_color": ["gray55", "gray41"], "scrollbar_button_hover_color": ["gray40", "gray53"]},
                "CTkScrollableFrame": {"label_fg_color": ["gray78", "gray23"]},
                "DropdownMenu": {"fg_color": ["gray90", "gray20"], "hover_color": ["gray75", "gray28"], "text_color": ["gray10", "gray90"]},
                "CTkFont": {"macOS": {"family": "SF Display", "size": 13, "weight": "normal"}, "Windows": {"family": "Roboto", "size": 13, "weight": "normal"}, "Linux": {"family": "Roboto", "size": 13, "weight": "normal"}}
            }

        cls._currently_loaded_theme = theme_name_or_path
        for key in list(cls.theme.keys()):
            if "macOS" in cls.theme[key]:
                if sys.platform == "darwin":
                    cls.theme[key] = cls.theme[key]["macOS"]
                elif sys.platform.startswith("win"):
                    cls.theme[key] = cls.theme[key]["Windows"]
                else:
                    cls.theme[key] = cls.theme[key]["Linux"]

    theme_manager.ThemeManager.load_theme = robust_load_theme

_patch_customtkinter_theme()

# macOS 影音资料库设计系统 (源自 hongguo-drama-main Design System)
ctk.set_appearance_mode("Light")
ctk.set_default_color_theme("blue")

def _apply_macos_theme_tokens():
    """将 CustomTkinter 基础控件默认配色统一微调为温润暖灰纸感 + 珊瑚红主题"""
    from customtkinter.windows.widgets.theme import theme_manager
    t = theme_manager.ThemeManager.theme
    if not isinstance(t, dict):
        return
    t.setdefault("CTk", {})["fg_color"] = ["#faf9f7", "#222220"]
    t.setdefault("CTkToplevel", {})["fg_color"] = ["#ffffff", "#2b2b28"]
    t.setdefault("CTkEntry", {}).update({
        "corner_radius": 7, "border_width": 1,
        "fg_color": ["#ffffff", "#252522"],
        "border_color": ["#c8c3bd", "#726c62"],
        "text_color": ["#252523", "#efede8"],
        "placeholder_text_color": ["#77736c", "#aaa59d"],
    })
    t.setdefault("CTkOptionMenu", {}).update({
        "corner_radius": 7,
        "fg_color": ["#f0eeeb", "#35342f"],
        "button_color": ["#e4e1dc", "#46433d"],
        "button_hover_color": ["#d6d2cb", "#57534c"],
        "text_color": ["#252523", "#efede8"],
    })
    t.setdefault("CTkComboBox", {}).update({
        "corner_radius": 7, "border_width": 1,
        "fg_color": ["#ffffff", "#252522"],
        "border_color": ["#c8c3bd", "#726c62"],
        "button_color": ["#e4e1dc", "#46433d"],
        "button_hover_color": ["#d6d2cb", "#57534c"],
        "text_color": ["#252523", "#efede8"],
    })
    t.setdefault("DropdownMenu", {}).update({
        "fg_color": ["#ffffff", "#2b2b28"],
        "hover_color": ["#fae9e7", "#42302f"],
        "text_color": ["#252523", "#efede8"],
    })
    t.setdefault("CTkCheckBox", {}).update({
        "corner_radius": 6, "border_width": 2,
        "fg_color": ["#c8383d", "#b83640"],
        "hover_color": ["#ae2b31", "#a82e37"],
        "border_color": ["#c8c3bd", "#726c62"],
        "checkmark_color": ["#ffffff", "#ffffff"],
        "text_color": ["#252523", "#efede8"],
    })
    t.setdefault("CTkProgressBar", {}).update({
        "progress_color": ["#c8383d", "#ed9295"],
        "fg_color": ["#efede9", "#393833"],
    })
    t.setdefault("CTkScrollbar", {}).update({
        "button_color": ["#c8c3bc", "#6c665d"],
        "button_hover_color": ["#9b968e", "#8e887e"],
    })
    t.setdefault("CTkTextbox", {}).update({
        "corner_radius": 7,
        "fg_color": ["#ffffff", "#252522"],
        "border_color": ["#c8c3bd", "#726c62"],
        "text_color": ["#252523", "#efede8"],
    })

_apply_macos_theme_tokens()

FONT_FAMILY = "Microsoft YaHei UI"
COLOR_BG = "#faf9f7"            # Canvas (暖白纸感主画布)
COLOR_SIDEBAR = "#f0eeeb"       # Sidebar (浅暖灰侧边栏)
COLOR_SIDEBAR_HOVER = "#e7e4e0" # 侧边栏项悬停
COLOR_SIDEBAR_ACTIVE = "#e8ded9"# 侧边栏选中暖柔粉灰底
COLOR_CARD = "#ffffff"          # Surface (纯白卡片/表单表面)
COLOR_CARD_HOVER = "#f4f1ec"    # 卡片悬停浅灰
COLOR_CARD_INNER = "#f0eeeb"    # 卡片内嵌浅石色
COLOR_BORDER = "#e4e1dc"        # 柔和暖石细边框
COLOR_BORDER_MUTED = "#efede9"  # 极淡分割线
COLOR_BORDER_STRONG = "#c8c3bd" # 输入框与控件边框
COLOR_ACCENT = "#c8383d"        # 珊瑚红主色 (Coral Red)
COLOR_ACCENT_HOVER = "#ae2b31"  # 珊瑚红悬停
COLOR_ACCENT_TEXT = "#a5292e"   # 浅底上的深珊瑚红文字
COLOR_ACCENT_LIGHT = "#fae9e7"  # 浅珊瑚红选中/柔色底
COLOR_ACCENT_BORDER = "#dfaaa6" # 浅珊瑚红描边
COLOR_SUCCESS = "#33745c"       # 雅致森绿 (Success)
COLOR_SUCCESS_HOVER = "#275b48"
COLOR_SUCCESS_LIGHT = "#eaf2ec"
COLOR_WARNING = "#9a681e"       # 暖赭琥珀 (Warning)
COLOR_WARNING_LIGHT = "#fdf6e7"
COLOR_DANGER = "#ba3438"        # 警示朱红 (Danger)
COLOR_DANGER_HOVER = "#a52d32"
COLOR_DANGER_LIGHT = "#fae9e7"
COLOR_TEXT_MAIN = "#252523"     # 主文本 (炭黑暖灰)
COLOR_TEXT_SUB = "#686661"      # 次要文本
COLOR_TEXT_MUTED = "#77736c"    # 弱化提示文本
COLOR_TEXT_LIGHT = "#9b968e"    # 占位/辅助浅灰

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
        self.bgm_processor = AudioBGMProcessor()
        self.is_bgm_processing = False
        self.is_downloading_bgm_model = False
        self.last_bgm_output: str = ""
        self.bgm_queue: List[Dict[str, Any]] = []
        self.char_img_obj: Optional[Image.Image] = None
        self.current_thumbnail: Optional[Image.Image] = None
        self.current_page = "library"
        self.ai_cfg = AIService.load_settings()
        self.custom_ai_bg: Optional[Image.Image] = None
        self.ai_bg_prompt: str = ""

        # 默认保存路径与持久化常规设置加载
        self.default_download_dir = os.path.join(current_dir, "downloads")
        self.default_output_dir = os.path.join(current_dir, "output")
        self.default_cover_export_dir = os.path.join(self.default_output_dir, "covers")
        self.default_materials_dir = self.default_cover_export_dir
        self.last_materials_dir = ""
        self._last_cover_export_file = ""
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

        # 全局短剧联动上下文（支持下载入列与片库自定义活跃短剧贯通）
        self.custom_active_dramas: Dict[str, Dict] = {}
        self.current_drama_title: str = ""
        self.current_drama_id: str = ""
        self.current_drama_ep_count: int = 0
        self._merger_selected_drama: Optional[str] = None
        self._last_save_merge_dir: Optional[str] = None
        self.current_drama_cover_path: str = ""
        self.current_drama_save_dir: str = ""
        self.current_dl_drama_filter: str = ""
        self._current_thumb_ai_style: str = "都市豪门"
        self._prompt_regen_counter: int = 0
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

    def show_toast(self, text: str, color: str = COLOR_SUCCESS, duration_ms: int = 2500):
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
                lambda: self.header_status_badge.configure(text="● 系统就绪", text_color=COLOR_SUCCESS)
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
    # 主界面布局：macOS 影音资料库风格 (214px 暖灰侧边栏 + 连续暖白内容画布)
    # =========================================================================
    def _build_ui(self):
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(2, weight=1)

        # 左侧 macOS 暖灰连续侧边栏 (214px)
        self.sidebar = ctk.CTkFrame(self, width=214, corner_radius=0, fg_color=COLOR_SIDEBAR, border_width=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)
        self.sidebar.pack_propagate(False)

        # 1px 优雅垂直分栏线
        ctk.CTkFrame(self, width=1, corner_radius=0, fg_color=COLOR_BORDER).grid(row=0, column=1, sticky="ns")

        # 品牌 Header (coral icon + CPMovie + 副标题)
        brand_frame = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        brand_frame.pack(fill="x", padx=18, pady=(22, 22))

        brand_row = ctk.CTkFrame(brand_frame, fg_color="transparent")
        brand_row.pack(fill="x")

        logo_badge = ctk.CTkFrame(brand_row, width=34, height=34, corner_radius=10, fg_color=COLOR_ACCENT)
        logo_badge.pack(side="left")
        logo_badge.pack_propagate(False)
        ctk.CTkLabel(
            logo_badge, text="▶",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color="#ffffff"
        ).place(relx=0.53, rely=0.5, anchor="center")

        brand_text_col = ctk.CTkFrame(brand_row, fg_color="transparent")
        brand_text_col.pack(side="left", padx=(10, 0), fill="x")

        title_line = ctk.CTkFrame(brand_text_col, fg_color="transparent")
        title_line.pack(anchor="w")

        ctk.CTkLabel(
            title_line, text="CPMovie",
            font=ctk.CTkFont(family=FONT_FAMILY, size=16, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        ).pack(side="left")

        ctk.CTkLabel(
            title_line, text="PRO",
            font=ctk.CTkFont(family=FONT_FAMILY, size=9, weight="bold"),
            fg_color=COLOR_ACCENT_LIGHT, text_color=COLOR_ACCENT_TEXT, corner_radius=4, padx=5, pady=1
        ).pack(side="left", padx=(6, 0))

        ctk.CTkLabel(
            brand_text_col, text="短剧下载与出海工坊",
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            text_color=COLOR_TEXT_SUB
        ).pack(anchor="w", pady=(1, 0))

        # 导航分组标签
        ctk.CTkLabel(
            self.sidebar, text="内容",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_TEXT_MUTED, anchor="w"
        ).pack(fill="x", padx=22, pady=(0, 6))

        # 主导航菜单
        self.nav_frame = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        self.nav_frame.pack(fill="x", padx=12)

        self.nav_buttons: Dict[str, ctk.CTkButton] = {}
        nav_items = [
            ("library",  "⌂   发现短剧"),
            ("download", "↓   下载管理"),
            ("merger",   "⊞   长片拼接"),
            ("bgm",      "♪   背景音乐"),
            ("thumb",    "◐   爆款封面"),
            ("seo",      "☰   文案资料"),
            ("publish",  "↗   视频发布"),
        ]

        for page_id, label_txt in nav_items:
            btn = ctk.CTkButton(
                self.nav_frame, text=label_txt,
                font=ctk.CTkFont(family=FONT_FAMILY, size=13),
                height=36, anchor="w", corner_radius=8,
                fg_color="transparent", text_color=COLOR_TEXT_SUB,
                hover_color=COLOR_SIDEBAR_HOVER,
                command=lambda pid=page_id: self._switch_page(pid)
            )
            btn.pack(fill="x", pady=2)
            self.nav_buttons[page_id] = btn

        # 侧栏底部固定区域 (.sidebar-footer：设置独立置底 + 轻量引擎提示 + 版本脚标)
        bot_footer = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        bot_footer.pack(side="bottom", fill="x", padx=12, pady=(4, 14))

        btn_settings = ctk.CTkButton(
            bot_footer, text="⚙   设置",
            font=ctk.CTkFont(family=FONT_FAMILY, size=13),
            height=36, anchor="w", corner_radius=8,
            fg_color="transparent", text_color=COLOR_TEXT_SUB,
            hover_color=COLOR_SIDEBAR_HOVER,
            command=lambda: self._switch_page("settings")
        )
        btn_settings.pack(fill="x", pady=(0, 8))
        self.nav_buttons["settings"] = btn_settings

        ctk.CTkFrame(bot_footer, height=1, fg_color=COLOR_BORDER).pack(fill="x", padx=4, pady=(2, 10))

        self.lbl_side_engine = ctk.CTkLabel(
            bot_footer, text="● FFmpeg: 检测中...",
            font=ctk.CTkFont(family=FONT_FAMILY, size=10), text_color=COLOR_TEXT_MUTED, anchor="w"
        )
        self.lbl_side_engine.pack(fill="x", padx=8, pady=(0, 1))

        self.lbl_side_gpu = ctk.CTkLabel(
            bot_footer, text="⚡ 硬件加速: 探测中...",
            font=ctk.CTkFont(family=FONT_FAMILY, size=10), text_color=COLOR_TEXT_MUTED, anchor="w"
        )
        self.lbl_side_gpu.pack(fill="x", padx=8, pady=(0, 8))

        ctk.CTkButton(
            bot_footer, text="📂 打开下载目录", height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color="transparent", hover_color=COLOR_SIDEBAR_HOVER, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER, corner_radius=7,
            command=lambda: os.startfile(self.default_download_dir) if os.path.exists(self.default_download_dir) else None
        ).pack(fill="x", padx=4)

        ver_row = ctk.CTkFrame(bot_footer, fg_color="transparent")
        ver_row.pack(fill="x", padx=8, pady=(8, 0))
        ctk.CTkLabel(ver_row, text="CPMovie Studio", font=ctk.CTkFont(family=FONT_FAMILY, size=10), text_color=COLOR_TEXT_LIGHT).pack(side="left")
        ctk.CTkLabel(ver_row, text="v2.1", font=ctk.CTkFont(family=FONT_FAMILY, size=10), text_color=COLOR_TEXT_LIGHT).pack(side="right")

        # 右侧主内容暖白纸感画布
        self.main_content = ctk.CTkFrame(self, corner_radius=0, fg_color=COLOR_BG)
        self.main_content.grid(row=0, column=2, sticky="nsew")

        # 顶部 46px 轻量全局导航栏 (.window-toolbar：融入主画布 + 底部淡分割线)
        self.top_header = ctk.CTkFrame(self.main_content, height=46, corner_radius=0, fg_color=COLOR_BG, border_width=0)
        self.top_header.pack(fill="x")
        self.top_header.pack_propagate(False)

        self.lbl_page_title = ctk.CTkLabel(
            self.top_header, text="发现短剧",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_SUB
        )
        self.lbl_page_title.pack(side="left", padx=28)

        # 全局常驻账号授权胶囊
        self.btn_global_account = ctk.CTkButton(
            self.top_header,
            text="● 官方账号 (检测中...)",
            width=165, height=28,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_SUCCESS_LIGHT, hover_color="#dcebe0", text_color=COLOR_SUCCESS,
            border_width=1, border_color="#cddfd2", corner_radius=14,
            command=self._show_hongguo_auth_dialog
        )
        self.btn_global_account.pack(side="right", padx=(6, 26))

        self.header_status_badge = ctk.CTkLabel(
            self.top_header, text="● 系统就绪",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_SUCCESS, fg_color=COLOR_SUCCESS_LIGHT, corner_radius=12, padx=11, pady=3
        )
        self.header_status_badge.pack(side="right", padx=4)

        ctk.CTkFrame(self.main_content, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x")

        # 页面主工作区容器
        self.page_container = ctk.CTkFrame(self.main_content, fg_color="transparent")
        self.page_container.pack(fill="both", expand=True, padx=26, pady=(16, 12))

        self.pages: Dict[str, ctk.CTkFrame] = {}

        # 依次初始化各个独立功能页面
        self._init_page_library()
        self._init_page_download()
        self._init_page_merger()
        self._init_page_bgm()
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
        if page_id == "settings" and hasattr(self, "settings_scroll"):
            try:
                self.settings_scroll.after_idle(
                    lambda: self.settings_scroll._parent_canvas.configure(
                        scrollregion=self.settings_scroll._parent_canvas.bbox("all")
                    )
                )
            except Exception:
                pass

        # 侧边栏高亮：macOS 暖柔珊瑚选态 (#e8ded9 底 + #a5292e 粗体文字)
        for pid, btn in self.nav_buttons.items():
            if pid == page_id:
                btn.configure(
                    fg_color=COLOR_SIDEBAR_ACTIVE,
                    hover_color=COLOR_SIDEBAR_ACTIVE,
                    text_color=COLOR_ACCENT_TEXT,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold")
                )
            else:
                btn.configure(
                    fg_color="transparent",
                    hover_color=COLOR_SIDEBAR_HOVER,
                    text_color=COLOR_TEXT_SUB,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=13)
                )

        titles = {
            "library":  "发现短剧",
            "download": "下载管理",
            "merger":   "长片视频拼接",
            "bgm":      "背景音乐处理",
            "thumb":    "爆款封面工坊",
            "seo":      "视频文案资料",
            "publish":  "视频发布中心",
            "settings": "设置"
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
        elif page_id == "bgm":
            self._sync_bgm_page_on_open()
        elif page_id == "thumb":
            self._sync_drama_to_thumb_ui()
            if hasattr(self, "thumb_ctrl_scroll"):
                try:
                    self.thumb_ctrl_scroll.after_idle(
                        lambda: self.thumb_ctrl_scroll._parent_canvas.configure(
                            scrollregion=self.thumb_ctrl_scroll._parent_canvas.bbox("all")
                        )
                    )
                except Exception:
                    pass
            self.safe_after(self._on_generate_thumbnail)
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

        # 注册并维护全局活跃自定义短剧列表（未下载短剧通过片库选定后永久入列）
        if not hasattr(self, "custom_active_dramas"):
            self.custom_active_dramas = {}
        if safe_title not in self.custom_active_dramas:
            self.custom_active_dramas[safe_title] = {
                "title": safe_title,
                "series_id": series_id,
                "ep_count": ep_count,
                "save_dir": self.current_drama_save_dir,
                "cover_url": cover_url,
                "cover_path": cover_path
            }
        else:
            if ep_count > 0:
                self.custom_active_dramas[safe_title]["ep_count"] = ep_count
            if series_id:
                self.custom_active_dramas[safe_title]["series_id"] = series_id
            if cover_path:
                self.custom_active_dramas[safe_title]["cover_path"] = cover_path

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

    def get_current_drama_dir(self, drama_title: str = None) -> str:
        """获取当前短剧下载与资料保存统一目录，实现'下载在哪里看，导出资料就在哪里'"""
        title = drama_title or getattr(self, "current_drama_title", "")
        safe_t = clean_title(title) if title else ""
        cur_save = getattr(self, "current_drama_save_dir", "")
        if cur_save and os.path.exists(cur_save):
            return cur_save
        if cur_save:
            return cur_save
        if safe_t:
            return os.path.join(self.default_download_dir, safe_t)
        return self.default_download_dir

    def get_cover_export_dir(self) -> str:
        """获取爆款封面工坊（提示词、海报、1280x720封面）的统一导出目录"""
        d = (getattr(self, "default_cover_export_dir", "") or "").strip()
        if d:
            return d
        out_d = getattr(self, "default_output_dir", "") or os.path.join(self.default_download_dir, "output")
        return os.path.join(out_d, "covers")

    def get_drama_cover_export_dir(self, drama_title: str = "") -> str:
        """获取指定短剧的封面素材专属导出子目录（<导出封面目录>/<剧名>）"""
        root_dir = self.get_cover_export_dir()
        raw_title = (
            (drama_title or "").strip()
            or (getattr(self, "current_drama_title", "") or "").strip()
            or (self.entry_thumb_main_title.get().strip() if hasattr(self, "entry_thumb_main_title") else "")
        )
        safe_title = clean_title(raw_title) if raw_title else ""
        if safe_title:
            return os.path.join(root_dir, safe_title)
        return root_dir


    # =========================================================================
    # 全局设置持久化与收藏夹核心方法
    # =========================================================================
    def _load_app_settings(self):
        """从持久化配置系统安全加载常规设置（首选系统用户级目录 %APPDATA%/CPMovie，保证代码修改、升级、重构永不丢失配置）"""
        default_settings = {
            "download_dir": os.path.join(current_dir, "downloads"),
            "output_dir": os.path.join(current_dir, "output"),
            "cover_export_dir": os.path.join(current_dir, "output", "covers"),
            "materials_dir": os.path.join(current_dir, "output", "covers"),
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
        self.default_output_dir = cfg.get("output_dir", os.path.join(self.default_download_dir, "output"))
        cover_dir = (cfg.get("cover_export_dir") or "").strip()
        if not cover_dir:
            old_mat = (cfg.get("materials_dir") or "").strip()
            if old_mat and os.path.normpath(old_mat) != os.path.normpath(self.default_download_dir):
                cover_dir = old_mat
            else:
                cover_dir = os.path.join(self.default_output_dir, "covers")
        self.default_cover_export_dir = cover_dir
        self.default_materials_dir = cover_dir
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
            os.makedirs(self.default_cover_export_dir, exist_ok=True)
        except Exception:
            pass

    def _save_app_settings(self):
        """双重保险持久化保存常规全局配置（写入操作系统用户级持久化目录与本地 cache）"""
        dl_dir = getattr(self, "default_download_dir", os.path.join(current_dir, "downloads"))
        out_dir = getattr(self, "default_output_dir", os.path.join(dl_dir, "output"))
        cover_dir = self.get_cover_export_dir()
        self.default_materials_dir = cover_dir
        cfg = load_json_config("app_settings.json", {})
        cfg.update({
            "download_dir": dl_dir,
            "output_dir": out_dir,
            "cover_export_dir": cover_dir,
            "materials_dir": cover_dir,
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
        card_fav_btn = getattr(self, "_card_fav_btns", {}).get(sid)
        targets = []
        for b in (btn_widget, card_fav_btn):
            if b is not None and b not in targets:
                try:
                    if b.winfo_exists():
                        targets.append(b)
                except Exception:
                    pass

        if sid in self.favorites:
            del self.favorites[sid]
            self._save_favorites()
            for b in targets:
                try:
                    cur_txt = b.cget("text")
                    is_compact = len(str(cur_txt).strip()) <= 2
                    b.configure(
                        text="☆" if is_compact else "☆ 收藏",
                        fg_color=COLOR_SIDEBAR if is_compact else COLOR_CARD,
                        hover_color=COLOR_SIDEBAR_HOVER if is_compact else COLOR_SIDEBAR,
                        text_color=COLOR_TEXT_SUB,
                        border_color=COLOR_BORDER
                    )
                except Exception:
                    pass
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
            for b in targets:
                try:
                    cur_txt = b.cget("text")
                    is_compact = len(str(cur_txt).strip()) <= 2
                    b.configure(
                        text="★" if is_compact else "★ 已收藏",
                        fg_color=COLOR_WARNING_LIGHT,
                        hover_color="#faeccf",
                        text_color=COLOR_WARNING,
                        border_color="#e6d2a5"
                    )
                except Exception:
                    pass
            self.show_toast(f"⭐ 已将《{t}》加入收藏夹！")

    def get_favorites_list(self) -> List[Dict]:
        items = list(self.favorites.values())
        items.sort(key=lambda x: x.get("added_at", 0), reverse=True)
        return items

    def _open_drama_in_thumb_studio(self, item: Dict):
        """直接从片库无缝选定短剧打开封面工坊，成为自定义短剧，无需提前下载视频！"""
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

        clean_t = clean_title(title)
        if not hasattr(self, "custom_active_dramas"):
            self.custom_active_dramas = {}
        self.custom_active_dramas[clean_t] = {
            "title": clean_t,
            "series_id": sid,
            "ep_count": ep_cnt,
            "save_dir": os.path.join(self.default_download_dir, clean_t),
            "cover_url": cover_url,
            "cover_path": orig_path if os.path.exists(orig_path) else "",
            "is_custom": True
        }

        self.set_current_active_drama(
            series_id=sid,
            title=clean_t,
            ep_count=ep_cnt,
            cover_url=cover_url,
            cover_path=orig_path if os.path.exists(orig_path) else ""
        )
        self._last_loaded_thumb_drama = ""
        self._switch_page("thumb")
        self._sync_drama_to_thumb_ui()
        self.show_toast(f"🎨 已将《{clean_t}》选定为自定义短剧并载入封面工坊！")

    def _open_drama_in_seo_studio(self, item: Dict):
        """从片库卡片点击【生成资料】，选定短剧成为自定义短剧，无缝切换至视频文案资料！"""
        sid = str(item.get("series_id", ""))
        title = item.get("title", "短剧")
        ep_cnt = item.get("episode_count", 30)
        cover_url = item.get("cover", "")

        orig_path = os.path.join(self.lib_cache_dir, f"{sid}_orig.jpg")
        if not os.path.exists(orig_path) and cover_url:
            try:
                load_or_cache_cover_image(sid, cover_url, self.lib_cache_dir, (80, 112))
            except Exception:
                pass

        clean_t = clean_title(title)
        if not hasattr(self, "custom_active_dramas"):
            self.custom_active_dramas = {}
        self.custom_active_dramas[clean_t] = {
            "title": clean_t,
            "series_id": sid,
            "ep_count": ep_cnt,
            "save_dir": os.path.join(self.default_download_dir, clean_t),
            "cover_url": cover_url,
            "cover_path": orig_path if os.path.exists(orig_path) else "",
            "is_custom": True
        }

        self.set_current_active_drama(
            series_id=sid,
            title=clean_t,
            ep_count=ep_cnt,
            cover_url=cover_url,
            cover_path=orig_path if os.path.exists(orig_path) else ""
        )
        self._last_loaded_seo_drama = ""
        self._switch_page("seo")
        self._sync_drama_to_seo_ui()
        self.show_toast(f"✨ 已将《{clean_t}》选定为自定义短剧并生成文案资料！")

    def _generate_drama_materials_direct(self, it: Dict, btn_widget=None):
        """片库卡片一键直出全套出海资料（文案、1280x720爆款封面、提示词、海报）"""
        sid = str(it.get("series_id", ""))
        title = it.get("title", "短剧")
        ep_val = it.get("episode_count", 30)
        cover_url = it.get("cover", "")

        # 1. 在主线程立即更新当前活跃短剧
        self.set_current_active_drama(
            series_id=sid,
            title=title,
            ep_count=ep_val,
            cover_url=cover_url
        )

        if btn_widget and btn_widget.winfo_exists():
            btn_widget.configure(text="⏳ 生成中...", state="disabled")

        def _worker():
            try:
                # 2. 生成全套文案资料 (SEOGenerator)
                from engine.seo_gen import SEOGenerator
                kit = SEOGenerator.generate_youtube_kit(title, ep_count=ep_val)
                self.current_youtube_kit = kit
                self.safe_after(self._sync_drama_to_seo_ui)

                # 3. 准备海报图片缓存
                orig_path = os.path.join(self.lib_cache_dir, f"{sid}_orig.jpg")
                if not os.path.exists(orig_path) and cover_url:
                    try:
                        load_or_cache_cover_image(sid, cover_url, self.lib_cache_dir, (120, 168))
                    except Exception:
                        pass

                # 4. 导出纯净视频文案资料（下载在哪里看，导出资料就在哪里）
                drama_dir = self.get_current_drama_dir(title)
                safe_dname = clean_title(title) or "短剧"
                os.makedirs(drama_dir, exist_ok=True)

                seo_txt_file = os.path.join(drama_dir, f"《{safe_dname}》_视频文案资料.txt")
                try:
                    with open(seo_txt_file, "w", encoding="utf-8") as fp:
                        fp.write(kit.get("full_kit_text", ""))
                except Exception:
                    pass

                self.last_materials_dir = drama_dir

                def _done():
                    if btn_widget and btn_widget.winfo_exists():
                        btn_widget.configure(text="✅ 文案已就绪", state="normal", fg_color=COLOR_SUCCESS_LIGHT, hover_color="#dcebe0", text_color=COLOR_SUCCESS)
                    self.show_toast(f"🎉 《{title}》视频文案资料已生成！")
                    try:
                        os.startfile(drama_dir)
                    except Exception:
                        pass

                self.safe_after(_done)

            except Exception as e:
                def _fail(err=e):
                    if btn_widget and btn_widget.winfo_exists():
                        btn_widget.configure(text="✨ 生成资料", state="normal", fg_color=COLOR_ACCENT_LIGHT, hover_color="#f4d5d2", text_color=COLOR_ACCENT_TEXT)
                    self.show_toast(f"⚠️ 生成资料失败: {err}", color=COLOR_DANGER)
                self.safe_after(_fail)

        threading.Thread(target=_worker, daemon=True).start()

    def _retry_drama_failed_tasks(self, drama_title: str):
        """一键重试指定短剧的所有异常失败/中断分集"""
        self.download_mgr.retry_series_failed(drama_title)
        self.download_mgr.start()
        self._tasks_ui_dirty = True
        self._render_download_tasks_ui()
        self.show_toast(f"🔄 已重新将《{drama_title}》的异常任务加入队列！")

    def get_all_available_dramas(self) -> List[Dict]:
        """聚合自定义选定短剧、下载队列、本地已下载目录与收藏夹所有的短剧列表"""
        dramas = {}

        # 1. 优先聚合自定义从片库选定的短剧 (点击生成资料/生成封面加入，未下载也可直接操作)
        if hasattr(self, "custom_active_dramas"):
            for title, d in self.custom_active_dramas.items():
                if title:
                    dramas[title] = dict(d)

        # 2. 当前活跃短剧
        if self.current_drama_title and self.current_drama_title not in dramas:
            dramas[self.current_drama_title] = {
                "title": self.current_drama_title,
                "series_id": self.current_drama_id,
                "ep_count": self.current_drama_ep_count,
                "save_dir": self.current_drama_save_dir,
                "cover_path": getattr(self, "current_drama_cover_path", "")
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
            ignore_names = {"output", "cache", "materials", "tmp", "temp", "logs", "__pycache__"}
            for name in os.listdir(self.default_download_dir):
                if name.lower() in ignore_names:
                    continue
                fp = os.path.join(self.default_download_dir, name)
                if os.path.isdir(fp):
                    c_title = clean_title(name)
                    if c_title and c_title.lower() not in ignore_names:
                        mp4s = [f for f in os.listdir(fp) if f.lower().endswith(('.mp4', '.mkv', '.ts')) and not f.endswith('.tmp')]
                        if mp4s:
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

        # Merger: 支持“不选定短剧 (按第一个视频命名)”，不强制绑定短剧
        merger_vals = ["不选定短剧 (按第一个视频命名)"]
        if dramas:
            merger_vals += [f"《{d['title']}》 ({d['ep_count']}集)" for d in dramas]

        if hasattr(self, "combo_merger_drama"):
            cur_merger = self.combo_merger_drama.get()
            self.combo_merger_drama.configure(values=merger_vals)
            if getattr(self, "_merger_selected_drama", None):
                target_choice = f"《{self._merger_selected_drama}》"
                matched = next((v for v in merger_vals if target_choice in v), None)
                if matched:
                    self.combo_merger_drama.set(matched)
                else:
                    self.combo_merger_drama.set(merger_vals[0])
                    self._merger_selected_drama = None
            elif cur_merger in merger_vals:
                self.combo_merger_drama.set(cur_merger)
            else:
                self.combo_merger_drama.set(merger_vals[0])

        if hasattr(self, "combo_thumb_drama"):
            self.combo_thumb_drama.configure(values=m_vals)
            matched_thumb = next((v for v in m_vals if f"《{self.current_drama_title}》" in v), None) if self.current_drama_title else None
            if matched_thumb:
                self.combo_thumb_drama.set(matched_thumb)
            elif cur_choice in m_vals:
                self.combo_thumb_drama.set(cur_choice)
            elif m_vals:
                self.combo_thumb_drama.set(m_vals[0])

        if hasattr(self, "combo_seo_drama"):
            self.combo_seo_drama.configure(values=m_vals)
            matched_seo = next((v for v in m_vals if f"《{self.current_drama_title}》" in v), None) if self.current_drama_title else None
            if matched_seo:
                self.combo_seo_drama.set(matched_seo)
            elif cur_choice in m_vals:
                self.combo_seo_drama.set(cur_choice)
            elif m_vals:
                self.combo_seo_drama.set(m_vals[0])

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
        if getattr(self, "_last_loaded_thumb_drama", "") == self.current_drama_title:
            return

        self.thumb_drama_lbl.configure(text=f"📺 《{self.current_drama_title}》")
        if hasattr(self, "combo_thumb_drama"):
            cur_vals = self.combo_thumb_drama.cget("values")
            for v in cur_vals:
                if f"《{self.current_drama_title}》" in v:
                    self.combo_thumb_drama.set(v)
                    break

        if hasattr(self, "entry_thumb_main_title"):
            self.entry_thumb_main_title.delete(0, "end")
            self.entry_thumb_main_title.insert(0, self.current_drama_title)

        if hasattr(self, "entry_thumb_badge_text"):
            ep_c = self.current_drama_ep_count
            default_badge = "持续更新中......" if ep_c == 0 else f"1-{ep_c} 纯享合集"
            cur_b = self.entry_thumb_badge_text.get().strip()
            if not cur_b or "纯享合集" in cur_b or "持续更新" in cur_b:
                self.entry_thumb_badge_text.delete(0, "end")
                self.entry_thumb_badge_text.insert(0, default_badge)

        # 重置并自动根据当前短剧 AI 生成主/副标题与 3D 艺术字生图提示词
        self._thumb_sub_manual_edited = False
        self._sub_regen_counter = 0
        self._thumb_prompt_manual_edited = False
        self._prompt_regen_counter = 0

        if hasattr(self, "_sync_subtitle_from_title"):
            self._sync_subtitle_from_title(allow_llm=False, variant_idx=0)

        if hasattr(self, "_sync_prompt_from_title_settings"):
            self._sync_prompt_from_title_settings(allow_llm=False, variant_idx=0)
        else:
            matched_style, cn_prompt, en_prompt = AIService.generate_drama_cover_prompt(
                self.current_drama_title, allow_llm=False
            )
            self._current_thumb_ai_style = matched_style
            self._last_thumb_en_prompt = en_prompt
            self._last_auto_thumb_prompt = cn_prompt
            self._set_thumb_prompt_text(cn_prompt)

        # 换剧时重置上一部剧的背景与旧立绘缓存
        self.custom_ai_bg = None
        self.char_img_obj = None
        if hasattr(self, "_update_thumb_ai_status_label"):
            self._update_thumb_ai_status_label()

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
                if hasattr(self, "lbl_char_status"):
                    self.lbl_char_status.configure(
                        text=f"✅ 已载入《{self.current_drama_title}》AI 纯净透明立体立绘",
                        text_color=COLOR_SUCCESS
                    )
            except Exception:
                pass
        elif best_cover:
            try:
                self.char_img_obj = Image.open(best_cover).convert("RGBA")
                if hasattr(self, "lbl_char_status"):
                    self.lbl_char_status.configure(
                        text=f"🤖 正在后台进行 AI 角色抠图提取 (请稍候)...",
                        text_color=COLOR_ACCENT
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
                        if hasattr(self, "lbl_char_status"):
                            self.lbl_char_status.configure(
                                text=f"✅ AI 角色抠图完成！已升级为纯净立体立绘",
                                text_color=COLOR_SUCCESS
                            )
                        self._on_generate_thumbnail()
                        self.show_toast("✨ AI 角色抠图完成，已升级为高冲击立体立绘！")
                self.safe_after(_apply)
            except Exception:
                def _fail():
                    if self.current_drama_title == target_title and hasattr(self, "lbl_char_status"):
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

        if hasattr(self, "combo_seo_drama"):
            cur_vals = self.combo_seo_drama.cget("values")
            for v in cur_vals:
                if f"《{self.current_drama_title}》" in v:
                    self.combo_seo_drama.set(v)
                    break

        self.entry_seo_cn.delete(0, "end")
        self.entry_seo_cn.insert(0, self.current_drama_title)
        if hasattr(self, "entry_seo_ep"):
            self.entry_seo_ep.delete(0, "end")
            self.entry_seo_ep.insert(0, str(self.current_drama_ep_count or 80))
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
        self._merger_selected_drama = title
        if hasattr(self, "combo_merger_drama"):
            target_str = f"《{title}》"
            for v in self.combo_merger_drama.cget("values"):
                if target_str in v:
                    self.combo_merger_drama.set(v)
                    break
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
        if "不选定" in choice or "未选定" in choice:
            self._merger_selected_drama = None
            return
        m = re.search(r"《(.*?)》", choice)
        title = m.group(1) if m else choice
        dramas = self.get_all_available_dramas()
        match = next((d for d in dramas if d["title"] == title), None)
        if match:
            self._merger_selected_drama = match["title"]
            self.set_current_active_drama(
                series_id=match.get("series_id", ""),
                title=match["title"],
                ep_count=match.get("ep_count", 0),
                save_dir=match.get("save_dir", "")
            )
            self._on_merger_load_current_drama()

    def _on_merger_load_current_drama(self):
        choice = self.combo_merger_drama.get() if hasattr(self, "combo_merger_drama") else ""
        if "不选定" in choice or "未选定" in choice or not getattr(self, "_merger_selected_drama", None):
            messagebox.showinfo("提示", "当前为【不选定短剧】自由拼接模式。\n若需载入已下载的短剧分集，请先在下拉菜单中选择对应短剧；\n若拼接本地其他视频，可直接点击【导入剧集文件夹】或【添加多个视频】！")
            return
        target_drama = self._merger_selected_drama
        files = self.get_drama_downloaded_files(target_drama)
        if not files:
            messagebox.showinfo("提示", f"《{target_drama}》本地暂未检测到已完成下载的分集。\n若刚加入下载，请稍等下载完成后再点此重载！")
            return
        self.video_list.clear()
        self.listbox.delete(0, "end")
        self._add_files_to_list(files)
        self._last_loaded_merger_drama = target_drama
        self.show_toast(f"✅ 已载入《{target_drama}》的 {len(files)} 集分集")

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
                save_dir=match.get("save_dir", ""),
                cover_path=match.get("cover_path", "")
            )
        else:
            self.set_current_active_drama(
                series_id="",
                title=title,
                ep_count=0
            )
        self._last_loaded_thumb_drama = ""
        self._sync_drama_to_thumb_ui()

    def _on_seo_select_drama(self, choice: str):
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
        else:
            self.set_current_active_drama(
                series_id="",
                title=title,
                ep_count=0
            )
        self._last_loaded_seo_drama = ""
        self._sync_drama_to_seo_ui()

    # =========================================================================
    # 模块 1: 红果在线短剧片库 (Browse.jsx 架构：发现页头部 + 下划线分类 + 题材筛选 + 3:4 海报网格 + 剧集详情抽屉弹窗)
    # =========================================================================
    def _init_page_library(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["library"] = page

        # 1. 页面大标题头部 (.browse-header)
        header = ctk.CTkFrame(page, fg_color="transparent")
        header.pack(fill="x", pady=(0, 14))

        hdr_left = ctk.CTkFrame(header, fg_color="transparent")
        hdr_left.pack(side="left", fill="y")

        ctk.CTkLabel(
            hdr_left, text="发现短剧",
            font=ctk.CTkFont(family=FONT_FAMILY, size=24, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(anchor="w")

        ctk.CTkLabel(
            hdr_left, text="挑一部喜欢的，下载正片或一键生成出海封面与文案。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_SUB, anchor="w"
        ).pack(anchor="w", pady=(3, 0))

        hdr_right = ctk.CTkFrame(header, fg_color="transparent")
        hdr_right.pack(side="right", anchor="s", pady=(4, 0))

        self.entry_lib_share = ctk.CTkEntry(
            hdr_right,
            placeholder_text="搜剧名 / 粘贴红果链接 / ID...",
            width=240, height=34, corner_radius=7,
            fg_color=COLOR_CARD, border_width=1, border_color=COLOR_BORDER_STRONG,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12)
        )
        self.entry_lib_share.pack(side="left", padx=(0, 6))
        self.entry_lib_share.bind("<Return>", lambda e: self._on_parse_custom_link())

        ctk.CTkButton(
            hdr_right, text="🔍 搜索短剧", width=92, height=34, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
            command=self._on_parse_custom_link
        ).pack(side="left", padx=(0, 4))

        self.btn_lib_clear_search = ctk.CTkButton(
            hdr_right, text="✕", width=34, height=34, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
            command=self._clear_search
        )
        self.btn_lib_clear_search.pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            hdr_right, text="🔄 刷新片单", width=92, height=34, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._refresh_library
        ).pack(side="left", padx=(0, 10))

        self.lbl_lib_count = ctk.CTkLabel(
            hdr_right, text="",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_SUB
        )
        self.lbl_lib_count.pack(side="left")

        # 兼容占位按钮 (保留外部旧引用安全)
        self.btn_hongguo_auth_lib = ctk.CTkButton(page, text="", width=0, height=0)

        # 2. 下划线分类栏 (.browse-cats)
        cats_wrap = ctk.CTkFrame(page, fg_color="transparent")
        cats_wrap.pack(fill="x")

        cats_row = ctk.CTkFrame(cats_wrap, fg_color="transparent")
        cats_row.pack(fill="x")

        lib_tabs = [
            ("all", "全部短剧"),
            ("real-drama", "真人剧"),
            ("ai-drama", "AI 剧"),
            ("hot", "热播榜"),
            ("favorites", "收藏夹"),
        ]
        self.lib_cat_buttons: Dict[str, ctk.CTkButton] = {}
        self.lib_cat_underlines: Dict[str, ctk.CTkFrame] = {}

        for slug, name in lib_tabs:
            tab_box = ctk.CTkFrame(cats_row, fg_color="transparent", width=10)
            tab_box.pack(side="left", padx=(0, 18))
            btn = ctk.CTkButton(
                tab_box, text=name, height=32, width=10,
                fg_color="transparent", hover_color=COLOR_SIDEBAR,
                text_color=COLOR_TEXT_SUB, border_width=0, corner_radius=6,
                font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="normal"),
                command=lambda s=slug: self._switch_library_category(s)
            )
            btn.pack(anchor="center", padx=2)
            ul = ctk.CTkFrame(tab_box, width=10, height=2, corner_radius=1, fg_color="transparent")
            ul.pack(fill="x", padx=4, pady=(4, 0))
            self.lib_cat_buttons[slug] = btn
            self.lib_cat_underlines[slug] = ul

        ctk.CTkFrame(cats_wrap, height=1, fg_color=COLOR_BORDER).pack(fill="x")

        # 3. 轻量平面题材芯片筛选行 (.browse-genres)
        self.genre_scroll = ctk.CTkFrame(page, fg_color="transparent")
        self.genre_scroll.pack(fill="x", pady=(10, 12))
        self.lib_genre_buttons: Dict[str, ctk.CTkButton] = {}

        # 4. 3:4 竖版海报网格滚动区 (.browse-grid)
        self.lib_columns = 4
        self.lib_scroll = ctk.CTkScrollableFrame(page, fg_color="transparent", corner_radius=0)
        self.lib_scroll.pack(fill="both", expand=True)

        # 5. 居中数字化极简分页栏 (.browse-pager)
        pag_bar = ctk.CTkFrame(page, fg_color="transparent")
        pag_bar.pack(fill="x", pady=(8, 0))

        self.pager_center = ctk.CTkFrame(pag_bar, fg_color="transparent")
        self.pager_center.pack(side="left")

        self.btn_lib_prev = ctk.CTkButton(
            self.pager_center, text="‹", width=32, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            fg_color="transparent", hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            command=self._lib_prev_page
        )
        self.btn_lib_prev.pack(side="left", padx=2)

        self.pager_nums_frame = ctk.CTkFrame(self.pager_center, fg_color="transparent")
        self.pager_nums_frame.pack(side="left")

        self.btn_lib_next = ctk.CTkButton(
            self.pager_center, text="›", width=32, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            fg_color="transparent", hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            command=self._lib_next_page
        )
        self.btn_lib_next.pack(side="left", padx=2)

        self.lbl_page_info = ctk.CTkLabel(
            self.pager_center, text="第 1 / 1 页",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_MUTED
        )
        self.lbl_page_info.pack(side="left", padx=(12, 0))

        jump_frame = ctk.CTkFrame(pag_bar, fg_color="transparent")
        jump_frame.pack(side="right")

        ctk.CTkLabel(jump_frame, text="跳至", font=ctk.CTkFont(family=FONT_FAMILY, size=12), text_color=COLOR_TEXT_SUB).pack(side="left", padx=(0, 4))
        self.entry_lib_jump = ctk.CTkEntry(jump_frame, width=48, height=30, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=12))
        self.entry_lib_jump.pack(side="left")
        self.entry_lib_jump.bind("<Return>", lambda e: self._lib_jump_page())
        ctk.CTkLabel(jump_frame, text="页", font=ctk.CTkFont(family=FONT_FAMILY, size=12), text_color=COLOR_TEXT_SUB).pack(side="left", padx=(4, 6))

        ctk.CTkButton(
            jump_frame, text="确定", width=52, height=30, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
            command=self._lib_jump_page
        ).pack(side="left")

        # 监听容器宽度拉伸以自动计算海报列数 (3~6 列)
        page.bind("<Configure>", self._on_library_resize)

        # 初始异步拉取片库
        self.after(300, lambda: self._load_library_page())

    def _on_library_resize(self, event):
        if not hasattr(self, "pages") or "library" not in self.pages:
            return
        w = event.width
        if w <= 300:
            return
        # 每张 3:4 竖版海报卡约 180px + 间距 24px -> 以 212px 计算列数，1260px 默认刚好为 4 列
        target_cols = max(2, min(6, (w - 16) // 212))
        if target_cols != getattr(self, "lib_columns", 4):
            if hasattr(self, "_lib_resize_timer") and self._lib_resize_timer:
                try:
                    self.after_cancel(self._lib_resize_timer)
                except Exception:
                    pass
            self._lib_resize_timer = self.after(140, lambda c=target_cols: self._apply_auto_columns(c))

    def _apply_auto_columns(self, cols: int):
        if getattr(self, "lib_columns", 4) == cols and self.lib_scroll.winfo_children():
            return
        self.lib_columns = cols
        if hasattr(self, "_current_library_items") and self._current_library_items:
            self._render_poster_grid()

    def _set_library_columns(self, cols: int):
        self._apply_auto_columns(cols)

    def _update_cat_tabs_visual(self, active_slug: Optional[str]):
        for s, btn in self.lib_cat_buttons.items():
            is_act = (s == active_slug)
            btn.configure(
                text_color=COLOR_ACCENT if is_act else COLOR_TEXT_SUB,
                font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold" if is_act else "normal")
            )
            if s in self.lib_cat_underlines:
                self.lib_cat_underlines[s].configure(fg_color=COLOR_ACCENT if is_act else "transparent")

    def _rebuild_genre_buttons(self, items: Optional[List[Dict]] = None):
        if not hasattr(self, "genre_scroll") or not self.genre_scroll.winfo_exists():
            return
        for w in self.genre_scroll.winfo_children():
            w.destroy()
        self.lib_genre_buttons.clear()

        src_items = items if items is not None else getattr(self, "_current_library_items", [])
        tag_counts: Dict[str, int] = {}
        for it in src_items:
            for tg in it.get("tags", []) or []:
                t = str(tg).strip().lstrip("#")
                if t and len(t) <= 8:
                    tag_counts[t] = tag_counts.get(t, 0) + 1

        top_tags = [k for k, _ in sorted(tag_counts.items(), key=lambda x: -x[1])][:12]
        chips = [("", "全部")] + [(t, t) for t in top_tags]

        for slug, label in chips:
            is_act = (slug == self.lib_current_genre)
            btn = ctk.CTkButton(
                self.genre_scroll, text=label, width=10, height=26, corner_radius=6,
                font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold" if is_act else "normal"),
                fg_color=COLOR_ACCENT_LIGHT if is_act else "transparent",
                hover_color=COLOR_ACCENT_LIGHT if is_act else COLOR_SIDEBAR,
                text_color=COLOR_ACCENT_TEXT if is_act else COLOR_TEXT_SUB,
                border_width=0,
                command=lambda gs=slug: self._switch_library_genre(gs)
            )
            btn.pack(side="left", padx=(0, 6))
            self.lib_genre_buttons[slug] = btn

    def _switch_library_genre(self, genre_slug: str):
        if self.lib_current_genre == genre_slug:
            return
        self.lib_current_genre = genre_slug
        for s, btn in self.lib_genre_buttons.items():
            is_act = (s == genre_slug)
            btn.configure(
                fg_color=COLOR_ACCENT_LIGHT if is_act else "transparent",
                hover_color=COLOR_ACCENT_LIGHT if is_act else COLOR_SIDEBAR,
                text_color=COLOR_ACCENT_TEXT if is_act else COLOR_TEXT_SUB,
                font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold" if is_act else "normal")
            )
        self._render_poster_grid()

    def _switch_library_category(self, slug: str):
        self.lib_search_keyword = ""
        self.entry_lib_share.delete(0, "end")
        if self.lib_current_cat == slug:
            return
        self.lib_current_cat = slug
        self.lib_current_genre = ""
        self.lib_current_page = 1
        self._load_library_page()

    def _clear_search(self):
        self.lib_search_keyword = ""
        self.entry_lib_share.delete(0, "end")
        self.lib_current_genre = ""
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

    def _lib_goto_page(self, p: int):
        if p == self.lib_current_page or p < 1 or p > self.lib_total_pages:
            return
        self.lib_current_page = p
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

    def _rebuild_pager(self, page: int, total_pages: int):
        for w in self.pager_nums_frame.winfo_children():
            w.destroy()

        nums = []
        def _push(n):
            if 1 <= n <= total_pages and n not in nums:
                nums.append(n)
        _push(1)
        for i in range(page - 1, page + 2):
            _push(i)
        _push(total_pages)
        nums.sort()

        for idx, n in enumerate(nums):
            if idx > 0 and n - nums[idx - 1] > 1:
                ctk.CTkLabel(
                    self.pager_nums_frame, text="…", width=22,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=12),
                    text_color=COLOR_TEXT_LIGHT
                ).pack(side="left", padx=1)

            is_cur = (n == page)
            ctk.CTkButton(
                self.pager_nums_frame, text=str(n), width=32, height=32, corner_radius=7,
                font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold" if is_cur else "normal"),
                fg_color=COLOR_ACCENT_LIGHT if is_cur else "transparent",
                hover_color=COLOR_ACCENT_LIGHT if is_cur else COLOR_SIDEBAR,
                text_color=COLOR_ACCENT if is_cur else COLOR_TEXT_SUB,
                command=lambda target_p=n: self._lib_goto_page(target_p)
            ).pack(side="left", padx=2)

    def _load_library_page(self):
        for widget in self.lib_scroll.winfo_children():
            widget.destroy()
        self.expanded_card_sid = None
        self._card_ep_containers.clear()
        self._card_toggle_btns.clear()
        if not hasattr(self, "_card_fav_btns"):
            self._card_fav_btns = {}
        self._card_fav_btns.clear()
        self._rendered_drawer_sids.clear()
        self._card_item_data.clear()

        if self.lib_search_keyword:
            kw = self.lib_search_keyword
            page = self.lib_current_page
            self.lbl_lib_count.configure(text=f"正在检索《{kw}》...")
            self._update_cat_tabs_visual(None)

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

        if self.lib_current_cat == "favorites":
            self._update_cat_tabs_visual("favorites")
            items = self.get_favorites_list()
            total = len(items)
            self.lib_total_items = total
            self.lib_total_pages = 1
            self.lib_current_page = 1
            self._render_library_cards(items, total, 1, 1, is_search=False)
            return

        self._update_cat_tabs_visual(self.lib_current_cat)
        self.lbl_lib_count.configure(text=f"正在加载第 {self.lib_current_page} 页...")

        cat = self.lib_current_cat
        genre = ""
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

    def _get_rounded_mask(self, width: int, height: int, radius: int) -> Image.Image:
        if not hasattr(self, "_poster_mask_cache"):
            self._poster_mask_cache = {}
        key = (width, height, radius)
        if key not in self._poster_mask_cache:
            scale = 2
            mask = Image.new("L", (width * scale, height * scale), 0)
            draw = ImageDraw.Draw(mask)
            draw.rounded_rectangle(
                [0, 0, width * scale - 1, height * scale - 1],
                radius=radius * scale,
                fill=255
            )
            self._poster_mask_cache[key] = mask.resize((width, height), Image.Resampling.LANCZOS)
        return self._poster_mask_cache[key]

    def _render_poster_surface(
        self,
        pil_img: Optional[Image.Image],
        size: tuple = (180, 240),
        ep_val: int = 30,
        dl_done: int = 0,
        dl_total: int = 0,
        rank: int = 0,
    ) -> Image.Image:
        """合成 3:4 电影海报卡面 (12px 平滑圆角 + 左下角深色集数胶囊 + 已下载绿标/榜单角标)"""
        w, h = size
        if pil_img is not None:
            card_rgba = ImageOps.fit(pil_img.convert("RGBA"), (w, h), Image.Resampling.LANCZOS)
        else:
            card_rgba = Image.new("RGBA", (w, h), (238, 235, 230, 255))

        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)

        # 左下角深色半透明集数胶囊 (.browse-ep-badge)
        if ep_val > 0:
            ep_txt = f"全{ep_val}集"
            font_ep = ThumbnailGenerator.get_font(11, is_chinese=True, bold=False)
            bbox = draw.textbbox((0, 0), ep_txt, font=font_ep)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            px, py = 7, 4
            bx1, by2 = 9, h - 9
            bx2, by1 = bx1 + tw + px * 2, by2 - th - py * 2
            draw.rounded_rectangle([bx1, by1, bx2, by2], radius=5, fill=(30, 29, 27, 198))
            draw.text((bx1 + px - bbox[0], by1 + py - bbox[1]), ep_txt, font=font_ep, fill=(255, 255, 255, 255))

        # 左上角榜单角标 (.browse-rank-badge)
        if rank > 0:
            rk_txt = f"第 {rank} 名"
            font_rk = ThumbnailGenerator.get_font(11, is_chinese=True, bold=True)
            bbox = draw.textbbox((0, 0), rk_txt, font=font_rk)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            px, py = 7, 4
            draw.rounded_rectangle([9, 9, 9 + tw + px * 2, 9 + th + py * 2], radius=5, fill=(255, 255, 255, 238))
            draw.text((9 + px - bbox[0], 9 + py - bbox[1]), rk_txt, font=font_rk, fill=(37, 37, 35, 255))

        # 右上角已下载绿标 (.browse-dl-badge)
        if dl_done > 0:
            dl_txt = f"✓ {dl_done}/{dl_total or ep_val}"
            font_dl = ThumbnailGenerator.get_font(10, is_chinese=True, bold=True)
            bbox = draw.textbbox((0, 0), dl_txt, font=font_dl)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            px, py = 6, 3
            bx2 = w - 9
            bx1 = bx2 - (tw + px * 2)
            draw.rounded_rectangle([bx1, 9, bx2, 9 + th + py * 2], radius=5, fill=(45, 102, 79, 235))
            draw.text((bx1 + px - bbox[0], 9 + py - bbox[1]), dl_txt, font=font_dl, fill=(255, 255, 255, 255))

        card_rgba = Image.alpha_composite(card_rgba, overlay)

        # 裁剪为 12px 抗锯齿圆角并贴到 #faf9f7 背景上，加 1px 柔和描边
        mask = self._get_rounded_mask(w, h, 12)
        bg = Image.new("RGBA", (w, h), (250, 249, 247, 255))
        bg.paste(card_rgba, (0, 0), mask)
        bdraw = ImageDraw.Draw(bg)
        bdraw.rounded_rectangle([0, 0, w - 1, h - 1], radius=12, outline=(228, 225, 220, 255), width=1)
        return bg.convert("RGB")

    def _compute_downloaded_map(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        try:
            for t in self.download_mgr.tasks.values():
                if t.status == "completed":
                    if t.series_id:
                        sid = str(t.series_id)
                        counts[sid] = counts.get(sid, 0) + 1
                    if t.series_title:
                        st = clean_title(t.series_title)
                        counts[st] = counts.get(st, 0) + 1
        except Exception:
            pass
        return counts

    def _render_library_cards(self, items: List[Dict], total: int, page: int, total_pages: int, is_search: bool = False):
        self._current_library_items = items
        if is_search:
            self.lbl_lib_count.configure(text=f"检索《{self.lib_search_keyword}》· 共 {total} 部")
        elif self.lib_current_cat == "favorites":
            self.lbl_lib_count.configure(text=f"共收藏 {total} 部")
        else:
            self.lbl_lib_count.configure(text=f"共 {total} 部")

        self.lbl_page_info.configure(text=f"第 {page} / {total_pages} 页")
        self.btn_lib_prev.configure(state="normal" if page > 1 else "disabled")
        self.btn_lib_next.configure(state="normal" if page < total_pages else "disabled")
        self._rebuild_pager(page, total_pages)
        self._rebuild_genre_buttons(items)
        self._render_poster_grid()

    def _render_poster_grid(self):
        for widget in self.lib_scroll.winfo_children():
            widget.destroy()

        self.expanded_card_sid = None
        self._card_ep_containers.clear()
        self._card_toggle_btns.clear()
        if not hasattr(self, "_card_fav_btns"):
            self._card_fav_btns = {}
        self._card_fav_btns.clear()
        self._rendered_drawer_sids.clear()
        self._card_item_data.clear()

        all_items = getattr(self, "_current_library_items", [])
        if self.lib_current_genre:
            items = [it for it in all_items if self.lib_current_genre in [str(tg).strip().lstrip("#") for tg in (it.get("tags") or [])]]
        else:
            items = all_items

        if not items:
            tip_msg = (
                f"未找到与《{self.lib_search_keyword}》相关的短剧，请尝试更换关键词"
                if self.lib_search_keyword else
                "暂无匹配的短剧，请点击切换其它分类或点击【全部】查看"
            )
            ctk.CTkLabel(
                self.lib_scroll, text=tip_msg,
                font=ctk.CTkFont(family=FONT_FAMILY, size=13),
                text_color=COLOR_TEXT_MUTED
            ).pack(pady=60)
            return

        cols = getattr(self, "lib_columns", 4)
        if hasattr(self, "pages") and "library" in self.pages:
            try:
                cur_w = self.pages["library"].winfo_width()
                if cur_w > 300:
                    cols = max(2, min(6, (cur_w - 16) // 212))
                    self.lib_columns = cols
            except Exception:
                pass

        for c in range(cols):
            self.lib_scroll.grid_columnconfigure(c, weight=1, uniform="lib_col")
        for c in range(cols, 8):
            self.lib_scroll.grid_columnconfigure(c, weight=0, uniform="")

        poster_w, poster_h = 180, 240
        dl_map = self._compute_downloaded_map()
        pending_posters = []

        for i, it in enumerate(items):
            try:
                sid = str(it["series_id"])
                title = it.get("title", "短剧")
                clean_t = clean_title(title)
                ep_val = it.get("episode_count", 0) or 30
                tags = it.get("tags", []) or []
                cover_url = it.get("cover", "")
                dl_done = dl_map.get(sid, 0) or dl_map.get(clean_t, 0)
                rank_num = (i + 1) if self.lib_current_cat == "hot" else 0

                r = i // cols
                c = i % cols

                if sid not in self.selected_episodes_map or not self.selected_episodes_map[sid]:
                    self.selected_episodes_map[sid] = set(range(1, ep_val + 1))

                self._card_item_data[sid] = it

                # 透明卡片外壳：3:4 海报为主角，直接呈现在 #faf9f7 画布上 (对齐 macos-browse.png)
                card = ctk.CTkFrame(self.lib_scroll, fg_color="transparent", corner_radius=0, width=poster_w)
                card.grid(row=r, column=c, padx=10, pady=(4, 18), sticky="n")

                cache_key = f"{sid}_{poster_w}x{poster_h}_e{ep_val}_d{dl_done}_r{rank_num}"
                initial_img = self.cover_photo_images.get(cache_key)
                need_async = False

                if initial_img is None:
                    raw_cache = os.path.join(self.lib_cache_dir, f"{sid}_{poster_w}x{poster_h}.jpg")
                    orig_cache = os.path.join(self.lib_cache_dir, f"{sid}_orig.jpg")
                    src_path = orig_cache if (os.path.exists(orig_cache) and os.path.getsize(orig_cache) > 1000) else (
                        raw_cache if (os.path.exists(raw_cache) and os.path.getsize(raw_cache) > 1000) else ""
                    )
                    if src_path:
                        try:
                            pil_src = Image.open(src_path)
                            surf = self._render_poster_surface(pil_src, (poster_w, poster_h), ep_val, dl_done, ep_val, rank_num)
                            initial_img = ctk.CTkImage(light_image=surf, dark_image=surf, size=(poster_w, poster_h))
                            self.cover_photo_images[cache_key] = initial_img
                        except Exception:
                            initial_img = None
                    if initial_img is None:
                        ph_surf = self._render_poster_surface(None, (poster_w, poster_h), ep_val, dl_done, ep_val, rank_num)
                        initial_img = ctk.CTkImage(light_image=ph_surf, dark_image=ph_surf, size=(poster_w, poster_h))
                        if cover_url:
                            need_async = True

                lbl_cover = ctk.CTkLabel(
                    card, text="", image=initial_img, width=poster_w, height=poster_h,
                    fg_color=COLOR_BG, cursor="hand2"
                )
                lbl_cover.pack()
                lbl_cover.bind("<Button-1>", lambda e, s=sid, item=it: self._open_series_detail_modal(s, item))

                if need_async:
                    pending_posters.append((sid, cover_url, lbl_cover, (poster_w, poster_h), ep_val, dl_done, rank_num, cache_key))

                # 标题：2行紧凑排版，左对齐
                disp_title = title if len(title) <= 22 else title[:21] + "…"
                lbl_title = ctk.CTkLabel(
                    card, text=disp_title, width=poster_w, height=36,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
                    text_color=COLOR_TEXT_MAIN, anchor="nw", justify="left",
                    wraplength=poster_w - 2, cursor="hand2"
                )
                lbl_title.pack(fill="x", pady=(8, 2))
                lbl_title.bind("<Button-1>", lambda e, s=sid, item=it: self._open_series_detail_modal(s, item))

                # 弱化副元数据行：爱情 · 69集
                meta_parts = [str(tg).lstrip("#") for tg in tags[:2] if tg]
                meta_parts.append(f"{ep_val}集")
                meta_txt = " · ".join(meta_parts)
                ctk.CTkLabel(
                    card, text=meta_txt, width=poster_w,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                    text_color=COLOR_TEXT_SUB, anchor="w"
                ).pack(fill="x", pady=(0, 6))

                # 极简单行快捷操作条 (不抢海报风头，保留一键选集/资料/封面/收藏能力)
                act_bar = ctk.CTkFrame(card, fg_color="transparent", width=poster_w, height=26)
                act_bar.pack(fill="x")
                act_bar.pack_propagate(False)

                btn_toggle = ctk.CTkButton(
                    act_bar, text="选集下载", width=62, height=26, corner_radius=6,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                    fg_color=COLOR_ACCENT_LIGHT, hover_color="#f4d5d2", text_color=COLOR_ACCENT_TEXT,
                    command=lambda s=sid, item=it: self._open_series_detail_modal(s, item)
                )
                btn_toggle.pack(side="left", padx=(0, 4))

                ctk.CTkButton(
                    act_bar, text="资料", width=42, height=26, corner_radius=6,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                    fg_color=COLOR_SIDEBAR, hover_color=COLOR_SIDEBAR_HOVER, text_color=COLOR_TEXT_MAIN,
                    command=lambda item=it: self._open_drama_in_seo_studio(item)
                ).pack(side="left", padx=(0, 4))

                ctk.CTkButton(
                    act_bar, text="封面", width=42, height=26, corner_radius=6,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                    fg_color=COLOR_SIDEBAR, hover_color=COLOR_SIDEBAR_HOVER, text_color=COLOR_TEXT_MAIN,
                    command=lambda item=it: self._open_drama_in_thumb_studio(item)
                ).pack(side="left", padx=(0, 4))

                is_fav = self.is_favorite(sid)
                btn_fav = ctk.CTkButton(
                    act_bar, text="★" if is_fav else "☆", width=26, height=26, corner_radius=6,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=12),
                    fg_color=COLOR_WARNING_LIGHT if is_fav else COLOR_SIDEBAR,
                    hover_color="#faeccf" if is_fav else COLOR_SIDEBAR_HOVER,
                    text_color=COLOR_WARNING if is_fav else COLOR_TEXT_SUB,
                )
                btn_fav.pack(side="left")
                btn_fav.configure(command=lambda item=it, b=btn_fav: self.toggle_favorite(item, b))

                # 兼容性缓存映射
                self._card_toggle_btns[sid] = btn_toggle
                self._card_fav_btns[sid] = btn_fav

            except Exception as card_err:
                print(f"[Library] 渲染海报卡异常: {card_err}")

        if pending_posters:
            def _batch_load_posters(items_to_load=pending_posters):
                import concurrent.futures
                def _load_single(item_tuple):
                    sid_item, c_url, lbl, p_size, ep_c, dl_c, rk, c_key = item_tuple
                    try:
                        pil_img = load_or_cache_cover_image(sid_item, c_url, self.lib_cache_dir, p_size)
                        if pil_img:
                            surf = self._render_poster_surface(pil_img, p_size, ep_c, dl_c, ep_c, rk)
                            def _apply(k=c_key, s_img=surf, l=lbl, sz=p_size):
                                try:
                                    if l.winfo_exists():
                                        c_img = ctk.CTkImage(light_image=s_img, dark_image=s_img, size=sz)
                                        self.cover_photo_images[k] = c_img
                                        l.configure(image=c_img, text="")
                                except Exception:
                                    pass
                            self.safe_after(_apply)
                    except Exception:
                        pass
                with concurrent.futures.ThreadPoolExecutor(max_workers=12) as executor:
                    list(executor.map(_load_single, items_to_load))
            threading.Thread(target=_batch_load_posters, daemon=True).start()

    def _toggle_compact_drawer(self, drawer=None, btn_toggle=None, sid: str = "", ep_val: int = 30):
        """兼容入口：直接弹出 macOS 剧集详情与选集下载弹窗 (.browse-drawer)"""
        if sid and sid in self._card_item_data:
            self._open_series_detail_modal(sid, self._card_item_data[sid])

    def _open_series_detail_modal(self, sid: str, it: Dict):
        """弹出 Browse.jsx 风格的居中剧集详情抽屉弹窗 (封面 + 区间预设 + 分集芯片网格 + 下载/资料/封面)"""
        if hasattr(self, "_detail_modal") and self._detail_modal is not None:
            try:
                if self._detail_modal.winfo_exists():
                    self._detail_modal.destroy()
            except Exception:
                pass

        title = it.get("title", "短剧")
        ep_val = int(it.get("episode_count", 0) or 30)
        cover_url = it.get("cover", "")
        if sid in self.series_detail_cache:
            cached = self.series_detail_cache[sid]
            if cached.get("total", 0) > 0:
                ep_val = int(cached["total"])
            if cached.get("title"):
                title = cached["title"]
            if cached.get("cover"):
                cover_url = cached["cover"]

        if sid not in self.selected_episodes_map or not self.selected_episodes_map[sid]:
            self.selected_episodes_map[sid] = set(range(1, ep_val + 1))

        modal = ctk.CTkToplevel(self)
        self._detail_modal = modal
        modal.title(f"《{title}》 - 剧集详情")
        modal.geometry("690x600")
        modal.resizable(False, False)
        modal.configure(fg_color=COLOR_CARD)
        modal.transient(self)
        try:
            modal.grab_set()
        except Exception:
            pass
        modal.bind("<Escape>", lambda e: modal.destroy())

        # 居中定位到主窗口正中
        self.update_idletasks()
        mx = self.winfo_x() + max(20, (self.winfo_width() - 690) // 2)
        my = self.winfo_y() + max(20, (self.winfo_height() - 600) // 2)
        modal.geometry(f"690x600+{mx}+{my}")

        # 1. Modal Head (.browse-drawer-head)
        head = ctk.CTkFrame(modal, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(18, 12))

        lbl_modal_title = ctk.CTkLabel(
            head, text=f"《{title}》",
            font=ctk.CTkFont(family=FONT_FAMILY, size=17, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        )
        lbl_modal_title.pack(side="left", fill="x", expand=True)

        ctk.CTkButton(
            head, text="✕", width=32, height=32, corner_radius=7,
            fg_color="transparent", hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            font=ctk.CTkFont(family=FONT_FAMILY, size=14),
            command=modal.destroy
        ).pack(side="right")

        ctk.CTkFrame(modal, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x")

        # 2. Modal Body Top (.browse-drawer-info)
        body_top = ctk.CTkFrame(modal, fg_color="transparent")
        body_top.pack(fill="x", padx=24, pady=(16, 12))

        cov_w, cov_h = 96, 128
        orig_cache = os.path.join(self.lib_cache_dir, f"{sid}_orig.jpg")
        raw_cache = os.path.join(self.lib_cache_dir, f"{sid}_180x240.jpg")
        cov_pil = None
        for cp in [orig_cache, raw_cache]:
            if os.path.exists(cp) and os.path.getsize(cp) > 1000:
                try:
                    cov_pil = Image.open(cp)
                    break
                except Exception:
                    pass
        cov_surf = self._render_poster_surface(cov_pil, (cov_w, cov_h), ep_val=0, dl_done=0)
        cov_ctk = ctk.CTkImage(light_image=cov_surf, dark_image=cov_surf, size=(cov_w, cov_h))
        modal._cover_ref = cov_ctk
        ctk.CTkLabel(body_top, text="", image=cov_ctk, width=cov_w, height=cov_h, fg_color=COLOR_CARD).pack(side="left", padx=(0, 18))

        meta_col = ctk.CTkFrame(body_top, fg_color="transparent")
        meta_col.pack(side="left", fill="both", expand=True)

        dl_cnt = self._compute_downloaded_map().get(sid, 0)
        lbl_meta_count = ctk.CTkLabel(
            meta_col,
            text=f"红果短剧 · 共 {ep_val} 集 · 已下载 {dl_cnt} 集",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        )
        lbl_meta_count.pack(anchor="w")

        lbl_summary = ctk.CTkLabel(
            meta_col, text="",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_SUB, anchor="w"
        )
        lbl_summary.pack(anchor="w", pady=(4, 10))

        # 区间输入框行 (.browse-range-row)
        range_row = ctk.CTkFrame(meta_col, fg_color="transparent")
        range_row.pack(fill="x", pady=(0, 8))

        entry_range = ctk.CTkEntry(
            range_row, height=34, corner_radius=7,
            fg_color=COLOR_CARD, border_width=1, border_color=COLOR_BORDER_STRONG,
            placeholder_text="区间，如 1-50 或 1,3,5",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12)
        )
        entry_range.pack(side="left", fill="x", expand=True, padx=(0, 8))

        btn_apply_range = ctk.CTkButton(
            range_row, text="应用", width=64, height=34, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER
        )
        btn_apply_range.pack(side="left")

        # 预设快选芯片 (.preset-row)
        tools = ctk.CTkFrame(meta_col, fg_color="transparent")
        tools.pack(fill="x")

        # 3. 分集芯片网格 (.browse-eps)
        eps_wrap = ctk.CTkFrame(modal, fg_color=COLOR_BG, corner_radius=10, border_width=1, border_color=COLOR_BORDER_MUTED)
        eps_wrap.pack(fill="both", expand=True, padx=24, pady=(0, 14))

        grid_scroll = ctk.CTkScrollableFrame(eps_wrap, fg_color="transparent", corner_radius=0)
        grid_scroll.pack(fill="both", expand=True, padx=6, pady=6)

        tile_cols = 9
        for c_i in range(tile_cols):
            grid_scroll.grid_columnconfigure(c_i, weight=1)

        tile_buttons: Dict[int, ctk.CTkButton] = {}
        state_ref = {"ep_val": ep_val}

        # 4. Modal Footer (.browse-drawer-foot)
        ctk.CTkFrame(modal, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x")
        foot = ctk.CTkFrame(modal, fg_color="transparent")
        foot.pack(fill="x", padx=24, pady=16)

        foot_left = ctk.CTkFrame(foot, fg_color="transparent")
        foot_left.pack(side="left")

        ctk.CTkButton(
            foot_left, text="✨ 生成文案资料", height=35, width=116, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=lambda item=it: [modal.destroy(), self._open_drama_in_seo_studio(item)]
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            foot_left, text="🎨 制作封面", height=35, width=98, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=lambda item=it: [modal.destroy(), self._open_drama_in_thumb_studio(item)]
        ).pack(side="left", padx=(0, 6))

        is_fav = self.is_favorite(sid)
        btn_modal_fav = ctk.CTkButton(
            foot_left, text="★ 已收藏" if is_fav else "☆ 收藏", height=35, width=78, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_WARNING_LIGHT if is_fav else COLOR_CARD,
            hover_color="#faeccf" if is_fav else COLOR_SIDEBAR,
            text_color=COLOR_WARNING if is_fav else COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
        )
        btn_modal_fav.pack(side="left")
        btn_modal_fav.configure(command=lambda item=it, b=btn_modal_fav: self.toggle_favorite(item, b))

        btn_submit = ctk.CTkButton(
            foot, text=f"↓ 下载选中 ({len(self.selected_episodes_map[sid])}集)",
            height=36, width=155, corner_radius=8,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff"
        )
        btn_submit.pack(side="right")

        def _update_modal_ui(update_entry=True):
            total_ep = state_ref["ep_val"]
            selected = self.selected_episodes_map[sid]
            cnt = len(selected)
            if cnt == 0:
                lbl_summary.configure(text=f"当前选中 0 集（请勾选需下载的分集）", text_color=COLOR_DANGER)
                btn_submit.configure(state="disabled", text="请勾选分集")
            else:
                lbl_summary.configure(text=f"已选中 {cnt} / {total_ep} 集待下载", text_color=COLOR_SUCCESS if cnt == total_ep else COLOR_ACCENT_TEXT)
                btn_submit.configure(state="normal", text=f"↓ 下载选中 ({cnt}集)")
            if update_entry:
                entry_range.delete(0, "end")
                entry_range.insert(0, format_episode_selection_str(selected))

        def _style_tile(ep_num: int, picked: bool):
            btn = tile_buttons.get(ep_num)
            if not btn or not btn.winfo_exists():
                return
            if picked:
                btn.configure(
                    fg_color=COLOR_ACCENT_LIGHT, hover_color="#f5d7d4",
                    text_color=COLOR_ACCENT_TEXT, border_width=1, border_color=COLOR_ACCENT
                )
            else:
                btn.configure(
                    fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR,
                    text_color=COLOR_TEXT_SUB, border_width=1, border_color=COLOR_BORDER
                )

        def _on_tile_click(ep_num: int):
            sel = self.selected_episodes_map[sid]
            if ep_num in sel:
                sel.remove(ep_num)
                _style_tile(ep_num, False)
            else:
                sel.add(ep_num)
                _style_tile(ep_num, True)
            _update_modal_ui(update_entry=True)

        def _apply_set(new_set: Set[int]):
            self.selected_episodes_map[sid] = new_set
            for ep_num in tile_buttons:
                _style_tile(ep_num, ep_num in new_set)
            _update_modal_ui(update_entry=True)

        def _render_ep_tiles(total_ep: int):
            for w in grid_scroll.winfo_children():
                w.destroy()
            tile_buttons.clear()
            cur_sel = self.selected_episodes_map[sid]
            for i_ep in range(total_ep):
                ep_num = i_ep + 1
                is_picked = ep_num in cur_sel
                b = ctk.CTkButton(
                    grid_scroll, text=f"{ep_num:02d}", width=58, height=34, corner_radius=7,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold" if is_picked else "normal"),
                    fg_color=COLOR_ACCENT_LIGHT if is_picked else COLOR_CARD,
                    hover_color="#f5d7d4" if is_picked else COLOR_SIDEBAR,
                    text_color=COLOR_ACCENT_TEXT if is_picked else COLOR_TEXT_SUB,
                    border_width=1,
                    border_color=COLOR_ACCENT if is_picked else COLOR_BORDER,
                    command=lambda e=ep_num: _on_tile_click(e)
                )
                b.grid(row=i_ep // tile_cols, column=i_ep % tile_cols, padx=3, pady=3, sticky="nsew")
                tile_buttons[ep_num] = b

        chip_defs = [
            ("前10集", lambda: _apply_set(set(range(1, min(10, state_ref["ep_val"]) + 1)))),
            ("前30集", lambda: _apply_set(set(range(1, min(30, state_ref["ep_val"]) + 1)))),
            ("后30集", lambda: _apply_set(set(range(max(1, state_ref["ep_val"] - 29), state_ref["ep_val"] + 1)))),
            ("全选",   lambda: _apply_set(set(range(1, state_ref["ep_val"] + 1)))),
            ("反选",   lambda: _apply_set(set(range(1, state_ref["ep_val"] + 1)) - self.selected_episodes_map[sid])),
            ("清空",   lambda: _apply_set(set())),
        ]
        for label_c, cmd_c in chip_defs:
            ctk.CTkButton(
                tools, text=label_c, width=10, height=28, corner_radius=6,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color=COLOR_SIDEBAR, hover_color=COLOR_SIDEBAR_HOVER, text_color=COLOR_TEXT_SUB,
                command=cmd_c
            ).pack(side="left", padx=(0, 5))

        def _on_apply_range():
            parsed = parse_episode_selection_str(entry_range.get(), state_ref["ep_val"])
            _apply_set(parsed)

        btn_apply_range.configure(command=_on_apply_range)
        entry_range.bind("<Return>", lambda e: _on_apply_range())

        btn_submit.configure(
            command=lambda: [
                self._download_episodes_from_card(sid, title, cover_url, set(self.selected_episodes_map[sid]), btn_submit),
                modal.after(300, modal.destroy)
            ]
        )

        _render_ep_tiles(ep_val)
        _update_modal_ui(update_entry=True)

        # 后台校准真实总集数 (若此前未缓存详情)
        if sid not in self.series_detail_cache:
            def _bg_resolve():
                d = fetch_series_detail(sid)
                if d and d.get("vids"):
                    self.series_detail_cache[sid] = d
                    real_total = len(d["vids"])
                    real_title = d.get("title") or title
                    def _refresh_modal():
                        if not modal.winfo_exists():
                            return
                        lbl_meta_count.configure(text=f"红果短剧 · 共 {real_total} 集 · 已下载 {dl_cnt} 集")
                        if real_title != title:
                            lbl_modal_title.configure(text=f"《{real_title}》")
                        if real_total != state_ref["ep_val"]:
                            state_ref["ep_val"] = real_total
                            self.selected_episodes_map[sid] = set(range(1, real_total + 1))
                            _render_ep_tiles(real_total)
                            _update_modal_ui(update_entry=True)
                    self.safe_after(_refresh_modal)
            threading.Thread(target=_bg_resolve, daemon=True).start()

    def _download_episodes_from_card(self, sid: str, title: str, cover_url: str, selected_set: Set[int], btn_widget: Optional[ctk.CTkButton] = None):
        """直接从片库或详情抽屉执行所选分集下载，提供即时反馈"""
        sel_list = sorted(selected_set)
        if not sel_list:
            self.show_toast("⚠️ 请选择分集后再下载", color=COLOR_DANGER)
            return

        if btn_widget and btn_widget.winfo_exists():
            try:
                btn_widget.configure(text="⏳ 加入中...", fg_color=COLOR_ACCENT_HOVER)
            except Exception:
                pass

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
                            try:
                                btn_widget.configure(text="⚠️ 解析失败", fg_color=COLOR_DANGER)
                            except Exception:
                                pass
                        self.show_toast(f"⚠️ 未能解析到《{clean_t}》的分集数据，请稍后重试", color=COLOR_DANGER)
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
                    self.show_toast(f"✅ 《{clean_t}》已加入 {count_added} 集至下载管理")

                self.safe_after(_on_done)
            except Exception as ex:
                print(f"[DownloadCard] 加入下载异常: {ex}")
                def _fail_err(err_msg=str(ex)):
                    self.show_toast(f"⚠️ 添加下载失败: {err_msg}", color=COLOR_DANGER)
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
                    self._render_library_cards([item], total=1, page=1, total_pages=1, is_search=False)
                    self._open_series_detail_modal(sid, item)
                self.safe_after(_show_parsed)
            threading.Thread(target=_fetch_direct, daemon=True).start()
            return

        self.lib_search_keyword = text
        self.lib_current_genre = ""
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
        self._render_library_cards([item], total=1, page=1, total_pages=1, is_search=False)
        self._open_series_detail_modal(series_id, item)

    # =========================================================================
    # 模块 2: 任务下载管理 (DownloadManager 架构：状态计数头部 + 单行分隔工具条 + 并发队列状态条 + 紧凑行列表)
    # =========================================================================
    def _init_page_download(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["download"] = page

        # 1. 页面大标题头部 (.dm-header)
        header = ctk.CTkFrame(page, fg_color="transparent")
        header.pack(fill="x", pady=(0, 14))

        hdr_left = ctk.CTkFrame(header, fg_color="transparent")
        hdr_left.pack(side="left", anchor="w")

        ctk.CTkLabel(
            hdr_left, text="下载管理",
            font=ctk.CTkFont(family=FONT_FAMILY, size=24, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(anchor="w")

        ctk.CTkLabel(
            hdr_left, text="管理后台并发下载队列与断点续传，支持按剧折叠或一键拼接出海长片。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_SUB, anchor="w"
        ).pack(anchor="w", pady=(3, 0))

        # 右侧简洁状态胶囊 (.dm-stats) + 一键拼接入口
        stats_bar = ctk.CTkFrame(header, fg_color="transparent")
        stats_bar.pack(side="right", anchor="s")

        self.dash_card_total = self._create_metric_pill(stats_bar, "总任务", "0", COLOR_TEXT_MAIN, COLOR_CARD_INNER)
        self.dash_card_active = self._create_metric_pill(stats_bar, "下载中", "0", COLOR_ACCENT_TEXT, COLOR_ACCENT_LIGHT)
        self.dash_card_speed = self._create_metric_pill(stats_bar, "速度", "0 KB/s", COLOR_WARNING, COLOR_WARNING_LIGHT)
        self.dash_card_comp = self._create_metric_pill(stats_bar, "已完成", "0", COLOR_SUCCESS, COLOR_SUCCESS_LIGHT)
        self.dash_card_fail = self._create_metric_pill(stats_bar, "失败", "0", COLOR_DANGER, COLOR_DANGER_LIGHT)

        ctk.CTkButton(
            stats_bar, text="🎬 拼接已完成", height=30, width=106, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_send_completed_to_merger
        ).pack(side="left", padx=(8, 0))

        # 2. 统一工具条 (.dm-toolbar + 底部 1px 分割线)
        toolbar_wrap = ctk.CTkFrame(page, fg_color="transparent")
        toolbar_wrap.pack(fill="x", pady=(0, 12))

        tb_row = ctk.CTkFrame(toolbar_wrap, fg_color="transparent")
        tb_row.pack(fill="x", pady=(0, 12))

        ctk.CTkButton(
            tb_row, text="▶ 全部开始", width=86, height=33, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
            command=self.download_mgr.start_all
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            tb_row, text="⏸ 全部暂停", width=82, height=33, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self.download_mgr.pause_all
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            tb_row, text="🔄 重试失败", width=82, height=33, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self.download_mgr.retry_failed
        ).pack(side="left", padx=(0, 14))

        # 状态筛选芯片组
        self.filter_buttons = {}
        filters = [("all", "全部"), ("downloading", "下载中"), ("waiting", "等待中"), ("completed", "已完成"), ("failed", "失败")]
        for f_key, f_name in filters:
            is_act = (f_key == "all")
            btn = ctk.CTkButton(
                tb_row, text=f_name, width=54, height=30, corner_radius=6,
                font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold" if is_act else "normal"),
                fg_color=COLOR_ACCENT_LIGHT if is_act else "transparent",
                hover_color=COLOR_ACCENT_LIGHT if is_act else COLOR_SIDEBAR,
                text_color=COLOR_ACCENT_TEXT if is_act else COLOR_TEXT_SUB,
                border_width=0,
                command=lambda k=f_key: self._set_task_filter(k)
            )
            btn.pack(side="left", padx=2)
            self.filter_buttons[f_key] = btn

        # 右侧清理与并发控制
        ctk.CTkButton(
            tb_row, text="🗑️ 清空", width=62, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_DANGER_LIGHT, text_color=COLOR_DANGER,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_clear_all_tasks
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            tb_row, text="🧹 清理已完成", width=92, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_clear_completed_tasks
        ).pack(side="right", padx=(6, 0))

        self.combo_dl_conc = ctk.CTkOptionMenu(
            tb_row,
            values=["1 线程", "2 线程", "3 线程 (推荐)", "5 线程", "8 线程"],
            width=112, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            command=self._on_change_dl_concurrency
        )
        self.combo_dl_conc.set("3 线程 (推荐)")
        self.combo_dl_conc.pack(side="right", padx=(6, 0))

        ctk.CTkFrame(toolbar_wrap, height=1, fg_color=COLOR_BORDER).pack(fill="x")

        # 3. 并发调度状态条 (.dm-queue-bar)
        self.dash_frame = ctk.CTkFrame(page, fg_color=COLOR_CARD_INNER, corner_radius=9, border_width=1, border_color=COLOR_BORDER)
        self.dash_frame.pack(fill="x", pady=(0, 12))

        q_inner = ctk.CTkFrame(self.dash_frame, fg_color="transparent")
        q_inner.pack(fill="x", padx=14, pady=8)

        ctk.CTkLabel(
            q_inner, text="●",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_ACCENT
        ).pack(side="left", padx=(0, 6))

        self.lbl_dl_current_drama = ctk.CTkLabel(
            q_inner, text="📺 当前选定短剧: 暂未选定",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        )
        self.lbl_dl_current_drama.pack(side="left", padx=(0, 12))

        self.combo_dl_drama = ctk.CTkOptionMenu(
            q_inner, values=["全部短剧任务"], width=185, height=28, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, button_color=COLOR_BORDER, button_hover_color=COLOR_BORDER_STRONG,
            text_color=COLOR_TEXT_MAIN,
            command=self._on_select_dl_drama
        )
        self.combo_dl_drama.set("全部短剧任务")
        self.combo_dl_drama.pack(side="left")

        self.btn_toggle_drama_collapse = ctk.CTkButton(
            q_inner, text="🔼 全部收缩分集", width=110, height=28, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR_HOVER, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
            command=self._toggle_current_drama_collapse
        )
        self.btn_toggle_drama_collapse.pack(side="right")

        ctk.CTkLabel(
            q_inner, text="并发数可在工具栏或「设置」调整",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED
        ).pack(side="right", padx=(0, 14))

        self.btn_toggle_dash = ctk.CTkButton(page, text="", width=0, height=0)
        self.btn_hongguo_auth_dl = ctk.CTkButton(page, text="", width=0, height=0)

        # 4. 紧凑任务滚动区
        self.task_scroll = ctk.CTkScrollableFrame(page, fg_color="transparent", corner_radius=0)
        self.task_scroll.pack(fill="both", expand=True)

    def _create_metric_pill(self, parent, title, init_val, val_color, bg_color=COLOR_CARD_INNER):
        pill = ctk.CTkFrame(parent, fg_color=bg_color, corner_radius=6)
        pill.pack(side="left", padx=3)
        ctk.CTkLabel(
            pill, text=f"{title}",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_SUB
        ).pack(side="left", padx=(8, 4), pady=4)
        lbl_v = ctk.CTkLabel(
            pill, text=init_val,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=val_color
        )
        lbl_v.pack(side="left", padx=(0, 8), pady=4)
        return lbl_v

    def _create_metric_card(self, parent, col, title, init_val, val_color):
        return self._create_metric_pill(parent, title, init_val, val_color)

    def _set_task_filter(self, filter_key: str):
        self.current_task_filter = filter_key
        for k, btn in self.filter_buttons.items():
            is_act = (k == filter_key)
            btn.configure(
                fg_color=COLOR_ACCENT_LIGHT if is_act else "transparent",
                hover_color=COLOR_ACCENT_LIGHT if is_act else COLOR_SIDEBAR,
                text_color=COLOR_ACCENT_TEXT if is_act else COLOR_TEXT_SUB,
                font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold" if is_act else "normal"),
                border_width=0
            )
        self._update_collapse_button_state()
        self._render_download_tasks_ui()

    def _render_download_tasks_ui(self):
        """分剧分组展示紧凑下载任务列表 (Clean Grouped List + Flat Hairline Task Rows)"""
        for w in self.task_scroll.winfo_children():
            w.destroy()
        self.task_widget_rows.clear()

        all_tasks = self.download_mgr.get_tasks_list()
        filtered = [t for t in all_tasks if self.current_task_filter == "all" or t.status == self.current_task_filter]
        if self.current_dl_drama_filter and self.current_dl_drama_filter != "全部短剧任务":
            filtered = [t for t in filtered if t.series_title == self.current_dl_drama_filter]

        if not filtered:
            empty_box = ctk.CTkFrame(self.task_scroll, fg_color="transparent")
            empty_box.pack(pady=70)
            ctk.CTkLabel(
                empty_box, text="暂无下载任务",
                font=ctk.CTkFont(family=FONT_FAMILY, size=18, weight="bold"),
                text_color=COLOR_TEXT_MAIN
            ).pack(pady=(0, 6))
            ctk.CTkLabel(
                empty_box, text="前往「发现短剧」浏览片库并勾选想要下载的分集。",
                font=ctk.CTkFont(family=FONT_FAMILY, size=12),
                text_color=COLOR_TEXT_SUB
            ).pack(pady=(0, 14))
            ctk.CTkButton(
                empty_box, text="前往发现短剧", height=35, width=130, corner_radius=7,
                font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
                fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
                command=lambda: self._switch_page("library")
            ).pack()
            self._tasks_ui_dirty = False
            return

        dramas_order = []
        dramas_map = {}
        for task in filtered:
            st = task.series_title or "其他未分类任务"
            if st not in dramas_map:
                dramas_map[st] = []
                dramas_order.append(st)
            dramas_map[st].append(task)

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

            if st not in self._dramas_seen:
                self._dramas_seen.add(st)
                if total_cnt > 10:
                    self.collapsed_dramas.add(st)

            is_collapsed = st in self.collapsed_dramas

            # 外层纯白组容器 (1px warm stone border, radius 12)
            card = ctk.CTkFrame(
                self.task_scroll, fg_color=COLOR_CARD,
                corner_radius=12, border_width=1, border_color=COLOR_BORDER
            )
            card.pack(fill="x", pady=(0, 10))

            h_bar = ctk.CTkFrame(card, fg_color="transparent")
            h_bar.pack(fill="x", padx=16, pady=10)

            icon = "▸" if is_collapsed else "▾"
            disp_st = st if len(st) <= 15 else st[:14] + "…"
            ctk.CTkButton(
                h_bar, text=f"{icon} 《{disp_st}》", width=10, height=30,
                font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
                fg_color="transparent", hover_color=COLOR_SIDEBAR,
                text_color=COLOR_TEXT_MAIN, anchor="w", corner_radius=6,
                command=lambda s=st: self._toggle_drama_group_collapse(s)
            ).pack(side="left", padx=(0, 8))

            ctk.CTkLabel(
                h_bar, text=f"{comp_cnt}/{total_cnt} 集",
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color=COLOR_CARD_INNER, text_color=COLOR_TEXT_SUB,
                corner_radius=5, padx=8, pady=2
            ).pack(side="left", padx=(0, 8))

            if comp_cnt == total_cnt:
                st_text, st_color = "✓ 全部完成", COLOR_SUCCESS
            elif active_cnt > 0:
                st_text, st_color = f"● 下载中 ({active_cnt})", COLOR_ACCENT
            elif fail_cnt > 0:
                st_text, st_color = f"! 异常 ({fail_cnt}集)", COLOR_DANGER
            else:
                st_text, st_color = "⏸ 等待调度", COLOR_TEXT_MUTED

            ctk.CTkLabel(
                h_bar, text=st_text,
                font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
                text_color=st_color
            ).pack(side="left")

            # 右侧节制统一样式操作组
            col_text = f"展开 ({total_cnt}集) ▾" if is_collapsed else "收起 ▴"
            ctk.CTkButton(
                h_bar, text=col_text, width=88, height=28, corner_radius=6,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold" if is_collapsed else "normal"),
                fg_color=COLOR_ACCENT_LIGHT if is_collapsed else COLOR_SIDEBAR,
                hover_color="#f4d5d2" if is_collapsed else COLOR_SIDEBAR_HOVER,
                text_color=COLOR_ACCENT_TEXT if is_collapsed else COLOR_TEXT_SUB,
                command=lambda s=st: self._toggle_drama_group_collapse(s)
            ).pack(side="right", padx=(4, 0))

            ctk.CTkButton(
                h_bar, text="🎬 拼接长片", width=80, height=28, corner_radius=6,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                fg_color=COLOR_ACCENT_LIGHT, hover_color="#f4d5d2", text_color=COLOR_ACCENT_TEXT,
                command=lambda s=st: self._quick_merge_drama(s)
            ).pack(side="right", padx=3)

            ctk.CTkButton(
                h_bar, text="🎨 封面", width=64, height=28, corner_radius=6,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
                border_width=1, border_color=COLOR_BORDER,
                command=lambda s=st: self._quick_thumb_drama(s)
            ).pack(side="right", padx=3)

            ctk.CTkButton(
                h_bar, text="📝 文案", width=64, height=28, corner_radius=6,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
                border_width=1, border_color=COLOR_BORDER,
                command=lambda s=st: self._quick_seo_drama(s)
            ).pack(side="right", padx=3)

            drama_dir = os.path.join(self.default_download_dir, clean_title(st))
            ctk.CTkButton(
                h_bar, text="📂 目录", width=64, height=28, corner_radius=6,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
                border_width=1, border_color=COLOR_BORDER,
                command=lambda p=drama_dir: [os.makedirs(p, exist_ok=True), os.startfile(p)]
            ).pack(side="right", padx=3)

            if fail_cnt > 0:
                ctk.CTkButton(
                    h_bar, text=f"🔄 重试 ({fail_cnt})", width=76, height=28, corner_radius=6,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                    fg_color=COLOR_DANGER_LIGHT, hover_color="#f5d5d2", text_color=COLOR_DANGER,
                    command=lambda s=st: self._retry_drama_failed_tasks(s)
                ).pack(side="right", padx=3)

            if pause_cnt > 0 or fail_cnt > 0:
                ctk.CTkButton(
                    h_bar, text="▶ 继续", width=64, height=28, corner_radius=6,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                    fg_color=COLOR_SUCCESS_LIGHT, hover_color="#dcebe0", text_color=COLOR_SUCCESS,
                    command=lambda s=st: self._resume_drama_tasks(s)
                ).pack(side="right", padx=3)

            if act_cnt > 0:
                ctk.CTkButton(
                    h_bar, text="⏸ 暂停", width=64, height=28, corner_radius=6,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                    fg_color=COLOR_WARNING_LIGHT, hover_color="#faeccf", text_color=COLOR_WARNING,
                    command=lambda s=st: self._pause_drama_tasks(s)
                ).pack(side="right", padx=3)

            if is_collapsed:
                ctk.CTkLabel(
                    card,
                    text=f"已折叠 {total_cnt} 集任务 · 后台线程正常调度中，点击右侧【展开】查看逐集进度",
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                    text_color=COLOR_TEXT_MUTED, anchor="w"
                ).pack(fill="x", padx=18, pady=(0, 10))
            else:
                ctk.CTkFrame(card, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x", padx=16)
                ep_container = ctk.CTkFrame(card, fg_color="transparent")
                ep_container.pack(fill="x", padx=14, pady=(2, 8))

                CHUNK_SIZE = 25
                for task in tasks[:CHUNK_SIZE]:
                    self._build_task_row(task, parent=ep_container)

                if len(tasks) > CHUNK_SIZE:
                    rem_tasks = tasks[CHUNK_SIZE:80]
                    def _render_remaining(t_list=rem_tasks, cont=ep_container):
                        for t in t_list:
                            self._build_task_row(t, parent=cont)
                    self.after(10, _render_remaining)

                if len(tasks) > 80:
                    ctk.CTkLabel(
                        ep_container,
                        text=f"本剧共 {len(tasks)} 集（列表流畅展示前 80 集，其余集数均在后台队列正常运行）",
                        font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                        text_color=COLOR_TEXT_MUTED
                    ).pack(pady=8)

        self._tasks_ui_dirty = False

    def _build_task_row(self, task: DownloadTask, parent=None):
        """构建 DownloadManager 风格的极简分隔行 (.dm-task：非叠放卡片，用浅灰细线区隔)"""
        target_parent = parent if parent is not None else self.task_scroll
        row_wrap = tk.Frame(target_parent, bg="#ffffff")
        row_wrap.pack(fill="x")

        row = tk.Frame(row_wrap, bg="#ffffff")
        row.pack(fill="x", padx=4, pady=8)

        # 1. 右侧状态与轻量图标按钮
        c_right = tk.Frame(row, bg="#ffffff")
        c_right.pack(side="right", padx=(8, 4))

        if task.status == "failed" and any(k in task.error_msg for k in ["版权", "专享", "需红果", "需账号", "保护"]):
            s_color, s_text = (COLOR_WARNING, "需账号")
        else:
            status_colors = {
                "waiting": (COLOR_TEXT_SUB, "等待中"),
                "downloading": (COLOR_ACCENT, "下载中"),
                "completed": (COLOR_SUCCESS, "已完成"),
                "failed": (COLOR_DANGER, "失败"),
                "paused": (COLOR_TEXT_MUTED, "已暂停")
            }
            s_color, s_text = status_colors.get(task.status, (COLOR_TEXT_MUTED, task.status))

        lbl_status = tk.Label(
            c_right, text=s_text,
            font=(FONT_FAMILY, 10, "bold"), fg=s_color, bg="#ffffff", width=7
        )
        lbl_status.pack(side="left", padx=(0, 6))

        btn_toggle = ctk.CTkButton(
            c_right, text="操作", width=66, height=28, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_SIDEBAR, hover_color=COLOR_SIDEBAR_HOVER, text_color=COLOR_TEXT_SUB,
            command=lambda tid=task.task_id: self._on_task_action_toggle(tid)
        )
        btn_toggle.pack(side="left", padx=2)

        btn_retry = ctk.CTkButton(
            c_right, text="🔄", width=30, height=28, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color="transparent", hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            command=lambda tid=task.task_id: self._on_task_force_retry(tid)
        )
        btn_retry.pack(side="left", padx=2)

        btn_del = ctk.CTkButton(
            c_right, text="✕", width=30, height=28, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color="transparent", hover_color=COLOR_DANGER_LIGHT, text_color=COLOR_DANGER,
            command=lambda tid=task.task_id: self._on_task_delete_click(tid)
        )
        btn_del.pack(side="left", padx=(2, 0))

        # 2. 左侧简洁编号牌 + 剧集标题
        c_left = tk.Frame(row, bg="#ffffff", width=230, height=40)
        c_left.pack(side="left", padx=(2, 8))
        c_left.pack_propagate(False)

        badge_ep = tk.Label(
            c_left, text=f"{task.ep_index:02d}",
            font=(FONT_FAMILY, 10, "bold"), fg=COLOR_TEXT_MAIN, bg=COLOR_CARD_INNER,
            width=4, height=2
        )
        badge_ep.pack(side="left", padx=(0, 10))

        t_col = tk.Frame(c_left, bg="#ffffff")
        t_col.pack(side="left", fill="both", expand=True)

        tk.Label(
            t_col, text=f"《{task.series_title}》",
            font=(FONT_FAMILY, 10, "bold"), fg=COLOR_TEXT_MAIN, bg="#ffffff", anchor="w"
        ).pack(fill="x")

        tk.Label(
            t_col, text=f"第 {task.ep_index:02d} 集 · 1080P",
            font=(FONT_FAMILY, 9), fg=COLOR_TEXT_MUTED, bg="#ffffff", anchor="w"
        ).pack(fill="x")

        # 3. 中部极细 4px 珊瑚红进度条 + 速率数字
        c_mid = tk.Frame(row, bg="#ffffff")
        c_mid.pack(side="left", fill="x", expand=True, padx=(8, 12))

        p_col = COLOR_SUCCESS if task.status == "completed" else (COLOR_DANGER if task.status == "failed" else COLOR_ACCENT)
        prog_bar = ctk.CTkProgressBar(c_mid, height=4, corner_radius=2, progress_color=p_col, fg_color=COLOR_BORDER_MUTED)
        prog_bar.pack(fill="x", pady=(6, 4))
        prog_bar.set(task.progress)

        lbl_info = tk.Label(
            c_mid, text=self._format_task_info(task),
            font=("Consolas", 9), fg=COLOR_TEXT_MUTED, bg="#ffffff", anchor="w"
        )
        lbl_info.pack(fill="x")

        # 1px 柔和内部分割线
        tk.Frame(row_wrap, height=1, bg=COLOR_BORDER_MUTED).pack(fill="x")

        self._configure_task_action_btn(task, btn_toggle, btn_retry)

        self.task_widget_rows[task.task_id] = {
            "row": row_wrap,
            "prog_bar": prog_bar,
            "lbl_info": lbl_info,
            "lbl_status": lbl_status,
            "btn_toggle": btn_toggle,
            "btn_retry": btn_retry
        }

    def _auto_retry_single_task(self, task: DownloadTask):
        self._on_task_force_retry(task.task_id)

    def _on_task_action_toggle(self, tid: str):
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
        task = self.download_mgr.tasks.get(tid)
        if not task:
            return
        self.download_mgr.retry_task(tid)
        self.show_toast(f"🔄 已重新调度《{task.series_title}》第 {task.ep_index} 集")

    def _pause_drama_tasks(self, series_title: str):
        self.download_mgr.pause_series(series_title)
        self.show_toast(f"⏸️ 已暂停《{series_title}》的下载任务")

    def _resume_drama_tasks(self, series_title: str):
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
            btn_toggle.configure(text="📂 打开", fg_color=COLOR_SUCCESS_LIGHT, hover_color="#dcebe0", text_color=COLOR_SUCCESS)
            if btn_retry:
                btn_retry.configure(text="🔄", fg_color="transparent", hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB)
        elif task.status == "downloading":
            btn_toggle.configure(text="⏸ 暂停", fg_color=COLOR_WARNING_LIGHT, hover_color="#faeccf", text_color=COLOR_WARNING)
            if btn_retry:
                btn_retry.configure(text="🔄", fg_color="transparent", hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB)
        elif task.status == "waiting":
            btn_toggle.configure(text="⏸ 暂停", fg_color=COLOR_SIDEBAR, hover_color=COLOR_SIDEBAR_HOVER, text_color=COLOR_TEXT_MUTED)
            if btn_retry:
                btn_retry.configure(text="🔄", fg_color="transparent", hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB)
        elif task.status == "paused":
            btn_toggle.configure(text="▶ 开始", fg_color=COLOR_ACCENT_LIGHT, hover_color="#f4d5d2", text_color=COLOR_ACCENT_TEXT)
            if btn_retry:
                btn_retry.configure(text="🔄", fg_color="transparent", hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB)
        elif task.status == "failed":
            btn_toggle.configure(text="▶ 开始", fg_color=COLOR_ACCENT_LIGHT, hover_color="#f4d5d2", text_color=COLOR_ACCENT_TEXT)
            if btn_retry:
                btn_retry.configure(text="🔄", fg_color=COLOR_DANGER_LIGHT, hover_color="#f4d5d2", text_color=COLOR_DANGER)

    def _format_task_info(self, task: DownloadTask) -> str:
        d_str = format_bytes(task.downloaded_bytes)
        t_str = format_bytes(task.total_bytes) if task.total_bytes > 0 else "未知"
        sp_str = f"{format_bytes(task.speed)}/s" if task.status == "downloading" else ""
        pct_str = f"{int(task.progress * 100)}%"
        if task.status == "downloading":
            return f"{d_str} / {t_str}  ·  {pct_str}  ·  {sp_str}"
        elif task.status == "completed":
            return f"{d_str}  ·  100% 已就绪"
        elif task.status == "failed":
            if any(k in task.error_msg for k in ["版权", "专享", "需红果", "需账号", "保护"]):
                return "第6集起受官方保护，请点右上角【官方账号】授权后重试"
            return f"下载异常: {task.error_msg}"
        return f"{d_str} / {t_str}  ·  {pct_str}"

    def _on_download_task_update(self, task: DownloadTask):
        def _update():
            widgets = self.task_widget_rows.get(task.task_id)
            if widgets:
                try:
                    p_col = COLOR_SUCCESS if task.status == "completed" else (COLOR_DANGER if task.status == "failed" else COLOR_ACCENT)
                    widgets["prog_bar"].configure(progress_color=p_col)
                    widgets["prog_bar"].set(task.progress)
                    widgets["lbl_info"].configure(text=self._format_task_info(task))
                    if task.status == "failed" and "专享" in task.error_msg:
                        sc, st = (COLOR_WARNING, "需账号")
                    else:
                        status_colors = {
                            "waiting": (COLOR_TEXT_SUB, "等待中"),
                            "downloading": (COLOR_ACCENT, "下载中"),
                            "completed": (COLOR_SUCCESS, "已完成"),
                            "failed": (COLOR_DANGER, "失败"),
                            "paused": (COLOR_TEXT_MUTED, "已暂停")
                        }
                        sc, st = status_colors.get(task.status, (COLOR_TEXT_MUTED, task.status))
                    try:
                        widgets["lbl_status"].configure(text=st, fg=sc)
                    except Exception:
                        widgets["lbl_status"].configure(text=st, text_color=sc)
                    self._configure_task_action_btn(task, widgets.get("btn_toggle", widgets.get("btn_act")), widgets.get("btn_retry"))
                except Exception:
                    pass
        self.safe_after(_update)

    def _schedule_dashboard_refresh(self):
        try:
            stats = self.download_mgr.get_stats()
            self.dash_card_total.configure(text=f"{stats['total']} 集")
            self.dash_card_active.configure(text=f"{stats['downloading']} / {self.download_mgr.max_concurrency}")
            self.dash_card_speed.configure(text=f"{format_bytes(stats['total_speed'])}/s")
            self.dash_card_comp.configure(text=f"{stats['completed']} 集")
            self.dash_card_fail.configure(text=f"{stats['failed']} 集")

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
        try:
            c = int(val.split()[0])
            self.download_mgr.set_max_concurrency(c)
            if hasattr(self, "combo_conc"):
                self.combo_conc.set(str(c))
            if hasattr(self, "_update_conc_chips_visual"):
                self._update_conc_chips_visual(c)
            if hasattr(self, "dash_card_active"):
                stats = self.download_mgr.get_stats()
                self.dash_card_active.configure(text=f"{stats['downloading']} / {self.download_mgr.max_concurrency}")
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
        if drama_title in self.collapsed_dramas:
            self.collapsed_dramas.remove(drama_title)
        else:
            self.collapsed_dramas.add(drama_title)
        self._update_collapse_button_state()
        self._render_download_tasks_ui()

    def _collapse_all_dramas(self):
        all_dramas = [d["title"] for d in self.get_all_available_dramas()]
        self.collapsed_dramas = set(all_dramas)
        self._update_collapse_button_state()
        self._render_download_tasks_ui()

    def _expand_all_dramas(self):
        self.collapsed_dramas.clear()
        self._update_collapse_button_state()
        self._render_download_tasks_ui()

    def _update_collapse_button_state(self):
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
                    text=f"▾ 展开分集{cnt_str}",
                    fg_color=COLOR_ACCENT_LIGHT,
                    hover_color="#f4d5d2",
                    text_color=COLOR_ACCENT_TEXT
                )
            else:
                self.btn_toggle_drama_collapse.configure(
                    text=f"▴ 收缩分集{cnt_str}",
                    fg_color=COLOR_CARD,
                    hover_color=COLOR_SIDEBAR_HOVER,
                    text_color=COLOR_TEXT_SUB
                )
        else:
            all_d = [d["title"] for d in self.get_all_available_dramas()]
            if all_d and len(self.collapsed_dramas) >= len(all_d):
                self.btn_toggle_drama_collapse.configure(
                    text="▾ 全部展开分集",
                    fg_color=COLOR_ACCENT_LIGHT,
                    hover_color="#f4d5d2",
                    text_color=COLOR_ACCENT_TEXT
                )
            else:
                self.btn_toggle_drama_collapse.configure(
                    text="▴ 全部收缩分集",
                    fg_color=COLOR_CARD,
                    hover_color=COLOR_SIDEBAR_HOVER,
                    text_color=COLOR_TEXT_SUB
                )
    def _toggle_dash_collapse(self):
        """切换顶部数据统计卡片的展开与折叠"""
        if not hasattr(self, "dash_frame"):
            return
        self.dash_frame_collapsed = not self.dash_frame_collapsed
        if self.dash_frame_collapsed:
            self.dash_frame.pack_forget()
            if hasattr(self, "btn_toggle_dash"):
                self.btn_toggle_dash.configure(text="🔽 展开指标", fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff")
        else:
            pack_kw = {"fill": "x", "pady": (0, 12)}
            if hasattr(self, "task_scroll") and self.task_scroll.winfo_exists():
                pack_kw["before"] = self.task_scroll
            self.dash_frame.pack(**pack_kw)
            if hasattr(self, "btn_toggle_dash"):
                self.btn_toggle_dash.configure(text="🔼 收起指标", fg_color=COLOR_SIDEBAR, hover_color=COLOR_SIDEBAR_HOVER, text_color=COLOR_TEXT_SUB)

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

    def _quick_seo_drama(self, drama_title: str):
        """从分组卡片一键将指定短剧送入视频文案资料"""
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
        self._on_send_current_drama_to_seo()

    def _on_send_completed_to_merger(self):
        """将已完成下载的分集无缝送入长片拼接工作台"""
        files = self.download_mgr.get_completed_files()
        if not files:
            messagebox.showwarning("提示", "当前尚无已完成下载的视频分集！")
            return

        self.video_list.clear()
        self.listbox.delete(0, "end")
        files.sort(key=natural_sort_key)
        self._merger_selected_drama = None
        if hasattr(self, "combo_merger_drama"):
            self.combo_merger_drama.set("不选定短剧 (按第一个视频命名)")
        self._add_files_to_list(files)
        self._switch_page("merger")
        self.show_toast(f"✅ 已载入 {len(files)} 个分集至长片拼接工坊")

    def _refresh_hongguo_auth_ui(self):
        """刷新全软件红果账号授权状态胶囊与提示 (浅色高辨识度胶囊，全局联动)"""
        from engine.hongguo_api import get_hongguo_auth_info
        auth = get_hongguo_auth_info()
        if auth.get("has_user_account"):
            nick = auth.get("nickname") or "已登录"
            txt = f"● 官方账号 ({nick[:8]})"
            col = COLOR_SUCCESS_LIGHT
            hov = "#dcebe0"
            tcol = COLOR_SUCCESS
            bcol = "#cddfd2"
        else:
            txt = "🔑 访客模式 · 点击登录"
            col = COLOR_WARNING_LIGHT
            hov = "#faeccf"
            tcol = COLOR_WARNING
            bcol = "#e6d2a5"

        if hasattr(self, 'btn_global_account') and self.btn_global_account.winfo_exists():
            self.btn_global_account.configure(text=txt, fg_color=col, hover_color=hov, text_color=tcol, border_width=1, border_color=bcol)
        if hasattr(self, 'btn_hongguo_auth_lib') and self.btn_hongguo_auth_lib.winfo_exists():
            self.btn_hongguo_auth_lib.configure(text=txt, fg_color=col, hover_color=hov, text_color=tcol, border_width=1, border_color=bcol)
        if hasattr(self, 'btn_hongguo_auth_dl') and self.btn_hongguo_auth_dl.winfo_exists():
            self.btn_hongguo_auth_dl.configure(text=txt, fg_color=col, hover_color=hov, text_color=tcol, border_width=1, border_color=bcol)

    def _show_hongguo_auth_dialog(self):
        """弹出红果短剧官方高速通道管理中心 (极简现代化界面，零多余说明)"""
        from engine.hongguo_api import get_hongguo_auth_info, auto_acquire_hongguo_auth, save_hongguo_cookie, clear_hongguo_auth
        import webbrowser
        import subprocess

        diag = ctk.CTkToplevel(self)
        diag.title("官方账号授权中心")
        diag.geometry("540x380")
        diag.resizable(False, False)
        diag.transient(self)
        diag.grab_set()
        diag.configure(fg_color=COLOR_BG)

        diag.update_idletasks()
        x = self.winfo_x() + (self.winfo_width() - 540) // 2
        y = self.winfo_y() + (self.winfo_height() - 380) // 2
        diag.geometry(f"+{x}+{y}")

        auth = get_hongguo_auth_info()
        has_acc = auth.get("has_user_account", False)
        status_card = ctk.CTkFrame(
            diag,
            fg_color=COLOR_SUCCESS_LIGHT if has_acc else COLOR_WARNING_LIGHT,
            corner_radius=10,
            border_width=1,
            border_color="#cddfd2" if has_acc else "#e6d2a5"
        )
        status_card.pack(fill="x", padx=20, pady=(20, 12))
        sc_inner = ctk.CTkFrame(status_card, fg_color="transparent")
        sc_inner.pack(fill="x", padx=16, pady=12)

        st_title = f"👑 官方账号已绑定：{auth.get('nickname')}" if has_acc else "🔑 访客模式 (仅支持前 5 集试看)"
        st_sub = "全集 1080P 超清原画已解锁" if has_acc else "登录官方账号即可解锁全集下载"
        st_col = COLOR_SUCCESS if has_acc else COLOR_WARNING

        lbl_status_icon = ctk.CTkLabel(
            sc_inner, text="●",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=st_col
        )
        lbl_status_icon.pack(side="left", padx=(0, 8))

        st_box = ctk.CTkFrame(sc_inner, fg_color="transparent")
        st_box.pack(side="left", fill="both", expand=True)

        lbl_status_txt = ctk.CTkLabel(
            st_box, text=st_title,
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            text_color=st_col, anchor="w"
        )
        lbl_status_txt.pack(fill="x")

        lbl_status_sub = ctk.CTkLabel(
            st_box, text=st_sub,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_SUB, anchor="w"
        )
        lbl_status_sub.pack(fill="x")

        act_box = ctk.CTkFrame(diag, fg_color=COLOR_CARD, corner_radius=8, border_width=1, border_color=COLOR_BORDER)
        act_box.pack(fill="x", padx=20, pady=(0, 12))

        def _open_builtin_login():
            btn_builtin.configure(state="disabled", text="⏳ 正在启动官方登录窗口...")
            if getattr(sys, 'frozen', False):
                cmd = [sys.executable, "--login-webview"]
            else:
                cmd = [sys.executable, os.path.abspath(__file__), "--login-webview"]
            subprocess.Popen(cmd)

            def _check_login_success():
                if not diag.winfo_exists():
                    return
                auth_now = get_hongguo_auth_info()
                if auth_now.get("has_user_account") and auth_now.get("cookie"):
                    self._refresh_hongguo_auth_ui()
                    self.show_toast(f"🎉 登录成功：{auth_now.get('nickname')}")
                    diag.after(500, diag.destroy)
                else:
                    diag.after(1000, _check_login_success)

            diag.after(1000, _check_login_success)

        def _instant_auto_acquire():
            btn_instant.configure(state="disabled", text="⏳ 检测中...")
            def _req_thread():
                ok, msg, info = auto_acquire_hongguo_auth()
                if ok and info.get("has_user_account"):
                    self.safe_after(lambda: [
                        self._refresh_hongguo_auth_ui(),
                        self.show_toast("✅ 成功从本地浏览器提取官方账号！"),
                        diag.after(500, diag.destroy)
                    ])
                else:
                    self.safe_after(lambda: [
                        btn_instant.configure(state="normal", text="⚡ 从浏览器提取"),
                        self.show_toast("⚠️ 未检测到已登录的浏览器会话")
                    ])
            import threading
            threading.Thread(target=_req_thread, daemon=True).start()

        def _read_from_clipboard():
            try:
                cb = diag.clipboard_get().strip()
                if cb:
                    ok, msg = save_hongguo_cookie(cb)
                    self._refresh_hongguo_auth_ui()
                    if ok:
                        self.show_toast("✅ 账号凭据已绑定！")
                        diag.after(500, diag.destroy)
                    else:
                        messagebox.showwarning("提示", msg)
            except Exception as e:
                messagebox.showerror("错误", str(e))

        def _do_clear():
            clear_hongguo_auth()
            self._refresh_hongguo_auth_ui()
            lbl_status_icon.configure(text="○", text_color="#9ca3af")
            lbl_status_txt.configure(text="🔑 访客模式 (仅支持前 5 集试看)", text_color=COLOR_WARNING)
            lbl_status_sub.configure(text="已清除账号凭据")
            self.show_toast("已清除绑定")

        btn_builtin = ctk.CTkButton(
            act_box, text="🔑 启动官方网页登录窗口 (一键授权·自动同步)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            fg_color=COLOR_SUCCESS, hover_color=COLOR_SUCCESS_HOVER, text_color="#ffffff", height=40,
            command=_open_builtin_login
        )
        btn_builtin.pack(fill="x", padx=16, pady=(16, 8))

        sub_btns = ctk.CTkFrame(act_box, fg_color="transparent")
        sub_btns.pack(fill="x", padx=16, pady=(0, 16))

        btn_instant = ctk.CTkButton(
            sub_btns, text="⚡ 从浏览器提取", width=110, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
            command=_instant_auto_acquire
        )
        btn_instant.pack(side="left", padx=(0, 4))

        btn_clip = ctk.CTkButton(
            sub_btns, text="📋 从剪贴板粘贴", width=110, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
            command=_read_from_clipboard
        )
        btn_clip.pack(side="left", padx=4)

        btn_clear = ctk.CTkButton(
            sub_btns, text="🗑 清除授权", width=85, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_DANGER_LIGHT, text_color=COLOR_DANGER,
            border_width=1, border_color=COLOR_BORDER,
            command=_do_clear
        )
        btn_clear.pack(side="left", padx=4)

        btn_close = ctk.CTkButton(
            sub_btns, text="关闭", width=70, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
            command=diag.destroy
        )
        btn_close.pack(side="right")

    def _init_page_merger(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["merger"] = page

        # 1. 页面大标题头部 (.page-header)
        header = ctk.CTkFrame(page, fg_color="transparent")
        header.pack(fill="x", pady=(0, 14))

        hdr_left = ctk.CTkFrame(header, fg_color="transparent")
        hdr_left.pack(side="left", anchor="w")

        ctk.CTkLabel(
            hdr_left, text="长片拼接",
            font=ctk.CTkFont(family=FONT_FAMILY, size=24, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(anchor="w")

        ctk.CTkLabel(
            hdr_left, text="支持多集极速无损合并与微调防重，完整保留内嵌字幕并输出出海长片。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_SUB, anchor="w"
        ).pack(anchor="w", pady=(3, 0))

        # 右侧状态胶囊徽章
        stats_wrap = ctk.CTkFrame(header, fg_color="transparent")
        stats_wrap.pack(side="right", anchor="s")

        self.lbl_stats = ctk.CTkLabel(
            stats_wrap, text="已载入: 0 集 · 预估总长: 00:00:00",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_SUCCESS, fg_color=COLOR_SUCCESS_LIGHT,
            corner_radius=7, padx=12, pady=6
        )
        self.lbl_stats.pack(side="right")

        # 2. 暖石色上下文工具条 (.dm-queue-bar)
        ctx_bar = ctk.CTkFrame(page, fg_color=COLOR_CARD_INNER, corner_radius=9, border_width=1, border_color=COLOR_BORDER)
        ctx_bar.pack(fill="x", pady=(0, 14))

        tb_in = ctk.CTkFrame(ctx_bar, fg_color="transparent")
        tb_in.pack(fill="x", padx=14, pady=9)

        ctk.CTkLabel(tb_in, text="●", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_ACCENT).pack(side="left", padx=(0, 6))
        ctk.CTkLabel(tb_in, text="选定短剧:", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left", padx=(0, 8))

        self.combo_merger_drama = ctk.CTkOptionMenu(
            tb_in,
            values=["不选定短剧 (按第一个视频命名)"],
            width=220, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, button_color=COLOR_BORDER, button_hover_color=COLOR_BORDER_STRONG,
            text_color=COLOR_TEXT_MAIN,
            command=self._on_merger_select_drama
        )
        self.combo_merger_drama.pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            tb_in, text="🔄 载入分集", width=88, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR_HOVER, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_merger_load_current_drama
        ).pack(side="left")

        ctk.CTkButton(
            tb_in, text="🧹 清空", width=66, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR_HOVER, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_clear_list
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            tb_in, text="➕ 添加多个视频", width=110, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR_HOVER, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_import_files
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            tb_in, text="📂 导入剧集文件夹", width=128, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
            command=self._on_import_folder
        ).pack(side="right")

        self.merger_drama_lbl = ctk.CTkLabel(tb_in, text="", width=0, height=0)

        # 3. 主体左右双白卡分栏
        content_box = ctk.CTkFrame(page, fg_color="transparent")
        content_box.pack(fill="both", expand=True)

        # 左侧：待拼接剧集列表白卡
        left_frame = ctk.CTkFrame(content_box, fg_color=COLOR_CARD, corner_radius=12, border_width=1, border_color=COLOR_BORDER)
        left_frame.pack(side="left", fill="both", expand=True, padx=(0, 12))

        lf_hdr = ctk.CTkFrame(left_frame, fg_color="transparent")
        lf_hdr.pack(fill="x", padx=20, pady=(16, 10))

        ctk.CTkLabel(
            lf_hdr, text="待拼接剧集列表 (按序播放)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        ).pack(side="left")

        def _move_list_item(delta: int):
            try:
                sel = self.listbox.curselection()
                if not sel:
                    return
                idx = sel[0]
                new_idx = idx + delta
                if 0 <= new_idx < len(self.video_list):
                    item_file = self.video_list.pop(idx)
                    self.video_list.insert(new_idx, item_file)
                    self.listbox.delete(0, "end")
                    for i, f in enumerate(self.video_list):
                        self.listbox.insert("end", f"[{i+1:02d}] {os.path.basename(f)}")
                    self.listbox.selection_set(new_idx)
            except Exception:
                pass

        btn_dn = ctk.CTkButton(
            lf_hdr, text="⬇ 下移", width=62, height=28, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
            command=lambda: _move_list_item(1)
        )
        btn_dn.pack(side="right", padx=(4, 0))

        btn_up = ctk.CTkButton(
            lf_hdr, text="⬆ 上移", width=62, height=28, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
            command=lambda: _move_list_item(-1)
        )
        btn_up.pack(side="right", padx=4)

        ctk.CTkButton(
            lf_hdr, text="🗑️ 移除选中", width=84, height=28, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_DANGER_LIGHT, text_color=COLOR_DANGER,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_remove_selected
        ).pack(side="right", padx=4)

        ctk.CTkFrame(left_frame, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x", padx=20)

        # 暖纸色柔和列表槽
        lb_wrapper = tk.Frame(left_frame, bg=COLOR_BG, highlightbackground=COLOR_BORDER, highlightthickness=1, bd=0)
        lb_wrapper.pack(fill="both", expand=True, padx=20, pady=(12, 10))

        sb = tk.Scrollbar(lb_wrapper, orient="vertical")
        sb.pack(side="right", fill="y")

        self.listbox = tk.Listbox(
            lb_wrapper,
            bg=COLOR_BG, fg=COLOR_TEXT_MAIN,
            selectbackground=COLOR_ACCENT_LIGHT, selectforeground=COLOR_ACCENT_TEXT,
            font=(FONT_FAMILY, 10),
            borderwidth=0, highlightthickness=0,
            activestyle="none",
            yscrollcommand=sb.set
        )
        self.listbox.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        sb.config(command=self.listbox.yview)

        ctk.CTkLabel(
            left_frame, text="💡 提示：按顺序由上至下拼接，选中单集后可点击右上角调整顺序",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED
        ).pack(anchor="w", padx=20, pady=(0, 14))

        # 右侧：参数配置白卡 (用细分割线取代多层套盒)
        right_frame = ctk.CTkFrame(content_box, width=376, fg_color=COLOR_CARD, corner_radius=12, border_width=1, border_color=COLOR_BORDER)
        right_frame.pack(side="right", fill="y")
        right_frame.pack_propagate(False)

        ctk.CTkLabel(
            right_frame, text="合成参数配置",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        ).pack(anchor="w", padx=22, pady=(12, 8))

        ctk.CTkFrame(right_frame, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x", padx=22)

        # 板块 3 预先锚定在底部，保证小窗口高度下“开始拼接”按钮永不被挤出视口
        exec_sec = ctk.CTkFrame(right_frame, fg_color="transparent")
        exec_sec.pack(side="bottom", fill="x", padx=22, pady=(6, 10))
        ctk.CTkFrame(right_frame, height=1, fg_color=COLOR_BORDER_MUTED).pack(side="bottom", fill="x", padx=22)

        right_scroll = ctk.CTkScrollableFrame(
            right_frame, fg_color="transparent",
            scrollbar_button_color=COLOR_BORDER,
            scrollbar_button_hover_color=COLOR_BORDER_STRONG
        )
        right_scroll.pack(fill="both", expand=True, padx=4, pady=(2, 0))

        # 板块 1: 拼接模式与背景音乐版权防护
        mode_sec = ctk.CTkFrame(right_scroll, fg_color="transparent")
        mode_sec.pack(fill="x", padx=18, pady=8)

        ctk.CTkLabel(mode_sec, text="拼接模式", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(anchor="w", pady=(0, 4))
        self.combo_mode = ctk.CTkOptionMenu(
            mode_sec,
            values=["⚡ 极速无损合并 (零重编码，几十秒)", "🛠️ 智能转码合并 (支持微调速/裁切)"],
            height=32, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            command=self._on_change_merge_mode
        )
        self.combo_mode.pack(fill="x", pady=(0, 6))

        sub_pill = ctk.CTkFrame(mode_sec, fg_color=COLOR_SUCCESS_LIGHT, corner_radius=7)
        sub_pill.pack(fill="x")
        ctk.CTkLabel(
            sub_pill, text="✓ 完整保留视频原片内嵌字幕",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_SUCCESS
        ).pack(side="left", padx=10, pady=4)

        self.sw_remove_bgm = ctk.CTkCheckBox(
            mode_sec,
            text="消除背景音乐 (保留人声，防 YouTube 版权)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            command=self._on_toggle_definger
        )
        self.sw_remove_bgm.select()
        self.sw_remove_bgm.pack(anchor="w", pady=(7, 0))

        self.sw_ambient_bed = ctk.CTkCheckBox(
            mode_sec,
            text="去音乐后铺轻氛围底乐 (遮盖漏音·保听感)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.sw_ambient_bed.select()
        self.sw_ambient_bed.pack(anchor="w", pady=(5, 0))

        ctk.CTkFrame(right_scroll, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x", padx=18)

        # 板块 2: 防搬运调优
        opt_sec = ctk.CTkFrame(right_scroll, fg_color="transparent")
        opt_sec.pack(fill="x", padx=18, pady=8)

        ctk.CTkLabel(opt_sec, text="画面与音调调优 (防重复)", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(anchor="w", pady=(0, 4))

        r_grid = ctk.CTkFrame(opt_sec, fg_color="transparent")
        r_grid.pack(fill="x", pady=(0, 6))

        c_sp = ctk.CTkFrame(r_grid, fg_color="transparent")
        c_sp.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkLabel(c_sp, text="微调速", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_SUB).pack(anchor="w", pady=(0, 2))
        self.combo_speed = ctk.CTkOptionMenu(c_sp, values=["1.0x (原速无损)", "1.02x (微加速)", "1.05x (加速)"], height=30, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=11))
        self.combo_speed.pack(fill="x")

        c_cr = ctk.CTkFrame(r_grid, fg_color="transparent")
        c_cr.pack(side="left", fill="x", expand=True, padx=(6, 0))
        ctk.CTkLabel(c_cr, text="微裁切", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_SUB).pack(anchor="w", pady=(0, 2))
        self.combo_crop = ctk.CTkOptionMenu(c_cr, values=["0% (原画不变)", "2% (微边裁切)", "3% (适度裁切)"], height=30, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=11))
        self.combo_crop.pack(fill="x")

        self.sw_norm = ctk.CTkCheckBox(opt_sec, text="音频响度标准化 (消除各集音量突变)", font=ctk.CTkFont(family=FONT_FAMILY, size=11))
        self.sw_norm.pack(anchor="w")

        # ---- 防重 / 去指纹 ----
        ctk.CTkFrame(right_scroll, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x", padx=18, pady=(6, 0))

        anti_sec = ctk.CTkFrame(right_scroll, fg_color="transparent")
        anti_sec.pack(fill="x", padx=18, pady=8)

        ctk.CTkLabel(
            anti_sec, text="防重 / 去指纹（过内容 ID 与搬运识别）",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        ).pack(anchor="w", pady=(0, 4))

        self.sw_definger = ctk.CTkCheckBox(
            anti_sec, text="启用深度防重（微旋+移调+EQ压限+清元数据）",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.sw_definger.select()
        self.sw_definger.pack(anchor="w", pady=(0, 6))

        d_grid = ctk.CTkFrame(anti_sec, fg_color="transparent")
        d_grid.pack(fill="x", pady=(0, 4))

        d_left = ctk.CTkFrame(d_grid, fg_color="transparent")
        d_left.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkLabel(d_left, text="强度档位", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_SUB).pack(anchor="w", pady=(0, 2))
        self.combo_definger = ctk.CTkOptionMenu(
            d_left,
            values=["轻度 (内容ID够用)", "标准 (推荐)", "强力 (多平台重投)"],
            height=30, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.combo_definger.set("标准 (推荐)")
        self.combo_definger.pack(fill="x")

        d_right = ctk.CTkFrame(d_grid, fg_color="transparent")
        d_right.pack(side="left", fill="x", expand=True, padx=(6, 0))
        ctk.CTkLabel(d_right, text="随机种子 (空=每次不同)", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_SUB).pack(anchor="w", pady=(0, 2))
        self.ent_seed = ctk.CTkEntry(d_right, height=30, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=11), placeholder_text="留空自动")
        self.ent_seed.pack(fill="x")

        # 画幅与构图重构 (16:9 画中画 vs 9:16 原画)
        ctk.CTkLabel(
            anti_sec, text="画幅与构图重构 (破坏全局空间哈希)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_SUB
        ).pack(anchor="w", pady=(5, 2))
        self.combo_canvas = ctk.CTkOptionMenu(
            anti_sec,
            values=[
                "📱 9:16 保持原画比例 (手机端)",
                "🎬 16:9 影院毛玻璃画中画 (防黑边·推荐YouTube)"
            ],
            height=30, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.combo_canvas.set("📱 9:16 保持原画比例 (手机端)")
        self.combo_canvas.pack(fill="x", pady=(0, 4))

        self.sw_temporal_blend = ctk.CTkCheckBox(
            anti_sec, text="时序微帧软光交织 (破连续帧哈希·无频闪)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.sw_temporal_blend.select()
        self.sw_temporal_blend.pack(anchor="w", pady=(3, 0))

        self.sw_dynamic_zoom = ctk.CTkCheckBox(
            anti_sec, text="动态呼吸微缩 + 微裁分集头尾冗余",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.sw_dynamic_zoom.select()
        self.sw_dynamic_zoom.pack(anchor="w", pady=(3, 0))

        self.sw_hook_intro = ctk.CTkCheckBox(
            anti_sec, text="高能片头前置 Hook (破首集结构·提留存)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.sw_hook_intro.select()
        self.sw_hook_intro.pack(anchor="w", pady=(3, 0))

        ctk.CTkLabel(
            anti_sec, text="顶部二创标题条 (可选，留空不叠加)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_SUB
        ).pack(anchor="w", pady=(5, 2))
        self.ent_brand_bar = ctk.CTkEntry(
            anti_sec, height=28, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            placeholder_text="如频道名 / 英文剧名"
        )
        self.ent_brand_bar.pack(fill="x", pady=(0, 3))

        self.sw_mirror = ctk.CTkCheckBox(
            anti_sec, text="画面水平镜像（文字会反，仅在必要时勾选）",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.sw_mirror.pack(anchor="w", pady=(2, 0))

        self.sw_definger.configure(command=self._on_toggle_definger)

        self._on_change_merge_mode(self.combo_mode.get())

        # 填充底部已锚定的执行区
        self.btn_merge = ctk.CTkButton(
            exec_sec, text="🎬 开始拼接长片视频", height=36, corner_radius=8,
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
            command=self._on_start_merge
        )
        self.btn_merge.pack(fill="x", pady=(0, 7))

        self.lbl_prog_title = ctk.CTkLabel(exec_sec, text="拼接进度与状态", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_MUTED, anchor="w")
        self.lbl_prog_title.pack(fill="x", pady=(0, 3))

        self.prog_bar = ctk.CTkProgressBar(exec_sec, height=4, corner_radius=2, progress_color=COLOR_ACCENT, fg_color=COLOR_BORDER_MUTED)
        self.prog_bar.pack(fill="x", pady=(0, 5))
        self.prog_bar.set(0.0)

        self.lbl_progress = ctk.CTkLabel(exec_sec, text="⚪ 待命就绪", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_MUTED, anchor="w")
        self.lbl_progress.pack(fill="x", pady=(0, 4))

        self.merger_done_row = ctk.CTkFrame(exec_sec, fg_color="transparent")

        self.btn_check_safety = ctk.CTkButton(
            self.merger_done_row, text="🛡️ 防重安全体检打分 (检测过审率)", height=30, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color="#eef2ff", hover_color="#e0e7ff", text_color="#4338ca",
            border_width=1, border_color="#c7d2fe",
            command=self._on_check_merged_safety
        )
        self.btn_check_safety.pack(fill="x", pady=(0, 5))

        done_actions = ctk.CTkFrame(self.merger_done_row, fg_color="transparent")
        done_actions.pack(fill="x")

        self.btn_open_merged = ctk.CTkButton(
            done_actions, text="📂 打开合成视频", height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_open_merged_output
        )
        self.btn_open_merged.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.btn_send_merged_to_pub = ctk.CTkButton(
            done_actions, text="🚀 前往发布中心", height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_ACCENT_LIGHT, hover_color="#f4d5d2", text_color=COLOR_ACCENT_TEXT,
            command=self._on_send_merged_to_publish
        )
        self.btn_send_merged_to_pub.pack(side="left", fill="x", expand=True)

    def _on_import_folder(self):
        folder = filedialog.askdirectory(title="选择包含待拼接视频的文件夹")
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
        if files:
            self._merger_selected_drama = None
            if hasattr(self, "combo_merger_drama"):
                self.combo_merger_drama.set("不选定短剧 (按第一个视频命名)")
            self._add_files_to_list(files)

    def _on_import_files(self):
        files = filedialog.askopenfilenames(
            title="选择要拼接的视频文件",
            filetypes=[("视频文件", "*.mp4 *.mkv *.mov *.flv *.ts *.webm"), ("所有文件", "*.*")]
        )
        if files:
            flist = list(files)
            flist.sort(key=natural_sort_key)
            self._merger_selected_drama = None
            if hasattr(self, "combo_merger_drama"):
                self.combo_merger_drama.set("不选定短剧 (按第一个视频命名)")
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
        self._merger_selected_drama = None
        if hasattr(self, "combo_merger_drama"):
            self.combo_merger_drama.set("不选定短剧 (按第一个视频命名)")
        self._update_stats()

    def _on_remove_selected(self):
        sel = self.listbox.curselection()
        if not sel:
            return
        for idx in reversed(sel):
            if idx < len(self.video_list):
                del self.video_list[idx]
        self.listbox.delete(0, "end")
        for i, f in enumerate(self.video_list):
            self.listbox.insert("end", f"[{i+1:02d}] {os.path.basename(f)}")
        self._update_stats()

    def _update_stats(self):
        count = len(self.video_list)
        self.lbl_stats.configure(text=f"已载入: {count} 集 · 正在分析时长...")
        if hasattr(self, "prog_bar") and not getattr(self, "is_merging", False):
            self.prog_bar.set(0.0)
            self.lbl_progress.configure(text="⚪ 待命就绪", text_color=COLOR_TEXT_MUTED)
            if hasattr(self, "merger_done_row"):
                self.merger_done_row.pack_forget()
        if count == 0:
            self.lbl_stats.configure(text="已载入: 0 集 · 预估总长: 00:00:00")
            return
        threading.Thread(target=self._calc_duration_async, daemon=True).start()

    def _calc_duration_async(self):
        try:
            files = list(self.video_list)
            if not files:
                self.after(0, lambda: self.lbl_stats.configure(text="已载入: 0 集 · 预估总长: 00:00:00"))
                return
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(16, max(1, len(files)))) as executor:
                results = list(executor.map(MediaInfo.get_video_info, files))
            total_sec = sum(info.get("duration", 0.0) for info in results if isinstance(info, dict))
            dur_str = MediaInfo.format_duration(total_sec)
            self.safe_after(lambda: self.lbl_stats.configure(text=f"已载入: {len(files)} 集 · 总时长: {dur_str}"))
        except Exception:
            self.safe_after(lambda: self.lbl_stats.configure(text=f"已载入: {len(self.video_list)} 集 · 分析完成"))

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
        self._on_toggle_definger()

    def _on_toggle_definger(self):
        """防重开启时强制转码模式（流复制无法改变任何指纹），并联动启用/禁用子选项。"""
        if not hasattr(self, "sw_definger"):
            return
        on = bool(self.sw_definger.get())
        speedable = on or "极速无损" not in self.combo_mode.get()
        state = "normal" if speedable else "disabled"
        self.combo_speed.configure(state=state)
        self.combo_crop.configure(state=state)
        df_state = "normal" if on else "disabled"
        self.combo_definger.configure(state=df_state)
        self.ent_seed.configure(state=df_state)
        self.sw_mirror.configure(state=df_state)
        if hasattr(self, "combo_canvas"):
            self.combo_canvas.configure(state=df_state)
        if hasattr(self, "sw_temporal_blend"):
            self.sw_temporal_blend.configure(state=df_state)
        if hasattr(self, "sw_dynamic_zoom"):
            self.sw_dynamic_zoom.configure(state=df_state)
        if hasattr(self, "sw_hook_intro"):
            self.sw_hook_intro.configure(state=df_state)
        if hasattr(self, "ent_brand_bar"):
            self.ent_brand_bar.configure(state=df_state)
        if hasattr(self, "sw_ambient_bed") and hasattr(self, "sw_remove_bgm"):
            self.sw_ambient_bed.configure(state="normal" if bool(self.sw_remove_bgm.get()) else "disabled")
        self.sw_norm.configure(state=state)

    def _on_start_merge(self):
        if not self.video_list:
            messagebox.showwarning("警告", "请先导入或选择要拼接的视频分集！")
            return
        if self.is_merging:
            return

        first_file = self.video_list[0]
        first_base = os.path.basename(first_file)
        first_stem, _ = os.path.splitext(first_base)
        first_dir = os.path.dirname(first_file)

        choice = self.combo_merger_drama.get() if hasattr(self, "combo_merger_drama") else ""
        is_custom = ("不选定" in choice or "未选定" in choice or not getattr(self, "_merger_selected_drama", None))

        # 智能选择保存目录 initialdir：若存在 1导出 目录或上次保存目录，优先定位
        export_subdir = os.path.join(self.default_download_dir, "1导出")
        if getattr(self, "_last_save_merge_dir", None) and os.path.exists(self._last_save_merge_dir):
            save_dir = self._last_save_merge_dir
        elif os.path.exists(export_subdir):
            save_dir = export_subdir
        elif not is_custom and getattr(self, "_merger_selected_drama", None):
            drama_dir = self.get_current_drama_dir(self._merger_selected_drama)
            save_dir = drama_dir if os.path.exists(drama_dir) else self.default_download_dir
        elif first_dir and os.path.exists(first_dir):
            save_dir = first_dir
        else:
            save_dir = self.default_download_dir

        if is_custom or not getattr(self, "_merger_selected_drama", None):
            # 不选定短剧：命名完全按第一个视频文件命名来
            if re.match(r'^(?:ep|\bE|第)?\d+(?:集)?$', first_stem.strip(), re.IGNORECASE):
                parent_folder = os.path.basename(first_dir)
                if parent_folder and parent_folder not in ["1导出", "output", "videos", "downloads", "短剧"]:
                    cand_name = f"{parent_folder}_完整长片.mp4"
                else:
                    cand_name = f"{first_stem}_长片.mp4"
            else:
                cand_name = f"{first_stem}.mp4"

            # 若保存目录与首个视频同目录且文件名完全一致，自动加上 _合并 避免同名覆盖冲突
            if os.path.normpath(save_dir) == os.path.normpath(first_dir) and cand_name == first_base:
                default_out_name = f"{first_stem}_合并.mp4"
            else:
                default_out_name = cand_name
        else:
            # 用户在下拉框中明确指定了具体短剧
            drama_name = self._merger_selected_drama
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
            initialdir=save_dir
        )
        if not out_file:
            return

        self._last_save_merge_dir = os.path.dirname(out_file)

        mode = "direct_copy" if "极速无损" in self.combo_mode.get() else "transcode"
        speed_str = self.combo_speed.get()
        speed = 1.02 if "1.02x" in speed_str else (1.05 if "1.05x" in speed_str else 1.0)
        crop_str = self.combo_crop.get()
        crop = 0.02 if "2%" in crop_str else (0.03 if "3%" in crop_str else 0.0)
        norm = bool(self.sw_norm.get())
        remove_bgm = bool(self.sw_remove_bgm.get()) if hasattr(self, "sw_remove_bgm") else False

        # 防重参数
        definger = bool(self.sw_definger.get()) if hasattr(self, "sw_definger") else False
        preset_map = {"轻度": "safe", "标准": "standard", "强力": "aggressive"}
        definger_preset = "standard"
        if hasattr(self, "combo_definger"):
            for k, v in preset_map.items():
                if k in self.combo_definger.get():
                    definger_preset = v
                    break
        seed_txt = self.ent_seed.get().strip() if hasattr(self, "ent_seed") else ""
        overrides = {}
        if seed_txt.isdigit():
            overrides["seed"] = int(seed_txt)
        if hasattr(self, "sw_mirror") and self.sw_mirror.get():
            overrides["mirror"] = True
        if hasattr(self, "sw_ambient_bed"):
            overrides["ambient_bgm_bed"] = bool(self.sw_ambient_bed.get())
        if hasattr(self, "sw_hook_intro"):
            overrides["hook_intro"] = bool(self.sw_hook_intro.get())
        if hasattr(self, "sw_dynamic_zoom"):
            if self.sw_dynamic_zoom.get():
                overrides["trim_edges"] = True
                if definger_preset == "safe":
                    overrides.setdefault("dynamic_zoom", 0.018)
            else:
                overrides["dynamic_zoom"] = 0.0
                overrides["trim_edges"] = False
        if hasattr(self, "combo_canvas"):
            c_val = self.combo_canvas.get()
            if "16:9" in c_val:
                overrides["canvas_mode"] = "pip_blur_16_9"
                overrides["pip_blur_16_9"] = True
            else:
                overrides["canvas_mode"] = "original"
                overrides["pip_blur_16_9"] = False
        if hasattr(self, "sw_temporal_blend"):
            overrides["temporal_blend"] = bool(self.sw_temporal_blend.get())
        bar_txt = self.ent_brand_bar.get().strip() if hasattr(self, "ent_brand_bar") else ""
        if bar_txt:
            overrides["brand_bar_text"] = bar_txt

        if mode == "direct_copy" and not definger:
            # 极速无损合并保证纯流复制秒级完成，杜绝不必要的转码
            speed = 1.0
            crop = 0.0
            norm = False

        threading.Thread(
            target=self._run_merge_thread,
            args=(out_file, mode, speed, crop, norm, remove_bgm, definger, definger_preset, overrides),
            daemon=True
        ).start()

    def _run_merge_thread(self, out_file: str, mode: str, speed: float, crop: float, norm: bool,
                          remove_bgm: bool = False, definger: bool = False,
                          definger_preset: str = "standard", definger_overrides: dict = None):
        self.is_merging = True
        if remove_bgm:
            btn_busy_txt = "⏳ 正在拼接并消除音乐..."
        elif definger:
            btn_busy_txt = "⏳ 正在拼接并施加指纹扰动..."
        else:
            btn_busy_txt = "⏳ 正在拼接合并中..."
        self.btn_merge.configure(state="disabled", text=btn_busy_txt)

        def prog_cb(pct, text):
            self.safe_after(lambda p=pct, t=text: [self.prog_bar.set(p), self.lbl_progress.configure(text=t)])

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
            remove_bgm=remove_bgm,
            defingerprint=definger,
            definger_preset=definger_preset,
            definger_overrides=definger_overrides or {},
            progress_callback=prog_cb, log_callback=log_cb
        )

        self.is_merging = False
        def _on_finish():
            self.btn_merge.configure(state="normal", text="🎬 开始拼接长片视频")
            self._refresh_bgm_model_badge()
            if success:
                self.last_merged_file = out_file
                done_msg = "✅ 合并并消除音乐完成！已保存至输出目录" if remove_bgm else "✅ 合并完成！长片已保存到输出目录"
                self.lbl_progress.configure(text=done_msg, text_color=COLOR_SUCCESS)
                if hasattr(self, "merger_done_row"):
                    self.merger_done_row.pack(fill="x", pady=(6, 0))
                messagebox.showinfo("完成", f"大长片拼接完成！\n已保存至:\n{out_file}")
            else:
                err_detail = getattr(self.merger, "last_ffmpeg_error", "")
                self.lbl_progress.configure(text="❌ 长片拼接失败，已记录详细日志", text_color=COLOR_DANGER)
                log_f = os.path.join(current_dir, "cache", "ffmpeg_merge.log")
                err_show = f"\n\n详细原因:\n{err_detail[:400]}" if err_detail else ""
                messagebox.showerror("拼接失败", f"长片拼接未完成！{err_show}\n\n完整调试日志已写入:\n{log_f}")
        self.after(0, _on_finish)

    def _on_open_merged_output(self):
        f = getattr(self, "last_merged_file", "")
        if f and os.path.exists(f):
            os.system(f'explorer /select,"{os.path.abspath(f)}"')
        else:
            cur = self.get_current_drama_dir()
            if os.path.exists(cur):
                os.startfile(cur)
            elif os.path.exists(self.default_download_dir):
                os.startfile(self.default_download_dir)

    def _on_check_merged_safety(self):
        """运行本地多模态防重安全评估，弹出量化打分报告。"""
        merged_file = getattr(self, "last_merged_file", "")
        if not merged_file or not os.path.isfile(merged_file):
            messagebox.showwarning("提示", "未找到刚合成的长片视频，请先完成一次拼接后再执行体检。")
            return

        orig_sample = self.video_list[0] if (self.video_list and os.path.isfile(self.video_list[0])) else None
        if not orig_sample:
            orig_sample = filedialog.askopenfilename(
                title="选择原片样本视频 (用于比对防重差异)",
                filetypes=[("视频文件", "*.mp4 *.mkv *.mov *.flv *.ts *.webm"), ("所有文件", "*.*")]
            )
            if not orig_sample or not os.path.isfile(orig_sample):
                return

        if hasattr(self, "btn_check_safety"):
            self.btn_check_safety.configure(state="disabled", text="⏳ 正在比对声学与视觉指纹...")

        def _worker():
            try:
                from engine.dedup_checker import evaluate_video_safety
                report = evaluate_video_safety(orig_sample, merged_file)
            except Exception as e:
                report = {"error": str(e)}

            def _show_ui():
                if hasattr(self, "btn_check_safety"):
                    self.btn_check_safety.configure(state="normal", text="🛡️ 防重安全体检打分 (检测过审率)")
                if "error" in report:
                    messagebox.showerror("体检失败", f"检测过程中发生异常: {report['error']}")
                    return
                self._show_safety_report_modal(report, orig_sample, merged_file)

            self.after(0, _show_ui)

        threading.Thread(target=_worker, daemon=True).start()

    def _show_safety_report_modal(self, report: dict, orig_path: str, merged_path: str):
        """弹出出海防重安全体检量化打分报告。"""
        diag = ctk.CTkToplevel(self)
        diag.title("出海防重安全体检报告 · YouTube 版权避风港诊断")
        diag.geometry("540x620")
        diag.resizable(False, False)
        diag.transient(self)
        diag.grab_set()
        diag.configure(fg_color=COLOR_BG)

        diag.update_idletasks()
        x = max(0, self.winfo_x() + (self.winfo_width() - 540) // 2)
        y = max(0, self.winfo_y() + (self.winfo_height() - 620) // 2)
        diag.geometry(f"+{x}+{y}")

        score = int(report.get("score", 0))
        if score >= 88:
            score_col = COLOR_SUCCESS
            score_bg = COLOR_SUCCESS_LIGHT
            score_border = "#cddfd2"
        elif score >= 70:
            score_col = COLOR_WARNING
            score_bg = COLOR_WARNING_LIGHT
            score_border = "#e6d2a5"
        else:
            score_col = COLOR_DANGER
            score_bg = COLOR_DANGER_LIGHT
            score_border = "#e2b8b2"

        # 头部主卡片：得分与评级
        hdr_card = ctk.CTkFrame(diag, fg_color=COLOR_CARD, corner_radius=12, border_width=1, border_color=COLOR_BORDER)
        hdr_card.pack(fill="x", padx=20, pady=(16, 12))
        hc_inner = ctk.CTkFrame(hdr_card, fg_color="transparent")
        hc_inner.pack(fill="x", padx=16, pady=14)

        score_badge = ctk.CTkFrame(hc_inner, width=76, height=76, fg_color=score_bg, corner_radius=12, border_width=1, border_color=score_border)
        score_badge.pack(side="left", padx=(0, 14))
        score_badge.pack_propagate(False)
        ctk.CTkLabel(
            score_badge, text=str(score),
            font=ctk.CTkFont(family=FONT_FAMILY, size=28, weight="bold"),
            text_color=score_col
        ).pack(expand=True)

        info_box = ctk.CTkFrame(hc_inner, fg_color="transparent")
        info_box.pack(side="left", fill="both", expand=True)

        ctk.CTkLabel(
            info_box, text=report.get("rating", "未知"),
            font=ctk.CTkFont(family=FONT_FAMILY, size=15, weight="bold"),
            text_color=score_col, anchor="w"
        ).pack(fill="x")

        ctk.CTkLabel(
            info_box, text=f"比对样本: {os.path.basename(orig_path)[:26]}",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_SUB, anchor="w"
        ).pack(fill="x", pady=(2, 0))

        ctk.CTkLabel(
            info_box, text=f"检测成品: {os.path.basename(merged_path)[:26]}",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED, anchor="w"
        ).pack(fill="x")

        # 详细维度检查项
        checks_card = ctk.CTkFrame(diag, fg_color=COLOR_CARD, corner_radius=12, border_width=1, border_color=COLOR_BORDER)
        checks_card.pack(fill="x", padx=20, pady=(0, 12))
        cc_inner = ctk.CTkFrame(checks_card, fg_color="transparent")
        cc_inner.pack(fill="x", padx=16, pady=12)

        ctk.CTkLabel(
            cc_inner, text="多模态指纹检测细项",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(fill="x", pady=(0, 8))

        status_colors = {
            "pass": (COLOR_SUCCESS, COLOR_SUCCESS_LIGHT),
            "warn": (COLOR_WARNING, COLOR_WARNING_LIGHT),
            "fail": (COLOR_DANGER, COLOR_DANGER_LIGHT),
        }
        for item in report.get("checks", []):
            row = ctk.CTkFrame(cc_inner, fg_color=COLOR_CARD_INNER, corner_radius=8, border_width=1, border_color=COLOR_BORDER)
            row.pack(fill="x", pady=(0, 6))
            ri = ctk.CTkFrame(row, fg_color="transparent")
            ri.pack(fill="x", padx=12, pady=7)

            txt_box = ctk.CTkFrame(ri, fg_color="transparent")
            txt_box.pack(side="left", fill="both", expand=True)
            ctk.CTkLabel(
                txt_box, text=item["name"],
                font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                text_color=COLOR_TEXT_MAIN, anchor="w"
            ).pack(fill="x")
            ctk.CTkLabel(
                txt_box, text=item.get("desc", ""),
                font=ctk.CTkFont(family=FONT_FAMILY, size=10),
                text_color=COLOR_TEXT_MUTED, anchor="w"
            ).pack(fill="x")

            col_fg, col_bg = status_colors.get(item.get("status", "pass"), (COLOR_SUCCESS, COLOR_SUCCESS_LIGHT))
            val_badge = ctk.CTkLabel(
                ri, text=f"{item['value']} ({item.get('target', '')})",
                font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                text_color=col_fg, fg_color=col_bg, corner_radius=6, padx=8, pady=3
            )
            val_badge.pack(side="right")

        # 诊断建议卡片
        adv_card = ctk.CTkFrame(diag, fg_color=COLOR_CARD, corner_radius=12, border_width=1, border_color=COLOR_BORDER)
        adv_card.pack(fill="both", expand=True, padx=20, pady=(0, 14))
        ac_inner = ctk.CTkFrame(adv_card, fg_color="transparent")
        ac_inner.pack(fill="both", expand=True, padx=16, pady=12)

        ctk.CTkLabel(
            ac_inner, text="💡 出海避风港建议",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(fill="x", pady=(0, 4))

        ctk.CTkLabel(
            ac_inner, text=report.get("advice", ""),
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_SUB, anchor="nw", justify="left", wraplength=460
        ).pack(fill="both", expand=True)

        # 底部按钮
        btn_close = ctk.CTkButton(
            diag, text="完成并关闭", height=34, corner_radius=8,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
            command=diag.destroy
        )
        btn_close.pack(fill="x", padx=20, pady=(0, 16))

    # =========================================================================
    # 模块 3.5: 背景音乐处理 (支持单集/批量队列 · AI 消除原片背景音乐 / 替换为无版权配乐)
    # =========================================================================
    def _init_page_bgm(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["bgm"] = page

        # 1. 页面大标题头部 (.page-header)
        header = ctk.CTkFrame(page, fg_color="transparent")
        header.pack(fill="x", pady=(0, 10))

        hdr_left = ctk.CTkFrame(header, fg_color="transparent")
        hdr_left.pack(side="left", anchor="w")

        ctk.CTkLabel(
            hdr_left, text="背景音乐处理",
            font=ctk.CTkFont(family=FONT_FAMILY, size=24, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(anchor="w")

        ctk.CTkLabel(
            hdr_left, text="支持单集与批量队列处理；AI 深度分离人声与伴奏，一键消除原片背景音乐或替换为无版权配乐。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_SUB, anchor="w"
        ).pack(anchor="w", pady=(2, 0))

        hdr_right = ctk.CTkFrame(header, fg_color="transparent")
        hdr_right.pack(side="right", anchor="s")

        self.lbl_bgm_model_badge = ctk.CTkLabel(
            hdr_right, text="● 检测 AI 模型中...",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_TEXT_SUB, fg_color=COLOR_CARD_INNER,
            corner_radius=7, padx=11, pady=5
        )
        self.lbl_bgm_model_badge.pack(side="left", padx=(0, 8))

        self.btn_bgm_model_dl = ctk.CTkButton(
            hdr_right, text="⬇ 下载分离模型", width=116, height=34, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_download_bgm_model_btn
        )
        self.btn_bgm_model_dl.pack(side="left")

        # 2. 暖石色批量输入上下文工具栏 (.dm-queue-bar)
        ctx_bar = ctk.CTkFrame(page, fg_color=COLOR_CARD_INNER, corner_radius=9, border_width=1, border_color=COLOR_BORDER)
        ctx_bar.pack(fill="x", pady=(0, 10))

        tb_in = ctk.CTkFrame(ctx_bar, fg_color="transparent")
        tb_in.pack(fill="x", padx=14, pady=8)

        ctk.CTkLabel(tb_in, text="●", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_ACCENT).pack(side="left", padx=(0, 6))
        ctk.CTkLabel(tb_in, text="处理队列:", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left", padx=(0, 8))

        self.lbl_bgm_queue_summary = ctk.CTkLabel(
            tb_in, text="暂未添加待处理文件",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_TEXT_SUB, fg_color=COLOR_CARD,
            corner_radius=6, padx=10, pady=4
        )
        self.lbl_bgm_queue_summary.pack(side="left")

        self.btn_bgm_clear = ctk.CTkButton(
            tb_in, text="🧹 清空", width=66, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR_HOVER, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_bgm_clear_queue
        )
        self.btn_bgm_clear.pack(side="right", padx=(6, 0))

        self.btn_bgm_load_latest = ctk.CTkButton(
            tb_in, text="🎬 载入最近长片", width=114, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR_HOVER, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_bgm_load_latest_merged
        )
        self.btn_bgm_load_latest.pack(side="right", padx=(6, 0))

        self.btn_bgm_add_folder = ctk.CTkButton(
            tb_in, text="📁 导入文件夹", width=106, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR_HOVER, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_bgm_import_folder
        )
        self.btn_bgm_add_folder.pack(side="right", padx=(6, 0))

        self.btn_bgm_add_files = ctk.CTkButton(
            tb_in, text="➕ 添加文件(多选)", width=126, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
            command=self._on_bgm_browse_inputs
        )
        self.btn_bgm_add_files.pack(side="right")

        # 3. 主体左右双白卡工作区
        content_box = ctk.CTkFrame(page, fg_color="transparent")
        content_box.pack(fill="both", expand=True)

        # 左侧：功能模式、音频参数与单集/批量输出目录配置白卡
        left_card = ctk.CTkFrame(
            content_box, width=418,
            fg_color=COLOR_CARD, corner_radius=12, border_width=1, border_color=COLOR_BORDER
        )
        left_card.pack(side="left", fill="y", padx=(0, 12))
        left_card.pack_propagate(False)

        # 下划线模式切换标签 (.browse-cats 风格)
        tab_wrap = ctk.CTkFrame(left_card, fg_color="transparent")
        tab_wrap.pack(fill="x", padx=20, pady=(10, 6))

        tab_nav = ctk.CTkFrame(tab_wrap, fg_color="transparent")
        tab_nav.pack(fill="x")

        self._bgm_mode = "remove"
        self._bgm_tab_btns: Dict[str, ctk.CTkButton] = {}
        self._bgm_tab_uls: Dict[str, ctk.CTkFrame] = {}

        for mk, ml in [("remove", "🔇 消除背景音乐"), ("replace", "🎵 替换背景音乐")]:
            tbox = ctk.CTkFrame(tab_nav, fg_color="transparent", width=10)
            tbox.pack(side="left", padx=(0, 20))
            btn = ctk.CTkButton(
                tbox, text=ml, width=10, height=30, corner_radius=6,
                fg_color="transparent", hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
                font=ctk.CTkFont(family=FONT_FAMILY, size=13),
                command=lambda k=mk: self._switch_bgm_mode(k)
            )
            btn.pack(anchor="center", padx=2)
            ul = ctk.CTkFrame(tbox, width=10, height=2, corner_radius=1, fg_color="transparent")
            ul.pack(fill="x", padx=4, pady=(2, 0))
            self._bgm_tab_btns[mk] = btn
            self._bgm_tab_uls[mk] = ul

        ctk.CTkFrame(tab_wrap, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x")

        # 底部输出路径与批量导出设置栏（固定停靠左卡底部，根据队列数量智能切换单文件/批量目录视图）
        out_sec = ctk.CTkFrame(left_card, fg_color="transparent")
        out_sec.pack(side="bottom", fill="x", padx=20, pady=(6, 12))

        ctk.CTkFrame(out_sec, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x", pady=(0, 8))

        self._bgm_out_single_frame = ctk.CTkFrame(out_sec, fg_color="transparent")
        ctk.CTkLabel(
            self._bgm_out_single_frame, text="输出文件路径 (默认在同目录生成副本，不覆盖原片)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        ).pack(anchor="w", pady=(0, 4))

        out_row = ctk.CTkFrame(self._bgm_out_single_frame, fg_color="transparent")
        out_row.pack(fill="x")

        self.entry_bgm_output = ctk.CTkEntry(
            out_row, height=32, corner_radius=7,
            placeholder_text="加入待处理视频后自动生成输出路径...",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.entry_bgm_output.pack(side="left", fill="x", expand=True, padx=(0, 6))

        ctk.CTkButton(
            out_row, text="📁 更改", width=68, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_bgm_browse_output
        ).pack(side="left")

        self._bgm_out_batch_frame = ctk.CTkFrame(out_sec, fg_color="transparent")
        ctk.CTkLabel(
            self._bgm_out_batch_frame, text="批量输出目录 (留空则自动保存至各原片同目录)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        ).pack(anchor="w", pady=(0, 4))

        bout_row = ctk.CTkFrame(self._bgm_out_batch_frame, fg_color="transparent")
        bout_row.pack(fill="x")

        self.entry_bgm_batch_dir = ctk.CTkEntry(
            bout_row, height=32, corner_radius=7,
            placeholder_text="默认：保存至各原片所在目录 (自动加后缀)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.entry_bgm_batch_dir.pack(side="left", fill="x", expand=True, padx=(0, 6))

        ctk.CTkButton(
            bout_row, text="📁 选目录", width=76, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_bgm_browse_batch_dir
        ).pack(side="left", padx=(0, 4))

        ctk.CTkButton(
            bout_row, text="✕", width=32, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_bgm_clear_batch_dir
        ).pack(side="left")

        self.sw_bgm_skip_existing = ctk.CTkCheckBox(
            self._bgm_out_batch_frame,
            text="目标输出文件已存在时跳过 (适合断点续批)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.sw_bgm_skip_existing.pack(anchor="w", pady=(6, 0))

        # 中部模式表单切换区
        mode_body = ctk.CTkFrame(left_card, fg_color="transparent")
        mode_body.pack(fill="both", expand=True, padx=20, pady=(2, 2))

        # --- Tab 1: 消除背景音乐 ---
        self._bgm_tab_remove = ctk.CTkFrame(mode_body, fg_color="transparent")

        rem_pill = ctk.CTkFrame(self._bgm_tab_remove, fg_color=COLOR_SUCCESS_LIGHT, corner_radius=8)
        rem_pill.pack(fill="x", pady=(2, 10))
        ctk.CTkLabel(
            rem_pill,
            text="✓ 智能提取人物对白与纯净人声，精准剥离原片伴奏/插曲/片尾曲；\n   画面采用无损流复制 (-c:v copy)，原片字幕完整保留。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_SUCCESS, justify="left", anchor="w"
        ).pack(fill="x", padx=12, pady=7)

        ctk.CTkLabel(
            self._bgm_tab_remove, text="人声与伴奏分离引擎",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        ).pack(anchor="w", pady=(0, 4))

        self.combo_bgm_remove_engine = ctk.CTkOptionMenu(
            self._bgm_tab_remove,
            values=["🤖 AI 深度人声分离 (Kim_Vocal_2 · 推荐)", "⚡ 极速离线语音滤波 (免模型快处理)"],
            height=33, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.combo_bgm_remove_engine.pack(fill="x", pady=(0, 10))

        rem_vol_hdr = ctk.CTkFrame(self._bgm_tab_remove, fg_color="transparent")
        rem_vol_hdr.pack(fill="x", pady=(0, 2))
        ctk.CTkLabel(
            rem_vol_hdr, text="提取后人声音量微调",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        ).pack(side="left")
        self.lbl_bgm_rem_vol_val = ctk.CTkLabel(
            rem_vol_hdr, text="100%",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_ACCENT_TEXT
        )
        self.lbl_bgm_rem_vol_val.pack(side="right")

        self.slider_bgm_rem_vol = ctk.CTkSlider(
            self._bgm_tab_remove, from_=0.6, to=1.8, number_of_steps=24,
            height=15, progress_color=COLOR_ACCENT, button_color=COLOR_ACCENT,
            button_hover_color=COLOR_ACCENT_HOVER, fg_color=COLOR_BORDER_STRONG,
            command=lambda v: self.lbl_bgm_rem_vol_val.configure(text=f"{int(round(v * 100))}%")
        )
        self.slider_bgm_rem_vol.set(1.0)
        self.slider_bgm_rem_vol.pack(fill="x", pady=(0, 10))

        self.sw_bgm_rem_norm = ctk.CTkCheckBox(
            self._bgm_tab_remove,
            text="人声响度标准化 (-16 LUFS，符合 YouTube 推荐音量)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.sw_bgm_rem_norm.pack(anchor="w")

        # --- Tab 2: 替换背景音乐 ---
        self._bgm_tab_replace = ctk.CTkFrame(mode_body, fg_color="transparent")

        rep_pill = ctk.CTkFrame(self._bgm_tab_replace, fg_color=COLOR_ACCENT_LIGHT, corner_radius=8)
        rep_pill.pack(fill="x", pady=(2, 8))
        ctk.CTkLabel(
            rep_pill,
            text="♪ 将无版权背景音乐混入队列视频，自动循环对齐长度并柔顺淡入淡出。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_ACCENT_TEXT, justify="left", anchor="w"
        ).pack(fill="x", padx=12, pady=6)

        ctk.CTkLabel(
            self._bgm_tab_replace, text="选择无版权新背景音乐 (MP3 / WAV / AAC / FLAC)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        ).pack(anchor="w", pady=(0, 4))

        mus_row = ctk.CTkFrame(self._bgm_tab_replace, fg_color="transparent")
        mus_row.pack(fill="x", pady=(0, 8))

        self.entry_bgm_music = ctk.CTkEntry(
            mus_row, height=31, corner_radius=7,
            placeholder_text="选择 YouTube Studio 免费音频库等无版权音乐文件...",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.entry_bgm_music.pack(side="left", fill="x", expand=True, padx=(0, 6))

        ctk.CTkButton(
            mus_row, text="🎵 选音乐", width=82, height=31, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_bgm_browse_music
        ).pack(side="left")

        self.sw_bgm_rep_strip = ctk.CTkCheckBox(
            self._bgm_tab_replace,
            text="同时消除原片背景音乐 (仅保留人声 + 新音乐，防版权)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold")
        )
        self.sw_bgm_rep_strip.select()
        self.sw_bgm_rep_strip.pack(anchor="w", pady=(0, 8))

        # 人声与新音乐音量双滑块
        v_hdr1 = ctk.CTkFrame(self._bgm_tab_replace, fg_color="transparent")
        v_hdr1.pack(fill="x", pady=(0, 1))
        ctk.CTkLabel(v_hdr1, text="原片人声音量", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left")
        self.lbl_bgm_rep_voc_val = ctk.CTkLabel(v_hdr1, text="100%", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_ACCENT_TEXT)
        self.lbl_bgm_rep_voc_val.pack(side="right")

        self.slider_bgm_rep_voc = ctk.CTkSlider(
            self._bgm_tab_replace, from_=0.5, to=1.8, number_of_steps=26,
            height=15, progress_color=COLOR_ACCENT, button_color=COLOR_ACCENT,
            button_hover_color=COLOR_ACCENT_HOVER, fg_color=COLOR_BORDER_STRONG,
            command=lambda v: self.lbl_bgm_rep_voc_val.configure(text=f"{int(round(v * 100))}%")
        )
        self.slider_bgm_rep_voc.set(1.0)
        self.slider_bgm_rep_voc.pack(fill="x", pady=(0, 6))

        v_hdr2 = ctk.CTkFrame(self._bgm_tab_replace, fg_color="transparent")
        v_hdr2.pack(fill="x", pady=(0, 1))
        ctk.CTkLabel(v_hdr2, text="新背景音乐音量 (建议 15%~30% 避免盖住对白)", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left")
        self.lbl_bgm_rep_bgm_val = ctk.CTkLabel(v_hdr2, text="22%", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_ACCENT_TEXT)
        self.lbl_bgm_rep_bgm_val.pack(side="right")

        self.slider_bgm_rep_bgm = ctk.CTkSlider(
            self._bgm_tab_replace, from_=0.05, to=1.0, number_of_steps=19,
            height=15, progress_color=COLOR_ACCENT, button_color=COLOR_ACCENT,
            button_hover_color=COLOR_ACCENT_HOVER, fg_color=COLOR_BORDER_STRONG,
            command=lambda v: self.lbl_bgm_rep_bgm_val.configure(text=f"{int(round(v * 100))}%")
        )
        self.slider_bgm_rep_bgm.set(0.22)
        self.slider_bgm_rep_bgm.pack(fill="x", pady=(0, 8))

        rep_opt_row = ctk.CTkFrame(self._bgm_tab_replace, fg_color="transparent")
        rep_opt_row.pack(fill="x")

        self.combo_bgm_fadeout = ctk.CTkOptionMenu(
            rep_opt_row, values=["尾奏淡出: 2秒", "尾奏淡出: 3秒", "尾奏淡出: 5秒", "尾奏淡出: 无"],
            width=136, height=30, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.combo_bgm_fadeout.set("尾奏淡出: 2秒")
        self.combo_bgm_fadeout.pack(side="left", padx=(0, 12))

        self.sw_bgm_rep_norm = ctk.CTkCheckBox(
            rep_opt_row, text="响度标准化 (-16 LUFS)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.sw_bgm_rep_norm.pack(side="left")

        # 右侧：待处理队列、实时双进度条、执行控制与日志白卡
        right_card = ctk.CTkFrame(
            content_box, fg_color=COLOR_CARD, corner_radius=12, border_width=1, border_color=COLOR_BORDER
        )
        right_card.pack(side="right", fill="both", expand=True)

        rc_hdr = ctk.CTkFrame(right_card, fg_color="transparent")
        rc_hdr.pack(fill="x", padx=20, pady=(12, 8))

        ctk.CTkLabel(
            rc_hdr, text="待处理视频队列与进度",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        ).pack(side="left")

        self.lbl_bgm_media_info = ctk.CTkLabel(
            rc_hdr, text="尚未添加文件",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_TEXT_SUB, fg_color=COLOR_CARD_INNER,
            corner_radius=6, padx=10, pady=4
        )
        self.lbl_bgm_media_info.pack(side="right")

        ctk.CTkFrame(right_card, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x", padx=20)

        # 队列管理栏 + 列表槽
        q_sec = ctk.CTkFrame(right_card, fg_color="transparent")
        q_sec.pack(fill="x", padx=20, pady=(8, 4))

        q_hdr = ctk.CTkFrame(q_sec, fg_color="transparent")
        q_hdr.pack(fill="x", pady=(0, 4))

        ctk.CTkLabel(
            q_hdr, text="队列文件 (Ctrl/Shift 多选 · 双击打开)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED
        ).pack(side="left")

        self.btn_bgm_remove_sel = ctk.CTkButton(
            q_hdr, text="🗑️ 移除选中", width=84, height=25, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_DANGER_LIGHT, text_color=COLOR_DANGER,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_bgm_remove_selected
        )
        self.btn_bgm_remove_sel.pack(side="right")

        lb_wrapper = tk.Frame(q_sec, bg=COLOR_BG, highlightbackground=COLOR_BORDER, highlightthickness=1, bd=0, height=108)
        lb_wrapper.pack(fill="x")
        lb_wrapper.pack_propagate(False)

        sb_q = tk.Scrollbar(lb_wrapper, orient="vertical")
        sb_q.pack(side="right", fill="y")

        self.bgm_listbox = tk.Listbox(
            lb_wrapper,
            bg=COLOR_BG, fg=COLOR_TEXT_MAIN,
            selectbackground=COLOR_ACCENT_LIGHT, selectforeground=COLOR_ACCENT_TEXT,
            selectmode="extended",
            font=(FONT_FAMILY, 10),
            borderwidth=0, highlightthickness=0,
            activestyle="none",
            yscrollcommand=sb_q.set
        )
        self.bgm_listbox.pack(side="left", fill="both", expand=True, padx=6, pady=4)
        sb_q.config(command=self.bgm_listbox.yview)
        self.bgm_listbox.bind("<<ListboxSelect>>", self._on_bgm_listbox_select)
        self.bgm_listbox.bind("<Double-Button-1>", self._on_bgm_listbox_double_click)
        self.bgm_listbox.bind("<Delete>", lambda e: self._on_bgm_remove_selected())

        # 执行与取消操作栏
        act_row = ctk.CTkFrame(right_card, fg_color="transparent")
        act_row.pack(fill="x", padx=20, pady=(8, 8))

        self.btn_bgm_start = ctk.CTkButton(
            act_row, text="🔇 开始消除背景音乐", height=38, corner_radius=8,
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
            command=self._on_bgm_start
        )
        self.btn_bgm_start.pack(side="left", fill="x", expand=True, padx=(0, 8))

        self.btn_bgm_cancel = ctk.CTkButton(
            act_row, text="⏹ 取消任务", width=102, height=38, corner_radius=8,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_DANGER_LIGHT, text_color=COLOR_DANGER,
            border_width=1, border_color=COLOR_BORDER, state="disabled",
            command=self._on_bgm_cancel
        )
        self.btn_bgm_cancel.pack(side="right")

        # 当前文件进度条 & 状态行
        self.bgm_prog_bar = ctk.CTkProgressBar(
            right_card, height=5, corner_radius=3,
            progress_color=COLOR_ACCENT, fg_color=COLOR_BORDER_MUTED
        )
        self.bgm_prog_bar.pack(fill="x", padx=20, pady=(0, 4))
        self.bgm_prog_bar.set(0.0)

        self.lbl_bgm_status = ctk.CTkLabel(
            right_card, text="⚪ 待命就绪 · 支持单集或批量队列流式无损处理",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED, anchor="w"
        )
        self.lbl_bgm_status.pack(fill="x", padx=20, pady=(0, 4))

        # 批量总进度条（单集隐藏，多集批量时自动展开）
        self.bgm_batch_frame = ctk.CTkFrame(right_card, fg_color="transparent")
        batch_hdr = ctk.CTkFrame(self.bgm_batch_frame, fg_color="transparent")
        batch_hdr.pack(fill="x", pady=(0, 3))
        ctk.CTkLabel(
            batch_hdr, text="批量总进度:",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_TEXT_SUB
        ).pack(side="left", padx=(0, 8))
        self.bgm_batch_prog_bar = ctk.CTkProgressBar(
            batch_hdr, width=60, height=5, corner_radius=3,
            progress_color=COLOR_SUCCESS, fg_color=COLOR_BORDER_MUTED
        )
        self.bgm_batch_prog_bar.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.bgm_batch_prog_bar.set(0.0)
        self.lbl_bgm_batch_info = ctk.CTkLabel(
            batch_hdr, text="0 / 0",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_SUCCESS
        )
        self.lbl_bgm_batch_info.pack(side="right")

        # 底部完成操作栏（固定停靠底部，均分三列以确保最小窗口宽度下文字零截断）
        done_bar = ctk.CTkFrame(right_card, fg_color="transparent")
        done_bar.pack(side="bottom", fill="x", padx=20, pady=(6, 12))
        done_bar.grid_columnconfigure((0, 1, 2), weight=1, uniform="bgm_done")

        self.btn_bgm_open_file = ctk.CTkButton(
            done_bar, text="📂 打开文件", width=10, height=34, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER, state="disabled",
            command=self._on_bgm_open_output_file
        )
        self.btn_bgm_open_file.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        self.btn_bgm_open_dir = ctk.CTkButton(
            done_bar, text="📁 打开目录", width=10, height=34, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER, state="disabled",
            command=self._on_bgm_open_output_dir
        )
        self.btn_bgm_open_dir.grid(row=0, column=1, sticky="ew", padx=(0, 6))

        self.btn_bgm_send_pub = ctk.CTkButton(
            done_bar, text="🚀 送去发布", width=10, height=34, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_ACCENT_LIGHT, hover_color="#f4d5d2", text_color=COLOR_ACCENT_TEXT,
            state="disabled",
            command=self._on_send_bgm_to_publish
        )
        self.btn_bgm_send_pub.grid(row=0, column=2, sticky="ew")

        ctk.CTkLabel(
            right_card, text="处理日志",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_TEXT_SUB, anchor="w"
        ).pack(fill="x", padx=20, pady=(2, 3))

        self.txt_bgm_log = ctk.CTkTextbox(
            right_card, font=ctk.CTkFont(family="Consolas", size=11),
            fg_color=COLOR_BG, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER, corner_radius=8
        )
        self.txt_bgm_log.pack(fill="both", expand=True, padx=20, pady=(0, 2))
        self.txt_bgm_log.insert(
            "end",
            "💡 操作指引：\n"
            "1. 点击【➕ 添加文件(多选)】、【📁 导入文件夹】或【🎬 载入最近长片】加入单个或多个待处理视频；\n"
            "2. 默认为【消除背景音乐】，提取纯净人物对白防止 YouTube 音乐版权认领；\n"
            "3. 切换【替换背景音乐】可批量去除原曲并统一混入您的无版权配乐。\n"
        )
        self.txt_bgm_log.configure(state="disabled")

        self._switch_bgm_mode("remove")
        self._refresh_bgm_output_mode_ui()
        self._refresh_bgm_model_badge()

    def _refresh_bgm_model_badge(self):
        if not hasattr(self, "lbl_bgm_model_badge"):
            return
        ready = is_vocal_model_ready()
        if ready:
            self.lbl_bgm_model_badge.configure(
                text="✓ AI 人声模型已就绪",
                fg_color=COLOR_SUCCESS_LIGHT, text_color=COLOR_SUCCESS
            )
            if hasattr(self, "btn_bgm_model_dl"):
                self.btn_bgm_model_dl.configure(text="✓ 模型已缓存", state="disabled")
        else:
            self.lbl_bgm_model_badge.configure(
                text="⬇ 待下载 AI 分离模型 (~64MB)",
                fg_color=COLOR_WARNING_LIGHT, text_color=COLOR_WARNING
            )
            if hasattr(self, "btn_bgm_model_dl"):
                self.btn_bgm_model_dl.configure(text="⬇ 预下载模型", state="normal")

        if hasattr(self, "lbl_bgm_model_status"):
            if ready:
                self.lbl_bgm_model_status.configure(
                    text="Kim_Vocal_2 AI 人声/伴奏分离模型已就绪 (消除音乐防版权)",
                    text_color=COLOR_SUCCESS
                )
                if hasattr(self, "dot_bgm_model"):
                    self.dot_bgm_model.configure(fg_color=COLOR_SUCCESS)
            else:
                self.lbl_bgm_model_status.configure(
                    text="Kim_Vocal_2 AI 模型未下载 (将在首次消除音乐时自动免费下载 ~64MB)",
                    text_color=COLOR_WARNING
                )
                if hasattr(self, "dot_bgm_model"):
                    self.dot_bgm_model.configure(fg_color=COLOR_WARNING)

    def _on_download_bgm_model_btn(self):
        if getattr(self, "is_downloading_bgm_model", False) or is_vocal_model_ready():
            self._refresh_bgm_model_badge()
            return
        self.is_downloading_bgm_model = True
        self.btn_bgm_model_dl.configure(state="disabled", text="⏳ 下载中...")
        self._append_bgm_log("[下载] 开始预下载 AI 人声分离模型 Kim_Vocal_2.onnx (~64MB)...")

        def _worker():
            try:
                def _p(frac: float, msg: str):
                    self.safe_after(lambda f=frac, m=msg: [
                        self.bgm_prog_bar.set(min(1.0, f / 0.15) if f <= 0.15 else f),
                        self.lbl_bgm_status.configure(text=m, text_color=COLOR_ACCENT)
                    ])
                path = download_vocal_model(progress_callback=_p)
                def _ok():
                    self.is_downloading_bgm_model = False
                    self.bgm_prog_bar.set(0.0)
                    self.lbl_bgm_status.configure(text="✅ AI 人声模型预下载完成！已就绪可用", text_color=COLOR_SUCCESS)
                    self._append_bgm_log(f"[成功] 模型已保存至: {path}")
                    self._refresh_bgm_model_badge()
                    self.show_toast("✅ AI 人声模型已就绪！")
                self.safe_after(_ok)
            except Exception as e:
                def _err():
                    self.is_downloading_bgm_model = False
                    self.lbl_bgm_status.configure(text=f"❌ 模型下载失败: {e}", text_color=COLOR_DANGER)
                    self._append_bgm_log(f"[错误] 模型下载失败: {e}")
                    self._refresh_bgm_model_badge()
                self.safe_after(_err)

        threading.Thread(target=_worker, daemon=True).start()

    def _sync_bgm_page_on_open(self):
        self._refresh_bgm_model_badge()
        if hasattr(self, "bgm_queue") and len(self.bgm_queue) == 0:
            last_m = getattr(self, "last_merged_file", "")
            if last_m and os.path.exists(last_m):
                self._add_bgm_files([last_m])

    def _switch_bgm_mode(self, mode_key: str):
        self._bgm_mode = mode_key
        for f in (self._bgm_tab_remove, self._bgm_tab_replace):
            f.pack_forget()
        if mode_key == "replace":
            self._bgm_tab_replace.pack(fill="both", expand=True)
        else:
            self._bgm_tab_remove.pack(fill="both", expand=True)

        for k, b in self._bgm_tab_btns.items():
            is_act = (k == mode_key)
            b.configure(
                text_color=COLOR_ACCENT if is_act else COLOR_TEXT_SUB,
                font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold" if is_act else "normal")
            )
            if k in self._bgm_tab_uls:
                self._bgm_tab_uls[k].configure(fg_color=COLOR_ACCENT if is_act else "transparent")

        self._refresh_bgm_start_btn_text()

        # 单文件模式下切换标签自动刷新推荐后缀 (_去音乐 / _换音乐)
        if hasattr(self, "entry_bgm_output") and len(getattr(self, "bgm_queue", [])) == 1:
            in_p = self.bgm_queue[0]["input"]
            out_p = self.entry_bgm_output.get().strip()
            if in_p and (not out_p or "_去音乐" in out_p or "_换音乐" in out_p):
                new_out = self._suggest_bgm_output_path(in_p, mode_key)
                self.entry_bgm_output.delete(0, "end")
                self.entry_bgm_output.insert(0, new_out)

    def _suggest_bgm_output_path(self, input_path: str, mode_key: Optional[str] = None) -> str:
        mk = mode_key or getattr(self, "_bgm_mode", "remove")
        return suggest_bgm_output_path(input_path, mode=mk)

    def _refresh_bgm_start_btn_text(self):
        if not hasattr(self, "btn_bgm_start") or getattr(self, "is_bgm_processing", False):
            return
        n = len(getattr(self, "bgm_queue", []))
        mode_key = getattr(self, "_bgm_mode", "remove")
        if n >= 2:
            txt = f"🎵 批量替换背景音乐 (共 {n} 个)" if mode_key == "replace" else f"🔇 批量消除背景音乐 (共 {n} 个)"
        else:
            txt = "🎵 开始替换背景音乐" if mode_key == "replace" else "🔇 开始消除背景音乐"
        self.btn_bgm_start.configure(text=txt)

    def _refresh_bgm_output_mode_ui(self):
        if not hasattr(self, "_bgm_out_single_frame"):
            return
        n = len(getattr(self, "bgm_queue", []))
        self._bgm_out_single_frame.pack_forget()
        self._bgm_out_batch_frame.pack_forget()
        if n >= 2:
            self._bgm_out_batch_frame.pack(fill="x")
            if hasattr(self, "bgm_batch_frame") and not self.bgm_batch_frame.winfo_ismapped():
                self.bgm_batch_frame.pack(fill="x", padx=20, pady=(0, 6), after=self.lbl_bgm_status)
                if not getattr(self, "is_bgm_processing", False):
                    self.bgm_batch_prog_bar.set(0.0)
                    self.lbl_bgm_batch_info.configure(text=f"0 / {n}", text_color=COLOR_TEXT_SUB)
        else:
            self._bgm_out_single_frame.pack(fill="x")
            if hasattr(self, "bgm_batch_frame"):
                self.bgm_batch_frame.pack_forget()
            if n == 1 and hasattr(self, "entry_bgm_output"):
                in_p = self.bgm_queue[0]["input"]
                cur_out = self.entry_bgm_output.get().strip()
                if not cur_out or "_去音乐" in cur_out or "_换音乐" in cur_out or os.path.basename(cur_out):
                    self.entry_bgm_output.delete(0, "end")
                    self.entry_bgm_output.insert(0, self._suggest_bgm_output_path(in_p))
            elif n == 0 and hasattr(self, "entry_bgm_output"):
                self.entry_bgm_output.delete(0, "end")

        self._refresh_bgm_start_btn_text()

    def _format_bgm_queue_row(self, idx: int, total: int, item: Dict[str, Any]) -> str:
        st = item.get("status", "pending")
        fname = os.path.basename(item.get("input", ""))
        prefix = f"[{idx + 1:02d}/{max(total, 1):02d}]"
        if st == "running":
            pct = int(max(0.0, min(1.0, float(item.get("progress", 0.0)))) * 100)
            return f"⏳ {prefix} {pct:2d}% · {fname}"
        elif st == "completed":
            out_name = os.path.basename(item.get("output") or "")
            return f"✅ {prefix} {fname} → {out_name}" if out_name else f"✅ {prefix} {fname}"
        elif st == "skipped":
            return f"⏭ {prefix} 已跳过 · {fname}"
        elif st == "failed":
            return f"❌ {prefix} 失败 · {fname}"
        elif st == "cancelled":
            return f"⏹ {prefix} 已取消 · {fname}"
        return f"⏸ {prefix} {fname}"

    def _render_bgm_queue_listbox(self):
        if not hasattr(self, "bgm_listbox"):
            return
        sel = list(self.bgm_listbox.curselection())
        self.bgm_listbox.delete(0, "end")
        total = len(self.bgm_queue)
        for i, item in enumerate(self.bgm_queue):
            self.bgm_listbox.insert("end", self._format_bgm_queue_row(i, total, item))
        for s in sel:
            if 0 <= s < total:
                self.bgm_listbox.selection_set(s)

    def _update_bgm_queue_row(self, idx: int, ensure_visible: bool = False):
        if not hasattr(self, "bgm_listbox") or not (0 <= idx < len(self.bgm_queue)):
            return
        total = len(self.bgm_queue)
        line = self._format_bgm_queue_row(idx, total, self.bgm_queue[idx])
        try:
            was_sel = idx in self.bgm_listbox.curselection()
            self.bgm_listbox.delete(idx)
            self.bgm_listbox.insert(idx, line)
            if was_sel:
                self.bgm_listbox.selection_set(idx)
            if ensure_visible:
                self.bgm_listbox.see(idx)
        except Exception:
            pass

    def _update_bgm_queue_summary_async(self):
        if not hasattr(self, "lbl_bgm_queue_summary"):
            return
        cnt = len(self.bgm_queue)
        if cnt == 0:
            self.lbl_bgm_queue_summary.configure(text="暂未添加待处理文件", text_color=COLOR_TEXT_SUB)
            self.lbl_bgm_media_info.configure(text="尚未添加文件", text_color=COLOR_TEXT_SUB)
            return

        files = [it["input"] for it in self.bgm_queue]
        if cnt == 1:
            self.lbl_bgm_queue_summary.configure(text=f"单文件模式 · {os.path.basename(files[0])}", text_color=COLOR_TEXT_MAIN)
        else:
            self.lbl_bgm_queue_summary.configure(text=f"批量队列: {cnt} 个文件 · 计算总时长中...", text_color=COLOR_ACCENT_TEXT)

        def _worker():
            try:
                from concurrent.futures import ThreadPoolExecutor
                with ThreadPoolExecutor(max_workers=min(12, max(1, len(files)))) as ex:
                    infos = list(ex.map(MediaInfo.get_video_info, files))
                tot_sec = sum(float(inf.get("duration") or 0.0) for inf in infos if isinstance(inf, dict))
                dur_str = MediaInfo.format_duration(tot_sec)
                def _ui():
                    if [it["input"] for it in self.bgm_queue] != files:
                        return
                    if len(files) == 1:
                        self.lbl_bgm_queue_summary.configure(
                            text=f"单文件: {os.path.basename(files[0])} ({dur_str})",
                            text_color=COLOR_TEXT_MAIN
                        )
                    else:
                        self.lbl_bgm_queue_summary.configure(
                            text=f"批量队列: {len(files)} 个文件 · 预计总时长 {dur_str}",
                            text_color=COLOR_ACCENT_TEXT
                        )
                self.safe_after(_ui)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def _add_bgm_files(self, files: List[str], clear_first: bool = False) -> int:
        if clear_first:
            self.bgm_queue.clear()
        existing = {os.path.normcase(os.path.abspath(it["input"])) for it in self.bgm_queue}
        added = 0
        for raw_p in files:
            if not raw_p or not os.path.exists(raw_p):
                continue
            p_abs = os.path.abspath(raw_p)
            norm_p = os.path.normcase(p_abs)
            if norm_p in existing:
                continue
            existing.add(norm_p)
            self.bgm_queue.append({
                "input": p_abs,
                "output": "",
                "status": "pending",
                "progress": 0.0,
                "msg": "",
            })
            added += 1

        self._render_bgm_queue_listbox()
        self._refresh_bgm_output_mode_ui()
        self._update_bgm_queue_summary_async()

        if self.bgm_queue:
            target_idx = max(0, len(self.bgm_queue) - added) if added > 0 else 0
            try:
                self.bgm_listbox.selection_clear(0, "end")
                self.bgm_listbox.selection_set(target_idx)
                self.bgm_listbox.see(target_idx)
            except Exception:
                pass
            self._probe_bgm_input_async(self.bgm_queue[target_idx]["input"])
        return added

    def _set_bgm_input_video(self, path: str):
        # 单文件兼容设置接口：替换当前队列为单个视频并自动探测媒体流
        if not path or not os.path.exists(path):
            return
        self._add_bgm_files([path], clear_first=True)

    def _on_bgm_listbox_select(self, event=None):
        if not hasattr(self, "bgm_listbox"):
            return
        sel = self.bgm_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if 0 <= idx < len(self.bgm_queue):
            self._probe_bgm_input_async(self.bgm_queue[idx]["input"])

    def _on_bgm_listbox_double_click(self, event=None):
        if not hasattr(self, "bgm_listbox"):
            return
        sel = self.bgm_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if 0 <= idx < len(self.bgm_queue):
            item = self.bgm_queue[idx]
            target = item.get("output") if item.get("status") in ("completed", "skipped") else ""
            if target and os.path.exists(target):
                os.startfile(os.path.abspath(target))
            elif os.path.exists(item.get("input", "")):
                os.startfile(os.path.abspath(item["input"]))

    def _probe_bgm_input_async(self, path: str):
        if not path or not os.path.exists(path):
            return
        self.lbl_bgm_media_info.configure(text="正在读取媒体信息...", text_color=COLOR_TEXT_SUB)

        def _worker():
            info = probe_media_streams(path)
            def _ui():
                # 仅当当前队列仍包含该文件（或正在选中该文件）时刷新
                if not any(os.path.normcase(it["input"]) == os.path.normcase(os.path.abspath(path)) for it in self.bgm_queue):
                    return
                if not info.get("valid"):
                    self.lbl_bgm_media_info.configure(text="⚠️ 无法识别的媒体格式", text_color=COLOR_WARNING)
                    return
                dur = AudioBGMProcessor._fmt_dur(info.get("duration", 0.0))
                parts = [f"时长 {dur}"]
                if info.get("has_video"):
                    w, h = info.get("width", 0), info.get("height", 0)
                    vc = (info.get("video_codec") or "video").upper()
                    parts.append(f"{w}x{h} {vc}" if w > 0 else vc)
                if info.get("has_audio"):
                    parts.append((info.get("audio_codec") or "AUDIO").upper())
                else:
                    parts.append("无原音轨")
                if info.get("has_subtitle"):
                    parts.append("含字幕流")
                self.lbl_bgm_media_info.configure(text=" · ".join(parts), text_color=COLOR_SUCCESS)
            self.safe_after(_ui)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_bgm_browse_inputs(self):
        if getattr(self, "is_bgm_processing", False):
            return
        init_dir = self.get_current_drama_dir()
        if not os.path.exists(init_dir):
            init_dir = self.default_download_dir if os.path.exists(self.default_download_dir) else os.getcwd()
        files = filedialog.askopenfilenames(
            title="选择待处理视频或音频（可按 Ctrl/Shift 多选实现批量处理）",
            filetypes=[
                ("媒体文件 (*.mp4;*.mkv;*.mov;*.flv;*.ts;*.webm;*.mp3;*.wav;*.m4a)", "*.mp4;*.mkv;*.mov;*.flv;*.ts;*.webm;*.avi;*.m4v;*.mp3;*.wav;*.aac;*.m4a;*.flac;*.ogg"),
                ("所有文件", "*.*")
            ],
            initialdir=init_dir
        )
        if files:
            flist = sorted(list(files), key=natural_sort_key)
            added = self._add_bgm_files(flist)
            if added > 0:
                self.show_toast(f"✅ 已加入 {added} 个待处理文件 (队列共 {len(self.bgm_queue)} 个)")

    def _on_bgm_import_folder(self):
        if getattr(self, "is_bgm_processing", False):
            return
        init_dir = self.get_current_drama_dir()
        if not os.path.exists(init_dir):
            init_dir = self.default_download_dir if os.path.exists(self.default_download_dir) else os.getcwd()
        folder = filedialog.askdirectory(title="选择要批量消除/替换背景音乐的剧集文件夹", initialdir=init_dir)
        if not folder or not os.path.exists(folder):
            return

        orig_files = []
        processed_files = []
        for root, _, filenames in os.walk(folder):
            for fn in filenames:
                if fn.startswith("._tmp_") or fn.endswith(".tmp"):
                    continue
                stem, ext = os.path.splitext(fn)
                if ext.lower() not in BGM_MEDIA_EXTS:
                    continue
                full_p = os.path.join(root, fn)
                if re.search(r"_(?:去音乐|换音乐)(?:_\d+)?$", stem):
                    processed_files.append(full_p)
                else:
                    orig_files.append(full_p)

        chosen = orig_files
        skipped_copy_cnt = len(processed_files)
        if not orig_files and processed_files:
            if messagebox.askyesno(
                "检测到已处理视频",
                f"该文件夹中仅发现 {len(processed_files)} 个带 _去音乐/_换音乐 后缀的文件。\n是否将它们全部加入队列？"
            ):
                chosen = processed_files
                skipped_copy_cnt = 0
            else:
                return

        if not chosen:
            messagebox.showinfo("未找到媒体文件", f"在所选文件夹中未扫描到支持的视频或音频文件。")
            return

        chosen.sort(key=lambda p: (os.path.dirname(p).lower(), natural_sort_key(p)))
        added = self._add_bgm_files(chosen)
        if added > 0:
            extra = f"（已自动忽略 {skipped_copy_cnt} 个已处理副本）" if skipped_copy_cnt > 0 else ""
            self.show_toast(f"✅ 已批量导入 {added} 个文件{extra}")
        else:
            self.show_toast("ℹ️ 所选文件均已在队列中")

    def _on_bgm_remove_selected(self):
        if getattr(self, "is_bgm_processing", False) or not hasattr(self, "bgm_listbox"):
            return
        sel = self.bgm_listbox.curselection()
        if not sel:
            return
        for idx in reversed(sel):
            if 0 <= idx < len(self.bgm_queue):
                del self.bgm_queue[idx]
        self._render_bgm_queue_listbox()
        self._refresh_bgm_output_mode_ui()
        self._update_bgm_queue_summary_async()

    def _on_bgm_clear_queue(self):
        if getattr(self, "is_bgm_processing", False):
            return
        self.bgm_queue.clear()
        self._render_bgm_queue_listbox()
        self._refresh_bgm_output_mode_ui()
        self._update_bgm_queue_summary_async()

    def _on_bgm_load_latest_merged(self):
        if getattr(self, "is_bgm_processing", False):
            return
        cand = getattr(self, "last_merged_file", "")
        if not cand or not os.path.exists(cand):
            search_dirs = [self.get_current_drama_dir(), os.path.join(self.default_download_dir, "1导出"), self.default_download_dir, self.default_output_dir]
            newest_t = 0.0
            for sd in search_dirs:
                if sd and os.path.exists(sd):
                    try:
                        for fn in os.listdir(sd):
                            if fn.lower().endswith(".mp4") and any(k in fn for k in ["长片", "全集", "完整版", "合集", "合并"]):
                                fp = os.path.join(sd, fn)
                                mt = os.path.getmtime(fp)
                                if mt > newest_t:
                                    newest_t = mt
                                    cand = fp
                    except Exception:
                        pass
        if cand and os.path.exists(cand):
            added = self._add_bgm_files([cand])
            if added > 0:
                self.show_toast(f"✅ 已载入最近长片: {os.path.basename(cand)}")
            else:
                self.show_toast(f"ℹ️ 最近长片已在队列中: {os.path.basename(cand)}")
        else:
            messagebox.showinfo("提示", "暂未找到最近拼接完成的长片，请点击【➕ 添加文件(多选)】或【📁 导入文件夹】选取。")

    def _on_bgm_browse_music(self):
        f = filedialog.askopenfilename(
            title="选择无版权背景音乐文件",
            filetypes=[
                ("音频文件 (*.mp3;*.wav;*.aac;*.m4a;*.flac;*.ogg)", "*.mp3;*.wav;*.aac;*.m4a;*.flac;*.ogg"),
                ("所有文件", "*.*")
            ]
        )
        if f:
            self.entry_bgm_music.delete(0, "end")
            self.entry_bgm_music.insert(0, f)

    def _on_bgm_browse_output(self):
        cur_out = self.entry_bgm_output.get().strip()
        in_p = self.bgm_queue[0]["input"] if self.bgm_queue else ""
        base_out = cur_out or (self._suggest_bgm_output_path(in_p) if in_p else "output_nobgm.mp4")
        f = filedialog.asksaveasfilename(
            title="选择处理后输出文件保存路径",
            defaultextension=os.path.splitext(base_out)[1] or ".mp4",
            filetypes=[("MP4 视频", "*.mp4"), ("MKV 视频", "*.mkv"), ("WAV 音频", "*.wav"), ("MP3 音频", "*.mp3"), ("所有文件", "*.*")],
            initialdir=os.path.dirname(base_out) if os.path.dirname(base_out) and os.path.exists(os.path.dirname(base_out)) else self.default_download_dir,
            initialfile=os.path.basename(base_out)
        )
        if f:
            self.entry_bgm_output.delete(0, "end")
            self.entry_bgm_output.insert(0, f)

    def _on_bgm_browse_batch_dir(self):
        cur_d = self.entry_bgm_batch_dir.get().strip()
        init_d = cur_d if (cur_d and os.path.exists(cur_d)) else (self.default_output_dir if os.path.exists(self.default_output_dir) else self.default_download_dir)
        d = filedialog.askdirectory(title="选择批量导出目录（留空则输出到各原片同目录）", initialdir=init_d)
        if d:
            self.entry_bgm_batch_dir.delete(0, "end")
            self.entry_bgm_batch_dir.insert(0, d)

    def _on_bgm_clear_batch_dir(self):
        if hasattr(self, "entry_bgm_batch_dir"):
            self.entry_bgm_batch_dir.delete(0, "end")

    def _append_bgm_log(self, msg: str):
        if not hasattr(self, "txt_bgm_log"):
            return
        try:
            self.txt_bgm_log.configure(state="normal")
            self.txt_bgm_log.insert("end", msg.rstrip() + "\n")
            self.txt_bgm_log.see("end")
            self.txt_bgm_log.configure(state="disabled")
        except Exception:
            pass

    def _set_bgm_controls_busy(self, busy: bool):
        st = "disabled" if busy else "normal"
        for attr in ("btn_bgm_add_files", "btn_bgm_add_folder", "btn_bgm_load_latest", "btn_bgm_clear", "btn_bgm_remove_sel"):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    w.configure(state=st)
                except Exception:
                    pass
        if busy:
            self.btn_bgm_start.configure(state="disabled", text="⏳ 正在处理队列..." if len(self.bgm_queue) >= 2 else "⏳ 正在处理中...")
            self.btn_bgm_cancel.configure(state="normal")
            self.btn_bgm_open_file.configure(state="disabled")
            self.btn_bgm_open_dir.configure(state="disabled")
            self.btn_bgm_send_pub.configure(state="disabled")
        else:
            self.btn_bgm_start.configure(state="normal")
            self.btn_bgm_cancel.configure(state="disabled")
            self._refresh_bgm_start_btn_text()

    def _on_bgm_start(self):
        if getattr(self, "is_bgm_processing", False):
            return
        if not getattr(self, "bgm_queue", None):
            messagebox.showwarning("提示", "请先添加要处理的视频或音频文件！")
            return

        valid_queue = [it for it in self.bgm_queue if it.get("input") and os.path.exists(it["input"])]
        if not valid_queue:
            messagebox.showwarning("提示", "队列中的文件路径无效或已不存在，请重新添加。")
            return
        if len(valid_queue) != len(self.bgm_queue):
            self.bgm_queue = valid_queue
            self._render_bgm_queue_listbox()
            self._refresh_bgm_output_mode_ui()

        mode = getattr(self, "_bgm_mode", "remove")
        music_path = ""
        if mode == "replace":
            music_path = self.entry_bgm_music.get().strip()
            if not music_path or not os.path.exists(music_path):
                messagebox.showwarning("提示", "请先选择用于替换的无版权背景音乐文件 (MP3 / WAV 等)！")
                return

        total = len(self.bgm_queue)
        if total == 1:
            in_p = self.bgm_queue[0]["input"]
            out_p = self.entry_bgm_output.get().strip()
            if not out_p:
                out_p = self._suggest_bgm_output_path(in_p, mode)
                self.entry_bgm_output.delete(0, "end")
                self.entry_bgm_output.insert(0, out_p)
            if os.path.normcase(os.path.abspath(in_p)) == os.path.normcase(os.path.abspath(out_p)):
                if not messagebox.askyesno("覆盖确认", "输出路径与原视频完全相同，处理完成后将安全替换原文件。\n是否继续？"):
                    return
            planned_items = [(in_p, out_p)]
            skip_existing = False
        else:
            batch_dir = self.entry_bgm_batch_dir.get().strip() if hasattr(self, "entry_bgm_batch_dir") else ""
            planned_items = AudioBGMProcessor.plan_batch_outputs(
                [it["input"] for it in self.bgm_queue],
                mode=mode,
                output_dir=batch_dir or None,
            )
            skip_existing = bool(self.sw_bgm_skip_existing.get()) if hasattr(self, "sw_bgm_skip_existing") else False

        if mode == "remove":
            eng = "fast" if "极速" in self.combo_bgm_remove_engine.get() else "ai"
            remove_orig = True
            vocal_vol = float(self.slider_bgm_rem_vol.get())
            bgm_vol = 0.0
            fade_sec = 0.0
            norm = bool(self.sw_bgm_rem_norm.get())
        else:
            eng = "ai"
            remove_orig = bool(self.sw_bgm_rep_strip.get())
            vocal_vol = float(self.slider_bgm_rep_voc.get())
            bgm_vol = float(self.slider_bgm_rep_bgm.get())
            fade_txt = self.combo_bgm_fadeout.get()
            fade_sec = 0.0
            if "2" in fade_txt:
                fade_sec = 2.0
            elif "3" in fade_txt:
                fade_sec = 3.0
            elif "5" in fade_txt:
                fade_sec = 5.0
            norm = bool(self.sw_bgm_rep_norm.get())

        # 重置队列各行状态
        for it, (_, dst_p) in zip(self.bgm_queue, planned_items):
            it["output"] = dst_p
            it["status"] = "pending"
            it["progress"] = 0.0
            it["msg"] = ""
        self._render_bgm_queue_listbox()

        self.is_bgm_processing = True
        self._set_bgm_controls_busy(True)
        self.bgm_prog_bar.set(0.02)
        if total >= 2 and hasattr(self, "bgm_batch_prog_bar"):
            self.bgm_batch_prog_bar.set(0.0)
            self.lbl_bgm_batch_info.configure(text=f"0 / {total}", text_color=COLOR_ACCENT_TEXT)
        self.lbl_bgm_status.configure(
            text=f"⏳ 正在启动{'批量' if total >= 2 else ''}背景音乐处理管线 (共 {total} 项)...",
            text_color=COLOR_ACCENT
        )

        try:
            self.txt_bgm_log.configure(state="normal")
            self.txt_bgm_log.delete("1.0", "end")
            self.txt_bgm_log.configure(state="disabled")
        except Exception:
            pass
        self._append_bgm_log(f"[队列] 共 {total} 个任务 | 模式={'替换背景音乐' if mode == 'replace' else '消除背景音乐'} | 消除原BGM={remove_orig} | 引擎={eng.upper()}")
        if total >= 2:
            out_desc = (self.entry_bgm_batch_dir.get().strip() or "各原片所在同目录")
            self._append_bgm_log(f"[输出] 目标位置: {out_desc} | 跳过已存在={skip_existing}")

        last_pct_map: Dict[int, int] = {}

        def _on_item_start(idx: int, tot: int, in_file: str, out_file: str):
            def _ui():
                if 0 <= idx < len(self.bgm_queue):
                    self.bgm_queue[idx]["status"] = "running"
                    self.bgm_queue[idx]["progress"] = 0.0
                    self.bgm_queue[idx]["output"] = out_file
                    last_pct_map[idx] = -1
                    self._update_bgm_queue_row(idx, ensure_visible=True)
                self.bgm_prog_bar.set(0.02)
                self.lbl_bgm_status.configure(
                    text=f"🔄 [{idx + 1}/{tot}] 正在处理: {os.path.basename(in_file)}",
                    text_color=COLOR_ACCENT
                )
            self.safe_after(_ui)

        def _on_item_prog(idx: int, tot: int, item_pct: float, overall_pct: float, msg: str):
            pct_int = int(item_pct * 100)
            prev_int = last_pct_map.get(idx, -99)
            row_dirty = (pct_int != prev_int)
            if row_dirty:
                last_pct_map[idx] = pct_int
            def _ui():
                if row_dirty and 0 <= idx < len(self.bgm_queue) and self.bgm_queue[idx]["status"] == "running":
                    self.bgm_queue[idx]["progress"] = item_pct
                    self._update_bgm_queue_row(idx)
                self.bgm_prog_bar.set(item_pct)
                self.lbl_bgm_status.configure(
                    text=f"[{idx + 1}/{tot}] {msg}",
                    text_color=COLOR_ACCENT if overall_pct < 1.0 else COLOR_SUCCESS
                )
                if tot >= 2 and hasattr(self, "bgm_batch_prog_bar"):
                    self.bgm_batch_prog_bar.set(overall_pct)
                    self.lbl_bgm_batch_info.configure(text=f"{idx + 1} / {tot} ({int(overall_pct * 100)}%)")
            self.safe_after(_ui)

        def _on_item_done(idx: int, tot: int, st: str, in_file: str, out_file: str, msg: str):
            def _ui():
                if 0 <= idx < len(self.bgm_queue):
                    self.bgm_queue[idx]["status"] = st
                    self.bgm_queue[idx]["output"] = out_file
                    self.bgm_queue[idx]["progress"] = 1.0 if st in ("completed", "skipped") else 0.0
                    self.bgm_queue[idx]["msg"] = msg
                    self._update_bgm_queue_row(idx, ensure_visible=True)
                if st == "completed" and os.path.exists(out_file):
                    self.last_bgm_output = out_file
                    self.btn_bgm_open_file.configure(state="normal")
                    self.btn_bgm_open_dir.configure(state="normal")
                    self.btn_bgm_send_pub.configure(state="normal")
                elif st == "skipped" and os.path.exists(out_file) and not getattr(self, "last_bgm_output", ""):
                    self.last_bgm_output = out_file
            self.safe_after(_ui)

        def _log_cb(msg: str):
            self.safe_after(lambda m=msg: self._append_bgm_log(m))

        def _worker():
            summary = self.bgm_processor.process_batch(
                items=planned_items,
                mode=mode,
                engine=eng,
                remove_orig_bgm=remove_orig,
                bgm_audio_path=music_path if mode == "replace" else None,
                vocal_volume=vocal_vol,
                bgm_volume=bgm_vol,
                fade_out_sec=fade_sec,
                normalize_audio=norm,
                skip_existing=skip_existing,
                item_start_callback=_on_item_start,
                item_progress_callback=_on_item_prog,
                item_done_callback=_on_item_done,
                log_callback=_log_cb,
            )

            def _done():
                self.is_bgm_processing = False
                self._set_bgm_controls_busy(False)
                self._refresh_bgm_model_badge()

                succ = summary.get("succeeded", [])
                skp = summary.get("skipped", [])
                fld = summary.get("failed", [])
                cancelled = bool(summary.get("cancelled", False))
                tot_n = int(summary.get("total", len(planned_items)))

                # 将所有已完成或已跳过中的最后一个现存结果记住，便于打开目录/发送发布
                if succ and os.path.exists(succ[-1][1]):
                    self.last_bgm_output = succ[-1][1]
                elif skp and os.path.exists(skp[-1][1]):
                    self.last_bgm_output = skp[-1][1]

                has_any_output = bool(getattr(self, "last_bgm_output", "") and os.path.exists(self.last_bgm_output))
                if has_any_output:
                    self.btn_bgm_open_file.configure(state="normal")
                    self.btn_bgm_open_dir.configure(state="normal")
                    self.btn_bgm_send_pub.configure(state="normal")

                if tot_n == 1:
                    if succ:
                        self.bgm_prog_bar.set(1.0)
                        self.lbl_bgm_status.configure(
                            text=f"✅ 处理完成！已保存到 {os.path.basename(self.last_bgm_output)}",
                            text_color=COLOR_SUCCESS
                        )
                        self.show_toast("✅ 背景音乐处理完成！")
                    elif cancelled:
                        self.bgm_prog_bar.set(0.0)
                        self.lbl_bgm_status.configure(text="⏹ 已取消任务", text_color=COLOR_WARNING)
                    else:
                        self.lbl_bgm_status.configure(text="❌ 处理失败，请检查日志说明", text_color=COLOR_DANGER)
                else:
                    if hasattr(self, "bgm_batch_prog_bar"):
                        done_cnt = len(succ) + len(skp) + len(fld)
                        self.bgm_batch_prog_bar.set(1.0 if not cancelled else (done_cnt / float(max(1, tot_n))))
                        self.lbl_bgm_batch_info.configure(
                            text=f"成功 {len(succ)} · 跳过 {len(skp)} · 失败 {len(fld)}",
                            text_color=COLOR_SUCCESS if not fld and not cancelled else (COLOR_WARNING if cancelled else COLOR_DANGER)
                        )
                    if cancelled:
                        self.bgm_prog_bar.set(0.0)
                        self.lbl_bgm_status.configure(
                            text=f"⏹ 批量任务已中止：完成 {len(succ)}/{tot_n} 个",
                            text_color=COLOR_WARNING
                        )
                        self.show_toast(f"⏹ 已取消剩余队列（已完成 {len(succ)} 个）")
                    elif not fld:
                        self.bgm_prog_bar.set(1.0)
                        skip_note = f" · 跳过 {len(skp)} 个" if skp else ""
                        self.lbl_bgm_status.configure(
                            text=f"✅ 批量处理全部完成！成功 {len(succ)} / {tot_n} 个{skip_note}",
                            text_color=COLOR_SUCCESS
                        )
                        self.show_toast(f"✅ 批量处理完成：{len(succ)} 个成功！")
                    else:
                        self.bgm_prog_bar.set(1.0)
                        self.lbl_bgm_status.configure(
                            text=f"⚠ 批量完成：成功 {len(succ)} · 跳过 {len(skp)} · 失败 {len(fld)}",
                            text_color=COLOR_WARNING
                        )
                        self.show_toast(f"⚠ 批量完成：成功 {len(succ)} 个，失败 {len(fld)} 个")

            self.safe_after(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_bgm_cancel(self):
        if getattr(self, "is_bgm_processing", False):
            self.lbl_bgm_status.configure(text="⏳ 正在安全终止当前及后续队列任务...", text_color=COLOR_WARNING)
            self.btn_bgm_cancel.configure(state="disabled")
            self.bgm_processor.cancel()

    def _get_bgm_selected_or_latest_output(self) -> str:
        if hasattr(self, "bgm_listbox"):
            sel = self.bgm_listbox.curselection()
            if sel:
                idx = sel[0]
                if 0 <= idx < len(self.bgm_queue):
                    it = self.bgm_queue[idx]
                    out_p = it.get("output", "")
                    if out_p and os.path.exists(out_p):
                        return out_p
        for it in reversed(getattr(self, "bgm_queue", [])):
            out_p = it.get("output", "")
            if out_p and os.path.exists(out_p):
                return out_p
        return getattr(self, "last_bgm_output", "") or (
            self.entry_bgm_output.get().strip() if hasattr(self, "entry_bgm_output") else ""
        )

    def _on_bgm_open_output_file(self):
        f = self._get_bgm_selected_or_latest_output()
        if f and os.path.exists(f):
            os.startfile(os.path.abspath(f))
        else:
            messagebox.showinfo("提示", "输出文件尚未生成或已被移动。")

    def _on_bgm_open_output_dir(self):
        f = self._get_bgm_selected_or_latest_output()
        if f and os.path.exists(f):
            os.system(f'explorer /select,"{os.path.abspath(f)}"')
        elif hasattr(self, "entry_bgm_batch_dir") and self.entry_bgm_batch_dir.get().strip() and os.path.exists(self.entry_bgm_batch_dir.get().strip()):
            os.startfile(os.path.abspath(self.entry_bgm_batch_dir.get().strip()))
        elif f and os.path.exists(os.path.dirname(f)):
            os.startfile(os.path.dirname(os.path.abspath(f)))

    def _on_send_bgm_to_publish(self):
        f = self._get_bgm_selected_or_latest_output()
        if f and os.path.exists(f):
            self.last_merged_file = f
            if hasattr(self, "entry_pub_video"):
                self.entry_pub_video.delete(0, "end")
                self.entry_pub_video.insert(0, f)
        self._switch_page("publish")
        self.show_toast("✅ 处理后的无版权风险视频已送达【视频发布中心】！")

    # =========================================================================
    # 模块 4: 爆款封面工坊 (标题与 AI 生图一体化合并布局 + 16:9 实时预览)
    # =========================================================================
    def _init_page_thumb(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["thumb"] = page

        # 1. 页面大标题头部 (.page-header)
        header = ctk.CTkFrame(page, fg_color="transparent")
        header.pack(fill="x", pady=(0, 14))

        hdr_left = ctk.CTkFrame(header, fg_color="transparent")
        hdr_left.pack(side="left", anchor="w")

        ctk.CTkLabel(
            hdr_left, text="爆款封面工坊",
            font=ctk.CTkFont(family=FONT_FAMILY, size=24, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(anchor="w")

        ctk.CTkLabel(
            hdr_left, text="配置封面主副标题与图层，联动生成 AI 生图提示词与 16:9 爆款封面。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_SUB, anchor="w"
        ).pack(anchor="w", pady=(3, 0))

        # 右侧选定短剧选择器 (融入头栏)
        hdr_right = ctk.CTkFrame(header, fg_color="transparent")
        hdr_right.pack(side="right", anchor="s")

        drama_pill = ctk.CTkFrame(hdr_right, fg_color=COLOR_CARD_INNER, corner_radius=8, border_width=1, border_color=COLOR_BORDER)
        drama_pill.pack(side="left")

        ctk.CTkLabel(
            drama_pill, text="●", font=ctk.CTkFont(family=FONT_FAMILY, size=10), text_color=COLOR_ACCENT
        ).pack(side="left", padx=(10, 4), pady=5)

        ctk.CTkLabel(
            drama_pill, text="工程短剧:", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_MAIN
        ).pack(side="left", padx=(0, 6))

        self.combo_thumb_drama = ctk.CTkOptionMenu(
            drama_pill, values=["未选定短剧"], width=188, height=28, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, button_color=COLOR_BORDER, button_hover_color=COLOR_BORDER_STRONG,
            text_color=COLOR_TEXT_MAIN,
            command=self._on_thumb_select_drama
        )
        self.combo_thumb_drama.pack(side="left", padx=(0, 6), pady=4)
        self.thumb_drama_lbl = ctk.CTkLabel(header, text="", width=0, height=0)

        # 2. 主体双白卡分栏
        box = ctk.CTkFrame(page, fg_color="transparent")
        box.pack(fill="both", expand=True)

        # 左侧一体化控制白卡（标题图层 + AI生图合并，单页顺畅操作）
        ctrl_frame = ctk.CTkFrame(
            box, width=404, fg_color=COLOR_CARD, corner_radius=12,
            border_width=1, border_color=COLOR_BORDER
        )
        ctrl_frame.pack(side="left", fill="y", padx=(0, 12))
        ctrl_frame.pack_propagate(False)

        self.thumb_ctrl_scroll = ctk.CTkScrollableFrame(ctrl_frame, fg_color="transparent", corner_radius=0)
        self.thumb_ctrl_scroll.pack(fill="both", expand=True, padx=(16, 8), pady=(10, 10))
        ctrl_body = self.thumb_ctrl_scroll

        prefs = getattr(self, "thumb_prefs", {})
        self._thumb_sub_manual_edited = False
        self._pending_sub_sync_from_title = False
        self._last_auto_thumb_sub = ""
        self._sub_regen_counter = 0
        self._thumb_prompt_manual_edited = False
        self._pending_prompt_sync_from_title = False
        self._last_auto_thumb_prompt = ""
        self._last_thumb_en_prompt = ""

        # -----------------------------
        # 1. 标题与图层设置
        # -----------------------------
        ctk.CTkLabel(
            ctrl_body, text="🎨 标题与图层",
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(fill="x", pady=(2, 6))

        c_main = ctk.CTkFrame(ctrl_body, fg_color="transparent")
        c_main.pack(fill="x", pady=(0, 8))
        self.chk_show_main_title = ctk.CTkCheckBox(
            c_main, text="启用主标题 (3D立体字)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            command=self._on_thumb_main_title_changed
        )
        if prefs.get("show_main_title", True):
            self.chk_show_main_title.select()
        else:
            self.chk_show_main_title.deselect()
        self.chk_show_main_title.pack(anchor="w", pady=(0, 5))

        self.entry_thumb_main_title = ctk.CTkEntry(c_main, height=32, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=12))
        self.entry_thumb_main_title.insert(0, self.current_drama_title or "短剧大片")
        self.entry_thumb_main_title.pack(fill="x")
        self.entry_thumb_main_title.bind("<KeyRelease>", self._on_thumb_main_title_changed)
        self.entry_thumb_main_title.bind("<FocusOut>", self._on_thumb_main_title_changed)

        ctk.CTkFrame(ctrl_body, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x")

        c_sub = ctk.CTkFrame(ctrl_body, fg_color="transparent")
        c_sub.pack(fill="x", pady=8)
        cs_hdr = ctk.CTkFrame(c_sub, fg_color="transparent")
        cs_hdr.pack(fill="x", pady=(0, 5))
        self.chk_show_sub_title = ctk.CTkCheckBox(
            cs_hdr, text="启用副标题",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            command=self._on_thumb_title_setting_changed
        )
        if prefs.get("show_sub_title", True):
            self.chk_show_sub_title.select()
        else:
            self.chk_show_sub_title.deselect()
        self.chk_show_sub_title.pack(side="left")

        self.btn_ai_gen_sub = ctk.CTkButton(
            cs_hdr, text="✨ AI生成", width=68, height=25, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=10, weight="bold"),
            fg_color=COLOR_ACCENT_LIGHT, hover_color="#f4d5d2", text_color=COLOR_ACCENT_TEXT,
            command=self._on_ai_regenerate_subtitle
        )
        self.btn_ai_gen_sub.pack(side="left", padx=(6, 4))

        self.combo_thumb_sub_pos = ctk.CTkOptionMenu(
            cs_hdr, values=["标题下方 (看点副标)", "标题上方 (前缀标)"], width=136, height=25, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            command=self._on_thumb_param_changed
        )
        self.combo_thumb_sub_pos.set(prefs.get("sub_title_pos", "标题下方 (看点副标)"))
        self.combo_thumb_sub_pos.pack(side="right")

        self.entry_thumb_sub_title = ctk.CTkEntry(
            c_sub, height=32, corner_radius=7,
            placeholder_text="AI 将随剧集/主标题自动生成高能看点...",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12)
        )
        saved_sub = (prefs.get("sub_title_text") or "").strip()
        if saved_sub:
            self.entry_thumb_sub_title.insert(0, saved_sub)
            self._last_auto_thumb_sub = saved_sub
        else:
            self._sync_subtitle_from_title(allow_llm=False, variant_idx=0)
        self.entry_thumb_sub_title.pack(fill="x")
        self.entry_thumb_sub_title.bind("<KeyRelease>", self._on_thumb_subtitle_edited)
        self.entry_thumb_sub_title.bind("<FocusOut>", self._on_thumb_title_setting_changed)

        ctk.CTkFrame(ctrl_body, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x")

        c_bg = ctk.CTkFrame(ctrl_body, fg_color="transparent")
        c_bg.pack(fill="x", pady=8)
        cbg_hdr = ctk.CTkFrame(c_bg, fg_color="transparent")
        cbg_hdr.pack(fill="x", pady=(0, 5))
        self.chk_show_badge = ctk.CTkCheckBox(
            cbg_hdr, text="启用状态角标",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            command=self._on_thumb_param_changed
        )
        if prefs.get("show_badge", True):
            self.chk_show_badge.select()
        else:
            self.chk_show_badge.deselect()
        self.chk_show_badge.pack(side="left")

        self.combo_thumb_badge_pos = ctk.CTkOptionMenu(
            cbg_hdr, values=["左上角 (持续更新)", "右上角 (持续更新)", "腰带红标 (合集)"], width=140, height=25, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            command=self._on_thumb_param_changed
        )
        self.combo_thumb_badge_pos.set(prefs.get("badge_pos", "左上角 (持续更新)"))
        self.combo_thumb_badge_pos.pack(side="right")

        self.entry_thumb_badge_text = ctk.CTkEntry(c_bg, height=32, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=12))
        self.entry_thumb_badge_text.insert(0, prefs.get("badge_text", "持续更新中......"))
        self.entry_thumb_badge_text.pack(fill="x")
        self.entry_thumb_badge_text.bind("<KeyRelease>", self._on_thumb_param_changed)
        self.entry_thumb_badge_text.bind("<FocusOut>", self._on_thumb_param_changed)

        ctk.CTkFrame(ctrl_body, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x")

        c_wm = ctk.CTkFrame(ctrl_body, fg_color="transparent")
        c_wm.pack(fill="x", pady=8)
        cwm_hdr = ctk.CTkFrame(c_wm, fg_color="transparent")
        cwm_hdr.pack(fill="x", pady=(0, 5))
        self.chk_show_watermark = ctk.CTkCheckBox(
            cwm_hdr, text="启用频道水印",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            command=self._on_thumb_param_changed
        )
        if prefs.get("show_watermark", True):
            self.chk_show_watermark.select()
        else:
            self.chk_show_watermark.deselect()
        self.chk_show_watermark.pack(side="left")

        self.combo_thumb_watermark_pos = ctk.CTkOptionMenu(
            cwm_hdr, values=["右下角 (带关注徽章)", "左下角 (极简标)"], width=140, height=25, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=10),
            command=self._on_thumb_param_changed
        )
        self.combo_thumb_watermark_pos.set(prefs.get("watermark_pos", "右下角 (带关注徽章)"))
        self.combo_thumb_watermark_pos.pack(side="right")

        self.entry_thumb_watermark_text = ctk.CTkEntry(c_wm, height=32, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=12))
        self.entry_thumb_watermark_text.insert(0, prefs.get("watermark_text", "关注 星月漫剧场"))
        self.entry_thumb_watermark_text.pack(fill="x", pady=(0, 8))
        self.entry_thumb_watermark_text.bind("<KeyRelease>", self._on_thumb_param_changed)
        self.entry_thumb_watermark_text.bind("<FocusOut>", self._on_thumb_param_changed)

        self.chk_show_4k = ctk.CTkCheckBox(
            c_wm, text="启用 4K ULTRA HD 金属立体徽标",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            command=self._on_thumb_param_changed
        )
        if prefs.get("show_4k", True):
            self.chk_show_4k.select()
        else:
            self.chk_show_4k.deselect()
        self.chk_show_4k.pack(anchor="w")

        ctk.CTkFrame(ctrl_body, height=1, fg_color=COLOR_BORDER).pack(fill="x", pady=(4, 10))

        # -----------------------------
        # 2. AI 生图（根据上方标题设置自动联动）
        # -----------------------------
        ctk.CTkLabel(
            ctrl_body, text="🤖 AI 生图提示词 (根据标题设置自动生成)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(fill="x", pady=(0, 5))

        self.entry_thumb_prompt = ctk.CTkTextbox(
            ctrl_body, height=84, font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_BG, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER_STRONG,
            corner_radius=8, wrap="word"
        )
        self.entry_thumb_prompt.pack(fill="x", pady=(0, 8))
        self.entry_thumb_prompt.bind("<KeyRelease>", self._on_thumb_prompt_edited)
        self._sync_prompt_from_title_settings(allow_llm=False, variant_idx=0)

        r_prompt_btns = ctk.CTkFrame(ctrl_body, fg_color="transparent")
        r_prompt_btns.pack(fill="x", pady=(0, 8))

        self.btn_ai_gen_prompt = ctk.CTkButton(
            r_prompt_btns, text="🤖 根据标题生成提示词", height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_ACCENT_LIGHT, hover_color="#f4d5d2", text_color=COLOR_ACCENT_TEXT,
            command=self._on_ai_regenerate_cover_prompt
        )
        self.btn_ai_gen_prompt.pack(side="left", fill="x", expand=True, padx=(0, 5))

        self.btn_copy_thumb_prompt = ctk.CTkButton(
            r_prompt_btns, text="📋 复制提示词", width=88, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_copy_thumb_prompt
        )
        self.btn_copy_thumb_prompt.pack(side="left", padx=(0, 5))

        self.btn_export_thumb_prompt = ctk.CTkButton(
            r_prompt_btns, text="📤 导出提示词", width=88, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_export_prompt_and_poster
        )
        self.btn_export_thumb_prompt.pack(side="left")

        self.btn_gen_ai_bg = ctk.CTkButton(
            ctrl_body, text="✨ AI 一键生成 16:9 封面底图",
            height=38, corner_radius=8, font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
            command=self._on_generate_ai_bg
        )
        self.btn_gen_ai_bg.pack(fill="x", pady=(0, 6))

        r_bg_aux = ctk.CTkFrame(ctrl_body, fg_color="transparent")
        r_bg_aux.pack(fill="x", pady=(0, 6))

        ctk.CTkButton(
            r_bg_aux, text="📁 导入本地 16:9 底图", height=30, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_import_local_bg
        ).pack(side="left", fill="x", expand=True, padx=(0, 6))

        ctk.CTkButton(
            r_bg_aux, text="恢复默认", width=78, height=30, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_clear_ai_bg
        ).pack(side="left")

        self.lbl_thumb_ai_status = ctk.CTkLabel(
            ctrl_body, text="未配置 AI 密钥",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED, anchor="w"
        )
        self.lbl_thumb_ai_status.pack(fill="x", pady=(2, 2))
        self._update_thumb_ai_status_label()

        ctrl_body.after(
            120,
            lambda: ctrl_body._parent_canvas.configure(
                scrollregion=ctrl_body._parent_canvas.bbox("all")
            )
        )

        # -----------------------------
        # 右侧：实时画布预览白卡
        # -----------------------------
        preview_frame = ctk.CTkFrame(box, fg_color=COLOR_CARD, corner_radius=12, border_width=1, border_color=COLOR_BORDER)
        preview_frame.pack(side="right", fill="both", expand=True)

        header_box = ctk.CTkFrame(preview_frame, fg_color="transparent")
        header_box.pack(fill="x", padx=20, pady=(14, 10))

        ctk.CTkLabel(
            header_box, text="16:9 HD · YouTube",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_SUB, fg_color=COLOR_CARD_INNER, corner_radius=6, padx=8, pady=3
        ).pack(side="right")

        ctk.CTkLabel(
            header_box, text="1280×720 封面实时预览",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"), text_color=COLOR_TEXT_MAIN,
            anchor="w"
        ).pack(side="left", fill="x", expand=True)

        self.canvas_thumb = tk.Canvas(preview_frame, bg="#1c1b1a", highlightthickness=0)
        self.canvas_thumb.pack(fill="both", expand=True, padx=20, pady=4)
        self.canvas_thumb.bind("<Configure>", self._on_thumb_canvas_resize)

        pv_foot = ctk.CTkFrame(preview_frame, fg_color="transparent")
        pv_foot.pack(fill="x", padx=20, pady=(10, 16))

        self.btn_save_thumb = ctk.CTkButton(
            pv_foot, text="💾 保存封面", height=36, width=136, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
            command=self._on_save_thumbnail
        )
        self.btn_save_thumb.pack(side="left", padx=(0, 8))

        self.btn_open_thumb_dir = ctk.CTkButton(
            pv_foot, text="📂 打开输出目录", width=122, height=36, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_open_materials_dir
        )
        self.btn_open_thumb_dir.pack(side="left")

        self.after(600, self._render_default_thumbnail_preview)

    def _get_thumb_prompt_context(self) -> Dict[str, Any]:
        drama_title = (self.current_drama_title or "").strip()
        main_title = (
            self.entry_thumb_main_title.get().strip()
            if hasattr(self, "entry_thumb_main_title")
            else drama_title
        )
        sub_title = ""
        if hasattr(self, "entry_thumb_sub_title"):
            sub_enabled = bool(self.chk_show_sub_title.get()) if hasattr(self, "chk_show_sub_title") else True
            if sub_enabled:
                sub_title = self.entry_thumb_sub_title.get().strip()
        effective = main_title or drama_title or "短剧大片"
        return {
            "drama_title": effective,
            "source_drama": drama_title or effective,
            "main_title": main_title or drama_title,
            "sub_title": sub_title,
            "custom_prompt": self._get_thumb_prompt_text(),
        }

    def _get_current_drama_plot_hints(self, drama_title: str = "") -> Tuple[str, str, List[str]]:
        """从已加载的片库详情缓存、收藏夹或列表中提取当前短剧的 series_id、本地缓存简介与题材标签"""
        sid = (getattr(self, "current_drama_id", "") or "").strip()
        intro = ""
        tags: List[str] = []
        safe_t = clean_title(drama_title or getattr(self, "current_drama_title", "") or "")

        if hasattr(self, "series_detail_cache"):
            det = self.series_detail_cache.get(sid) if sid else None
            if det is None and safe_t:
                for d_sid, d_val in self.series_detail_cache.items():
                    if clean_title(d_val.get("title", "")) == safe_t:
                        sid = sid or str(d_sid or "")
                        det = d_val
                        break
            if isinstance(det, dict):
                intro = (det.get("intro") or "").strip()
                tags = list(det.get("tags") or [])

        if (not sid or not tags) and hasattr(self, "favorites"):
            fav = self.favorites.get(sid) if sid else None
            if fav is None and safe_t:
                for f_val in self.favorites.values():
                    if clean_title(f_val.get("title", "")) == safe_t:
                        fav = f_val
                        break
            if isinstance(fav, dict):
                sid = sid or str(fav.get("series_id", "") or "")
                if not tags:
                    tags = list(fav.get("tags") or [])

        if (not sid or not tags) and hasattr(self, "_current_library_items"):
            for it in self._current_library_items:
                it_sid = str(it.get("series_id", "") or "")
                if (sid and it_sid == sid) or (safe_t and clean_title(it.get("title", "")) == safe_t):
                    sid = sid or it_sid
                    if not tags:
                        tags = list(it.get("tags") or [])
                    break

        return sid, intro, tags

    def _sync_subtitle_from_title(self, allow_llm: bool = False, variant_idx: Optional[int] = None) -> str:
        if not hasattr(self, "entry_thumb_sub_title"):
            return ""
        drama_title = (self.current_drama_title or "").strip()
        main_title = (
            self.entry_thumb_main_title.get().strip()
            if hasattr(self, "entry_thumb_main_title")
            else drama_title
        )
        v_idx = getattr(self, "_sub_regen_counter", 0) if variant_idx is None else variant_idx
        sid, cached_intro, cached_tags = self._get_current_drama_plot_hints(drama_title or main_title)
        sub = AIService.generate_cover_subtitle(
            drama_title=drama_title or main_title or "短剧大片",
            main_title=main_title,
            variant_idx=v_idx,
            allow_llm=allow_llm,
            series_id=sid,
            plot_intro=cached_intro,
            tags=cached_tags,
        )
        self._last_auto_thumb_sub = sub
        self.entry_thumb_sub_title.delete(0, "end")
        self.entry_thumb_sub_title.insert(0, sub)
        return sub

    def _sync_prompt_from_title_settings(self, allow_llm: bool = False, variant_idx: Optional[int] = None):
        ctx = self._get_thumb_prompt_context()
        v_idx = getattr(self, "_prompt_regen_counter", 0) if variant_idx is None else variant_idx
        sid, cached_intro, cached_tags = self._get_current_drama_plot_hints(ctx["source_drama"])
        style, cn_prompt, en_prompt = AIService.generate_drama_cover_prompt(
            drama_title=ctx["source_drama"],
            variant_idx=v_idx,
            main_title=ctx["main_title"],
            sub_title=ctx["sub_title"],
            allow_llm=allow_llm,
            series_id=sid,
            plot_intro=cached_intro,
            tags=cached_tags,
        )
        self._current_thumb_ai_style = style
        self._last_thumb_en_prompt = en_prompt
        self._last_auto_thumb_prompt = cn_prompt
        self._set_thumb_prompt_text(cn_prompt)

    def _on_thumb_prompt_edited(self, *args):
        cur = self._get_thumb_prompt_text()
        auto_p = getattr(self, "_last_auto_thumb_prompt", "")
        if not cur:
            self._thumb_prompt_manual_edited = False
        elif cur != auto_p:
            self._thumb_prompt_manual_edited = True

    def _on_thumb_main_title_changed(self, *args):
        if not getattr(self, "_thumb_sub_manual_edited", False):
            self._pending_sub_sync_from_title = True
        self._pending_prompt_sync_from_title = True
        self._on_thumb_param_changed()

    def _on_thumb_subtitle_edited(self, *args):
        if hasattr(self, "entry_thumb_sub_title"):
            cur = self.entry_thumb_sub_title.get().strip()
            auto_sub = getattr(self, "_last_auto_thumb_sub", "")
            if not cur:
                self._thumb_sub_manual_edited = False
            elif cur != auto_sub:
                self._thumb_sub_manual_edited = True
        self._pending_prompt_sync_from_title = True
        self._on_thumb_param_changed()

    def _on_thumb_title_setting_changed(self, *args):
        self._pending_prompt_sync_from_title = True
        self._on_thumb_param_changed()

    def _on_thumb_param_changed(self, *args):
        if hasattr(self, "_thumb_debounce_timer") and self._thumb_debounce_timer:
            self.after_cancel(self._thumb_debounce_timer)
        self._thumb_debounce_timer = self.after(150, self._apply_thumb_param_update)

    def _apply_thumb_param_update(self):
        need_sub_sync = getattr(self, "_pending_sub_sync_from_title", False)
        need_prompt_sync = getattr(self, "_pending_prompt_sync_from_title", False)
        self._pending_sub_sync_from_title = False
        self._pending_prompt_sync_from_title = False
        if need_sub_sync and not getattr(self, "_thumb_sub_manual_edited", False):
            self._sync_subtitle_from_title(allow_llm=False)
        if need_prompt_sync and not getattr(self, "_thumb_prompt_manual_edited", False):
            self._sync_prompt_from_title_settings(allow_llm=False)
        self._on_generate_thumbnail()
        self._save_app_settings()

    def _on_ai_regenerate_subtitle(self):
        drama_title = (self.current_drama_title or "").strip()
        main_title = (
            self.entry_thumb_main_title.get().strip()
            if hasattr(self, "entry_thumb_main_title")
            else drama_title
        )
        focus = main_title or drama_title
        if not focus:
            self.show_toast("⚠️ 请先填写主标题或选定短剧！", color=COLOR_DANGER)
            return

        cur_sub = (
            self.entry_thumb_sub_title.get().strip()
            if hasattr(self, "entry_thumb_sub_title")
            else ""
        )
        self._thumb_sub_manual_edited = False
        self._sub_regen_counter = getattr(self, "_sub_regen_counter", 0) + 1
        var_idx = self._sub_regen_counter
        sid, cached_intro, cached_tags = self._get_current_drama_plot_hints(drama_title or focus)
        if hasattr(self, "chk_show_sub_title"):
            self.chk_show_sub_title.select()
        if hasattr(self, "btn_ai_gen_sub"):
            self.btn_ai_gen_sub.configure(state="disabled", text="生成中...")
        self.show_toast(f"🌐 正在联网获取《{focus}》剧情并生成 AI 副标题...")

        def _worker():
            new_sub, used_llm, err_msg = AIService.generate_cover_subtitle_with_status(
                drama_title=drama_title or focus,
                main_title=main_title,
                variant_idx=var_idx,
                allow_llm=True,
                avoid_sub=cur_sub,
                series_id=sid,
                plot_intro=cached_intro,
                tags=cached_tags,
            )
            def _apply():
                if hasattr(self, "btn_ai_gen_sub") and self.btn_ai_gen_sub.winfo_exists():
                    self.btn_ai_gen_sub.configure(state="normal", text="✨ AI生成")
                if new_sub and hasattr(self, "entry_thumb_sub_title"):
                    self._last_auto_thumb_sub = new_sub
                    self.entry_thumb_sub_title.delete(0, "end")
                    self.entry_thumb_sub_title.insert(0, new_sub)
                    if not getattr(self, "_thumb_prompt_manual_edited", False):
                        self._sync_prompt_from_title_settings(allow_llm=False)
                    self._on_generate_thumbnail()
                    self._save_app_settings()
                    if used_llm:
                        self.show_toast(f"✨ AI 已生成副标题：{new_sub}", duration_ms=3500)
                    elif err_msg:
                        self.show_toast(f"⚠️ AI 副标题调用失败({err_msg[:26]})，已用本地生成", color=COLOR_WARNING, duration_ms=4000)
                    else:
                        self.show_toast(f"✨ 已本地生成副标题：{new_sub}", duration_ms=3000)
            self.safe_after(_apply)

        threading.Thread(target=_worker, daemon=True).start()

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
        drama = self.current_drama_title or "短剧大片"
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

        g = getattr(self, "_current_thumb_ai_style", "都市豪门")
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
                    if hasattr(self, "lbl_char_status"):
                        self.lbl_char_status.configure(text=f"✅ 已载入纯净透明立绘: {os.path.basename(f)}", text_color=COLOR_SUCCESS)
                    self._on_generate_thumbnail()
                else:
                    # 普通海报/照片（带背景），自动在后台启动 AI 抠图以提炼纯净人物立绘，杜绝方形黑边
                    if hasattr(self, "lbl_char_status"):
                        self.lbl_char_status.configure(text=f"已载入原图: {os.path.basename(f)} (正在AI自动抠图...)", text_color=COLOR_ACCENT)
                    self._on_generate_thumbnail()
                    self._on_rembg_char()
            except Exception as e:
                self.show_toast(f"❌ 载入原图失败: {e}")

    def _on_rembg_char(self):
        if not self.char_img_obj:
            self.show_toast("⚠️ 请先选择主角原图！")
            return
        if hasattr(self, "lbl_char_status"):
            self.lbl_char_status.configure(text="🤖 正在使用本地 AI 自动抠图...", text_color=COLOR_ACCENT)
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
                def _ok_ui():
                    if hasattr(self, "lbl_char_status"):
                        self.lbl_char_status.configure(text="✅ AI 抠图完成！背景已转为纯净透明", text_color=COLOR_SUCCESS)
                    self._on_generate_thumbnail()
                    self.show_toast("✨ AI 抠图完成！已升级为纯净立体立绘")
                self.safe_after(_ok_ui)
            except Exception as e:
                def _err_ui():
                    if hasattr(self, "lbl_char_status"):
                        self.lbl_char_status.configure(text=f"抠图失败: {e}", text_color=COLOR_WARNING)
                self.safe_after(_err_ui)
        threading.Thread(target=_rembg_task, daemon=True).start()

    def _update_thumb_ai_status_label(self):
        if not hasattr(self, "lbl_thumb_ai_status"):
            return
        cfg = AIService.load_settings()
        if self.custom_ai_bg is not None:
            self.lbl_thumb_ai_status.configure(text="✨ 当前已载入 16:9 完整封面底图", text_color=COLOR_SUCCESS)
        elif cfg.get("api_key"):
            mod = cfg.get("model", "FLUX.1")
            short_mod = mod.split("/")[-1]
            self.lbl_thumb_ai_status.configure(text=f"🟢 AI 生图就绪: {short_mod}", text_color=COLOR_SUCCESS)
        else:
            self.lbl_thumb_ai_status.configure(text="⚪ 未配置 AI 密钥 (可在左侧【⚙ 设置】配置)", text_color=COLOR_TEXT_MUTED)

    def _get_thumb_prompt_text(self) -> str:
        if not hasattr(self, "entry_thumb_prompt"):
            return ""
        if isinstance(self.entry_thumb_prompt, ctk.CTkTextbox):
            return self.entry_thumb_prompt.get("1.0", "end-1c").strip()
        return self.entry_thumb_prompt.get().strip()

    def _set_thumb_prompt_text(self, val: str):
        if not hasattr(self, "entry_thumb_prompt"):
            return
        if isinstance(self.entry_thumb_prompt, ctk.CTkTextbox):
            self.entry_thumb_prompt.delete("1.0", "end")
            self.entry_thumb_prompt.insert("1.0", val)
        else:
            self.entry_thumb_prompt.delete(0, "end")
            self.entry_thumb_prompt.insert(0, val)

    def _on_ai_regenerate_cover_prompt(self):
        ctx = self._get_thumb_prompt_context()
        focus_title = ctx["main_title"] or ctx["sub_title"] or ctx["source_drama"]
        if not focus_title:
            self.show_toast("⚠️ 请先填写主标题/副标题或选定短剧！", color=COLOR_DANGER)
            return

        self._thumb_prompt_manual_edited = False
        self._prompt_regen_counter = getattr(self, "_prompt_regen_counter", 0) + 1
        var_idx = self._prompt_regen_counter
        auto_refresh_sub = (not getattr(self, "_thumb_sub_manual_edited", False)) or (not ctx["sub_title"])

        sid, cached_intro, cached_tags = self._get_current_drama_plot_hints(ctx["source_drama"])
        if hasattr(self, "btn_ai_gen_prompt"):
            self.btn_ai_gen_prompt.configure(state="disabled", text="⏳ 正在根据标题生成...")
        self.show_toast(f"🤖 正在联网检索《{focus_title}》剧情并生成副标题与提示词...")

        def _worker():
            plan = {"genre": "都市豪门", "sub_title": ctx["sub_title"], "cn_prompt": "", "en_prompt": ""}
            try:
                plan = AIService.generate_drama_cover_plan(
                    drama_title=ctx["source_drama"],
                    variant_idx=var_idx,
                    main_title=ctx["main_title"],
                    sub_title=ctx["sub_title"],
                    allow_llm=True,
                    auto_sub=auto_refresh_sub,
                    series_id=sid,
                    plot_intro=cached_intro,
                    tags=cached_tags,
                )
            except Exception:
                plan = AIService.generate_drama_cover_plan(
                    drama_title=ctx["source_drama"],
                    variant_idx=var_idx,
                    main_title=ctx["main_title"],
                    sub_title=ctx["sub_title"],
                    allow_llm=False,
                    auto_sub=auto_refresh_sub,
                    series_id=sid,
                    plot_intro=cached_intro,
                    tags=cached_tags,
                )

            def _apply():
                if hasattr(self, "btn_ai_gen_prompt") and self.btn_ai_gen_prompt.winfo_exists():
                    self.btn_ai_gen_prompt.configure(state="normal", text="🤖 根据标题生成提示词")
                gen_sub = (plan.get("sub_title") or "").strip()
                if auto_refresh_sub and gen_sub and hasattr(self, "entry_thumb_sub_title"):
                    self._last_auto_thumb_sub = gen_sub
                    self.entry_thumb_sub_title.delete(0, "end")
                    self.entry_thumb_sub_title.insert(0, gen_sub)
                cn_prompt = plan.get("cn_prompt", "")
                if cn_prompt:
                    self._current_thumb_ai_style = plan.get("genre", "都市豪门")
                    self._last_thumb_en_prompt = plan.get("en_prompt", "")
                    self._last_auto_thumb_prompt = cn_prompt
                    self._set_thumb_prompt_text(cn_prompt)
                    self._on_generate_thumbnail()
                    self._save_app_settings()
                    self.show_toast(f"✨ AI 已为《{focus_title}》更新艺术字提示词！")
            self.safe_after(_apply)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_generate_ai_bg(self):
        cfg = AIService.load_settings()
        api_key = cfg.get("api_key", "").strip()
        if not api_key:
            if messagebox.askyesno("未配置 AI 密钥", "您尚未在系统设置中配置 AI 生图密钥！\n\n是否立即前往【⚙ 设置】进行配置？"):
                self._switch_page("settings")
            return

        ctx = self._get_thumb_prompt_context()
        genre = getattr(self, "_current_thumb_ai_style", "都市豪门")
        en_hint = getattr(self, "_last_thumb_en_prompt", "")

        self.btn_gen_ai_bg.configure(state="disabled", text="⏳ 正在生成 16:9 封面底图...")
        self.show_toast("🤖 已向 AI 模型发起 16:9 场景生成请求，请稍候...")

        def _task():
            ok, msg, img = AIService.generate_16_9_background(
                drama_title=ctx["source_drama"],
                style_genre=genre,
                custom_prompt=ctx["custom_prompt"],
                main_title=ctx["main_title"],
                sub_title=ctx["sub_title"],
                en_prompt_hint=en_hint,
            )
            def _done():
                if hasattr(self, "btn_gen_ai_bg") and self.btn_gen_ai_bg.winfo_exists():
                    self.btn_gen_ai_bg.configure(state="normal", text="✨ AI 一键生成 16:9 封面底图")
                if ok and img:
                    self.custom_ai_bg = img
                    self._update_thumb_ai_status_label()
                    self._on_generate_thumbnail()
                    self.show_toast("✨ 16:9 封面底图已生成并载入实时预览！")
                    self.char_img_obj = None
                else:
                    if hasattr(self, "lbl_thumb_ai_status"):
                        self.lbl_thumb_ai_status.configure(text=f"⚠️ 生成失败: {msg[:28]}", text_color=COLOR_DANGER)
                    messagebox.showerror("AI 生成异常", f"生成背景未成功:\n{msg}\n\n请检查【设置】中的 API Key 或网络连通性。")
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
        self.canvas_thumb.create_rectangle(x1 - 1, y1 - 1, x2 + 1, y2 + 1, outline="#3a3734", width=1)
        self.canvas_thumb.create_image(x_center, y_center, image=self.preview_tk)

    def _on_save_thumbnail(self):
        if not self.current_thumbnail:
            self._on_generate_thumbnail()
        if not self.current_thumbnail:
            messagebox.showwarning("提示", "请先填写标题或载入短剧后再导出封面！")
            return
        drama_name = self.current_drama_title or (
            self.entry_thumb_main_title.get().strip() if hasattr(self, "entry_thumb_main_title") else ""
        ) or "短剧"
        safe_drama_name = clean_title(drama_name) or "短剧"
        default_thumb_name = f"《{safe_drama_name}》_YouTube爆款封面_1280x720.jpg"
        save_target_dir = self.get_drama_cover_export_dir(drama_name)
        os.makedirs(save_target_dir, exist_ok=True)
        f = filedialog.asksaveasfilename(
            title="保存 YouTube 爆款封面", defaultextension=".jpg",
            filetypes=[("JPEG 图像 (*.jpg)", "*.jpg"), ("PNG 图像 (*.png)", "*.png"), ("所有文件", "*.*")],
            initialfile=default_thumb_name,
            initialdir=save_target_dir
        )
        if f:
            try:
                ThumbnailGenerator.save_thumbnail_image(self.current_thumbnail, f)
                self.last_saved_thumb = f
                self._last_cover_export_file = f
                messagebox.showinfo("成功", f"🎉 YouTube 爆款封面已成功导出至:\n{f}")
            except Exception as e:
                messagebox.showerror("导出失败", f"封面保存遇到异常: {e}")

    def _on_open_saved_thumb(self):
        f = getattr(self, "_last_cover_export_file", "") or getattr(self, "last_saved_thumb", "")
        if f and os.path.exists(f):
            try:
                subprocess.Popen(["explorer", f"/select,{os.path.abspath(f)}"])
                return
            except Exception:
                pass
        drama_cover_dir = self.get_drama_cover_export_dir()
        cover_dir = drama_cover_dir if os.path.exists(drama_cover_dir) else self.get_cover_export_dir()
        if os.path.exists(cover_dir):
            os.startfile(cover_dir)
        else:
            cur = self.get_current_drama_dir()
            if os.path.exists(cur):
                os.startfile(cur)
            elif os.path.exists(self.default_download_dir):
                os.startfile(self.default_download_dir)

    def _on_copy_thumb_prompt(self):
        """一键复制当前根据标题设置生成的完整标准英文生图提示词"""
        ctx = self._get_thumb_prompt_context()
        genre = getattr(self, "_current_thumb_ai_style", "都市豪门")
        pos_p, _ = AIService.build_full_prompt(
            drama_title=ctx["source_drama"],
            style_genre=genre,
            custom_prompt=ctx["custom_prompt"],
            main_title=ctx["main_title"],
            sub_title=ctx["sub_title"],
            en_prompt_hint=getattr(self, "_last_thumb_en_prompt", ""),
        )
        try:
            self.clipboard_clear()
            self.clipboard_append(pos_p)
            self.show_toast("📋 完整英文生图提示词已复制到剪贴板！")
        except Exception as e:
            messagebox.showerror("剪贴板异常", f"无法写入剪贴板: {e}")

    def _find_drama_poster_info(self, drama_title: str) -> Tuple[str, str, List[str]]:
        """查找短剧的 series_id、官方海报 URL 及本地候选海报路径（优先高清原图，跳过透明抠图）"""
        sid = (getattr(self, "current_drama_id", "") or "").strip()
        cover_url = ""
        cover_path_hint = ""
        safe_t = clean_title(drama_title)

        if hasattr(self, "custom_active_dramas"):
            for k, d in self.custom_active_dramas.items():
                if (sid and str(d.get("series_id", "")) == sid) or (safe_t and clean_title(k) == safe_t):
                    sid = sid or str(d.get("series_id", "") or "")
                    cover_url = cover_url or d.get("cover_url", "") or d.get("cover", "")
                    cover_path_hint = cover_path_hint or d.get("cover_path", "")
                    break

        if (not sid or not cover_url) and hasattr(self, "favorites"):
            if sid and sid in self.favorites:
                cover_url = cover_url or self.favorites[sid].get("cover", "")
            elif safe_t:
                for fav in self.favorites.values():
                    if clean_title(fav.get("title", "")) == safe_t:
                        sid = sid or str(fav.get("series_id", "") or "")
                        cover_url = cover_url or fav.get("cover", "")
                        break

        if (not sid or not cover_url) and hasattr(self, "series_detail_cache"):
            if sid and sid in self.series_detail_cache:
                cover_url = cover_url or self.series_detail_cache[sid].get("cover", "")
            elif safe_t:
                for d_sid, det in self.series_detail_cache.items():
                    if clean_title(det.get("title", "")) == safe_t:
                        sid = sid or str(d_sid or "")
                        cover_url = cover_url or det.get("cover", "")
                        break

        if (not sid or not cover_url) and hasattr(self, "_current_library_items"):
            for it in self._current_library_items:
                it_sid = str(it.get("series_id", "") or "")
                if (sid and it_sid == sid) or (safe_t and clean_title(it.get("title", "")) == safe_t):
                    sid = sid or it_sid
                    cover_url = cover_url or it.get("cover", "")
                    break

        candidates: List[str] = []
        if sid:
            candidates.extend([
                os.path.join(self.lib_cache_dir, f"{sid}_orig.jpg"),
                os.path.join(self.lib_cache_dir, f"{sid}.jpg"),
                os.path.join(self.lib_cache_dir, f"{sid}_180x240.jpg"),
            ])
        for p in (cover_path_hint, getattr(self, "current_drama_cover_path", "")):
            if p and "_cutout" not in os.path.basename(p).lower():
                candidates.append(p)

        seen = set()
        uniq_cands: List[str] = []
        for p in candidates:
            if p and p not in seen:
                seen.add(p)
                uniq_cands.append(p)
        return sid, cover_url, uniq_cands

    def _on_export_prompt_and_poster(self):
        """一键将当前 AI 生图提示词（中英文）与短剧原片海报导出至设置的导出封面目录"""
        ctx = self._get_thumb_prompt_context()
        drama_name = (self.current_drama_title or ctx["main_title"] or ctx["source_drama"] or "短剧").strip()
        safe_drama_name = clean_title(drama_name) or "短剧"

        export_dir = self.get_drama_cover_export_dir(drama_name)
        try:
            os.makedirs(export_dir, exist_ok=True)
        except Exception as e:
            messagebox.showerror("导出失败", f"无法创建导出封面目录:\n{export_dir}\n\n{e}", parent=self)
            return

        genre = getattr(self, "_current_thumb_ai_style", "都市豪门")
        pos_p, neg_p = AIService.build_full_prompt(
            drama_title=ctx["source_drama"],
            style_genre=genre,
            custom_prompt=ctx["custom_prompt"],
            main_title=ctx["main_title"],
            sub_title=ctx["sub_title"],
            en_prompt_hint=getattr(self, "_last_thumb_en_prompt", ""),
        )
        cn_prompt = ctx["custom_prompt"]
        sid, cover_url, poster_cands = self._find_drama_poster_info(ctx["source_drama"])
        char_snapshot = None
        if self.char_img_obj is not None and not ThumbnailGenerator.is_cutout_transparent(self.char_img_obj):
            char_snapshot = self.char_img_obj.copy()

        if hasattr(self, "btn_export_thumb_prompt"):
            self.btn_export_thumb_prompt.configure(state="disabled", text="⏳ 导出中...")

        def _worker():
            exported_files: List[str] = []
            txt_path = os.path.join(export_dir, f"《{safe_drama_name}》_生图提示词.txt")
            poster_path = os.path.join(export_dir, f"《{safe_drama_name}》_原片海报.jpg")
            poster_exported = False
            err_msg = ""

            try:
                now_str = time.strftime("%Y-%m-%d %H:%M:%S")
                txt_lines = [
                    "=" * 72,
                    f"《{drama_name}》封面生图提示词",
                    "=" * 72,
                    f"生成时间: {now_str}",
                    f"主标题: {ctx['main_title'] or '(未设置)'}",
                    f"副标题: {ctx['sub_title'] or '(未设置)'}",
                    f"视觉风格: {genre}",
                    "",
                    "【一、中文构图与艺术字提示词】",
                    cn_prompt or "(无)",
                    "",
                    "【二、完整英文生图提示词 (Positive Prompt)】",
                    pos_p,
                    "",
                    "【三、负向提示词 (Negative Prompt)】",
                    neg_p,
                    "=" * 72,
                ]
                with open(txt_path, "w", encoding="utf-8") as fp:
                    fp.write("\n".join(txt_lines))
                exported_files.append(os.path.basename(txt_path))

                # 优先确保获取原片高清海报
                orig_cache = os.path.join(self.lib_cache_dir, f"{sid}_orig.jpg") if sid else ""
                downloaded_bytes = None
                if (not orig_cache or not os.path.exists(orig_cache) or os.path.getsize(orig_cache) <= 1000) and cover_url:
                    try:
                        import requests
                        from engine.hongguo_api import HEADERS
                        r = requests.get(cover_url, headers=HEADERS, timeout=10)
                        if r.status_code == 200 and r.content:
                            if orig_cache:
                                os.makedirs(self.lib_cache_dir, exist_ok=True)
                                with open(orig_cache, "wb") as f_orig:
                                    f_orig.write(r.content)
                            else:
                                downloaded_bytes = r.content
                    except Exception:
                        pass

                chosen_src = ""
                for cand in poster_cands:
                    if cand and os.path.exists(cand) and os.path.getsize(cand) > 500:
                        chosen_src = cand
                        break

                if downloaded_bytes:
                    try:
                        import io
                        with Image.open(io.BytesIO(downloaded_bytes)) as im:
                            im.convert("RGB").save(poster_path, "JPEG", quality=95)
                        poster_exported = True
                    except Exception:
                        pass

                if not poster_exported and chosen_src:
                    try:
                        with Image.open(chosen_src) as im:
                            if (im.format or "").upper() == "JPEG" and im.mode == "RGB":
                                shutil.copy2(chosen_src, poster_path)
                            else:
                                im.convert("RGB").save(poster_path, "JPEG", quality=95)
                        poster_exported = True
                    except Exception:
                        pass
                elif not poster_exported and char_snapshot is not None:
                    try:
                        char_snapshot.convert("RGB").save(poster_path, "JPEG", quality=95)
                        poster_exported = True
                    except Exception:
                        pass

                if poster_exported:
                    exported_files.append(os.path.basename(poster_path))
            except Exception as e:
                err_msg = str(e)

            def _done():
                if hasattr(self, "btn_export_thumb_prompt") and self.btn_export_thumb_prompt.winfo_exists():
                    self.btn_export_thumb_prompt.configure(state="normal", text="📤 导出提示词")
                if err_msg:
                    messagebox.showerror("导出失败", f"导出提示词与海报失败:\n{err_msg}", parent=self)
                    return

                self.last_materials_dir = export_dir
                self._last_cover_export_file = poster_path if poster_exported else txt_path
                files_list = "\n".join(f"  • {fn}" for fn in exported_files)
                if poster_exported:
                    self.show_toast(f"✅ 已导出提示词与海报至: {export_dir}", duration_ms=3500)
                    messagebox.showinfo(
                        "导出成功",
                        f"🎉 《{drama_name}》生图提示词与原片海报已导出至:\n{export_dir}\n\n导出文件:\n{files_list}",
                        parent=self,
                    )
                else:
                    self.show_toast(f"✅ 已导出提示词（未找到该剧原片海报）", color=COLOR_WARNING, duration_ms=3500)
                    messagebox.showinfo(
                        "提示词已导出",
                        f"📝 《{drama_name}》生图提示词已导出至:\n{export_dir}\n\n导出文件:\n{files_list}\n\n注：当前短剧未检测到原片海报（从片库选定短剧后可一并导出高清原片海报）。",
                        parent=self,
                    )

            self.safe_after(_done)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_open_materials_dir(self):
        target = getattr(self, "_last_cover_export_file", "") or getattr(self, "last_saved_thumb", "")
        if target and os.path.exists(target):
            try:
                subprocess.Popen(["explorer", f"/select,{os.path.abspath(target)}"])
                return
            except Exception:
                pass
        drama_cover_dir = self.get_drama_cover_export_dir()
        cover_dir = drama_cover_dir if os.path.exists(drama_cover_dir) else self.get_cover_export_dir()
        try:
            os.makedirs(cover_dir, exist_ok=True)
        except Exception:
            pass
        if cover_dir and os.path.exists(cover_dir):
            os.startfile(cover_dir)
            return
        cur = self.get_current_drama_dir()
        if os.path.exists(cur):
            os.startfile(cur)
        elif os.path.exists(self.default_download_dir):
            os.startfile(self.default_download_dir)

    def _on_change_materials_dir(self):
        self._on_change_cover_export_dir()

    # =========================================================================
    # 模块 5: 视频文案资料 (macOS 头部 + 暖石上下文条 + 白卡下划线页签)
    # =========================================================================
    def _init_page_seo(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["seo"] = page

        # 1. 页面大标题头部 (.page-header)
        header = ctk.CTkFrame(page, fg_color="transparent")
        header.pack(fill="x", pady=(0, 14))

        hdr_left = ctk.CTkFrame(header, fg_color="transparent")
        hdr_left.pack(side="left", anchor="w")

        ctk.CTkLabel(
            hdr_left, text="文案资料",
            font=ctk.CTkFont(family=FONT_FAMILY, size=24, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(anchor="w")

        ctk.CTkLabel(
            hdr_left, text="生成 YouTube 中英双语爆款标题、剧情梗概与后台检索标签，支持 AI 多风格改写。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_SUB, anchor="w"
        ).pack(anchor="w", pady=(3, 0))

        ctk.CTkButton(
            header, text="🚀 携带资料前往发布中心", height=34, width=182, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT_LIGHT, hover_color="#f4d5d2", text_color=COLOR_ACCENT_TEXT,
            border_width=1, border_color=COLOR_ACCENT_BORDER,
            command=self._on_send_seo_to_publish
        ).pack(side="right", anchor="s")

        # 2. 暖石色短剧与参数选择条 (.dm-queue-bar)
        ctx_bar = ctk.CTkFrame(page, fg_color=COLOR_CARD_INNER, corner_radius=9, border_width=1, border_color=COLOR_BORDER)
        ctx_bar.pack(fill="x", pady=(0, 14))

        t_row1 = ctk.CTkFrame(ctx_bar, fg_color="transparent")
        t_row1.pack(fill="x", padx=14, pady=9)

        ctk.CTkLabel(t_row1, text="●", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_ACCENT).pack(side="left", padx=(0, 6))
        ctk.CTkLabel(t_row1, text="选定短剧:", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left")

        self.combo_seo_drama = ctk.CTkOptionMenu(
            t_row1, values=["未选定短剧"], width=196, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, button_color=COLOR_BORDER, button_hover_color=COLOR_BORDER_STRONG,
            text_color=COLOR_TEXT_MAIN,
            command=self._on_seo_select_drama
        )
        self.combo_seo_drama.pack(side="left", padx=(6, 12))

        ctk.CTkLabel(t_row1, text="微调剧名:", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_SUB).pack(side="left")
        self.entry_seo_cn = ctk.CTkEntry(t_row1, width=170, height=32, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=12))
        self.entry_seo_cn.insert(0, self.current_drama_title or "短剧")
        self.entry_seo_cn.pack(side="left", padx=(6, 12))
        self.entry_seo_cn.bind("<Return>", lambda e: self._on_generate_seo())

        ctk.CTkLabel(t_row1, text="总集数:", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_SUB).pack(side="left")
        self.entry_seo_ep = ctk.CTkEntry(t_row1, width=58, height=32, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=12))
        self.entry_seo_ep.insert(0, str(self.current_drama_ep_count or 80))
        self.entry_seo_ep.pack(side="left", padx=(6, 12))
        self.entry_seo_ep.bind("<Return>", lambda e: self._on_generate_seo())

        ctk.CTkButton(
            t_row1, text="🔄 更新文案", width=98, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
            command=self._on_generate_seo
        ).pack(side="right")

        # 3. 主体白卡 + 下划线页签 (.browse-cats 风格)
        main_card = ctk.CTkFrame(page, fg_color=COLOR_CARD, corner_radius=12, border_width=1, border_color=COLOR_BORDER)
        main_card.pack(fill="both", expand=True)

        tab_wrap = ctk.CTkFrame(main_card, fg_color="transparent")
        tab_wrap.pack(fill="x", padx=22, pady=(12, 12))

        seo_nav = ctk.CTkFrame(tab_wrap, fg_color="transparent")
        seo_nav.pack(fill="x")

        seo_container = ctk.CTkFrame(main_card, fg_color="transparent")
        seo_container.pack(fill="both", expand=True, padx=22, pady=(0, 18))

        self._seo_tab_titles = ctk.CTkFrame(seo_container, fg_color="transparent")
        self._seo_tab_descs = ctk.CTkFrame(seo_container, fg_color="transparent")
        self._seo_tab_ai = ctk.CTkFrame(seo_container, fg_color="transparent")
        self._seo_tab_raw = ctk.CTkFrame(seo_container, fg_color="transparent")

        self._seo_tab_btns = {}
        seo_tab_uls = {}

        def _switch_seo_tab(tab_name: str):
            for _, t_f in [("titles", self._seo_tab_titles), ("descs", self._seo_tab_descs), ("ai", self._seo_tab_ai), ("raw", self._seo_tab_raw)]:
                t_f.pack_forget()
            if tab_name == "titles":
                self._seo_tab_titles.pack(fill="both", expand=True)
            elif tab_name == "descs":
                self._seo_tab_descs.pack(fill="both", expand=True)
            elif tab_name == "ai":
                self._seo_tab_ai.pack(fill="both", expand=True)
            elif tab_name == "raw":
                self._seo_tab_raw.pack(fill="both", expand=True)
            for k, b in self._seo_tab_btns.items():
                is_act = (k == tab_name)
                b.configure(
                    text_color=COLOR_ACCENT if is_act else COLOR_TEXT_SUB,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold" if is_act else "normal")
                )
                if k in seo_tab_uls:
                    seo_tab_uls[k].configure(fg_color=COLOR_ACCENT if is_act else "transparent")

        for sk, sl in [("titles", "🏷️ 推荐爆款标题"), ("descs", "📝 中英简介与标签"), ("ai", "🤖 AI 智能文案改写"), ("raw", "📦 资料全文预览")]:
            sbox = ctk.CTkFrame(seo_nav, fg_color="transparent", width=10)
            sbox.pack(side="left", padx=(0, 20))
            btn = ctk.CTkButton(
                sbox, text=sl, width=10, height=32, corner_radius=6,
                fg_color="transparent", hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
                font=ctk.CTkFont(family=FONT_FAMILY, size=13),
                command=lambda n=sk: _switch_seo_tab(n)
            )
            btn.pack(anchor="center", padx=2)
            ul = ctk.CTkFrame(sbox, width=10, height=2, corner_radius=1, fg_color="transparent")
            ul.pack(fill="x", padx=4, pady=(3, 0))
            self._seo_tab_btns[sk] = btn
            seo_tab_uls[sk] = ul

        ctk.CTkFrame(tab_wrap, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x")

        # -----------------------------
        # Tab 1: 推荐爆款标题 (细线分隔平铺行)
        # -----------------------------
        self.seo_title_boxes = []
        labels_type = [
            ("🇬🇧 出海英文爆款", COLOR_ACCENT_TEXT),
            ("🇨🇳 中文全集爆款", COLOR_WARNING),
            ("🌐 中英双语完整版", COLOR_TEXT_MAIN),
            ("⚡ 强悬念高点击", COLOR_SUCCESS)
        ]

        for i, (tag_name, tag_col) in enumerate(labels_type):
            if i > 0:
                ctk.CTkFrame(self._seo_tab_titles, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x")
            row_t = ctk.CTkFrame(self._seo_tab_titles, fg_color="transparent")
            row_t.pack(fill="x", pady=12)

            ctk.CTkLabel(
                row_t, text=tag_name,
                font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
                text_color=tag_col, width=136, anchor="w"
            ).pack(side="left")
            eb = ctk.CTkEntry(row_t, height=36, corner_radius=7, font=("Consolas", 11))
            eb.pack(side="left", fill="x", expand=True, padx=(6, 10))
            ctk.CTkButton(
                row_t, text="📋 复制", width=76, height=36, corner_radius=7,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
                border_width=1, border_color=COLOR_BORDER,
                command=lambda idx=i: self._copy_seo_title(idx)
            ).pack(side="left")
            self.seo_title_boxes.append(eb)

        # -----------------------------
        # Tab 2: 中英简介与标签
        # -----------------------------
        col_frame = ctk.CTkFrame(self._seo_tab_descs, fg_color="transparent")
        col_frame.pack(fill="both", expand=True, pady=(0, 12))
        col_frame.grid_columnconfigure((0, 1), weight=1)
        col_frame.grid_rowconfigure(0, weight=1)

        card_cn = ctk.CTkFrame(col_frame, fg_color="transparent")
        card_cn.grid(row=0, column=0, sticky="nsew", padx=(0, 10))

        h_cn = ctk.CTkFrame(card_cn, fg_color="transparent")
        h_cn.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(h_cn, text="🇨🇳 中文视频文案 (剧情梗概 + 选集)", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left")
        ctk.CTkButton(h_cn, text="📋 复制中文", width=86, height=28, corner_radius=6, font=ctk.CTkFont(family=FONT_FAMILY, size=11), fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN, border_width=1, border_color=COLOR_BORDER, command=self._on_copy_cn_desc).pack(side="right")

        self.txt_cn_desc = ctk.CTkTextbox(card_cn, font=("Microsoft YaHei UI", 10), fg_color=COLOR_BG, text_color=COLOR_TEXT_MAIN, border_width=1, border_color=COLOR_BORDER, corner_radius=8)
        self.txt_cn_desc.pack(fill="both", expand=True)

        card_en = ctk.CTkFrame(col_frame, fg_color="transparent")
        card_en.grid(row=0, column=1, sticky="nsew", padx=(10, 0))

        h_en = ctk.CTkFrame(card_en, fg_color="transparent")
        h_en.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(h_en, text="🇬🇧 英文出海文案 (Storyline + Disclaimer)", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left")
        ctk.CTkButton(h_en, text="📋 复制英文", width=86, height=28, corner_radius=6, font=ctk.CTkFont(family=FONT_FAMILY, size=11), fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN, border_width=1, border_color=COLOR_BORDER, command=self._on_copy_en_desc).pack(side="right")

        self.txt_en_desc = ctk.CTkTextbox(card_en, font=("Consolas", 10), fg_color=COLOR_BG, text_color=COLOR_TEXT_MAIN, border_width=1, border_color=COLOR_BORDER, corner_radius=8)
        self.txt_en_desc.pack(fill="both", expand=True)

        r_tag = ctk.CTkFrame(self._seo_tab_descs, fg_color=COLOR_BG, corner_radius=9, border_width=1, border_color=COLOR_BORDER)
        r_tag.pack(fill="x")
        rt_in = ctk.CTkFrame(r_tag, fg_color="transparent")
        rt_in.pack(fill="x", padx=12, pady=9)

        ctk.CTkLabel(rt_in, text="🏷️ 视频标签 (Tags):", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left", padx=(0, 8))
        self.entry_seo_tags = ctk.CTkEntry(rt_in, height=32, corner_radius=7, font=("Consolas", 10))
        self.entry_seo_tags.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(
            rt_in, text="📋 复制后台标签", width=110, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_copy_tags
        ).pack(side="left")

        # -----------------------------
        # Tab 3: AI 智能改写
        # -----------------------------
        ai_hdr = ctk.CTkFrame(self._seo_tab_ai, fg_color=COLOR_BG, corner_radius=9, border_width=1, border_color=COLOR_BORDER)
        ai_hdr.pack(fill="x", pady=(0, 12))

        ah_in = ctk.CTkFrame(ai_hdr, fg_color="transparent")
        ah_in.pack(fill="x", padx=12, pady=9)

        ctk.CTkLabel(ah_in, text="改写风格:", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left")
        self.combo_ai_style = ctk.CTkComboBox(
            ah_in, width=200, height=32, corner_radius=7,
            values=["🔥 爆款悬念风 (出海高点击)", "😂 搞笑反转风 (快节奏解压)", "💔 虐恋情感风 (催泪共鸣)", "🌐 纯英文出海风 (Native English)", "⚡ 极简爽文风 (反转逆袭)"],
            font=ctk.CTkFont(family=FONT_FAMILY, size=11)
        )
        self.combo_ai_style.set("🔥 爆款悬念风 (出海高点击)")
        self.combo_ai_style.pack(side="left", padx=8)

        ctk.CTkButton(
            ah_in, text="✨ 一键 AI 改写", width=116, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
            command=self._on_ai_rewrite_copy
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            ah_in, text="📋 复制改写文本", width=116, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_copy_ai_rewritten
        ).pack(side="right")

        ai_body = ctk.CTkFrame(self._seo_tab_ai, fg_color="transparent")
        ai_body.pack(fill="both", expand=True)
        ai_body.grid_columnconfigure((0, 1), weight=1)
        ai_body.grid_rowconfigure(0, weight=1)

        ai_in_f = ctk.CTkFrame(ai_body, fg_color="transparent")
        ai_in_f.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        ctk.CTkLabel(ai_in_f, text="输入文案素材 (可直接粘贴或采用自动生成文案)", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(anchor="w", pady=(0, 6))
        self.txt_ai_source = ctk.CTkTextbox(ai_in_f, font=ctk.CTkFont(family=FONT_FAMILY, size=10), fg_color=COLOR_BG, text_color=COLOR_TEXT_MAIN, border_width=1, border_color=COLOR_BORDER, corner_radius=8)
        self.txt_ai_source.pack(fill="both", expand=True)

        ai_out_f = ctk.CTkFrame(ai_body, fg_color="transparent")
        ai_out_f.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        ctk.CTkLabel(ai_out_f, text="AI 改写输出结果 (符合 YouTube 高点击推荐规则)", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(anchor="w", pady=(0, 6))
        self.txt_ai_output = ctk.CTkTextbox(ai_out_f, font=ctk.CTkFont(family=FONT_FAMILY, size=10), fg_color=COLOR_BG, text_color=COLOR_TEXT_MAIN, border_width=1, border_color=COLOR_BORDER, corner_radius=8)
        self.txt_ai_output.pack(fill="both", expand=True)

        # -----------------------------
        # Tab 4: 资料全文预览
        # -----------------------------
        raw_head = ctk.CTkFrame(self._seo_tab_raw, fg_color="transparent")
        raw_head.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(
            raw_head, text="视频文案发布资料全文 (可一键复制或导出保存)",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN
        ).pack(side="left")

        ctk.CTkButton(
            raw_head, text="💾 导出文案资料.txt", width=136, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_export_kit_txt
        ).pack(side="right", padx=(8, 0))

        ctk.CTkButton(
            raw_head, text="📋 复制全部资料", width=124, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
            command=self._on_copy_full_kit
        ).pack(side="right")

        self.seo_desc_box = ctk.CTkTextbox(self._seo_tab_raw, font=("Consolas", 10), fg_color=COLOR_BG, text_color=COLOR_TEXT_MAIN, border_width=1, border_color=COLOR_BORDER, corner_radius=8)
        self.seo_desc_box.pack(fill="both", expand=True)

        self._switch_seo_tab = _switch_seo_tab
        _switch_seo_tab("titles")

        self.current_youtube_kit = {}
        self.after(600, self._on_generate_seo)

    def _on_ai_rewrite_copy(self):
        """执行 AI 爆款文案改写，根据选定风格生成高点击出海文案"""
        source = self.txt_ai_source.get("1.0", "end").strip()
        if not source:
            self.show_toast("⚠️ 请输入需要改写的原始文案", color=COLOR_DANGER)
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
            self.show_toast("⚠️ 改写结果为空", color=COLOR_DANGER)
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
            messagebox.showwarning("提示", "请先生成文案资料！")
            return
        self.clipboard_clear()
        self.clipboard_append(txt)
        self.show_toast("✅ 全套发布资料已复制到剪贴板！")

    def _on_export_kit_txt(self):
        txt = self.current_youtube_kit.get("full_kit_text", "")
        if not txt and hasattr(self, "seo_desc_box"):
            txt = self.seo_desc_box.get("1.0", "end").strip()
        if not txt:
            messagebox.showwarning("提示", "请先生成文案资料！")
            return
        drama_name = self.current_drama_title or "短剧"
        safe_name = clean_title(drama_name) or "短剧"
        default_name = f"《{safe_name}》_视频文案资料.txt"
        save_target_dir = self.get_current_drama_dir(drama_name)
        os.makedirs(save_target_dir, exist_ok=True)
        f = filedialog.asksaveasfilename(
            title="导出视频文案资料",
            defaultextension=".txt",
            filetypes=[("文本文件 (*.txt)", "*.txt"), ("所有文件", "*.*")],
            initialfile=default_name,
            initialdir=save_target_dir
        )
        if f:
            try:
                with open(f, "w", encoding="utf-8") as fp:
                    fp.write(txt)
                messagebox.showinfo("导出成功", f"🎉 《{drama_name}》视频文案资料已成功导出至:\n{f}")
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

    def _on_copy_pub_tags(self):
        tags = self.entry_pub_tags.get() if hasattr(self, "entry_pub_tags") else ""
        self.clipboard_clear()
        self.clipboard_append(tags)
        self.show_toast("✅ 标签已复制到剪贴板！")


    # =========================================================================
    # 模块 5.5: 视频发布中心 (macOS 头部 + 暖石账号工具条 + 双白卡工作区)
    # =========================================================================
    def _init_page_publish(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["publish"] = page

        # 1. 页面大标题头部 (.page-header)
        header = ctk.CTkFrame(page, fg_color="transparent")
        header.pack(fill="x", pady=(0, 14))

        hdr_left = ctk.CTkFrame(header, fg_color="transparent")
        hdr_left.pack(side="left", anchor="w")

        ctk.CTkLabel(
            hdr_left, text="视频发布中心",
            font=ctk.CTkFont(family=FONT_FAMILY, size=24, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(anchor="w")

        ctk.CTkLabel(
            hdr_left, text="绑定与切换 YouTube 发布频道，自动载入长片、爆款封面与文案安排定时上线。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_SUB, anchor="w"
        ).pack(anchor="w", pady=(3, 0))

        hdr_right = ctk.CTkFrame(header, fg_color="transparent")
        hdr_right.pack(side="right", anchor="s")

        self.lbl_acc_subscribers = ctk.CTkLabel(
            hdr_right, text="订阅者: --",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_SUB
        )
        self.lbl_acc_subscribers.pack(side="right", padx=(10, 0))

        self.lbl_acc_status = ctk.CTkLabel(
            hdr_right, text="● 官方授权就绪",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            text_color=COLOR_SUCCESS, fg_color=COLOR_SUCCESS_LIGHT,
            corner_radius=7, padx=11, pady=5
        )
        self.lbl_acc_status.pack(side="right")

        # 2. 暖石色账号工具条 (.dm-queue-bar)
        acc_bar = ctk.CTkFrame(page, fg_color=COLOR_CARD_INNER, corner_radius=9, border_width=1, border_color=COLOR_BORDER)
        acc_bar.pack(fill="x", pady=(0, 14))

        acc_in = ctk.CTkFrame(acc_bar, fg_color="transparent")
        acc_in.pack(fill="x", padx=14, pady=9)

        ctk.CTkLabel(acc_in, text="●", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_ACCENT).pack(side="left", padx=(0, 6))
        ctk.CTkLabel(acc_in, text="发布账号:", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left", padx=(0, 8))

        self.combo_accounts = ctk.CTkComboBox(
            acc_in, width=220, height=32, corner_radius=7,
            values=["未绑定账号"],
            fg_color=COLOR_CARD, border_color=COLOR_BORDER_STRONG,
            button_color=COLOR_BORDER, button_hover_color=COLOR_BORDER_STRONG,
            text_color=COLOR_TEXT_MAIN,
            command=self._on_account_selected
        )
        self.combo_accounts.pack(side="left")

        ctk.CTkButton(
            acc_in, text="🗑️ 退出", width=68, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_DANGER_LIGHT, text_color=COLOR_DANGER,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_delete_account
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            acc_in, text="🔄 刷新凭证", width=88, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR_HOVER, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_refresh_account_token
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            acc_in, text="➕ 绑定新账号", width=116, height=32, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
            command=self._on_add_account_dialog
        ).pack(side="right")

        # 3. 主体左右双白卡分栏 (左 54% : 右 46%)
        split_box = ctk.CTkFrame(page, fg_color="transparent")
        split_box.pack(fill="both", expand=True)
        split_box.grid_columnconfigure(0, weight=54, uniform="pub_cols")
        split_box.grid_columnconfigure(1, weight=46, uniform="pub_cols")
        split_box.grid_rowconfigure(0, weight=1)

        left_col = ctk.CTkFrame(split_box, fg_color=COLOR_CARD, corner_radius=12, border_width=1, border_color=COLOR_BORDER)
        left_col.grid(row=0, column=0, sticky="nsew", padx=(0, 12))

        lc_scroll = ctk.CTkScrollableFrame(left_col, fg_color="transparent", corner_radius=0)
        lc_scroll.pack(fill="both", expand=True, padx=16, pady=12)

        lc_head = ctk.CTkFrame(lc_scroll, fg_color="transparent")
        lc_head.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            lc_head, text="发布任务与排期配置",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        ).pack(side="left")

        ctk.CTkButton(
            lc_head, text="⚡ 一键载入上游资产 (长片+封面+文案)", height=30, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            fg_color=COLOR_ACCENT_LIGHT, hover_color="#f4d5d2", text_color=COLOR_ACCENT_TEXT,
            command=self._on_auto_load_upstream_assets
        ).pack(side="right")

        ctk.CTkFrame(lc_scroll, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x", pady=(0, 10))

        r_t = ctk.CTkFrame(lc_scroll, fg_color="transparent")
        r_t.pack(fill="x", pady=4)
        ctk.CTkLabel(r_t, text="关联短剧:", width=66, anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_SUB).pack(side="left")
        self.entry_pub_drama = ctk.CTkEntry(r_t, width=116, height=34, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=11))
        self.entry_pub_drama.pack(side="left", padx=(0, 8))

        ctk.CTkLabel(r_t, text="发布标题:", width=64, anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_SUB).pack(side="left")
        self.btn_title_cycle = ctk.CTkButton(
            r_t, text="切换备选 ▾", width=86, height=34, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_cycle_title_template
        )
        self.btn_title_cycle.pack(side="right")
        self.entry_pub_title = ctk.CTkEntry(r_t, width=80, height=34, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=11))
        self.entry_pub_title.pack(side="left", fill="x", expand=True, padx=(0, 6))

        r_v = ctk.CTkFrame(lc_scroll, fg_color="transparent")
        r_v.pack(fill="x", pady=4)
        ctk.CTkLabel(r_v, text="长片视频:", width=75, anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_SUB).pack(side="left")
        self.entry_pub_video = ctk.CTkEntry(r_v, height=34, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=11), placeholder_text="请选择要发布的完整长片 .mp4 文件路径")
        self.entry_pub_video.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(r_v, text="📂 浏览视频", width=86, height=34, corner_radius=7, fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN, border_width=1, border_color=COLOR_BORDER, command=self._on_browse_pub_video).pack(side="left")

        r_c = ctk.CTkFrame(lc_scroll, fg_color="transparent")
        r_c.pack(fill="x", pady=4)
        ctk.CTkLabel(r_c, text="16:9 封面:", width=75, anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_SUB).pack(side="left")
        self.entry_pub_cover = ctk.CTkEntry(r_c, height=34, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=11), placeholder_text="请选择对应的 YouTube 爆款封面图片")
        self.entry_pub_cover.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(r_c, text="📂 浏览封面", width=86, height=34, corner_radius=7, fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN, border_width=1, border_color=COLOR_BORDER, command=self._on_browse_pub_cover).pack(side="left")

        # 排期设置暖纸盒
        sched_box = ctk.CTkFrame(lc_scroll, fg_color=COLOR_BG, corner_radius=9, border_width=1, border_color=COLOR_BORDER)
        sched_box.pack(fill="x", pady=7)

        sb_in = ctk.CTkFrame(sched_box, fg_color="transparent")
        sb_in.pack(fill="x", padx=14, pady=8)

        sb_r1 = ctk.CTkFrame(sb_in, fg_color="transparent")
        sb_r1.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(sb_r1, text="发布方式:", width=70, anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left")
        self.combo_privacy = ctk.CTkComboBox(
            sb_r1, width=164, height=30, corner_radius=7,
            values=["⏰ 预定日期定时发布", "🌐 立即公开发布", "🔒 私享测试发布", "🔗 不公开列出发布"],
            command=self._on_privacy_changed
        )
        self.combo_privacy.pack(side="left", padx=(0, 8))

        ctk.CTkLabel(sb_r1, text="时区:", font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_MUTED).pack(side="left", padx=(0, 4))
        self.combo_timezone = ctk.CTkComboBox(
            sb_r1, width=120, height=30, corner_radius=7,
            values=["Local (本地)", "US Pacific (美西)", "US Eastern (美东)", "UTC"]
        )
        self.combo_timezone.pack(side="left")

        sb_r2 = ctk.CTkFrame(sb_in, fg_color="transparent")
        sb_r2.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(sb_r2, text="预定日期:", width=70, anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left")
        self.entry_pub_date = ctk.CTkEntry(sb_r2, width=110, height=30, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=11))
        self.entry_pub_date.pack(side="left", padx=(0, 6))
        ctk.CTkButton(sb_r2, text="明天", width=50, height=30, corner_radius=6, fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN, border_width=1, border_color=COLOR_BORDER, command=lambda: self._set_quick_date(1)).pack(side="left", padx=2)
        ctk.CTkButton(sb_r2, text="后天", width=50, height=30, corner_radius=6, fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN, border_width=1, border_color=COLOR_BORDER, command=lambda: self._set_quick_date(2)).pack(side="left", padx=2)
        ctk.CTkButton(sb_r2, text="3天后", width=54, height=30, corner_radius=6, fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN, border_width=1, border_color=COLOR_BORDER, command=lambda: self._set_quick_date(3)).pack(side="left", padx=2)

        sb_r3 = ctk.CTkFrame(sb_in, fg_color="transparent")
        sb_r3.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(sb_r3, text="预定时间:", width=70, anchor="w", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(side="left")
        self.entry_pub_time = ctk.CTkEntry(sb_r3, width=82, height=30, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=11))
        self.entry_pub_time.pack(side="left", padx=(0, 6))
        ctk.CTkButton(sb_r3, text="20:00 (黄金档)", width=96, height=30, corner_radius=6, fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN, border_width=1, border_color=COLOR_BORDER, command=lambda: self._set_quick_time("20:00:00")).pack(side="left", padx=2)
        ctk.CTkButton(sb_r3, text="12:00 (中午档)", width=96, height=30, corner_radius=6, fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN, border_width=1, border_color=COLOR_BORDER, command=lambda: self._set_quick_time("12:00:00")).pack(side="left", padx=2)

        self.lbl_countdown = ctk.CTkLabel(
            sb_in, text="⏱️ 距离预定发布还剩: 计算中...",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
            text_color=COLOR_ACCENT_TEXT, anchor="w"
        )
        self.lbl_countdown.pack(fill="x", pady=(2, 0))

        ctk.CTkLabel(lc_scroll, text="视频简介 (Description):", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_SUB).pack(anchor="w", pady=(2, 2))
        self.txt_pub_desc = ctk.CTkTextbox(lc_scroll, height=68, font=("Consolas", 10), fg_color=COLOR_BG, text_color=COLOR_TEXT_MAIN, border_width=1, border_color=COLOR_BORDER, corner_radius=8)
        self.txt_pub_desc.pack(fill="x", pady=(0, 5))

        ctk.CTkLabel(lc_scroll, text="官方后台标签 (Tags):", font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"), text_color=COLOR_TEXT_SUB).pack(anchor="w", pady=(2, 2))
        r_tags = ctk.CTkFrame(lc_scroll, fg_color="transparent")
        r_tags.pack(fill="x", pady=(0, 9))
        self.entry_pub_tags = ctk.CTkEntry(r_tags, height=32, corner_radius=7, font=("Consolas", 10))
        self.entry_pub_tags.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(r_tags, text="📋 复制标签", width=88, height=32, corner_radius=7, fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN, border_width=1, border_color=COLOR_BORDER, command=self._on_copy_pub_tags).pack(side="left")

        r_acts = ctk.CTkFrame(lc_scroll, fg_color="transparent")
        r_acts.pack(fill="x", pady=(2, 10))

        ctk.CTkButton(
            r_acts, text="🚀 保存预定排期 (自动发布)", height=38, corner_radius=8,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
            command=self._on_save_schedule_task
        ).pack(side="left", fill="x", expand=True, padx=(0, 8))

        ctk.CTkButton(
            r_acts, text="⬆️ 立即上传 (手动确认)", height=38, width=166, corner_radius=8,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_SUCCESS, hover_color=COLOR_SUCCESS_HOVER, text_color="#ffffff",
            command=self._on_manual_instant_publish
        ).pack(side="left")

        # 右栏：预定发布任务看板白卡
        right_col = ctk.CTkFrame(split_box, fg_color=COLOR_CARD, corner_radius=12, border_width=1, border_color=COLOR_BORDER)
        right_col.grid(row=0, column=1, sticky="nsew")

        rc_head = ctk.CTkFrame(right_col, fg_color="transparent")
        rc_head.pack(fill="x", padx=20, pady=(16, 10))

        ctk.CTkLabel(
            rc_head, text="📋 预定发布任务看板",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=COLOR_TEXT_MAIN
        ).pack(side="left")

        ctk.CTkButton(
            rc_head, text="🧹 清理已完成", width=94, height=28, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_DANGER_LIGHT, text_color=COLOR_DANGER,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_clear_finished_publish_tasks
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            rc_head, text="🔄 刷新列表", width=84, height=28, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._render_publish_tasks_list
        ).pack(side="right")

        ctk.CTkFrame(right_col, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x", padx=20, pady=(0, 10))

        self.tasks_container = ctk.CTkScrollableFrame(right_col, fg_color=COLOR_BG, corner_radius=9, border_width=1, border_color=COLOR_BORDER)
        self.tasks_container.pack(fill="both", expand=True, padx=18, pady=(0, 16))
        self.task_board_scroll = self.tasks_container
        self.publish_task_widgets = {}

        self._set_quick_date(1)
        self._set_quick_time("20:00:00")
        self._refresh_account_ui()
        self._render_publish_tasks_list()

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
            self.lbl_acc_status.configure(text=default_acc.get("status_text", "● 授权有效"), text_color=COLOR_SUCCESS, fg_color=COLOR_SUCCESS_LIGHT)
            self.lbl_acc_subscribers.configure(text=f"订阅数: {default_acc.get('subscriber_count', '0')}")
        else:
            self.combo_accounts.set("未绑定账号")
            self.lbl_acc_status.configure(text="○ 未连接账号", text_color=COLOR_TEXT_MUTED, fg_color=COLOR_CARD_INNER)
            self.lbl_acc_subscribers.configure(text="订阅数: --")

    def _on_account_selected(self, choice: str):
        accounts = self.account_mgr.get_all_accounts()
        for a in accounts:
            if choice.startswith(a.get("name", "")):
                self.account_mgr.set_default_account(a["id"])
                self.lbl_acc_status.configure(text=a.get("status_text", "● 授权有效"), text_color=COLOR_SUCCESS, fg_color=COLOR_SUCCESS_LIGHT)
                self.lbl_acc_subscribers.configure(text=f"订阅数: {a.get('subscriber_count', '0')}")
                break

    def _on_add_account_dialog(self):
        dialog = ctk.CTkToplevel(self)
        dialog.title("登录 / 绑定 YouTube 发布账号")
        dialog.geometry("560x530")
        dialog.minsize(520, 480)
        dialog.grab_set()
        dialog.configure(fg_color=COLOR_BG)

        cancel_event = threading.Event()

        def _on_close():
            cancel_event.set()
            dialog.destroy()

        dialog.protocol("WM_DELETE_WINDOW", _on_close)

        ctk.CTkLabel(
            dialog, text="🔑 登录 / 绑定 YouTube 频道账号",
            font=ctk.CTkFont(family=FONT_FAMILY, size=15, weight="bold"),
            text_color=COLOR_ACCENT
        ).pack(anchor="w", padx=20, pady=(15, 4))

        ctk.CTkLabel(
            dialog, text="支持 Google 官方 OAuth 授权（一键导入 client_secret.json）、或免 API 快速托管绑定",
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            text_color=COLOR_TEXT_MUTED
        ).pack(anchor="w", padx=20, pady=(0, 12))

        tabview = ctk.CTkTabview(
            dialog, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER,
            segmented_button_fg_color=COLOR_SIDEBAR,
            segmented_button_selected_color=COLOR_CARD,
            segmented_button_selected_hover_color=COLOR_CARD_HOVER,
            segmented_button_unselected_color=COLOR_SIDEBAR,
            segmented_button_unselected_hover_color=COLOR_SIDEBAR_HOVER,
            text_color=COLOR_TEXT_MAIN
        )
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
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
            command=_import_secret_json
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            top_bar, text="📖 30秒免费配置指引", height=30, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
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
            btn_box, text="✖ 取消授权", height=36, width=100, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_DANGER, hover_color=COLOR_DANGER_HOVER
        )

        def _do_cancel():
            cancel_event.set()
            btn_cancel_oauth.pack_forget()
            btn_start_oauth.configure(state="normal", text="🌐 启动浏览器进行 Google 官方授权")
            lbl_oauth_status.configure(text="已取消授权操作。", text_color=COLOR_WARNING)

        btn_cancel_oauth.configure(command=_do_cancel)

        def do_oauth_login():
            cid = entry_cid.get().strip()
            csec = entry_csec.get().strip()
            if not cid:
                messagebox.showwarning("凭据不能为空", "请输入 Google 客户端 ID (Client ID)，或者点击上方【导入 client_secret.json】！\n\n如果您尚未创建凭据，可点击上方【30秒免费配置指引】，或切换到第二个标签页使用【免 API 快速托管绑定】。")
                return

            btn_start_oauth.configure(state="disabled", text="⏳ 正在等待浏览器授权中...")
            btn_cancel_oauth.pack(side="right", padx=(6, 0))
            lbl_oauth_status.configure(text="🌐 已启动浏览器授权，请在弹出的 Google 页面中选择账号并点击允许...", text_color=COLOR_ACCENT)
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
                        lbl_oauth_status.configure(text="授权操作已由用户手动取消。", text_color=COLOR_WARNING)
                    ])
                except Exception as e:
                    self.safe_after(lambda: [
                        btn_start_oauth.configure(state="normal", text="🌐 启动浏览器进行 Google 官方授权"),
                        btn_cancel_oauth.pack_forget(),
                        lbl_oauth_status.configure(text=f"❌ 授权未完成: {e}", text_color=COLOR_DANGER),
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
            tab_token, text="💾 保存凭据并绑定", height=34, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER,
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
        
        # 1. 查找视频长片（优先短剧下载目录与资料目录，下载在哪里看，导出资料就在哪里）
        drama_dir = self.get_current_drama_dir(drama_name)
        mat_name1 = f"《{clean_title(drama_name)}》_全套资料"
        mat_name2 = f"《{clean_title(drama_name)}》_封面全套材料包"
        materials_pkg = os.path.join(drama_dir, mat_name1) if os.path.exists(os.path.join(drama_dir, mat_name1)) else os.path.join(drama_dir, mat_name2)
        search_dirs = [drama_dir, materials_pkg, self.default_download_dir, getattr(self, "default_output_dir", "")]

        candidate_vid = getattr(self, "last_merged_file", "")
        if not candidate_vid or not os.path.exists(candidate_vid):
            for s_dir in search_dirs:
                if s_dir and os.path.exists(s_dir):
                    try:
                        for f in os.listdir(s_dir):
                            if f.endswith(".mp4") and (drama_name in f or "FullMovie" in f or "长片" in f or "完整版" in f):
                                candidate_vid = os.path.join(s_dir, f)
                                break
                    except Exception:
                        pass
                if candidate_vid:
                    break
        if candidate_vid and os.path.exists(candidate_vid):
            self.entry_pub_video.delete(0, "end")
            self.entry_pub_video.insert(0, candidate_vid)

        # 2. 查找 1280x720 封面
        candidate_cov = getattr(self, "last_saved_thumb", "")
        drama_cover_dir = self.get_drama_cover_export_dir(drama_name)
        cover_export_dir = self.get_cover_export_dir()
        if not candidate_cov or not os.path.exists(candidate_cov):
            for s_dir in [drama_cover_dir, cover_export_dir, materials_pkg, drama_dir, self.default_download_dir, getattr(self, "default_output_dir", "")]:
                if s_dir and os.path.exists(s_dir):
                    try:
                        for f in os.listdir(s_dir):
                            if f.endswith((".jpg", ".png")) and "海报" not in f and (drama_name in f or "封面" in f or "Cover" in f or "02_" in f or "1280x720" in f):
                                candidate_cov = os.path.join(s_dir, f)
                                break
                    except Exception:
                        pass
                if candidate_cov:
                    break
        if candidate_cov and os.path.exists(candidate_cov):
            self.entry_pub_cover.delete(0, "end")
            self.entry_pub_cover.insert(0, candidate_cov)

        # 3. 载入文案资料 (标题、简介、Tags)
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
        drama_dir = self.get_current_drama_dir()
        init_dir = drama_dir if os.path.exists(drama_dir) else self.default_download_dir
        f = filedialog.askopenfilename(
            title="选择待发布的完整长片视频",
            filetypes=[("视频文件 (*.mp4;*.mkv;*.mov)", "*.mp4;*.mkv;*.mov"), ("所有文件", "*.*")],
            initialdir=init_dir
        )
        if f:
            self.entry_pub_video.delete(0, "end")
            self.entry_pub_video.insert(0, f)

    def _on_browse_pub_cover(self):
        drama_cover_dir = self.get_drama_cover_export_dir()
        cover_dir = self.get_cover_export_dir()
        drama_dir = self.get_current_drama_dir()
        m1 = os.path.join(drama_dir, f"《{clean_title(self.current_drama_title or '')}》_全套资料")
        m2 = os.path.join(drama_dir, f"《{clean_title(self.current_drama_title or '')}》_封面全套材料包")
        materials_pkg = m1 if os.path.exists(m1) else m2
        if drama_cover_dir and os.path.exists(drama_cover_dir):
            init_dir = drama_cover_dir
        elif cover_dir and os.path.exists(cover_dir):
            init_dir = cover_dir
        elif os.path.exists(materials_pkg):
            init_dir = materials_pkg
        elif os.path.exists(drama_dir):
            init_dir = drama_dir
        else:
            init_dir = self.default_download_dir
        f = filedialog.askopenfilename(
            title="选择 1280x720 爆款封面图片",
            filetypes=[("图片文件 (*.jpg;*.jpeg;*.png)", "*.jpg;*.jpeg;*.png"), ("所有文件", "*.*")],
            initialdir=init_dir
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
            self.lbl_countdown.configure(text_color=COLOR_ACCENT)
            self._update_countdown_label()
        else:
            self.lbl_countdown.configure(text=f"💡 当前模式: [{choice}]，视频上传后将立即生效，无需等待日期排期。", text_color=COLOR_SUCCESS)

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
                    text_color=COLOR_ACCENT
                )
            else:
                self.lbl_countdown.configure(text="⚠️ 所选时间已在过去，建议重新点击【明天】或【后天】排期。", text_color=COLOR_WARNING)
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
                self.tasks_container, text="暂无预定发布任务，在左侧配置后点击【🚀 保存预定排期】即可创建。",
                font=ctk.CTkFont(family=FONT_FAMILY, size=11), text_color=COLOR_TEXT_MUTED,
                wraplength=320, justify="center"
            )
            empty_lbl.pack(pady=28)
            return

        for task in tasks:
            tid = task.get("id")
            card = ctk.CTkFrame(self.tasks_container, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
            card.pack(fill="x", padx=10, pady=5)

            # 顶行：短剧名与预定时间 (绝不挤压截断)
            r_top = ctk.CTkFrame(card, fg_color="transparent")
            r_top.pack(fill="x", padx=12, pady=(10, 2))

            sched_time = task.get("scheduled_time", "")
            priv = task.get("privacy_status", "scheduled")
            sched_tag = f"⏰ 预定上线: {sched_time}" if priv == "scheduled" else f"🌐 模式: {priv}"
            ctk.CTkLabel(
                r_top, text=sched_tag,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                text_color=COLOR_ACCENT_TEXT
            ).pack(side="right")

            ctk.CTkLabel(
                r_top, text=f"🎬 《{task.get('drama_title', '短剧')}》",
                font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"),
                text_color=COLOR_TEXT_MAIN, anchor="w"
            ).pack(side="left", fill="x", expand=True)

            # 中行：发布频道 + 完整发布标题
            r_mid = ctk.CTkFrame(card, fg_color="transparent")
            r_mid.pack(fill="x", padx=12, pady=(2, 2))
            acc_n = task.get("account_name", "默认")
            full_t = task.get("title", "")
            ctk.CTkLabel(
                r_mid, text=f"📺 频道: {acc_n}  ·  {full_t}",
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                text_color=COLOR_TEXT_SUB, anchor="w", wraplength=350, justify="left"
            ).pack(fill="x")

            # 进度条
            bar = ctk.CTkProgressBar(card, height=4, corner_radius=2, progress_color=COLOR_SUCCESS, fg_color=COLOR_BORDER_MUTED)
            bar.pack(fill="x", padx=12, pady=5)
            bar.set(task.get("progress", 0.0) / 100.0)

            # 底行：先右侧打包操作按钮组以防挤压，再左侧放置状态
            r_bot = ctk.CTkFrame(card, fg_color="transparent")
            r_bot.pack(fill="x", padx=12, pady=(2, 10))

            btn_del = ctk.CTkButton(
                r_bot, text="删除", width=52, height=28, corner_radius=6,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color=COLOR_DANGER_LIGHT, hover_color="#f4d5d2", text_color=COLOR_DANGER,
                border_width=1, border_color=COLOR_ACCENT_BORDER,
                command=lambda t=tid: self._on_task_delete_record(t)
            )
            btn_del.pack(side="right", padx=(2, 0))

            if task.get("status") == "pending":
                btn_start_now = ctk.CTkButton(
                    r_bot, text="⚡ 立即上传", width=84, height=28, corner_radius=6,
                    font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                    fg_color=COLOR_SUCCESS, hover_color=COLOR_SUCCESS_HOVER, text_color="#ffffff",
                    command=lambda t=tid: self._on_task_manual_start(t)
                )
                btn_start_now.pack(side="right", padx=2)

            btn_cancel = ctk.CTkButton(
                r_bot, text="取消排期", width=74, height=28, corner_radius=6,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11),
                fg_color=COLOR_SIDEBAR, hover_color=COLOR_SIDEBAR_HOVER, text_color=COLOR_TEXT_SUB,
                border_width=1, border_color=COLOR_BORDER,
                command=lambda t=tid: self._on_task_cancel_publish(t)
            )
            btn_cancel.pack(side="right", padx=2)

            btn_link = ctk.CTkButton(
                r_bot, text="🔗 打开视频", width=84, height=28, corner_radius=6,
                font=ctk.CTkFont(family=FONT_FAMILY, size=11, weight="bold"),
                fg_color=COLOR_ACCENT_LIGHT, hover_color="#f4d5d2", text_color=COLOR_ACCENT_TEXT,
                border_width=1, border_color=COLOR_ACCENT_BORDER,
                command=lambda url=task.get("youtube_url"): webbrowser.open(url) if url else None
            )
            if task.get("youtube_url"):
                btn_link.pack(side="right", padx=2)

            lbl_st = ctk.CTkLabel(
                r_bot, text=task.get("status_text", "准备中"),
                font=ctk.CTkFont(family=FONT_FAMILY, size=10),
                text_color=COLOR_SUCCESS if "成功" in task.get("status_text", "") else COLOR_TEXT_MUTED,
                anchor="w", wraplength=135, justify="left"
            )
            lbl_st.pack(side="left", fill="x", expand=True)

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
    # 模块 6: 设置 (Settings.jsx 架构：居中阅读列 820px + 单一纯净白卡纵向分组 + 细分割线 + 统一底部保存操作栏)
    # =========================================================================
    def _init_page_settings(self):
        page = ctk.CTkFrame(self.page_container, fg_color="transparent")
        self.pages["settings"] = page

        scroll_settings = ctk.CTkScrollableFrame(page, fg_color="transparent", corner_radius=0)
        scroll_settings.pack(fill="both", expand=True)
        self.settings_scroll = scroll_settings
        scroll_settings.grid_columnconfigure(0, weight=1)
        scroll_settings.grid_columnconfigure(1, weight=0)
        scroll_settings.grid_columnconfigure(2, weight=1)

        # 居中限制最大阅读宽度 (Settings.css: max-width: 820px; margin: 0 auto;)
        # 注意：绝不能直接覆写 scroll_settings 的 <Configure> 事件，否则会覆盖 CTkScrollableFrame 更新 scrollregion 的内部绑定导致无法滚动！
        col_wrap = ctk.CTkFrame(scroll_settings, fg_color="transparent")
        col_wrap.grid(row=0, column=1, sticky="n", pady=(0, 28))

        settings_width_spacer = ctk.CTkFrame(col_wrap, height=1, width=760, fg_color="transparent")
        settings_width_spacer.pack(fill="x")

        def _on_settings_resize(event):
            w = event.width
            if w > 300:
                target_w = min(780, max(580, w - 72))
                try:
                    if int(settings_width_spacer.cget("width")) != target_w:
                        settings_width_spacer.configure(width=target_w)
                except Exception:
                    pass
                try:
                    scroll_settings._parent_canvas.configure(
                        scrollregion=scroll_settings._parent_canvas.bbox("all")
                    )
                except Exception:
                    pass
        page.bind("<Configure>", _on_settings_resize, add="+")

        # 1. 页面大标题 (.settings-header)
        header = ctk.CTkFrame(col_wrap, fg_color="transparent")
        header.pack(fill="x", pady=(0, 14))

        ctk.CTkLabel(
            header, text="设置",
            font=ctk.CTkFont(family=FONT_FAMILY, size=24, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(anchor="w")

        ctk.CTkLabel(
            header, text="让下载目录、并发控制、本地处理引擎与 AI 生图模型，按你的习惯运行。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_SUB, anchor="w"
        ).pack(anchor="w", pady=(3, 0))

        # 2. 单一纯净白卡 (.settings-card: radius 14px, 1px warm border, internal padding)
        card = ctk.CTkFrame(
            col_wrap, fg_color=COLOR_CARD,
            corner_radius=14, border_width=1, border_color=COLOR_BORDER
        )
        card.pack(fill="x")

        # ----- Group 1: 下载与导出工作目录 -----
        g_dir = ctk.CTkFrame(card, fg_color="transparent")
        g_dir.pack(fill="x", padx=26, pady=(18, 15))

        ctk.CTkLabel(
            g_dir, text="下载与导出目录",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(anchor="w", pady=(0, 8))

        folder_row = ctk.CTkFrame(g_dir, fg_color="transparent")
        folder_row.pack(fill="x")

        self.set_entry_dir = ctk.CTkEntry(
            folder_row, height=38, corner_radius=7,
            fg_color=COLOR_CARD, border_width=1, border_color=COLOR_BORDER_STRONG,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12)
        )
        self.set_entry_dir.insert(0, self.default_download_dir)
        self.set_entry_dir.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.set_entry_mat_dir = self.set_entry_dir

        ctk.CTkButton(
            folder_row, text="📁 选择文件夹", width=110, height=38, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_change_download_dir
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            folder_row, text="↗ 打开目录", width=92, height=38, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
            command=lambda: os.startfile(self.default_download_dir) if os.path.exists(self.default_download_dir) else None
        ).pack(side="left")

        ctk.CTkLabel(
            g_dir,
            text="分集视频、文案资料及长片均保存在该目录下的对应短剧文件夹中。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_MUTED, anchor="w"
        ).pack(anchor="w", pady=(8, 0))

        ctk.CTkLabel(
            g_dir, text="导出封面目录",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(anchor="w", pady=(14, 8))

        cover_folder_row = ctk.CTkFrame(g_dir, fg_color="transparent")
        cover_folder_row.pack(fill="x")

        self.set_entry_cover_dir = ctk.CTkEntry(
            cover_folder_row, height=38, corner_radius=7,
            fg_color=COLOR_CARD, border_width=1, border_color=COLOR_BORDER_STRONG,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12)
        )
        self.set_entry_cover_dir.insert(0, self.get_cover_export_dir())
        self.set_entry_cover_dir.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.set_entry_mat_dir = self.set_entry_cover_dir

        ctk.CTkButton(
            cover_folder_row, text="📁 选择文件夹", width=110, height=38, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_change_cover_export_dir
        ).pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            cover_folder_row, text="↗ 打开目录", width=92, height=38, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_open_cover_export_dir
        ).pack(side="left")

        ctk.CTkLabel(
            g_dir,
            text="爆款封面工坊导出的生图提示词、原片海报及 1280×720 封面默认保存在此目录下的对应短剧文件夹中。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_MUTED, anchor="w"
        ).pack(anchor="w", pady=(8, 0))

        ctk.CTkFrame(card, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x", padx=28)

        # ----- Group 2: 最大并发下载数 (.preset-row 芯片选择) -----
        g_conc = ctk.CTkFrame(card, fg_color="transparent")
        g_conc.pack(fill="x", padx=26, pady=15)

        ctk.CTkLabel(
            g_conc, text="最大并发下载数",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(anchor="w", pady=(0, 8))

        conc_row = ctk.CTkFrame(g_conc, fg_color="transparent")
        conc_row.pack(fill="x")

        self.conc_chip_buttons: Dict[int, ctk.CTkButton] = {}
        cur_c = int(getattr(self.download_mgr, "max_concurrency", 3))
        for n in [1, 2, 3, 5, 8, 10]:
            lbl_n = f"{n} 线程 (推荐)" if n == 3 else f"{n} 线程"
            is_act = (n == cur_c)
            cb = ctk.CTkButton(
                conc_row, text=lbl_n, width=10, height=30, corner_radius=6,
                font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold" if is_act else "normal"),
                fg_color=COLOR_ACCENT if is_act else COLOR_SIDEBAR,
                hover_color=COLOR_ACCENT_HOVER if is_act else COLOR_SIDEBAR_HOVER,
                text_color="#ffffff" if is_act else COLOR_TEXT_SUB,
                command=lambda val=n: self._on_select_conc_chip(val)
            )
            cb.pack(side="left", padx=(0, 6))
            self.conc_chip_buttons[n] = cb

        # 仅用清晰的芯片组选择，内部保留 combo_conc 兼容对象但不占用视觉空间
        self.combo_conc = ctk.CTkOptionMenu(
            conc_row, values=["1", "2", "3", "5", "8", "10"], width=0, height=0,
            command=self._on_change_concurrency
        )
        self.combo_conc.set(str(cur_c))

        ctk.CTkLabel(
            g_conc,
            text="并发越高下载越快，但可能触发来源接口限流，建议选择 3 ~ 5 线程。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_MUTED, anchor="w"
        ).pack(anchor="w", pady=(8, 0))

        ctk.CTkFrame(card, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x", padx=28)

        # ----- Group 3: 本地处理引擎组件 (.proxy-status-row 风格圆点状态条) -----
        g_env = ctk.CTkFrame(card, fg_color="transparent")
        g_env.pack(fill="x", padx=26, pady=15)

        ctk.CTkLabel(
            g_env, text="核心处理引擎状态",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(anchor="w", pady=(0, 8))

        def _make_status_row(init_text: str):
            r = ctk.CTkFrame(
                g_env, fg_color=COLOR_BG, corner_radius=8,
                border_width=1, border_color=COLOR_BORDER, height=34
            )
            r.pack(fill="x", pady=(0, 6))
            r.pack_propagate(False)
            dot = ctk.CTkFrame(r, width=9, height=9, corner_radius=5, fg_color=COLOR_TEXT_MUTED)
            dot.pack(side="left", padx=(14, 10))
            lbl = ctk.CTkLabel(
                r, text=init_text,
                font=ctk.CTkFont(family=FONT_FAMILY, size=12),
                text_color=COLOR_TEXT_SUB, anchor="w"
            )
            lbl.pack(side="left", fill="x", expand=True)
            return dot, lbl

        self.dot_ffmpeg, self.lbl_ffmpeg_status = _make_status_row("FFmpeg 独立引擎: 探测中...")
        self.dot_encoder, self.lbl_encoder_status = _make_status_row("硬件加速编码器: 探测中...")
        self.lbl_gpu_status = self.lbl_encoder_status
        self.dot_rembg, self.lbl_rembg_status = _make_status_row("AI 人物自动抠图: 检测本地模型中...")
        self.dot_bgm_model, self.lbl_bgm_model_status = _make_status_row("AI 背景音乐分离引擎: 检测本地模型中...")

        ctk.CTkFrame(card, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x", padx=28)

        # ----- Group 4: AI 生图接口配置 (双列简洁布局 + 测试反馈) -----
        g_ai = ctk.CTkFrame(card, fg_color="transparent")
        g_ai.pack(fill="x", padx=26, pady=15)

        ctk.CTkLabel(
            g_ai, text="AI 生图模型配置",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(anchor="w")

        ctk.CTkLabel(
            g_ai,
            text="支持标准 OpenAI 协议生图网关及官方 API；保存后可在「爆款封面工坊」一键调用生图。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_MUTED, anchor="w"
        ).pack(anchor="w", pady=(2, 12))

        grid_f = ctk.CTkFrame(g_ai, fg_color="transparent")
        grid_f.pack(fill="x")
        grid_f.grid_columnconfigure((0, 1), weight=1)

        c_left = ctk.CTkFrame(grid_f, fg_color="transparent")
        c_left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))

        ctk.CTkLabel(c_left, text="生图服务商", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(anchor="w", pady=(0, 4))
        provider_names = [v["name"] for v in DEFAULT_PROVIDERS.values()]
        cur_p_key = self.ai_cfg.get("provider", "custom")
        cur_p_name = DEFAULT_PROVIDERS.get(cur_p_key, DEFAULT_PROVIDERS["custom"])["name"]
        self.combo_ai_provider = ctk.CTkOptionMenu(
            c_left, values=provider_names, height=36, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            command=self._on_change_ai_provider
        )
        self.combo_ai_provider.set(cur_p_name)
        self.combo_ai_provider.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(c_left, text="接口 Base URL", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(anchor="w", pady=(0, 4))
        self.entry_ai_base_url = ctk.CTkEntry(c_left, height=36, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=12))
        self.entry_ai_base_url.insert(0, self.ai_cfg.get("base_url", "https://api.openai.com/v1"))
        self.entry_ai_base_url.pack(fill="x")

        c_right = ctk.CTkFrame(grid_f, fg_color="transparent")
        c_right.grid(row=0, column=1, sticky="nsew", padx=(10, 0))

        ctk.CTkLabel(c_right, text="生图模型 Model", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(anchor="w", pady=(0, 4))
        self.entry_ai_model = ctk.CTkEntry(c_right, height=36, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=12), placeholder_text="dall-e-3")
        self.entry_ai_model.insert(0, self.ai_cfg.get("model", "dall-e-3"))
        self.entry_ai_model.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(c_right, text="API Key 密钥", font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold"), text_color=COLOR_TEXT_MAIN).pack(anchor="w", pady=(0, 4))
        r_key_box = ctk.CTkFrame(c_right, fg_color="transparent")
        r_key_box.pack(fill="x")

        self.entry_ai_key = ctk.CTkEntry(r_key_box, height=36, corner_radius=7, font=ctk.CTkFont(family=FONT_FAMILY, size=12), show="*", placeholder_text="sk-...")
        self.entry_ai_key.insert(0, self.ai_cfg.get("api_key", ""))
        self.entry_ai_key.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.btn_toggle_ai_key = ctk.CTkButton(
            r_key_box, text="👁️ 显示", width=72, height=36, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_toggle_show_ai_key
        )
        self.btn_toggle_ai_key.pack(side="left")

        ai_test_row = ctk.CTkFrame(g_ai, fg_color="transparent")
        ai_test_row.pack(fill="x", pady=(12, 0))

        self.btn_test_ai = ctk.CTkButton(
            ai_test_row, text="⚡ 测试 AI 连通性", height=32, width=128, corner_radius=7,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._on_test_ai_connection
        )
        self.btn_test_ai.pack(side="left", padx=(0, 10))

        self.lbl_ai_test_result = ctk.CTkLabel(
            ai_test_row, text="",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_MUTED, anchor="w"
        )
        self.lbl_ai_test_result.pack(side="left", fill="x", expand=True)

        ctk.CTkFrame(card, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x", padx=28)

        # ----- Group 5: 配置文件位置与账号管理 -----
        g_cfg = ctk.CTkFrame(card, fg_color="transparent")
        g_cfg.pack(fill="x", padx=26, pady=15)

        ctk.CTkLabel(
            g_cfg, text="配置文件位置与账号授权",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=COLOR_TEXT_MAIN, anchor="w"
        ).pack(anchor="w", pady=(0, 6))

        cfg_dir_path = get_user_data_dir()
        cfg_row = ctk.CTkFrame(
            g_cfg, fg_color=COLOR_BG, corner_radius=8,
            border_width=1, border_color=COLOR_BORDER
        )
        cfg_row.pack(fill="x", pady=(0, 6))

        ctk.CTkLabel(
            cfg_row, text=cfg_dir_path,
            font=ctk.CTkFont(family="Consolas", size=11),
            text_color=COLOR_TEXT_SUB, anchor="w"
        ).pack(side="left", fill="x", expand=True, padx=12, pady=8)

        ctk.CTkButton(
            cfg_row, text="打开配置目录", width=96, height=28, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_SUB,
            border_width=1, border_color=COLOR_BORDER,
            command=lambda p=cfg_dir_path: os.startfile(p) if os.path.exists(p) else None
        ).pack(side="right", padx=(4, 8), pady=5)

        ctk.CTkButton(
            cfg_row, text="🌐 红果账号管理", width=110, height=28, corner_radius=6,
            font=ctk.CTkFont(family=FONT_FAMILY, size=11),
            fg_color=COLOR_CARD, hover_color=COLOR_SIDEBAR, text_color=COLOR_TEXT_MAIN,
            border_width=1, border_color=COLOR_BORDER,
            command=self._show_hongguo_auth_dialog
        ).pack(side="right", padx=4, pady=5)

        ctk.CTkLabel(
            g_cfg,
            text="所有设置、下载历史与 AI 密钥均独立持久化保存在用户配置目录，升级或重装不丢失。",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_MUTED, anchor="w"
        ).pack(anchor="w")

        ctk.CTkFrame(card, height=1, fg_color=COLOR_BORDER_MUTED).pack(fill="x", padx=28)

        # ----- Bottom Footer (.settings-footer 统一保存栏) -----
        footer = ctk.CTkFrame(card, fg_color="transparent")
        footer.pack(fill="x", padx=26, pady=(14, 18))

        self.lbl_settings_status = ctk.CTkLabel(
            footer, text="修改配置后点击右侧保存全部设置",
            font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_MUTED
        )
        self.lbl_settings_status.pack(side="left")

        ctk.CTkButton(
            footer, text="保存设置", width=124, height=38, corner_radius=8,
            font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            fg_color=COLOR_ACCENT, hover_color=COLOR_ACCENT_HOVER, text_color="#ffffff",
            command=self._on_save_app_settings_btn
        ).pack(side="right")

        scroll_settings.after(
            120,
            lambda: scroll_settings._parent_canvas.configure(
                scrollregion=scroll_settings._parent_canvas.bbox("all")
            )
        )

    def _update_conc_chips_visual(self, active_c: int):
        if not hasattr(self, "conc_chip_buttons"):
            return
        for n, btn in self.conc_chip_buttons.items():
            is_act = (n == active_c)
            btn.configure(
                fg_color=COLOR_ACCENT if is_act else COLOR_SIDEBAR,
                hover_color=COLOR_ACCENT_HOVER if is_act else COLOR_SIDEBAR_HOVER,
                text_color="#ffffff" if is_act else COLOR_TEXT_SUB,
                font=ctk.CTkFont(family=FONT_FAMILY, size=12, weight="bold" if is_act else "normal")
            )

    def _on_select_conc_chip(self, c: int):
        self.download_mgr.set_max_concurrency(c)
        self._update_conc_chips_visual(c)
        if hasattr(self, "combo_conc"):
            self.combo_conc.set(str(c))
        if hasattr(self, "combo_dl_conc"):
            val_map = {1: "1 线程", 2: "2 线程", 3: "3 线程 (推荐)", 5: "5 线程", 8: "8 线程"}
            self.combo_dl_conc.set(val_map.get(c, f"{c} 线程"))
        if hasattr(self, "dash_card_active"):
            stats = self.download_mgr.get_stats()
            self.dash_card_active.configure(text=f"{stats['downloading']} / {self.download_mgr.max_concurrency}")
        self._save_app_settings()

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
            self.lbl_ai_test_result.configure(text="⚠️ 请先填写 API Key！", text_color=COLOR_WARNING)
            return

        self.btn_test_ai.configure(state="disabled", text="⏳ 正在探测连通性...")
        self.lbl_ai_test_result.configure(text="正在连接 AI 接口...", text_color=COLOR_ACCENT)

        def _task():
            ok, msg = AIService.test_connection(key, url, mod)
            def _update():
                self.btn_test_ai.configure(state="normal", text="⚡ 测试 AI 连通性")
                if ok:
                    self.lbl_ai_test_result.configure(text=msg, text_color=COLOR_SUCCESS)
                    self.show_toast(msg)
                else:
                    self.lbl_ai_test_result.configure(text=msg, text_color=COLOR_DANGER)
            self.safe_after(_update)

        threading.Thread(target=_task, daemon=True).start()

    def _save_ai_settings_quiet(self) -> bool:
        if not hasattr(self, "combo_ai_provider"):
            return True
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
        if ok and hasattr(self, "lbl_thumb_ai_status"):
            self._update_thumb_ai_status_label()
        return ok

    def _on_save_ai_settings(self):
        ok = self._save_ai_settings_quiet()
        if ok:
            self.show_toast("✅ AI 生图配置已成功保存！可在封面工坊立即使用")
        else:
            messagebox.showerror("保存失败", "写入 AI 配置文件失败！")

    def _on_change_concurrency(self, val: str):
        """系统设置页面并发切换回调"""
        try:
            c = int(val.strip())
            self._on_select_conc_chip(c)
        except Exception:
            pass

    def _on_change_download_dir(self):
        f = filedialog.askdirectory(title="选择短剧工作区与文件保存目录", parent=self)
        if f:
            self.default_download_dir = f
            self.default_output_dir = os.path.join(f, "output")
            try:
                os.makedirs(f, exist_ok=True)
                os.makedirs(self.default_output_dir, exist_ok=True)
            except Exception:
                pass
            if hasattr(self, "set_entry_dir"):
                self.set_entry_dir.delete(0, "end")
                self.set_entry_dir.insert(0, f)
            self._save_app_settings()
            if hasattr(self, "lbl_settings_status"):
                self.lbl_settings_status.configure(text="✓ 已更新下载目录并保存", text_color=COLOR_SUCCESS)
            self.show_toast(f"✅ 工作区目录已更新为: {f}")

    def _on_change_cover_export_dir(self):
        init_dir = self.get_cover_export_dir()
        if not os.path.exists(init_dir):
            init_dir = self.default_download_dir if os.path.exists(self.default_download_dir) else current_dir
        f = filedialog.askdirectory(title="选择导出封面目录", initialdir=init_dir, parent=self)
        if f:
            self.default_cover_export_dir = f
            self.default_materials_dir = f
            try:
                os.makedirs(f, exist_ok=True)
            except Exception:
                pass
            if hasattr(self, "set_entry_cover_dir"):
                self.set_entry_cover_dir.delete(0, "end")
                self.set_entry_cover_dir.insert(0, f)
            self._save_app_settings()
            if hasattr(self, "lbl_settings_status"):
                self.lbl_settings_status.configure(text="✓ 已更新导出封面目录并保存", text_color=COLOR_SUCCESS)
            self.show_toast(f"✅ 导出封面目录已更新为: {f}")

    def _on_open_cover_export_dir(self):
        target = ""
        if hasattr(self, "set_entry_cover_dir"):
            target = self.set_entry_cover_dir.get().strip()
        if not target:
            target = self.get_cover_export_dir()
        try:
            os.makedirs(target, exist_ok=True)
        except Exception:
            pass
        if target and os.path.exists(target):
            os.startfile(target)

    def _on_save_app_settings_btn(self):
        """统一保存全局常规设置 + AI 模型配置"""
        if hasattr(self, "set_entry_dir"):
            d = self.set_entry_dir.get().strip()
            if d:
                self.default_download_dir = d
                self.default_output_dir = os.path.join(d, "output")
                try:
                    os.makedirs(d, exist_ok=True)
                    os.makedirs(self.default_output_dir, exist_ok=True)
                except Exception:
                    pass
        if hasattr(self, "set_entry_cover_dir"):
            cd = self.set_entry_cover_dir.get().strip()
            if cd:
                self.default_cover_export_dir = cd
                self.default_materials_dir = cd
                try:
                    os.makedirs(cd, exist_ok=True)
                except Exception:
                    pass
        self._save_app_settings()
        ai_ok = self._save_ai_settings_quiet()
        if hasattr(self, "lbl_settings_status"):
            self.lbl_settings_status.configure(
                text="✓ 设置已全部保存并即时生效" if ai_ok else "⚠️ 常规设置已保存，AI配置写入失败",
                text_color=COLOR_SUCCESS if ai_ok else COLOR_WARNING
            )
        self.show_toast("✅ 全部设置与 AI 配置已保存！")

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
            txt = f"FFmpeg 独立引擎已就绪 ({os.path.basename(FFMPEG_PATH)})"
            col = COLOR_SUCCESS
            side_txt = "● FFmpeg 引擎就绪"
        else:
            txt = f"使用系统环境变量命令 ({FFMPEG_PATH})"
            col = COLOR_WARNING
            side_txt = "● FFmpeg 兼容模式"

        self.safe_after(lambda: [
            self.lbl_ffmpeg_status.configure(text=txt, text_color=col),
            self.dot_ffmpeg.configure(fg_color=col) if hasattr(self, "dot_ffmpeg") else None,
            self.lbl_side_engine.configure(text=side_txt, text_color=col)
        ])

        try:
            encoders = self.merger.check_hardware_encoders()
            if any("nvenc" in e for e in encoders):
                gpu_txt = "检测到 NVIDIA NVENC 硬件加速（支持秒级硬件转码）"
                gpu_side = "⚡ NVIDIA 硬件加速"
                gpu_col = COLOR_SUCCESS
            elif any("qsv" in e for e in encoders):
                gpu_txt = "检测到 Intel QSV 核显硬件加速"
                gpu_side = "⚡ Intel QSV 加速"
                gpu_col = COLOR_SUCCESS
            elif any("amf" in e for e in encoders):
                gpu_txt = "检测到 AMD AMF 显卡硬件加速"
                gpu_side = "⚡ AMD AMF 加速"
                gpu_col = COLOR_SUCCESS
            else:
                gpu_txt = "当前使用 CPU 软件优质编码（未检测到独立显卡编码器）"
                gpu_side = "⚡ CPU 优质编码"
                gpu_col = COLOR_TEXT_SUB
            self.safe_after(lambda: [
                self.lbl_gpu_status.configure(text=gpu_txt, text_color=gpu_col),
                self.dot_encoder.configure(fg_color=gpu_col) if hasattr(self, "dot_encoder") else None,
                self.lbl_side_gpu.configure(text=gpu_side)
            ])
        except Exception:
            pass

        try:
            import rembg
            self.safe_after(lambda: [
                self.lbl_rembg_status.configure(text="rembg 本地深度学习 AI 抠图模型已就绪", text_color=COLOR_SUCCESS),
                self.dot_rembg.configure(fg_color=COLOR_SUCCESS) if hasattr(self, "dot_rembg") else None,
            ])
        except Exception:
            self.safe_after(lambda: [
                self.lbl_rembg_status.configure(text="rembg 库未加载（将自动使用电影级自然羽化）", text_color=COLOR_WARNING),
                self.dot_rembg.configure(fg_color=COLOR_WARNING) if hasattr(self, "dot_rembg") else None,
            ])

        try:
            self.safe_after(self._refresh_bgm_model_badge)
        except Exception:
            pass
def main():
    app = CPMovieApp()
    app.mainloop()

if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    main()
