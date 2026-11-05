"""
CPMovie Browser Cookie Extractor
Supports extracting authenticated cookies directly from modern Chromium browsers (Chrome, Edge)
via DevTools Protocol and rookiepy fallback.
"""

import os
import glob
import json
import socket
import struct
import urllib.request
from typing import Dict, Optional, Tuple


def _get_websocket_frame(payload_bytes: bytes) -> bytes:
    frame = bytearray()
    frame.append(0x81)  # FIN + text opcode
    length = len(payload_bytes)
    mask = os.urandom(4)
    if length <= 125:
        frame.append(0x80 | length)
    elif length <= 65535:
        frame.append(0x80 | 126)
        frame.extend(struct.pack("!H", length))
    else:
        frame.append(0x80 | 127)
        frame.extend(struct.pack("!Q", length))
    frame.extend(mask)
    masked_payload = bytearray(b ^ mask[i % 4] for i, b in enumerate(payload_bytes))
    frame.extend(masked_payload)
    return bytes(frame)


def _recv_websocket_frame(sock: socket.socket) -> Optional[bytes]:
    try:
        header = sock.recv(2)
        if not header or len(header) < 2:
            return None
        b1, b2 = header[0], header[1]
        length = b2 & 0x7F
        if length == 126:
            ext = sock.recv(2)
            length = struct.unpack("!H", ext)[0]
        elif length == 127:
            ext = sock.recv(8)
            length = struct.unpack("!Q", ext)[0]
        data = bytearray()
        while len(data) < length:
            chunk = sock.recv(min(length - len(data), 65536))
            if not chunk:
                break
            data.extend(chunk)
        return bytes(data)
    except Exception:
        return None


def extract_from_cdp_port_file(port_file_path: str) -> Optional[str]:
    """通过 DevToolsActivePort 文件与 Chrome/Edge CDP WebSocket 通信获取 Cookie"""
    if not os.path.exists(port_file_path):
        return None
    try:
        with open(port_file_path, "r", encoding="utf-8", errors="ignore") as f:
            lines = [l.strip() for l in f.readlines() if l.strip()]
        if len(lines) < 2:
            return None
        port = int(lines[0])
        browser_path = lines[1]
        if not browser_path.startswith("/"):
            browser_path = "/" + browser_path

        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(3.0)
        s.connect(("127.0.0.1", port))

        req_handshake = (
            f"GET {browser_path} HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        s.sendall(req_handshake.encode())
        resp = s.recv(4096).decode(errors="ignore")
        if "101" not in resp:
            s.close()
            return None

        # 发送 Storage.getCookies 请求获取所有 Cookie
        cmd = json.dumps({"id": 1, "method": "Storage.getCookies", "params": {}})
        s.sendall(_get_websocket_frame(cmd.encode("utf-8")))

        resp_data = _recv_websocket_frame(s)
        s.close()

        if not resp_data:
            return None

        res_json = json.loads(resp_data.decode("utf-8", errors="ignore"))
        cookies = res_json.get("result", {}).get("cookies", [])

        hongguo_dict = {}
        for c in cookies:
            domain = c.get("domain", "")
            if "hongguoduanju.com" in domain or "bytedance.com" in domain:
                name = c.get("name")
                val = c.get("value")
                if name and val:
                    hongguo_dict[name] = val

        if "sessionid" in hongguo_dict or "uid_tt" in hongguo_dict or len(hongguo_dict) >= 3:
            return "; ".join([f"{k}={v}" for k, v in hongguo_dict.items()])
    except Exception:
        pass
    return None


def extract_hongguo_cookies_from_browser() -> Tuple[bool, str, str]:
    """
    自动全方位扫描用户本机 Chrome、Edge、Firefox 浏览器中的红果短剧登录凭据。
    返回: (成功与否, cookie字符串, 提示说明)
    """
    # 1. 尝试从 Chrome DevToolsActivePort
    chrome_port_files = [
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data\DevToolsActivePort"),
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\User Data\DevToolsActivePort"),
    ]
    for pf in chrome_port_files:
        cookie_str = extract_from_cdp_port_file(pf)
        if cookie_str and ("sessionid" in cookie_str or "uid_tt" in cookie_str):
            b_name = "Google Chrome" if "Chrome" in pf else "Microsoft Edge"
            return True, cookie_str, f"成功从已运行的 {b_name} 中自动获取到官方登录凭证！"

    # 2. 尝试 rookiepy 提取 (Edge, Firefox, Chrome)
    try:
        import rookiepy
        target_domains = ["hongguoduanju.com", "douyin.com", "bytedance.com"]
        for b in ["edge", "firefox", "chrome"]:
            try:
                fn = getattr(rookiepy, b)
                cookies = fn(domains=target_domains)
                cdict = {}
                for c in cookies:
                    name = c.get("name")
                    val = c.get("value")
                    domain = c.get("domain", "")
                    if ("hongguo" in domain or "bytedance" in domain) and name and val:
                        cdict[name] = val
                if "sessionid" in cdict or "uid_tt" in cdict:
                    cookie_str = "; ".join([f"{k}={v}" for k, v in cdict.items()])
                    return True, cookie_str, f"成功通过本地浏览器 ({b.title()}) 自动提取到官方登录凭据！"
            except Exception:
                continue
    except ImportError:
        pass

    return False, "", "未在运行的浏览器中检测到红果账号，请在浏览器中登录 hongguoduanju.com 后重试"
