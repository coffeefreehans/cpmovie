import os
import sys
import time
import json
import re
import requests
import webview

AUTH_CACHE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cache", "hongguo_auth.json")

class HongguoLoginWatcher:
    def __init__(self, window):
        self.window = window
        self.is_done = False

    def check_loop(self):
        while not self.is_done:
            try:
                cookies = self.window.get_cookies()
                cookie_dict = {}
                for c in cookies:
                    if hasattr(c, 'items'):
                        for k, morsel in c.items():
                            cookie_dict[k] = morsel.value
                    elif hasattr(c, 'name') and hasattr(c, 'value'):
                        cookie_dict[c.name] = c.value
                    elif isinstance(c, dict):
                        cookie_dict[c.get('name')] = c.get('value')

                # Check if user logged in (sessionid, passport_auth, or uid_tt)
                if 'sessionid' in cookie_dict or 'uid_tt' in cookie_dict or 'passport_csrf_token' in cookie_dict:
                    cookie_str = "; ".join([f"{k}={v}" for k, v in cookie_dict.items() if v])
                    
                    # Verify and get nickname
                    nickname = "已授权账号用户"
                    try:
                        r = requests.get(
                            "https://hongguoduanju.com/",
                            headers={
                                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36',
                                'Cookie': cookie_str
                            },
                            timeout=5
                        )
                        m_name = re.search(r'"screen_name"\s*:\s*"([^"]+)"', r.text)
                        if m_name:
                            try:
                                nickname = m_name.group(1).encode('utf-8').decode('unicode_escape', errors='ignore')
                            except Exception:
                                nickname = m_name.group(1)
                        elif 'uid_tt' in cookie_dict:
                            nickname = f"用户_{cookie_dict['uid_tt'][:8]}"
                    except Exception:
                        pass

                    auth_data = {
                        "cookie": cookie_str,
                        "is_logged_in": True,
                        "has_user_account": True,
                        "nickname": nickname,
                        "updated_at": int(time.time())
                    }
                    os.makedirs(os.path.dirname(AUTH_CACHE_FILE), exist_ok=True)
                    with open(AUTH_CACHE_FILE, "w", encoding="utf-8") as f:
                        json.dump(auth_data, f, ensure_ascii=False, indent=2)

                    self.is_done = True
                    time.sleep(1)
                    self.window.destroy()
                    return
            except Exception:
                pass
            time.sleep(1)

def run_login_window():
    """打开内置独立的官方登录窗口"""
    w = webview.create_window(
        "红果短剧 - 官方账号登录授权 (扫码/手机验证码登录)",
        "https://hongguoduanju.com/",
        width=1000,
        height=720,
        resizable=True
    )
    watcher = HongguoLoginWatcher(w)
    import threading
    t = threading.Thread(target=watcher.check_loop, daemon=True)
    t.start()
    webview.start()

if __name__ == '__main__':
    run_login_window()
