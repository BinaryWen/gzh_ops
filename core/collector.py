# -*- coding: utf-8 -*-
"""微信公众号后台采集器：会话探测、接口调用、限速保护与数据落库。

仅用于采集你本人登录并有权限管理的公众号后台数据。
凭证（Cookie / token）只保存在进程内存，不写入磁盘、不写入日志、不进入导出文件。
"""
from __future__ import annotations

import io
import json
import os
import random
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, time as dtime, timedelta
from typing import Any, Callable

import requests

from . import db
from .cdp import BrowserSession, mask_token

BASE = os.environ.get("GZH_WX_BASE", "https://mp.weixin.qq.com")
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
ProgressFn = Callable[[str, int, str], None]


class CollectorError(RuntimeError):
    """采集异常基类。异常信息可直接展示给用户，不能包含凭证。"""


class AuthError(CollectorError):
    pass


class RateLimitError(CollectorError):
    pass


class ApiError(CollectorError):
    pass


class TendencyParseError(CollectorError):
    pass


@dataclass
class Session:
    mode: str  # cdp | manual
    token: str
    cookie: str = field(repr=False)
    cookie_count: int = 0
    browser: str = ""
    tab_title: str = ""
    tab_host: str = ""
    connected_at: str = ""

    def public(self) -> dict[str, Any]:
        return {
            "connected": True,
            "mode": self.mode,
            "token_masked": mask_token(self.token),
            "cookie_count": self.cookie_count,
            "browser": self.browser,
            "tab_title": self.tab_title,
            "tab_host": self.tab_host,
            "connected_at": self.connected_at,
        }


def parse_manual_credentials(token_input: str, cookie_input: str) -> tuple[str, str]:
    """从用户粘贴的 token / 后台地址与 Cookie 中提取干净凭证。"""
    token_raw = (token_input or "").strip()
    m = re.search(r"[?&#]token=(\d+)", token_raw)
    if m:
        token = m.group(1)
    else:
        token = token_raw.strip().strip("'\"")
    if not re.fullmatch(r"\d{3,20}", token or ""):
        raise CollectorError("token 格式不正确：应为后台地址栏里的数字 token，或包含 token= 的完整后台链接。")

    raw = (cookie_input or "").strip()
    if raw.lower().startswith("curl "):
        m = re.search(r"(?:-H|--header)\s+['\"]cookie:\s*([^'\"]+)['\"]", raw, flags=re.I | re.S)
        if m:
            raw = m.group(1).strip()
    m = re.match(r"(?is)^cookie:\s*(.+)$", raw)
    if m:
        raw = m.group(1).strip()
    raw = raw.replace("\r", "").replace("\n", " ").strip().strip("'\"")
    if not raw or "=" not in raw:
        raise CollectorError("Cookie 格式不正确：请从开发者工具 Network → 请求头中复制完整的 Cookie 值。")
    return token, raw


def count_cookie_pairs(cookie: str) -> int:
    return len([p for p in cookie.split(";") if "=" in p])


def session_from_browser(bs: BrowserSession) -> Session:
    return Session(
        mode="cdp",
        token=bs.token,
        cookie=bs.cookie_header,
        cookie_count=bs.cookie_count,
        browser=bs.browser,
        tab_title=bs.tab_title,
        tab_host=bs.tab_host,
        connected_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )


def session_from_manual(token: str, cookie: str) -> Session:
    return Session(
        mode="manual",
        token=token,
        cookie=cookie,
        cookie_count=count_cookie_pairs(cookie),
        browser="手动会话",
        tab_title="手动粘贴的会话",
        tab_host="mp.weixin.qq.com",
        connected_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )


def _safe_int(v: Any, default: int | None = None) -> int | None:
    if v is None or v == "":
        return default
    try:
        if isinstance(v, str):
            v = v.replace(",", "").strip()
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _safe_float(v: Any, default: float | None = None) -> float | None:
    if v is None or v == "":
        return default
    try:
        if isinstance(v, str):
            v = v.replace(",", "").replace("%", "").strip()
        return float(v)
    except (TypeError, ValueError):
        return default


def _ts(v: Any) -> int | None:
    ts = _safe_int(v)
    if not ts or ts <= 0:
        return None
    if ts > 10_000_000_000:
        ts //= 1000
    return ts


def _norm_date(v: Any) -> str:
    if v is None:
        return ""
    try:
        if hasattr(v, "strftime"):
            return v.strftime("%Y-%m-%d")
    except Exception:
        pass
    if isinstance(v, (int, float)):
        # Excel 序列日期
        if 20000 < float(v) < 80000:
            try:
                return (datetime(1899, 12, 30) + timedelta(days=float(v))).strftime("%Y-%m-%d")
            except Exception:
                return ""
        return ""
    s = str(v).strip()
    m = re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            return ""
    if re.fullmatch(r"\d{10}", s):
        try:
            return datetime.fromtimestamp(int(s)).strftime("%Y-%m-%d")
        except (OverflowError, OSError, ValueError):
            return ""
    return ""


AUTO_TAG_RULES: list[tuple[str, str]] = [
    ("读书笔记", r"读《|书评|读书笔记|读完|这本书"),
    ("AI 观察", r"\bAI\b|人工智能|大模型|模型|Agent|智能体|提示词|GPT|Claude|DeepSeek|Kimi|Cursor|Copilot|生成式"),
    ("效率工具", r"效率|工具|自动化|笔记|工作流|脚本|模板|清单|知识库|桌面|搜索技巧"),
    ("运营复盘", r"公众号|涨粉|粉丝|推文|打开率|复盘|运营|标题党|内容日历|取关|内容矩阵"),
    ("产品思考", r"产品|需求|用户|定价|增长|功能|体验|灰度|评审|新手指引"),
    ("生活随笔", r"随笔|周末|生活|通勤|冬至|朋友|日常|薄荷|爬山|下午|晚上"),
]


def auto_tags(title: str, digest: str = "") -> list[str]:
    text = f"{title} {digest}".strip()
    for tag, pattern in AUTO_TAG_RULES:
        if re.search(pattern, text, flags=re.I):
            return [tag]
    return []


class WxClient:
    """微信公众号后台内部接口客户端（带礼貌间隔与频率限制识别）。"""

    def __init__(self, session: Session, delay: float = 1.2, timeout: float = 25.0, base_url: str | None = None):
        self.session = session
        self.delay = max(0.05, float(delay or 1.2))
        self.timeout = timeout
        self.base = (base_url or BASE).rstrip("/")
        self.http = requests.Session()
        self.http.headers.update(
            {
                "User-Agent": UA,
                "Referer": self.base + "/",
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Cookie": session.cookie,
            }
        )
        self._calls = 0

    def _polite_wait(self) -> None:
        if self._calls > 0:
            time.sleep(self.delay * random.uniform(0.85, 1.2))
        self._calls += 1

    def _base_params(self, extra: dict[str, Any] | None = None, json_mode: bool = True) -> dict[str, Any]:
        p: dict[str, Any] = {"token": self.session.token, "lang": "zh_CN"}
        if json_mode:
            p.update({"f": "json", "ajax": "1"})
        if extra:
            p.update(extra)
        return p

    def _get(self, path: str, params: dict[str, Any], binary: bool = False) -> Any:
        self._polite_wait()
        try:
            resp = self.http.get(self.base + path, params=params, timeout=self.timeout)
        except requests.Timeout as exc:
            raise CollectorError("请求公众号后台超时，请检查网络后重试。") from exc
        except requests.RequestException as exc:
            raise CollectorError("无法连接公众号后台，请检查网络或代理设置。") from exc
        if resp.status_code in (401, 403):
            raise AuthError("公众号后台拒绝了本次请求（HTTP 401/403），登录态可能已失效，请重新登录后连接。")
        if resp.status_code >= 400:
            raise ApiError(f"公众号后台返回异常状态 HTTP {resp.status_code}，请稍后再试。")
        if binary:
            return resp.content
        text = resp.text or ""
        try:
            data = resp.json()
        except ValueError as exc:
            # 返回登录页 / 验证页 HTML
            raise AuthError("接口返回的不是 JSON，登录态可能已失效或触发了安全验证，请重新登录公众号后台后再试。") from exc
        if not isinstance(data, dict):
            raise ApiError("接口返回格式异常。")
        base = data.get("base_resp") or {}
        ret = _safe_int(base.get("ret"), 0)
        if ret == 0:
            return data
        msg = str(base.get("err_msg") or "")
        if ret == 200003:
            raise AuthError("登录会话已失效（ret=200003），请重新登录公众号后台后再次连接。")
        if ret == 200013:
            raise RateLimitError("触发了公众号后台频率限制（ret=200013）。请等待 30–60 分钟后再同步，期间不要连续重试。")
        # 某些接口（如 useranalysis）不返回 base_resp，则 ret 默认为 0；非 0 才报错
        raise ApiError(f"接口返回错误（ret={ret}{('：' + msg) if msg else ''}），请稍后重试。")

    # ---------- 发表记录 ----------
    def fetch_publish_page(self, begin: int = 0, count: int = 20) -> dict[str, Any]:
        params = self._base_params(
            {
                "sub": "list",
                "search_field": "null",
                "begin": begin,
                "count": count,
                "query": "",
                "fakeid": "",
                "type": "101_1",
                "free_publish_type": "1",
                "sub_action": "list_ex",
            }
        )
        return self._get("/cgi-bin/appmsgpublish", params)

    @staticmethod
    def parse_publish_page(resp: dict[str, Any]) -> tuple[list[dict[str, Any]], int, int]:
        """解析三层嵌套 JSON，返回（文章列表，本页原始条数，total_count）。"""
        raw_page = resp.get("publish_page")
        if not raw_page:
            return [], 0, 0
        try:
            page = json.loads(raw_page) if isinstance(raw_page, str) else raw_page
        except (TypeError, ValueError):
            raise ApiError("发表记录数据结构异常（publish_page 解析失败）。")
        if not isinstance(page, dict):
            return [], 0, 0
        total_count = _safe_int(page.get("total_count"), 0) or 0
        out: list[dict[str, Any]] = []
        raw_count = 0
        for item in page.get("publish_list") or []:
            info = item.get("publish_info") if isinstance(item, dict) else None
            if isinstance(info, str):
                try:
                    info = json.loads(info)
                except (TypeError, ValueError):
                    continue
            if not isinstance(info, dict):
                continue
            sent_info = info.get("sent_info") if isinstance(info.get("sent_info"), dict) else {}
            sent_status = info.get("sent_status") if isinstance(info.get("sent_status"), dict) else {}
            appmsgex = info.get("appmsgex") or info.get("appmsg_info") or []
            if not isinstance(appmsgex, list):
                continue
            for m in appmsgex:
                if not isinstance(m, dict):
                    continue
                raw_count += 1
                idx = _safe_int(m.get("itemidx")) or _safe_int(m.get("idx")) or 1
                appmsgid = m.get("appmsgid") or m.get("appmsg_id") or info.get("appmsgid")
                title = str(m.get("title") or "").strip()
                if not title or not appmsgid:
                    continue
                msgid = f"{appmsgid}_{idx}"
                sent_ts = _ts(sent_info.get("time"))
                create_ts = _ts(m.get("create_time")) or _ts(m.get("send_time")) or _ts(info.get("update_time"))
                publish_ts = sent_ts or create_ts
                if not publish_ts:
                    continue
                dt = datetime.fromtimestamp(publish_ts)
                copyright_type = _safe_int(m.get("copyright_type"))
                is_orig = (
                    _safe_int(m.get("copyright_stat")) == 1
                    or copyright_type == 1
                    or _safe_int(m.get("is_original"), 0) == 1
                )
                sent_succ = _safe_int(sent_status.get("succ"), 0) or 0
                ptype = 0 if (sent_ts and (sent_succ > 0 or sent_info.get("is_send_all"))) else 1
                out.append(
                    {
                        "msgid": msgid,
                        "appmsgid": str(appmsgid),
                        "idx": idx,
                        "title": title,
                        "digest": str(m.get("digest") or "").strip(),
                        "link": str(m.get("link") or m.get("content_url") or ""),
                        "cover": str(m.get("cover") or m.get("cover_url") or ""),
                        "author": str(m.get("author") or m.get("author_name") or "").strip(),
                        "is_original": 1 if is_orig else 0,
                        "publish_ts": publish_ts,
                        "publish_date": dt.strftime("%Y-%m-%d"),
                        "publish_datetime": dt.strftime("%Y-%m-%d %H:%M"),
                        "sent_status": sent_succ,
                        "del_type": _safe_int(m.get("del_type"), 0) or 0,
                        "read_num": _safe_int(m.get("read_num")),
                        "like_num": _safe_int(m.get("like_num")),
                        "old_like_num": _safe_int(m.get("old_like_num")),
                        "comment_num": _safe_int(m.get("comment_num")),
                        "share_num": _safe_int(m.get("share_num")),
                        "reward_money": _safe_float(m.get("reward_money"), 0.0) or 0.0,
                        "copyright_type": copyright_type,
                        "ptype": ptype,
                    }
                )
        return out, raw_count, total_count

    def fetch_publish_articles(
        self,
        cutoff_ts: int | None = None,
        max_pages: int = 80,
        on_page: Callable[[int, int], None] | None = None,
        upper_ts: int | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        """拉取发表记录；保留 [cutoff_ts, upper_ts] 区间内的文章，更早的停止翻页。"""
        begin = 0
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        total_seen = 0
        for page_no in range(max_pages):
            resp = self.fetch_publish_page(begin=begin, count=20)
            entries, raw_count, total_count = self.parse_publish_page(resp)
            if raw_count == 0:
                break
            total_seen += raw_count
            reached_old = False
            for e in entries:
                if e["msgid"] in seen:
                    continue
                seen.add(e["msgid"])
                if cutoff_ts and e["publish_ts"] < cutoff_ts:
                    reached_old = True
                    continue
                if upper_ts is not None and e["publish_ts"] > upper_ts:
                    # 晚于自定义结束日期的文章跳过，但仍需继续往后翻页
                    continue
                out.append(e)
            if on_page:
                on_page(page_no + 1, len(out))
            if reached_old:
                break
            begin += raw_count
            if total_count and begin >= total_count:
                break
        out.sort(key=lambda a: a["publish_ts"], reverse=True)
        return out, total_seen

    # ---------- 文章级统计 ----------
    def fetch_article_stats(self, begin_ts: int, end_ts: int, on_page: Callable[[int, int], None] | None = None) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        seen: set[tuple[str, str, int]] = set()
        page_counter = 0
        for ptype in (0, 1):
            offset = 0
            for _ in range(120):
                params = {
                    "action": "get_article_total",
                    "begin_timestamp": begin_ts,
                    "end_timestamp": end_ts,
                    "offset": offset,
                    "size": 20,
                    "publish_list_type": ptype,
                    "token": self.session.token,
                    "lang": "zh_CN",
                    "f": "json",
                }
                data = self._get("/misc/appmsganalysis", params)
                body = data.get("body") or {}
                if isinstance(body, str):
                    try:
                        body = json.loads(body)
                    except (TypeError, ValueError):
                        body = {}
                tables = (body.get("tables") if isinstance(body, dict) else None) or data.get("tables") or []
                got = 0
                for tb in tables:
                    if not isinstance(tb, dict):
                        continue
                    for line in tb.get("lines") or []:
                        if not isinstance(line, dict):
                            continue
                        fields: dict[str, Any] = {}
                        for f in line.get("fields") or []:
                            if isinstance(f, dict) and f.get("key") is not None:
                                fields[str(f["key"])] = f.get("value")
                        msgid = str(fields.get("msgid") or "").strip()
                        if not msgid:
                            continue
                        ref_date = _norm_date(fields.get("ref_date") or fields.get("date"))
                        key = (msgid, ref_date, ptype)
                        if key in seen:
                            continue
                        seen.add(key)
                        got += 1
                        rows.append(
                            {
                                "msgid": msgid,
                                "ref_date": ref_date,
                                "ptype": ptype,
                                "title": str(fields.get("title") or "").strip(),
                                "read_user": _safe_int(fields.get("read_user")),
                                "share_user": _safe_int(fields.get("share_user")),
                                "read_subscribe_user": _safe_int(fields.get("read_subscribe_user")),
                                "finish_read_rate": _safe_float(fields.get("finish_read_rate")),
                                "read_rate": _safe_float(fields.get("read_rate")),
                                "audio_listen_uv": _safe_int(fields.get("audio_listen_uv")),
                                "raw": fields,
                            }
                        )
                page_counter += 1
                if on_page:
                    on_page(page_counter, len(rows))
                if got == 0:
                    break
                offset += got
        return rows

    # ---------- 用户增长 ----------
    def fetch_user_growth(self, begin_date: str, end_date: str) -> list[dict[str, Any]]:
        params = {
            "begin_date": begin_date,
            "end_date": end_date,
            "source": 0,
            "token": self.session.token,
            "lang": "zh_CN",
            "f": "json",
        }
        data = self._get("/misc/useranalysis", params)
        cats = data.get("category_list") or []
        rows: list[dict[str, Any]] = []
        if cats and isinstance(cats[0], dict):
            for r in cats[0].get("list") or []:
                if not isinstance(r, dict):
                    continue
                d = _norm_date(r.get("date") or r.get("ref_date"))
                if not d:
                    continue
                rows.append(
                    {
                        "date": d,
                        "new_user": _safe_int(r.get("new_user")),
                        "netgain_user": _safe_int(r.get("netgain_user")),
                        "cancel_user": _safe_int(r.get("cancel_user")),
                        "cumulate_user": _safe_int(r.get("cumulate_user")),
                        "raw": r,
                    }
                )
        rows.sort(key=lambda x: x["date"])
        return rows

    # ---------- 每日趋势 xls ----------
    def download_tendency(self, begin_ts: int, end_ts: int) -> bytes:
        params = {
            "action": "download_summary_tendency",
            "begin_timestamp": begin_ts,
            "end_timestamp": end_ts,
            "token": self.session.token,
            "lang": "zh_CN",
        }
        raw = self._get("/misc/appmsganalysis", params, binary=True)
        head = (raw or b"")[:64].lstrip()
        if head.startswith(b"<") or b"<html" in head.lower():
            raise AuthError("渠道趋势下载失败：后台返回了登录页或错误页，请重新登录后再试。")
        return raw

    # ---------- 连通性探测 ----------
    def probe(self) -> dict[str, Any]:
        resp = self.fetch_publish_page(begin=0, count=5)
        entries, raw_count, total_count = self.parse_publish_page(resp)
        return {"ok": True, "sample_count": len(entries), "raw_count": raw_count, "total_count": total_count}


def _cell_text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v != v:  # NaN
        return ""
    if hasattr(v, "strftime"):
        try:
            return v.strftime("%Y-%m-%d")
        except Exception:
            return str(v)
    s = str(v).strip()
    return "" if s.lower() in ("nan", "nat", "none") else s


def parse_tendency_xls(content: bytes) -> dict[str, list[dict[str, Any]]]:
    """解析「下载数据」得到的每日趋势 xls（三块横向排布）。"""
    if not content or len(content) < 64:
        raise TendencyParseError("渠道趋势文件为空。")
    try:
        import pandas as pd
    except ImportError as exc:
        raise TendencyParseError("未安装 pandas，无法解析渠道趋势文件。") from exc
    try:
        df = pd.read_excel(io.BytesIO(content), header=None, engine="xlrd")
    except Exception as exc:
        raise TendencyParseError("渠道趋势文件不是有效的 xls 工作簿。") from exc
    if df.shape[1] < 16:
        # 补齐列，避免越界
        for c in range(df.shape[1], 16):
            df[c] = None

    daily_reads: list[dict[str, Any]] = []
    daily_activity: list[dict[str, Any]] = []
    article_channels: list[dict[str, Any]] = []
    for i in range(len(df)):
        d1 = _norm_date(df.iloc[i, 1])
        ch1 = _cell_text(df.iloc[i, 2])
        if d1 and ch1 and ch1 not in ("渠道", "传播渠道"):
            val = _safe_int(df.iloc[i, 3], 0)
            if val is not None:
                daily_reads.append({"date": d1, "channel": ch1, "reads": int(val)})
        d2 = _norm_date(df.iloc[i, 5])
        if d2:
            daily_activity.append(
                {
                    "date": d2,
                    "share_user": _safe_int(df.iloc[i, 6], 0) or 0,
                    "read_original": _safe_int(df.iloc[i, 7], 0) or 0,
                    "favorite": _safe_int(df.iloc[i, 8], 0) or 0,
                    "publish_count": _safe_int(df.iloc[i, 9], 0) or 0,
                }
            )
        ch3 = _cell_text(df.iloc[i, 11])
        if ch3 and ch3 not in ("传播渠道", "渠道"):
            pubdate = _norm_date(df.iloc[i, 12])
            title = _cell_text(df.iloc[i, 13])
            reads = _safe_int(df.iloc[i, 14])
            if pubdate and title and reads is not None:
                pct = _safe_float(df.iloc[i, 15], 0.0) or 0.0
                if pct > 1.0:
                    pct = pct / 100.0
                article_channels.append(
                    {"channel": ch3, "pubdate": pubdate, "title": title, "reads": int(reads), "pct": round(pct, 4)}
                )
    if not (daily_reads or daily_activity or article_channels):
        raise TendencyParseError("渠道趋势文件中未识别到有效数据行。")
    # 去重
    dedup_reads = {(r["date"], r["channel"]): r for r in daily_reads}
    dedup_act = {r["date"]: r for r in daily_activity}
    return {
        "daily_reads": list(dedup_reads.values()),
        "daily_activity": list(dedup_act.values()),
        "article_channel_reads": article_channels,
    }


def _to_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        raise CollectorError("日期格式不正确，请使用「年-月-日」格式。")


def sync_live(
    session: Session,
    days: int = 90,
    include_trend: bool = True,
    include_growth: bool = True,
    progress: ProgressFn | None = None,
    delay: float = 1.2,
    base_url: str | None = None,
    start_date: date | str | None = None,
    end_date: date | str | None = None,
) -> dict[str, Any]:
    """执行一次完整同步，返回标准化后的原始数据集合。

    默认按 days 取近 N 天或全部；传入 start_date + end_date 时按发表的
    「年-月-日」闭区间采集，文章、统计、粉丝与渠道趋势都限定在该区间。
    """
    def emit(stage: str, pct: int, msg: str) -> None:
        if progress:
            progress(stage, pct, msg)

    days = int(days or 0)
    today = date.today()
    sd = _to_date(start_date)
    ed = _to_date(end_date)
    custom = sd is not None or ed is not None
    if custom:
        if sd is None or ed is None:
            raise CollectorError("自定义采集范围需要同时提供开始日期和结束日期。")
        if sd > ed:
            raise CollectorError("开始日期不能晚于结束日期。")
        if ed > today:
            raise CollectorError("结束日期不能晚于今天。")
        if sd.year < 2018:
            raise CollectorError("开始日期不能早于 2018 年 1 月 1 日。")
        start = sd
        end = ed
        cutoff_ts: int | None = int(datetime.combine(start, dtime.min).timestamp())
        upper_ts: int | None = (
            int(datetime.combine(end + timedelta(days=1), dtime.min).timestamp()) - 1 if end < today else int(time.time())
        )
        end_ts = upper_ts
        scope = start.isoformat() if start == end else f"{start.isoformat()} 至 {end.isoformat()}"
    else:
        end = today
        upper_ts = None
        if days > 0:
            start = today - timedelta(days=days - 1)
            cutoff_ts = int(datetime.combine(start, dtime.min).timestamp())
        else:
            start = date(2018, 1, 1)
            cutoff_ts = None
        end_ts = int(time.time())
        scope = f"近{days}天" if days > 0 else "全部"

    client = WxClient(session, delay=delay, base_url=base_url)
    warnings: list[str] = []

    emit("probe", 4, "正在校验登录态并读取第 1 页发表记录…")
    articles, total_seen = client.fetch_publish_articles(
        cutoff_ts=cutoff_ts,
        upper_ts=upper_ts,
        on_page=lambda p, n: emit("list", min(34, 6 + p * 3), f"正在读取发表记录：第 {p} 页，已收集 {n} 篇"),
    )
    if not articles:
        raise CollectorError("没有读取到发表记录。请确认该公众号在所选时间范围内有已发表内容，或适当扩大采集时间范围。")
    emit("list", 36, f"发表记录读取完成：时间范围内 {len(articles)} 篇（本次共扫描 {total_seen} 篇）。")

    # 统计与趋势的起始时间：自定义区间用区间起点，近 N 天用起点，全部历史用最早文章时间
    if custom or days > 0:
        stat_start = start
    else:
        earliest = min(int(a["publish_ts"]) for a in articles)
        stat_start = datetime.fromtimestamp(earliest).date() - timedelta(days=1)
    begin_ts = int(datetime.combine(stat_start, dtime.min).timestamp())

    emit("stats", 40, "正在拉取文章级统计（阅读人数、完读率、分享人数）…")
    stats = client.fetch_article_stats(
        begin_ts,
        end_ts,
        on_page=lambda p, n: emit("stats", min(66, 42 + p), f"正在读取文章统计：第 {p} 批，累计 {n} 条"),
    )
    matched = sum(1 for a in articles if any(s["msgid"] == a["msgid"] for s in stats))
    if not stats:
        warnings.append("未获取到文章级统计（可能尚未到 T+1 出数时间），本次将回退使用列表页阅读数。")
        emit("stats", 68, warnings[-1])
    else:
        emit("stats", 68, f"文章统计读取完成：{len(stats)} 条，覆盖 {matched}/{len(articles)} 篇文章。")

    growth: list[dict[str, Any]] = []
    if include_growth:
        if custom:
            g_start, g_end = start, end
        else:
            g_start = start if days > 0 else min(datetime.fromtimestamp(min(a["publish_ts"] for a in articles)).date(), today - timedelta(days=30))
            g_end = today
        emit("growth", 74, "正在拉取粉丝增长曲线…")
        growth = client.fetch_user_growth(g_start.isoformat(), g_end.isoformat())
        emit("growth", 82, f"粉丝数据读取完成：{len(growth)} 天。")

    tendency: dict[str, list[dict[str, Any]]] = {"daily_reads": [], "daily_activity": [], "article_channel_reads": []}
    if include_trend:
        emit("trend", 86, "正在下载并解析每日渠道趋势报表…")
        try:
            raw_xls = client.download_tendency(begin_ts, end_ts)
            tendency = parse_tendency_xls(raw_xls)
            emit("trend", 95, f"渠道趋势解析完成：{len(tendency['daily_reads'])} 条渠道日数据。")
        except AuthError:
            raise
        except Exception as exc:
            msg = "渠道趋势报表解析失败，本次跳过渠道构成与逐日趋势（不影响文章与粉丝数据）：" + str(exc)[:120]
            warnings.append(msg)
            emit("trend", 95, msg)

    emit("save", 97, "正在清洗、去重并写入本地数据库…")
    return {
        "articles": articles,
        "article_stats": stats,
        "user_growth": growth,
        "tendency": tendency,
        "warnings": warnings,
        "scope": scope,
        "days": 0 if custom else days,
        "start_date": start.isoformat() if (custom or days > 0) else (min(a["publish_date"] for a in articles) if articles else ""),
        "end_date": end.isoformat(),
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def save_live_payload(payload: dict[str, Any]) -> dict[str, int]:
    """将一次真实同步结果写入 SQLite，保留用户对已有文章的标签与备注。"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db.get_db() as conn:
        old = {r["msgid"]: {"tags": r["tags"], "note": r["note"]} for r in conn.execute("SELECT msgid, tags, note FROM articles").fetchall()}
        meta = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta").fetchall()}
        old_source = meta.get("data_source") or ""
        conn.execute("DELETE FROM articles")
        conn.execute("DELETE FROM article_stats")
        conn.execute("DELETE FROM user_growth")
        conn.execute("DELETE FROM daily_reads")
        conn.execute("DELETE FROM daily_activity")
        conn.execute("DELETE FROM article_channel_reads")

        for a in payload["articles"]:
            prev = old.get(a["msgid"])
            if prev is not None:
                tags_json, note = prev["tags"], prev["note"]
            else:
                tags_json = json.dumps(auto_tags(a["title"], a.get("digest", "")), ensure_ascii=False)
                note = ""
            conn.execute(
                """
                INSERT OR REPLACE INTO articles(msgid, appmsgid, idx, title, digest, link, cover, author, is_original,
                    publish_ts, publish_date, publish_datetime, sent_status, del_type, read_num, like_num,
                    old_like_num, comment_num, share_num, reward_money, copyright_type, ptype, tags, note, created_at, updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    a["msgid"], a["appmsgid"], a["idx"], a["title"], a.get("digest", ""), a.get("link", ""), a.get("cover", ""),
                    a.get("author", ""), a.get("is_original", 0), a.get("publish_ts"), a.get("publish_date"), a.get("publish_datetime"),
                    a.get("sent_status", 0), a.get("del_type", 0), a.get("read_num"), a.get("like_num"), a.get("old_like_num"),
                    a.get("comment_num"), a.get("share_num"), a.get("reward_money", 0), a.get("copyright_type"), a.get("ptype", 0),
                    tags_json, note, now, now,
                ),
            )
        for s in payload["article_stats"]:
            conn.execute(
                """
                INSERT OR REPLACE INTO article_stats(msgid, ref_date, ptype, title, read_user, share_user,
                    read_subscribe_user, finish_read_rate, read_rate, audio_listen_uv, raw)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    s["msgid"], s.get("ref_date", ""), s.get("ptype", 0), s.get("title", ""), s.get("read_user"),
                    s.get("share_user"), s.get("read_subscribe_user"), s.get("finish_read_rate"), s.get("read_rate"),
                    s.get("audio_listen_uv"), json.dumps(s.get("raw") or {}, ensure_ascii=False),
                ),
            )
        for g in payload.get("user_growth") or []:
            conn.execute(
                "INSERT OR REPLACE INTO user_growth(date, new_user, netgain_user, cancel_user, cumulate_user, raw) VALUES(?,?,?,?,?,?)",
                (g["date"], g.get("new_user"), g.get("netgain_user"), g.get("cancel_user"), g.get("cumulate_user"), json.dumps(g.get("raw") or {}, ensure_ascii=False)),
            )
        ten = payload.get("tendency") or {}
        conn.executemany(
            "INSERT OR REPLACE INTO daily_reads(date, channel, reads) VALUES(:date, :channel, :reads)",
            ten.get("daily_reads") or [],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO daily_activity(date, share_user, read_original, favorite, publish_count) VALUES(:date, :share_user, :read_original, :favorite, :publish_count)",
            ten.get("daily_activity") or [],
        )
        conn.executemany(
            "INSERT INTO article_channel_reads(channel, pubdate, title, reads, pct) VALUES(:channel, :pubdate, :title, :reads, :pct)",
            ten.get("article_channel_reads") or [],
        )

        new_meta: dict[str, Any] = {
            "data_source": "live",
            "last_sync_at": now,
            "last_sync_mode": "live",
            "last_scope": payload.get("scope", ""),
        }
        if old_source != "live" or not meta.get("account_name") or meta.get("account_name") in ("山窗札记", "我的公众号"):
            new_meta["account_name"] = "我的公众号"
            new_meta["account_tagline"] = "内容与数据工作台"
            new_meta["report_title"] = "公众号运营数据看板"
        conn.executemany("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", [(k, str(v)) for k, v in new_meta.items()])

        counts = {
            "articles": len(payload["articles"]),
            "article_stats": len(payload["article_stats"]),
            "user_growth": len(payload.get("user_growth") or []),
            "daily_reads": len(ten.get("daily_reads") or []),
            "daily_activity": len(ten.get("daily_activity") or []),
            "article_channel_reads": len(ten.get("article_channel_reads") or []),
        }
    return counts
