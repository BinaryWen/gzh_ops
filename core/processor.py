# -*- coding: utf-8 -*-
"""数据清洗、关联与指标计算。所有看板与导出都从同一套口径出数。"""
from __future__ import annotations

import json
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any, Iterable

from . import db

CHANNEL_ORDER = ["公众号消息", "聊天会话", "朋友圈", "公众号主页", "搜一搜", "推荐", "其他"]


def safe_int(v: Any, default: int | None = None) -> int | None:
    if v is None or v == "":
        return default
    try:
        if isinstance(v, str):
            v = v.replace(",", "").strip()
        return int(float(v))
    except (TypeError, ValueError):
        return default


def safe_float(v: Any, default: float | None = None) -> float | None:
    if v is None or v == "":
        return default
    try:
        if isinstance(v, str):
            v = v.replace(",", "").replace("%", "").strip()
        return float(v)
    except (TypeError, ValueError):
        return default


def parse_tags(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(t).strip() for t in raw if str(t).strip()]
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return [str(t).strip() for t in data if str(t).strip()]
    except (TypeError, ValueError, json.JSONDecodeError):
        pass
    return [t.strip() for t in str(raw).replace("，", ",").split(",") if t.strip()]


def median(values: Iterable[float]) -> float | None:
    vals = [float(v) for v in values if v is not None]
    return round(statistics.median(vals), 2) if vals else None


def pct_change(cur: float | None, prev: float | None) -> float | None:
    if cur is None or prev in (None, 0):
        return None
    return round((cur - prev) / prev * 100, 1)


def _ts_to_dt(ts: Any) -> datetime | None:
    ts = safe_int(ts)
    if not ts:
        return None
    try:
        if ts > 10_000_000_000:  # 毫秒时间戳
            ts = ts // 1000
        return datetime.fromtimestamp(ts)
    except (OverflowError, OSError, ValueError):
        return None


def _date_range(start: date, end: date) -> list[str]:
    out, cur = [], start
    while cur <= end:
        out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def get_articles_with_metrics(conn, days: int = 0, today: date | None = None) -> list[dict[str, Any]]:
    """文章主表左连接统计表，统一生成派生指标。"""
    rows = conn.execute(
        """
        SELECT a.*, s.read_user, s.share_user, s.read_subscribe_user,
               s.finish_read_rate, s.read_rate, s.ref_date AS stat_date
        FROM articles a
        LEFT JOIN (
            SELECT msgid,
                   MAX(read_user) AS read_user,
                   MAX(share_user) AS share_user,
                   MAX(read_subscribe_user) AS read_subscribe_user,
                   MAX(finish_read_rate) AS finish_read_rate,
                   MAX(read_rate) AS read_rate,
                   MAX(ref_date) AS ref_date
            FROM article_stats GROUP BY msgid
        ) s ON a.msgid = s.msgid
        ORDER BY a.publish_ts DESC, a.msgid DESC
        """
    ).fetchall()
    items: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        reads = d.get("read_user")
        reads_source = "stat"
        if reads is None:
            rn = safe_int(d.get("read_num"))
            reads = rn if rn and rn > 0 else None
            reads_source = "list" if reads is not None else "none"
        share = d.get("share_user")
        if share is None:
            share = safe_int(d.get("share_num"), 0) or 0
        likes = safe_int(d.get("old_like_num"), 0) or 0       # 点赞
        wow = safe_int(d.get("like_num"), 0) or 0             # 在看
        comments = safe_int(d.get("comment_num"), 0) or 0
        interactions = int(share or 0) + likes + wow + comments
        tags = parse_tags(d.get("tags"))
        finish = safe_float(d.get("finish_read_rate"))
        read_rate = safe_float(d.get("read_rate"))
        item = {
            "msgid": d.get("msgid"),
            "appmsgid": d.get("appmsgid"),
            "idx": safe_int(d.get("idx"), 1),
            "title": d.get("title") or "",
            "digest": d.get("digest") or "",
            "link": d.get("link") or "",
            "cover": d.get("cover") or "",
            "author": d.get("author") or "",
            "is_original": bool(d.get("is_original")),
            "publish_ts": safe_int(d.get("publish_ts")),
            "publish_date": d.get("publish_date") or "",
            "publish_datetime": d.get("publish_datetime") or "",
            "read_num": safe_int(d.get("read_num")),
            "reads": int(reads) if reads is not None else None,
            "reads_source": reads_source,
            "share": int(share or 0),
            "likes": likes,
            "wow": wow,
            "comments": comments,
            "interactions": interactions,
            "interaction_rate": round(interactions / reads, 5) if reads and reads > 0 else None,
            "finish_read_rate": finish,
            "read_rate": read_rate,
            "read_subscribe_user": safe_int(d.get("read_subscribe_user")),
            "tags": tags,
            "note": d.get("note") or "",
            "title_len": len(d.get("title") or ""),
            "ptype": safe_int(d.get("ptype"), 0),
        }
        items.append(item)
    if days and days > 0:
        as_of = today or date.today()
        cutoff = (as_of - timedelta(days=days - 1)).isoformat()
        items = [it for it in items if (it["publish_date"] or "") >= cutoff]
    return items


def _filter_daily(conn, days: int, today: date) -> tuple[date | None, date]:
    if days and days > 0:
        return today - timedelta(days=days - 1), today
    row = conn.execute("SELECT MIN(d) AS d FROM (SELECT MIN(publish_date) AS d FROM articles UNION ALL SELECT MIN(date) FROM daily_reads UNION ALL SELECT MIN(date) FROM user_growth)").fetchone()
    start_raw = row["d"] if row else None
    if start_raw:
        try:
            start = datetime.strptime(str(start_raw)[:10], "%Y-%m-%d").date()
        except ValueError:
            start = today - timedelta(days=89)
    else:
        start = today - timedelta(days=89)
    return min(start, today), today


def _followers(conn, start: date | None, today: date) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT date, new_user, netgain_user, cancel_user, cumulate_user FROM user_growth ORDER BY date").fetchall()
    all_rows = [dict(r) for r in rows]
    if not all_rows:
        return []
    prev_cum = None
    out: list[dict[str, Any]] = []
    for r in all_rows:
        cum = safe_int(r.get("cumulate_user"))
        if start is not None and (r.get("date") or "") < start.isoformat():
            if cum is not None:
                prev_cum = cum
            continue
        if (r.get("date") or "") > today.isoformat():
            continue
        derived = None
        if cum is not None and prev_cum is not None:
            derived = cum - prev_cum
        out.append(
            {
                "date": r.get("date"),
                "cumulate_user": cum,
                "new_user": safe_int(r.get("new_user")),
                "cancel_user": safe_int(r.get("cancel_user")),
                "netgain_user": derived if derived is not None else safe_int(r.get("netgain_user")),
                "derived_net": derived,
            }
        )
        if cum is not None:
            prev_cum = cum
    return out


def _channels(conn, start: date | None, today: date) -> list[dict[str, Any]]:
    sql = "SELECT date, channel, reads FROM daily_reads WHERE 1=1"
    params: list[Any] = []
    if start is not None:
        sql += " AND date >= ?"
        params.append(start.isoformat())
    sql += " AND date <= ?"
    params.append(today.isoformat())
    rows = conn.execute(sql, params).fetchall()
    agg: dict[str, int] = defaultdict(int)
    for r in rows:
        ch = (r["channel"] or "").strip()
        if not ch or ch == "全部":
            continue
        agg[ch] += safe_int(r["reads"], 0) or 0
    if not agg:
        # 只有「全部」时兜底；这种情况无法拆分渠道，不绘制渠道构成
        return []
    ordered = sorted(agg.items(), key=lambda kv: (-kv[1], CHANNEL_ORDER.index(kv[0]) if kv[0] in CHANNEL_ORDER else 99))
    return [{"channel": k, "reads": int(v)} for k, v in ordered if v >= 0]


def _trend(conn, start: date | None, today: date, articles: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    start_d = start or (today - timedelta(days=89))
    if start_d > today:
        start_d = today

    sql = "SELECT date, channel, reads FROM daily_reads WHERE date >= ? AND date <= ?"
    rows = conn.execute(sql, (start_d.isoformat(), today.isoformat())).fetchall()
    by_date_excl: dict[str, int] = defaultdict(int)
    by_date_all: dict[str, int] = defaultdict(int)
    for r in rows:
        val = safe_int(r["reads"], 0) or 0
        if r["channel"] == "全部":
            by_date_all[r["date"]] = val
        else:
            by_date_excl[r["date"]] += val
    fallback = not bool(rows)
    if fallback:
        # 无渠道趋势时，按文章发布日回退；并截到最后一篇有数据的文章日期，避免尾部补零造成“断崖”
        by_date: dict[str, int] = defaultdict(int)
        for a in articles:
            d = a.get("publish_date") or ""
            if not d or d < start_d.isoformat() or d > today.isoformat():
                continue
            if a.get("reads") is None:
                continue
            by_date[d] += int(a["reads"] or 0)
        pub_dates = [d for d, v in by_date.items() if v > 0] or list(by_date.keys())
        data_end = today
        if pub_dates:
            try:
                data_end = min(today, date.fromisoformat(max(pub_dates)))
            except ValueError:
                pass
    else:
        by_date = by_date_excl if by_date_excl else by_date_all
        data_end = today
        # 截到最后一个有阅读数据的日期，避免当日尚未出数时在折线尾部出现“断崖式归零”
        nonzero = [d for d, v in by_date.items() if v > 0]
        latest = max(nonzero) if nonzero else max((r["date"] or "") for r in rows)
        try:
            data_end = min(today, date.fromisoformat(latest[:10]))
        except ValueError:
            pass
    if data_end < start_d:
        return [], fallback
    dates = _date_range(start_d, data_end)

    pub_by_date: dict[str, int] = defaultdict(int)
    for a in articles:
        if a["publish_date"] in dates:
            pub_by_date[a["publish_date"]] += 1

    return (
        [
            {"date": d, "reads": int(by_date.get(d, 0)), "articles": int(pub_by_date.get(d, 0))}
            for d in dates
        ],
        fallback,
    )


def _tag_performance(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in items:
        if a["reads"] is None:
            continue
        tags = a["tags"] or ["未分类"]
        for t in tags:
            buckets[t].append(a)
    out = []
    for tag, arr in buckets.items():
        reads = [x["reads"] for x in arr]
        fin = [x["finish_read_rate"] for x in arr if x["finish_read_rate"] is not None]
        out.append(
            {
                "tag": tag,
                "count": len(arr),
                "reads_sum": int(sum(reads)),
                "reads_median": int(median(reads) or 0),
                "reads_avg": int(round(sum(reads) / len(reads))) if reads else 0,
                "finish_median": round(median(fin), 4) if fin else None,
            }
        )
    out.sort(key=lambda x: (-x["reads_median"], -x["count"]))
    return out


def _insights(items: list[dict[str, Any]], trend: list[dict[str, Any]], tags: list[dict[str, Any]]) -> list[dict[str, str]]:
    data = [a for a in items if a["reads"] is not None]
    if not data:
        return []
    reads = sorted([a["reads"] for a in data], reverse=True)
    total = sum(reads) or 1
    top_n = max(1, round(len(reads) * 0.1))
    top_share = sum(reads[:top_n]) / total * 100
    med = median(reads) or 0
    avg = sum(reads) / len(reads)
    out: list[dict[str, str]] = [
        {
            "kicker": "阅读结构",
            "title": f"头部 {top_n} 篇贡献 {top_share:.0f}% 阅读",
            "text": f"阅读中位数 {int(med):,}，均值 {int(avg):,}。" + ("头部拉动明显，评估常态表现请优先看中位数。" if avg > med * 1.3 else "均值与中位数接近，内容表现较均衡。"),
        }
    ]
    if tags and tags[0]["count"] >= 2:
        t = tags[0]
        out.append(
            {
                "kicker": "标签信号",
                "title": f"「{t['tag']}」中位阅读最高",
                "text": f"{t['count']} 篇内容的中位阅读 {t['reads_median']:,}，可作为近期选题的优先方向。",
            }
        )
    active_days = sum(1 for d in trend if d["articles"] > 0)
    weeks = max(1, round(len(trend) / 7)) if trend else 1
    out.append(
        {
            "kicker": "更新节奏",
            "title": f"统计期内发文 {len(items)} 篇",
            "text": f"约每周 {len(items) / weeks:.1f} 篇，覆盖 {active_days} 个发布日；稳定节奏比集中冲刺更利于推荐流冷启动。" if weeks > 1 else "数据周期较短，建议积累 4 周以上再做节奏判断。",
        }
    )
    return out


def build_overview(days: int = 90, today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    days = int(days or 0)
    with db.get_db() as conn:
        meta = db.get_meta_all()
        all_items = get_articles_with_metrics(conn, 0, today)
        items = get_articles_with_metrics(conn, days, today)
        start, _ = _filter_daily(conn, days, today)
        followers = _followers(conn, start, today)
        channels = _channels(conn, start, today)
        trend, trend_fallback = _trend(conn, start, today, all_items if days == 0 else items)
        counts = db.table_counts()
        history = [dict(r) for r in conn.execute("SELECT id, started_at, finished_at, status, mode, scope, message, counts FROM sync_runs ORDER BY id DESC LIMIT 8").fetchall()]
        data_minmax = conn.execute("SELECT MIN(publish_date) AS mn, MAX(publish_date) AS mx FROM articles").fetchone()

    data = [a for a in items if a["reads"] is not None]
    reads_list = [a["reads"] for a in data]
    reads_total = int(sum(reads_list))
    avg_reads = int(round(reads_total / len(reads_list))) if reads_list else 0
    median_reads = int(median(reads_list) or 0)
    interactions = sum(a["interactions"] for a in data)
    shares = sum(a["share"] for a in data)
    likes = sum(a["likes"] for a in data)
    wow = sum(a["wow"] for a in data)
    comments = sum(a["comments"] for a in data)
    finish_vals = [a["finish_read_rate"] for a in data if a["finish_read_rate"] is not None]
    read_rate_vals = [a["read_rate"] for a in data if a["read_rate"] is not None]
    original_count = sum(1 for a in items if a["is_original"])

    # 粉丝
    follower_stats: dict[str, Any] = {"current": None, "start": None, "net": None, "pct": None, "days": len(followers)}
    if followers:
        cum_now = next((f["cumulate_user"] for f in reversed(followers) if f["cumulate_user"] is not None), None)
        first = next((f["cumulate_user"] for f in followers if f["cumulate_user"] is not None), None)
        follower_stats["current"] = cum_now
        follower_stats["start"] = first
        if cum_now is not None and first is not None and len(followers) > 1:
            # 净增 = 期末累计 - 期初（如果期初有前一日值，则用前值做基期）
            before = None
            if start is not None:
                with db.get_db() as conn:
                    row = conn.execute("SELECT cumulate_user FROM user_growth WHERE date < ? ORDER BY date DESC LIMIT 1", (start.isoformat(),)).fetchone()
                    before = safe_int(row["cumulate_user"]) if row else None
            base = before if before is not None else first
            follower_stats["net"] = cum_now - base
            follower_stats["pct"] = pct_change(cum_now, base)

    # 上一周期对比
    compare: dict[str, Any] = {}
    if days > 0:
        prev_end = today - timedelta(days=days)
        prev_start = prev_end - timedelta(days=days - 1)
        prev_items = [a for a in all_items if prev_start.isoformat() <= (a["publish_date"] or "") <= prev_end.isoformat()]
        prev_data = [a for a in prev_items if a["reads"] is not None]
        prev_reads = sum(a["reads"] for a in prev_data)
        prev_avg = prev_reads / len(prev_data) if prev_data else None
        compare = {
            "count": pct_change(len(items), len(prev_items)),
            "reads": pct_change(reads_total, prev_reads) if prev_data else None,
            "avg_reads": pct_change(avg_reads, prev_avg) if prev_avg else None,
            "prev_count": len(prev_items),
            "prev_reads": int(prev_reads),
        }

    top_articles = [
        {
            "msgid": a["msgid"],
            "title": a["title"],
            "publish_date": a["publish_date"],
            "reads": a["reads"],
            "interaction_rate": a["interaction_rate"],
            "tags": a["tags"],
            "finish_read_rate": a["finish_read_rate"],
        }
        for a in sorted(data, key=lambda x: (-(x["reads"] or 0), x["publish_ts"] or 0))[:6]
    ]

    scatter = [
        {
            "msgid": a["msgid"],
            "title": a["title"],
            "publish_date": a["publish_date"],
            "reads": a["reads"],
            "finish": a["finish_read_rate"],
            "interactions": a["interactions"],
            "tag": (a["tags"] or ["未分类"])[0],
        }
        for a in data
        if a["finish_read_rate"] is not None
    ]

    tag_perf = _tag_performance(items)[:8]

    return {
        "meta": {
            "account_name": meta.get("account_name") or "我的公众号",
            "account_tagline": meta.get("account_tagline") or "",
            "report_title": meta.get("report_title") or "公众号运营数据看板",
            "data_source": meta.get("data_source") or "none",
            "last_sync_at": meta.get("last_sync_at") or "",
            "last_sync_mode": meta.get("last_sync_mode") or "",
            "data_min_date": data_minmax["mn"] if data_minmax else None,
            "data_max_date": data_minmax["mx"] if data_minmax else None,
            "today": today.isoformat(),
            "range_days": days,
        },
        "kpis": {
            "articles": len(items),
            "articles_with_stats": len(data),
            "coverage": round(len(data) / len(items), 4) if items else 0,
            "original_count": original_count,
            "original_rate": round(original_count / len(items), 4) if items else 0,
            "reads_total": reads_total,
            "avg_reads": avg_reads,
            "median_reads": median_reads,
            "shares": shares,
            "likes": likes,
            "wow": wow,
            "comments": comments,
            "interactions": interactions,
            "engagement_rate": round(interactions / reads_total, 5) if reads_total else 0,
            "finish_median": round(median(finish_vals), 4) if finish_vals else None,
            "read_rate_median": round(median(read_rate_vals), 4) if read_rate_vals else None,
            "followers": follower_stats,
            "top10_share": round(sum(sorted(reads_list, reverse=True)[: max(1, round(len(reads_list) * 0.1))]) / reads_total, 4) if reads_total else 0,
            "publish_per_week": round(len(items) / max(1, (days if days > 0 else max(28, len(_date_range(date.fromisoformat(trend[0]["date"]), date.fromisoformat(trend[-1]["date"]))) if trend else 28)) / 7), 2),
        },
        "compare": compare,
        "trend": trend,
        "trend_fallback": trend_fallback,
        "followers": followers,
        "channels": channels,
        "top_articles": top_articles,
        "tag_performance": tag_perf,
        "scatter": scatter,
        "insights": _insights(items, trend, tag_perf),
        "history": history,
        "counts": counts,
    }


def _parse_date_parts(value: str | None) -> tuple[int, int, int] | None:
    if not value:
        return None
    parts = value[:10].split("-")
    if len(parts) != 3:
        return None
    try:
        return int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return None


def _matches_publish_date(value: str | None, year: int | None, month: int | None, day: int | None) -> bool:
    parsed = _parse_date_parts(value)
    if not parsed:
        return False
    y, m, d = parsed
    if year and y != year:
        return False
    if month and m != month:
        return False
    if day and d != day:
        return False
    return True


def list_articles(
    days: int = 0,
    q: str = "",
    tag: str = "",
    original: str = "",
    sort: str = "latest",
    page: int = 1,
    page_size: int = 10,
    today: date | None = None,
    year: int | None = None,
    month: int | None = None,
    day: int | None = None,
) -> dict[str, Any]:
    today = today or date.today()
    if month is None:
        day = None
    date_filtered = bool(year or month or day)
    with db.get_db() as conn:
        all_items = get_articles_with_metrics(conn, 0, today)
        all_tags = sorted({t for a in all_items for t in a["tags"]})
    date_years = sorted(
        {parsed[0] for a in all_items if (parsed := _parse_date_parts(a.get("publish_date")))},
        reverse=True,
    )
    # 按年月日精确筛选时不叠加顶部的「近 N 天」范围，避免出现必然为空的组合
    items = get_articles_with_metrics_for_range(all_items, 0 if date_filtered else days, today)
    if q:
        ql = q.lower().strip()
        items = [a for a in items if ql in a["title"].lower() or ql in a["digest"].lower() or ql in " ".join(a["tags"]).lower()]
    if tag:
        if tag == "__untagged__":
            items = [a for a in items if not a["tags"]]
        else:
            items = [a for a in items if tag in a["tags"]]
    if original == "1":
        items = [a for a in items if a["is_original"]]
    elif original == "0":
        items = [a for a in items if not a["is_original"]]
    if date_filtered:
        items = [a for a in items if _matches_publish_date(a.get("publish_date"), year, month, day)]
    sorters = {
        "latest": lambda a: (a["publish_ts"] or 0),
        "reads": lambda a: (a["reads"] if a["reads"] is not None else -1),
        "interaction": lambda a: (a["interaction_rate"] if a["interaction_rate"] is not None else -1),
        "finish": lambda a: (a["finish_read_rate"] if a["finish_read_rate"] is not None else -1),
        "shares": lambda a: a["share"],
    }
    items.sort(key=sorters.get(sort, sorters["latest"]), reverse=True)
    total = len(items)
    page_size = max(1, min(int(page_size or 10), 100))
    pages = max(1, (total + page_size - 1) // page_size)
    page = max(1, min(int(page or 1), pages))
    start = (page - 1) * page_size
    return {
        "items": items[start : start + page_size],
        "total": total,
        "page": page,
        "pages": pages,
        "page_size": page_size,
        "all_tags": all_tags,
        "date_years": date_years,
        "date_filtered": date_filtered,
        "filters": {"year": year, "month": month, "day": day},
    }


def get_articles_with_metrics_for_range(all_items: list[dict[str, Any]], days: int, today: date) -> list[dict[str, Any]]:
    if not days or days <= 0:
        return list(all_items)
    cutoff = (today - timedelta(days=days - 1)).isoformat()
    return [a for a in all_items if (a["publish_date"] or "") >= cutoff]


def dashboard_payload(days: int = 90, today: date | None = None) -> dict[str, Any]:
    """供独立 HTML 看板使用：完整聚合 + 必要明细。"""
    payload = build_overview(days=days, today=today)
    with db.get_db() as conn:
        items = get_articles_with_metrics(conn, days, today)
    payload["article_table"] = sorted(
        [
            {
                "title": a["title"],
                "publish_date": a["publish_date"],
                "reads": a["reads"],
                "finish_read_rate": a["finish_read_rate"],
                "share": a["share"],
                "interaction_rate": a["interaction_rate"],
                "tags": a["tags"],
                "is_original": a["is_original"],
            }
            for a in items
            if a["reads"] is not None
        ],
        key=lambda x: -(x["reads"] or 0),
    )[:12]
    return payload
