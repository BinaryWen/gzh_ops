# -*- coding: utf-8 -*-
"""连接本机已开启远程调试的 Chrome / Edge，复用已登录标签页的会话。

安全说明：
- 只通过浏览器调试协议读取 Cookie 与当前标签页地址；
- Cookie 仅用于本次采集，不写入磁盘、不写日志、不出现在接口响应中。
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.request
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlparse

import websocket


class CdpError(RuntimeError):
    pass


class BrowserNotConnected(CdpError):
    pass


class MpTabNotFound(CdpError):
    pass


@dataclass
class BrowserEndpoint:
    browser: str
    label: str
    port: int
    ws_path: str | None
    ws_url: str
    source: str


@dataclass
class BrowserSession:
    token: str
    cookie_header: str
    cookie_count: int
    tab_title: str
    tab_host: str
    browser: str

    def __repr__(self) -> str:  # 避免凭证进入日志
        return f"BrowserSession(token=***, cookies={self.cookie_count}, browser={self.browser})"


BROWSERS = {
    "chrome": {"label": "Google Chrome", "dirs": ["Google/Chrome"], "file": "Chrome/User Data"},
    "chromium": {"label": "Chromium", "dirs": ["Chromium"], "file": "Chromium/User Data"},
    "edge": {"label": "Microsoft Edge", "dirs": ["Microsoft/Edge"], "file": "Edge/User Data"},
}


def _devtools_port_path(browser: str) -> str | None:
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local"))
        mapping = {
            "chrome": os.path.join(local, "Google", "Chrome", "User Data", "DevToolsActivePort"),
            "chromium": os.path.join(local, "Chromium", "User Data", "DevToolsActivePort"),
            "edge": os.path.join(local, "Microsoft", "Edge", "User Data", "DevToolsActivePort"),
        }
    elif sys.platform == "darwin":
        base = os.path.join(home, "Library", "Application Support")
        mapping = {
            "chrome": os.path.join(base, "Google", "Chrome", "DevToolsActivePort"),
            "chromium": os.path.join(base, "Chromium", "DevToolsActivePort"),
            "edge": os.path.join(base, "Microsoft Edge", "DevToolsActivePort"),
        }
    else:
        base = os.path.join(home, ".config")
        mapping = {
            "chrome": os.path.join(base, "google-chrome", "DevToolsActivePort"),
            "chromium": os.path.join(base, "chromium", "DevToolsActivePort"),
            "edge": os.path.join(base, "microsoft-edge", "DevToolsActivePort"),
        }
    return mapping.get(browser)


def _probe_http_endpoint(port: int, timeout: float = 2.0) -> str | None:
    """兼容手动 --remote-debugging-port 启动的 Chrome。"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        ua = str(data.get("Browser") or "") + " " + str(data.get("User-Agent") or "")
        if "headless" in ua.lower():
            return None
        ws = data.get("webSocketDebuggerUrl")
        if ws and ws.startswith("ws://"):
            return ws.replace("localhost", "127.0.0.1")
    except Exception:
        return None
    return None


def discover_browser(browser: str = "chrome", explicit_port: int | None = None, explicit_ws_path: str | None = None) -> BrowserEndpoint:
    """发现可用的浏览器调试端点。优先读 DevToolsActivePort；否则探测固定端口。"""
    browser = (browser or "chrome").lower()
    if browser not in BROWSERS:
        raise BrowserNotConnected("不支持的浏览器类型，请选择 Chrome、Chromium 或 Edge。")
    label = BROWSERS[browser]["label"]

    if explicit_port:
        ws_path = explicit_ws_path or None
        if ws_path:
            return BrowserEndpoint(browser, label, explicit_port, ws_path, f"ws://127.0.0.1:{explicit_port}{ws_path}", "toggle")
        ws = _probe_http_endpoint(explicit_port)
        if ws:
            return BrowserEndpoint(browser, label, explicit_port, None, ws, "port")
        raise BrowserNotConnected(f"端口 {explicit_port} 未提供可用的调试端点。")

    port_file = _devtools_port_path(browser)
    if port_file and os.path.exists(port_file):
        try:
            lines = [ln.strip() for ln in open(port_file, encoding="utf-8").read().splitlines() if ln.strip()]
            port = int(lines[0])
            ws_path = lines[1] if len(lines) > 1 else None
            if ws_path:
                return BrowserEndpoint(browser, label, port, ws_path, f"ws://127.0.0.1:{port}{ws_path}", "toggle")
            ws = _probe_http_endpoint(port)
            if ws:
                return BrowserEndpoint(browser, label, port, None, ws, "port")
        except (OSError, ValueError, IndexError):
            pass

    # 兜底：常见固定端口
    for port in (9222, 9229, 9333):
        ws = _probe_http_endpoint(port)
        if ws:
            return BrowserEndpoint(browser, label, port, None, ws, "port")

    raise BrowserNotConnected(
        f"未检测到 {label} 的远程调试端口。请在 {label} 地址栏打开 "
        f"{browser}://inspect/#remote-debugging 并开启 “Allow remote debugging for this browser instance”，"
        "保持公众号后台标签页打开后重试。"
    )


class CDPClient:
    def __init__(self, ws_url: str, timeout: float = 15.0):
        try:
            self.ws = websocket.create_connection(ws_url, timeout=timeout, suppress_origin=True)
        except Exception as exc:  # 连接被拒绝 / 未授权
            raise BrowserNotConnected(
                "无法连接到浏览器调试端口。请确认已开启远程调试开关，并在浏览器弹出的授权提示中点击“允许”。"
            ) from exc
        self._id = 0

    def send(self, method: str, params: dict[str, Any] | None = None, session_id: str | None = None) -> dict[str, Any]:
        self._id += 1
        msg_id = self._id
        payload: dict[str, Any] = {"id": msg_id, "method": method, "params": params or {}}
        if session_id:
            payload["sessionId"] = session_id
        self.ws.send(json.dumps(payload, ensure_ascii=False))
        deadline = time.time() + 20
        while time.time() < deadline:
            raw = self.ws.recv()
            if not raw:
                continue
            data = json.loads(raw)
            if data.get("id") == msg_id:
                if "error" in data:
                    raise CdpError(f"{method} 失败：{data['error'].get('message', 'unknown error')}")
                return data.get("result", {})
        raise CdpError(f"{method} 超时")

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass


def _mask_token(token: str) -> str:
    if not token:
        return ""
    if len(token) <= 4:
        return "*" * len(token)
    return token[:2] + "*" * max(2, len(token) - 4) + token[-2:]


def mask_token(token: str) -> str:
    return _mask_token(token)


def _token_from_url(url: str) -> str | None:
    try:
        q = parse_qs(urlparse(url).query)
        if q.get("token"):
            return q["token"][0]
    except Exception:
        pass
    m = re.search(r"[?&#]token=(\d+)", url or "")
    return m.group(1) if m else None


def read_browser_session(
    browser: str = "chrome",
    endpoint: BrowserEndpoint | None = None,
    url_prefix: str = "https://mp.weixin.qq.com",
    cookie_domain_suffix: str = "weixin.qq.com",
) -> BrowserSession:
    """读取已登录公众号后台标签页的 token，以及该标签页可用的微信公众号 Cookie。"""
    endpoint = endpoint or discover_browser(browser)
    client = CDPClient(endpoint.ws_url)
    try:
        targets = client.send("Target.getTargets").get("targetInfos", [])
        pages = [t for t in targets if t.get("type") == "page" and str(t.get("url", "")).startswith(url_prefix)]
        if not pages:
            raise MpTabNotFound(
                "没有找到微信公众号后台标签页。请先在 Chrome 中打开 https://mp.weixin.qq.com/ 并扫码登录，保持该标签页打开后重试。"
            )
        # 优先带 token 的标签页
        page = next((t for t in pages if _token_from_url(t.get("url", ""))), pages[0])
        url = page.get("url", "")
        token = _token_from_url(url)
        if not token:
            raise MpTabNotFound(
                "已找到公众号页面，但地址中没有登录 token。请打开后台首页（地址形如 /cgi-bin/home?...&token=...）后重试。"
            )
        try:
            raw_cookies = client.send("Storage.getCookies").get("cookies", [])
        except CdpError:
            # 兼容极少数只允许页面级 Network 域的浏览器实现
            attached = client.send("Target.attachToTarget", {"targetId": page.get("targetId"), "flatten": True})
            raw_cookies = client.send("Network.getAllCookies", session_id=attached.get("sessionId")).get("cookies", [])
        now = time.time()
        picked: list[dict[str, Any]] = []
        for c in raw_cookies:
            domain = str(c.get("domain") or "").lstrip(".").lower()
            name = str(c.get("name") or "")
            if not name:
                continue
            if not (domain == cookie_domain_suffix or domain.endswith("." + cookie_domain_suffix)):
                continue
            expires = c.get("expires", -1)
            if isinstance(expires, (int, float)) and expires not in (-1, 0) and expires < now - 60:
                continue
            picked.append(c)
        if not picked:
            raise MpTabNotFound("未在浏览器中找到可用的公众号会话 Cookie，请确认已成功登录公众号后台。")
        # 更具体的域名放前面，同名去重
        picked.sort(key=lambda c: (len(str(c.get("domain") or "")), len(str(c.get("path") or ""))), reverse=True)
        seen: set[str] = set()
        parts: list[str] = []
        for c in picked:
            n = str(c.get("name"))
            if n in seen:
                continue
            seen.add(n)
            parts.append(f"{n}={c.get('value', '')}")
        return BrowserSession(
            token=token,
            cookie_header="; ".join(parts),
            cookie_count=len(parts),
            tab_title=str(page.get("title") or "微信公众号后台"),
            tab_host=urlparse(url).netloc or "mp.weixin.qq.com",
            browser=endpoint.label,
        )
    finally:
        client.close()
