import os
import json
import sys
from typing import Dict, Any, Optional

def get_base_dir() -> str:
    """获取程序当前运行根目录"""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def get_user_data_dir() -> str:
    """
    获取操作系统用户级持久化数据目录。
    独立于程序打包目录与代码工作区。无论软件如何升级、更新代码、重新打包或移动位置，
    保存在此目录下的用户配置（AI密钥、下载路径、素材目录、并发数、收藏夹、授权凭据等）永久保留，绝对不会丢失！
    """
    app_data = os.environ.get("APPDATA")
    if app_data and os.path.isdir(app_data):
        target = os.path.join(app_data, "CPMovie")
    else:
        target = os.path.join(os.path.expanduser("~"), ".cpmovie")
    try:
        os.makedirs(target, exist_ok=True)
    except Exception:
        pass
    return target

def get_config_path(filename: str) -> str:
    """获取用户持久化目录中的文件绝对路径"""
    return os.path.join(get_user_data_dir(), filename)

def get_local_cache_path(filename: str) -> str:
    """获取程序本地 cache 目录中的文件绝对路径"""
    return os.path.join(get_base_dir(), "cache", filename)

def load_json_config(filename: str, default: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    双重保险读取 JSON 配置：
    1. 优先读取操作系统持久化用户目录（重装/升级/重编译永不被清理）
    2. 兜底读取本地工作区 cache 目录
    """
    res = dict(default or {})
    paths = [get_config_path(filename), get_local_cache_path(filename)]
    for p in paths:
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        res.update(data)
                        return res
            except Exception as e:
                print(f"[ConfigStore] 读取 {p} 异常: {e}")
    return res

def save_json_config(filename: str, data: Any) -> bool:
    """
    双重保险持久化保存 JSON 配置：
    同时写入操作系统持久化用户目录（%APPDATA%/CPMovie）与程序本地 cache 目录，
    确保升级、二次打包或跨目录移动时配置数据永不丢失！
    """
    success = False
    paths = [get_config_path(filename), get_local_cache_path(filename)]
    for p in paths:
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            success = True
        except Exception as e:
            print(f"[ConfigStore] 写入 {p} 异常: {e}")
    return success
