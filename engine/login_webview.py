"""
CPMovie Built-in Login Window using pywebview
Opens the official Hongguo Short Drama web page, listens for authentication cookies,
and automatically saves them to hongguo_auth.json upon successful login.
"""

import os
import sys
import time
import threading
import webview


def run_login_webview():
    # Make sure app environment is set up
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from engine.hongguo_api import save_hongguo_cookie, get_hongguo_auth_info

    window = webview.create_window(
        title="⚡ 红果短剧 - 官方账号安全登录与全自动授权同步",
        url="https://hongguoduanju.com/",
        width=600,
        height=760,
        resizable=True
    )

    is_done = False

    def monitor_login():
        nonlocal is_done
        # Give webview a short moment to load the page
        time.sleep(2.0)
        while not is_done:
            time.sleep(1.0)
            try:
                cookies = window.get_cookies()
                cookie_dict = {}
                if cookies:
                    for sc in cookies:
                        if hasattr(sc, 'items'):
                            for k, morsel in sc.items():
                                val = getattr(morsel, 'value', morsel)
                                cookie_dict[k] = str(val)
                        elif isinstance(sc, dict):
                            name = sc.get('name')
                            val = sc.get('value')
                            if name:
                                cookie_dict[name] = str(val)
                        elif isinstance(sc, str):
                            parts = sc.split('=', 1)
                            if len(parts) == 2:
                                cookie_dict[parts[0].strip()] = parts[1].strip()

                # Secondary fallback: check document.cookie
                try:
                    doc_c = window.evaluate_js("document.cookie")
                    if doc_c and isinstance(doc_c, str):
                        for pair in doc_c.split(';'):
                            if '=' in pair:
                                pk, pv = pair.strip().split('=', 1)
                                if pk not in cookie_dict:
                                    cookie_dict[pk] = pv
                except Exception:
                    pass

                # Check if session credentials arrived
                if 'sessionid' in cookie_dict or 'uid_tt' in cookie_dict:
                    is_done = True
                    cookie_str = "; ".join([f"{k}={v}" for k, v in cookie_dict.items()])
                    ok, msg = save_hongguo_cookie(cookie_str)
                    print(f"[LoginWebview] SUCCESS: {msg}")
                    time.sleep(0.8)
                    window.destroy()
                    break
            except Exception as e:
                pass

    t = threading.Thread(target=monitor_login, daemon=True)
    t.start()
    webview.start()


if __name__ == "__main__":
    run_login_webview()
