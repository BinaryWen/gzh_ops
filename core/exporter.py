# -*- coding: utf-8 -*-
"""CSV、独立 HTML 看板与 ZIP 打包导出。"""
from __future__ import annotations

import csv
import html
import io
import json
import os
import zipfile
from datetime import date, datetime
from typing import Any

from . import db, processor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPORT_DIR = db.EXPORT_DIR
REPORT_FILE = "gzh_report.html"
ZIP_FILE = "gzh_export_bundle.zip"
MANIFEST_FILE = "_manifest.json"

EXPORT_VERSION = 3
CSV_FILES = [
    ("summary.csv", "指标概览", "当前口径下的核心指标汇总"),
    ("articles.csv", "文章总表", "文章基础信息 + 阅读、分享、完读、互动率等派生指标"),
    ("article_stats.csv", "文章统计明细", "后台「文章级统计」口径：阅读人数、分享人数、完读率、送达阅读率"),
    ("daily_reads.csv", "每日渠道阅读", "按天 × 渠道的阅读人数，适合做趋势与渠道分析"),
    ("user_growth.csv", "每日粉丝增长", "累计粉丝、新增、取关与累计差分净增"),
    ("daily_activity.csv", "每日互动与发文", "每日分享人数、跳转原文、收藏与发表篇数"),
    ("article_channel_reads.csv", "单篇渠道构成", "每篇文章在各传播渠道的阅读人数与占比"),
]


def _write_csv(filename: str, headers: list[str], rows: list[list[Any]]) -> int:
    path = os.path.join(EXPORT_DIR, filename)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        for row in rows:
            writer.writerow(["" if v is None else v for v in row])
    return len(rows)


def _pct(v: Any) -> str:
    if v is None:
        return ""
    try:
        return f"{float(v) * 100:.2f}%"
    except (TypeError, ValueError):
        return ""


def _date_range(a: str, b: str) -> list[str]:
    try:
        d1, d2 = date.fromisoformat(a[:10]), date.fromisoformat(b[:10])
    except Exception:
        return []
    out = []
    while d1 <= d2:
        out.append(d1.isoformat())
        d1 = date.fromordinal(d1.toordinal() + 1)
    return out


def _build_csvs(today: date | None = None) -> list[dict[str, Any]]:
    today = today or date.today()
    os.makedirs(EXPORT_DIR, exist_ok=True)
    result: list[dict[str, Any]] = []
    with db.get_db() as conn:
        articles = processor.get_articles_with_metrics(conn, 0, today)
        raw_stats = [dict(r) for r in conn.execute("SELECT * FROM article_stats ORDER BY ref_date DESC, read_user DESC").fetchall()]
        growth = [dict(r) for r in conn.execute("SELECT * FROM user_growth ORDER BY date").fetchall()]
        daily_reads = [dict(r) for r in conn.execute("SELECT date, channel, reads FROM daily_reads ORDER BY date, channel").fetchall()]
        activity = [dict(r) for r in conn.execute("SELECT * FROM daily_activity ORDER BY date").fetchall()]
        art_channels = [dict(r) for r in conn.execute("SELECT channel, pubdate, title, reads, pct FROM article_channel_reads ORDER BY pubdate DESC, title, reads DESC").fetchall()]

    # 1. 指标概览
    ov = processor.build_overview(days=0, today=today)
    k = ov["kpis"]
    f = k["followers"]
    summary_rows = [
        ["统计范围", "全部已同步数据"],
        ["数据起始日", ov["meta"].get("data_min_date") or ""],
        ["数据截止日", ov["meta"].get("data_max_date") or ""],
        ["已发表内容数", k["articles"]],
        ["其中有统计的文章数", k["articles_with_stats"]],
        ["原创内容数", k["original_count"]],
        ["累计阅读人数(UV)", k["reads_total"]],
        ["篇均阅读人数", k["avg_reads"]],
        ["阅读人数中位数", k["median_reads"]],
        ["分享人数合计", k["shares"]],
        ["在看数合计", k["wow"]],
        ["点赞数合计", k["likes"]],
        ["留言数合计", k["comments"]],
        ["互动率(互动/阅读人数)", k["engagement_rate"]],
        ["完读率中位数", k["finish_median"]],
        ["送达阅读率中位数", k["read_rate_median"]],
        ["当前累计粉丝", f.get("current")],
        ["头部10%文章阅读占比", k["top10_share"]],
        ["最近同步时间", ov["meta"].get("last_sync_at") or ""],
    ]
    rows = _write_csv("summary.csv", ["指标", "数值"], summary_rows)
    result.append({"name": "summary.csv", "kind": "csv", "label": "指标概览", "desc": "核心指标一页汇总", "rows": rows})

    # 2. 文章总表
    headers = ["标题", "发布日期", "发布时间", "星期", "原创", "标签", "阅读人数(UV)", "阅读数来源", "分享人数", "完读率(0-1)", "送达阅读率(0-1)", "在看数", "点赞数", "留言数", "互动数", "互动率(0-1)", "标题字数", "作者", "摘要", "原文链接", "msgid"]
    weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    rows_data = []
    for a in articles:
        wd = ""
        try:
            wd = weekdays[datetime.strptime(a["publish_date"], "%Y-%m-%d").weekday()]
        except Exception:
            pass
        rows_data.append(
            [
                a["title"], a["publish_date"], a["publish_datetime"], wd, "是" if a["is_original"] else "否",
                " / ".join(a["tags"]), a["reads"], {"stat": "文章统计", "list": "列表页阅读数", "none": "无"}.get(a["reads_source"], ""),
                a["share"], a["finish_read_rate"], a["read_rate"], a["wow"], a["likes"], a["comments"], a["interactions"],
                a["interaction_rate"], a["title_len"], a["author"], a["digest"], a["link"], a["msgid"],
            ]
        )
    rows = _write_csv("articles.csv", headers, rows_data)
    result.append({"name": "articles.csv", "kind": "csv", "label": "文章总表", "desc": "全部文章 + 派生指标，一行一篇", "rows": rows})

    # 3. 文章统计明细
    title_map = {a["msgid"]: a["title"] for a in articles}
    rows_data = []
    for s in raw_stats:
        rows_data.append(
            [
                s.get("ref_date") or "", s.get("msgid"), s.get("title") or title_map.get(s.get("msgid"), ""), s.get("ptype"),
                "群发" if s.get("ptype") == 0 else "仅发表",
                s.get("read_user"), s.get("share_user"), s.get("read_subscribe_user"), s.get("finish_read_rate"),
                s.get("read_rate"), s.get("audio_listen_uv"),
            ]
        )
    headers = ["发布日期", "msgid", "标题", "publish_list_type", "发布类型", "阅读人数(UV)", "分享人数", "送达阅读人数", "完读率(0-1)", "送达阅读率(0-1)", "音频收听UV"]
    rows = _write_csv("article_stats.csv", headers, rows_data)
    result.append({"name": "article_stats.csv", "kind": "csv", "label": "文章统计明细", "desc": "后台文章级统计原始口径", "rows": rows})

    # 4. 每日渠道阅读（宽表）
    dates = sorted({r["date"] for r in daily_reads})
    channels = [c for c in processor.CHANNEL_ORDER]
    for r in daily_reads:
        if r["channel"] not in channels and r["channel"] != "全部":
            channels.append(r["channel"])
    if not dates and activity:
        dates = [r["date"] for r in activity]
    cmap: dict[tuple[str, str], int] = {(r["date"], r["channel"]): int(r["reads"] or 0) for r in daily_reads}
    headers = ["日期"] + channels + ["全渠道合计", "后台全部口径"]
    rows_data = []
    for d in dates:
        vals = [cmap.get((d, ch), 0) for ch in channels]
        total = sum(vals)
        all_v = cmap.get((d, "全部"), "")
        rows_data.append([d] + vals + [total, all_v])
    rows = _write_csv("daily_reads.csv", headers, rows_data)
    result.append({"name": "daily_reads.csv", "kind": "csv", "label": "每日渠道阅读", "desc": "按天 × 渠道的阅读人数（宽表）", "rows": rows})

    # 5. 粉丝增长
    rows_data = []
    prev_cum = None
    for g in growth:
        cum = processor.safe_int(g.get("cumulate_user"))
        derived = (cum - prev_cum) if (cum is not None and prev_cum is not None) else None
        rows_data.append([g.get("date"), cum, g.get("new_user"), g.get("cancel_user"), g.get("netgain_user"), derived])
        if cum is not None:
            prev_cum = cum
    headers = ["日期", "累计粉丝", "新增关注(后台)", "取消关注(后台)", "净增关注(后台)", "累计差分净增"]
    rows = _write_csv("user_growth.csv", headers, rows_data)
    result.append({"name": "user_growth.csv", "kind": "csv", "label": "每日粉丝增长", "desc": "累计粉丝曲线与每日变化", "rows": rows})

    # 6. 每日互动
    rows_data = [[r.get("date"), r.get("share_user"), r.get("read_original"), r.get("favorite"), r.get("publish_count")] for r in activity]
    headers = ["日期", "分享人数", "跳转阅读原文", "微信收藏", "发表篇数"]
    rows = _write_csv("daily_activity.csv", headers, rows_data)
    result.append({"name": "daily_activity.csv", "kind": "csv", "label": "每日互动与发文", "desc": "分享、收藏、原文跳转与发文篇数", "rows": rows})

    # 7. 单篇渠道
    rows_data = [[r.get("channel"), r.get("pubdate"), r.get("title"), r.get("reads"), r.get("pct")] for r in art_channels]
    headers = ["传播渠道", "发布日期", "标题", "阅读人数", "占该篇比例(0-1)"]
    rows = _write_csv("article_channel_reads.csv", headers, rows_data)
    result.append({"name": "article_channel_reads.csv", "kind": "csv", "label": "单篇渠道构成", "desc": "每篇文章在各渠道的阅读分布", "rows": rows})

    for item in result:
        path = os.path.join(EXPORT_DIR, item["name"])
        item["size"] = os.path.getsize(path) if os.path.exists(path) else 0
        item["download_url"] = f"/exports/{item['name']}"
    return result


REPORT_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>__TITLE__</title>
<style>
:root{
  --paper:#f4f1e9; --card:#fffdf8; --ink:#17231d; --ink-2:#34463d; --muted:#7b837b;
  --line:#e5dfd2; --coral:#dd5837; --coral-soft:#fbe7df; --pine:#1f4d3f; --pine-soft:#e4ede8;
  --gold:#c9973f; --gold-soft:#f7edd8; --blue:#3d6b7d;
  --shadow:0 12px 32px rgba(23,35,29,.06), 0 2px 6px rgba(23,35,29,.04);
  --serif:"Noto Serif SC","Source Han Serif SC","Songti SC","STSong","SimSun",serif;
  --sans:"PingFang SC","Microsoft YaHei","Noto Sans SC",-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:
  radial-gradient(1200px 480px at 88% -10%, rgba(221,88,55,.10), transparent 60%),
  radial-gradient(900px 420px at -8% 8%, rgba(31,77,63,.09), transparent 55%),
  var(--paper);
  color:var(--ink);font-family:var(--sans);font-size:14px;line-height:1.65;-webkit-font-smoothing:antialiased;}
.shell{max-width:1240px;margin:0 auto;padding:30px 28px 56px}
.report-head{display:flex;align-items:flex-start;justify-content:space-between;gap:24px;padding-bottom:24px;border-bottom:1px solid var(--line)}
.brand-line{display:flex;align-items:center;gap:12px;margin-bottom:14px}
.brand-seal{width:38px;height:38px;border-radius:9px;background:var(--coral);color:#fff9f2;display:grid;place-items:center;font-family:var(--serif);font-size:21px;font-weight:700;box-shadow:0 6px 16px rgba(221,88,55,.28)}
.brand-text{display:flex;flex-direction:column;line-height:1.2}
.brand-text b{font-family:var(--serif);font-size:17px;letter-spacing:.08em}
.brand-text span{font-size:10px;letter-spacing:.24em;color:var(--muted);margin-top:4px}
h1{font-family:var(--serif);font-weight:700;font-size:36px;line-height:1.25;margin:0 0 8px;letter-spacing:.01em}
.subtitle{color:var(--muted);font-size:13.5px;margin:0}
.head-right{display:flex;flex-direction:column;align-items:flex-end;gap:12px;flex-wrap:wrap}
.range-tabs{display:inline-flex;background:#ebe6da;border-radius:999px;padding:4px;gap:2px}
.range-tabs button{border:0;background:transparent;color:var(--ink-2);font-family:var(--sans);font-size:12.5px;padding:7px 15px;border-radius:999px;cursor:pointer;transition:.2s}
.range-tabs button.active{background:var(--ink);color:#fffdf8;box-shadow:0 4px 10px rgba(23,35,29,.18)}
.btn-print{border:1px solid var(--line);background:var(--card);color:var(--ink-2);font-family:var(--sans);font-size:12px;padding:7px 13px;border-radius:9px;cursor:pointer}
.btn-print:hover{border-color:var(--ink-2)}
.meta-line{font-size:11.5px;color:var(--muted);letter-spacing:.02em}
.kpi-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:16px;margin-top:24px}
.kpi{position:relative;background:var(--card);border:1px solid rgba(23,35,29,.06);border-radius:16px;padding:19px 20px 17px;box-shadow:var(--shadow);overflow:hidden}
.kpi::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--accent,var(--pine))}
.kpi .label{font-size:12px;color:var(--muted);letter-spacing:.04em;display:flex;align-items:center;gap:6px}
.kpi .value{font-family:var(--serif);font-weight:700;font-size:35px;line-height:1.22;margin-top:7px;letter-spacing:-.01em}
.kpi .value small{font-family:var(--sans);font-size:13px;font-weight:500;color:var(--muted);margin-left:3px}
.kpi .foot{display:flex;align-items:center;gap:8px;margin-top:7px;font-size:11.5px;color:var(--muted);flex-wrap:wrap}
.delta{display:inline-flex;align-items:center;gap:3px;border-radius:999px;padding:1px 7px;font-size:11px;font-weight:600}
.delta.up{color:#1c6344;background:#e3f0e8}.delta.down{color:#b0462c;background:#fae6de}.delta.flat{color:#7b837b;background:#eeeae0}
.quality-strip{display:flex;gap:10px;flex-wrap:wrap;margin-top:14px}
.q-item{flex:1;min-width:170px;display:flex;justify-content:space-between;align-items:baseline;background:rgba(255,253,248,.64);border:1px dashed var(--line);border-radius:11px;padding:10px 14px}
.q-item span{font-size:11.5px;color:var(--muted)}
.q-item b{font-family:var(--serif);font-size:18px}
.insight-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin-top:18px}
.insight{background:var(--card);border-radius:14px;padding:16px 18px;border:1px solid rgba(23,35,29,.06);box-shadow:var(--shadow);position:relative;overflow:hidden}
.insight .kicker{font-size:10px;letter-spacing:.18em;color:var(--coral);font-weight:700;margin-bottom:6px}
.insight h3{font-family:var(--serif);font-size:17px;margin:0 0 5px;line-height:1.4}
.insight p{margin:0;font-size:12px;color:var(--ink-2);line-height:1.7}
.insight::after{content:"";position:absolute;right:-22px;bottom:-22px;width:76px;height:76px;border-radius:50%;background:var(--coral-soft);opacity:.6}
.grid-main{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr);gap:16px;margin-top:18px}
.grid-even{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin-top:16px}
.card{background:var(--card);border:1px solid rgba(23,35,29,.06);border-radius:18px;padding:20px 22px 18px;box-shadow:var(--shadow);min-width:0}
.card-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;margin-bottom:8px}
.card-title{font-family:var(--serif);font-size:19px;font-weight:700;margin:0;line-height:1.4}
.card-sub{font-size:11.5px;color:var(--muted);margin:3px 0 0}
.chart{width:100%;height:318px}
.chart.tall{height:352px}
.list-wrap{display:flex;flex-direction:column;gap:2px}
.rank-row{display:flex;gap:12px;align-items:flex-start;padding:11px 0;border-bottom:1px dashed var(--line);cursor:default}
.rank-row:last-child{border-bottom:0}
.rank-no{font-family:var(--serif);font-size:22px;line-height:1.15;width:28px;flex:none;color:#b7ad9c;font-weight:700}
.rank-row:nth-child(1) .rank-no{color:var(--coral)}
.rank-body{flex:1;min-width:0}
.rank-title{font-size:13px;font-weight:600;color:var(--ink);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.rank-meta{font-size:11px;color:var(--muted);margin-top:2px;display:flex;gap:8px;flex-wrap:wrap}
.rank-bar{height:4px;background:#ece7dc;border-radius:99px;margin-top:7px;overflow:hidden}
.rank-bar i{display:block;height:100%;background:linear-gradient(90deg,var(--pine),#5b8a76);border-radius:99px}
.rank-reads{flex:none;text-align:right;font-family:var(--serif);font-size:17px;font-weight:700;line-height:1.4}
.rank-reads small{display:block;font-family:var(--sans);font-size:10px;color:var(--muted);font-weight:400}
.tag-list{display:flex;flex-direction:column;gap:13px;padding-top:6px}
.tag-row{display:grid;grid-template-columns:92px 1fr 64px;gap:10px;align-items:center}
.tag-name{font-size:12.5px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tag-name em{font-style:normal;color:var(--muted);font-weight:400;font-size:11px;margin-left:4px}
.tag-track{height:9px;border-radius:99px;background:#ece7dc;overflow:hidden}
.tag-track i{display:block;height:100%;border-radius:99px;background:linear-gradient(90deg,var(--coral),#ee8f70)}
.tag-val{text-align:right;font-family:var(--serif);font-size:15px;font-weight:700}
.table-card{margin-top:16px}
.table-scroll{overflow-x:auto;margin-top:8px}
table.data{width:100%;border-collapse:collapse;font-size:12.5px;min-width:760px}
table.data th{text-align:left;font-weight:500;color:var(--muted);font-size:11px;letter-spacing:.04em;padding:10px 10px;border-bottom:1px solid var(--line);white-space:nowrap}
table.data td{padding:11px 10px;border-bottom:1px dashed var(--line);vertical-align:middle}
table.data tr:last-child td{border-bottom:0}
table.data td.num,table.data th.num{text-align:right;font-variant-numeric:tabular-nums}
table.data td.title{font-weight:600;max-width:380px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pill{display:inline-block;padding:1px 7px;border-radius:999px;font-size:10.5px;background:var(--pine-soft);color:var(--pine);margin-right:4px}
.pill.orig{background:var(--gold-soft);color:#8a6118}
.muted{color:var(--muted)}
.empty{display:flex;align-items:center;justify-content:center;height:100%;min-height:180px;color:var(--muted);font-size:12px;text-align:center;padding:20px}
.foot{margin-top:26px;padding-top:18px;border-top:1px solid var(--line);display:flex;justify-content:space-between;gap:20px;flex-wrap:wrap;font-size:11.5px;color:var(--muted)}
.foot b{color:var(--ink-2);font-weight:600}
.note-box{background:rgba(255,253,248,.6);border:1px solid var(--line);border-radius:12px;padding:12px 16px;margin-top:16px;font-size:11.5px;color:var(--ink-2);line-height:1.8}
@media (max-width:980px){.kpi-grid{grid-template-columns:repeat(2,1fr)}.grid-main,.grid-even{grid-template-columns:1fr}.insight-grid{grid-template-columns:1fr}.report-head{flex-direction:column}.head-right{align-items:flex-start}}
@media (max-width:560px){.shell{padding:20px 14px 40px}h1{font-size:27px}.kpi-grid{grid-template-columns:1fr}.kpi .value{font-size:31px}.card{padding:16px}.chart{height:280px}}
@media print{body{background:#fff}.shell{max-width:none;padding:10px}.card,.kpi,.insight{box-shadow:none;break-inside:avoid}.range-tabs,.btn-print{display:none}.grid-main{grid-template-columns:2fr 1fr}}
</style>
</head>
<body>
<div class="shell">
  <header class="report-head">
    <div>
      <div class="brand-line">
        <div class="brand-seal">观</div>
        <div class="brand-text"><b>观澜</b><span>CONTENT INSIGHTS</span></div>
      </div>
      <h1 id="report-title">__TITLE__</h1>
      <p class="subtitle" id="report-subtitle">__SUBTITLE__</p>
    </div>
    <div class="head-right">
      <div class="range-tabs" id="range-tabs">
        <button type="button" data-range="30">近 30 天</button>
        <button type="button" data-range="90" class="active">近 90 天</button>
        <button type="button" data-range="0">全部</button>
      </div>
      <button type="button" class="btn-print" onclick="window.print()">打印 / 保存为 PDF</button>
      <div class="meta-line" id="meta-line">生成于 __GENERATED__</div>
    </div>
  </header>

  <section class="kpi-grid" id="kpi-grid"></section>
  <section class="quality-strip" id="quality-strip"></section>
  <section class="insight-grid" id="insight-grid"></section>

  <section class="grid-main">
    <div class="card">
      <div class="card-head"><div><h3 class="card-title">阅读趋势与发文节奏</h3><p class="card-sub" id="trend-sub">每日阅读人数（UV）与发文篇数</p></div></div>
      <div id="chart-trend" class="chart"></div>
    </div>
    <div class="card">
      <div class="card-head"><div><h3 class="card-title">粉丝增长</h3><p class="card-sub">累计关注人数</p></div></div>
      <div id="chart-followers" class="chart"></div>
    </div>
  </section>

  <section class="grid-main">
    <div class="card">
      <div class="card-head"><div><h3 class="card-title">高阅读内容 Top 6</h3><p class="card-sub">按累计阅读人数（UV）排序</p></div></div>
      <div class="list-wrap" id="top-list"></div>
    </div>
    <div class="card">
      <div class="card-head"><div><h3 class="card-title">传播渠道构成</h3><p class="card-sub">各渠道阅读人数占比</p></div></div>
      <div id="chart-channels" class="chart"></div>
    </div>
  </section>

  <section class="grid-even">
    <div class="card">
      <div class="card-head"><div><h3 class="card-title">完读率 × 阅读人数</h3><p class="card-sub">每个点是一篇文章，右上角为「高完读、高阅读」内容；金色虚线为中位数</p></div></div>
      <div id="chart-scatter" class="chart tall"></div>
    </div>
    <div class="card">
      <div class="card-head"><div><h3 class="card-title">标签表现</h3><p class="card-sub">按标签聚合的阅读人数中位数</p></div></div>
      <div class="tag-list" id="tag-list"></div>
    </div>
  </section>

  <section class="card table-card">
    <div class="card-head"><div><h3 class="card-title">高阅读文章明细</h3><p class="card-sub" id="table-sub">当前范围内阅读人数前 12 篇</p></div></div>
    <div class="table-scroll">
      <table class="data">
        <thead><tr><th>#</th><th>标题</th><th>发布日期</th><th>标签</th><th class="num">阅读人数</th><th class="num">完读率</th><th class="num">分享人数</th><th class="num">互动率</th></tr></thead>
        <tbody id="table-body"></tbody>
      </table>
    </div>
  </section>

  <div class="note-box">
    <b>口径说明：</b>阅读口径统一为「阅读人数（UV）」，与原后台文章统计保持一致；「篇均 / 中位」均只在已获得统计的文章中计算。
    头条与次条、群发与仅发表内容一并纳入。今天刚发表的内容可能因 T+1 出数尚未包含统计，属正常现象。
    粉丝净增优先采用累计粉丝差分，避免后台新增/取关字段口径不完全一致带来的偏差。
  </div>

  <footer class="foot">
    <div><b>观澜 · 公众号工作台</b> · 数据仅保存在本机，本看板为离线单文件，可独立打开、分享或打印。</div>
    <div>生成时间：__GENERATED__</div>
  </footer>
</div>

<script>__ECHARTS__</script>
<script>
const PAYLOADS = __PAYLOADS__;
const COLORS = ['#1f4d3f','#dd5837','#c9973f','#6f8f7c','#9c6b4e','#3d6b7d','#b7a58f'];
let currentRange = 90;
let charts = {};

function fmt(n, digits){
  if(n === null || n === undefined || isNaN(n)) return '—';
  const d = digits === undefined ? 0 : digits;
  return Number(n).toLocaleString('zh-CN', {minimumFractionDigits:d, maximumFractionDigits:d});
}
function pct(v, digits){ if(v === null || v === undefined || isNaN(v)) return '—'; return (Number(v)*100).toFixed(digits === undefined ? 1 : digits) + '%'; }
function signed(n){ if(n === null || n === undefined || isNaN(n)) return '—'; return (n>0?'+':'') + fmt(n); }
function esc(s){ return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function deltaChip(v, suffix){
  if(v === null || v === undefined || isNaN(v)) return '<span class="delta flat">— 无上期对比</span>';
  const cls = v > 0.05 ? 'up' : (v < -0.05 ? 'down' : 'flat');
  const arrow = v > 0.05 ? '↑' : (v < -0.05 ? '↓' : '→');
  return '<span class="delta ' + cls + '">' + arrow + ' ' + Math.abs(v).toFixed(1) + '%' + (suffix || '') + '</span>';
}
function deltaText(v, prevLabel){
  if(v === null || v === undefined || isNaN(v)) return '<span class="delta flat">— 无上期对比</span>';
  const cls = v > 0.05 ? 'up' : (v < -0.05 ? 'down' : 'flat');
  const arrow = v > 0.05 ? '↑' : (v < -0.05 ? '↓' : '→');
  return '<span class="delta ' + cls + '">' + arrow + ' ' + Math.abs(v).toFixed(1) + '% 较上期</span>';
}
function renderKpis(p){
  const k = p.kpis, c = p.compare || {}, f = k.followers || {};
  const cards = [
    {label:'已发表内容', value: fmt(k.articles), unit:'篇', accent:'var(--pine)', foot: deltaText(c.count) + '<span>原创 ' + k.original_count + ' 篇 · 原创率 ' + pct(k.original_rate,0) + '</span>'},
    {label:'累计阅读人数', value: fmt(k.reads_total), unit:'UV', accent:'var(--coral)', foot: deltaText(c.reads) + '<span>覆盖 ' + k.articles_with_stats + ' 篇有统计内容</span>'},
    {label:'互动率', value: (k.engagement_rate*100).toFixed(2), unit:'%', accent:'var(--gold)', foot: '<span>分享 ' + fmt(k.shares) + ' · 在看 ' + fmt(k.wow) + ' · 点赞 ' + fmt(k.likes) + '</span>'},
    {label:'粉丝净增', value: (f.net === null || f.net === undefined) ? '—' : signed(f.net), unit: (f.net === null || f.net === undefined) ? '' : '人', accent:'var(--blue)', foot: '<span>当前累计粉丝 ' + fmt(f.current) + '</span>' + (f.pct === null || f.pct === undefined ? '' : '<span class="delta up">↑ ' + f.pct.toFixed(1) + '%</span>')}
  ];
  document.getElementById('kpi-grid').innerHTML = cards.map(x =>
    '<div class="kpi" style="--accent:'+x.accent+'"><div class="label">'+x.label+'</div><div class="value">'+x.value+(x.unit?'<small>'+x.unit+'</small>':'')+'</div><div class="foot">'+x.foot+'</div></div>'
  ).join('');
  document.getElementById('quality-strip').innerHTML = [
    ['篇均阅读', fmt(k.avg_reads) + ' UV'],
    ['阅读中位数', fmt(k.median_reads) + ' UV'],
    ['完读率中位', k.finish_median == null ? '—' : pct(k.finish_median)],
    ['送达阅读率中位', k.read_rate_median == null ? '—' : pct(k.read_rate_median)],
    ['周均发文', k.publish_per_week + ' 篇']
  ].map(x => '<div class="q-item"><span>'+x[0]+'</span><b>'+x[1]+'</b></div>').join('');
  document.getElementById('insight-grid').innerHTML = (p.insights || []).map(x =>
    '<div class="insight"><div class="kicker">'+esc(x.kicker)+'</div><h3>'+esc(x.title)+'</h3><p>'+esc(x.text)+'</p></div>'
  ).join('');
  document.getElementById('trend-sub').textContent = p.trend_fallback ? '每日发布文章的阅读人数（未获取渠道趋势时的回退口径）' : '每日阅读人数（UV）与发文篇数';
}
function chartBase(){
  return {
    textStyle:{fontFamily:'"PingFang SC","Microsoft YaHei",sans-serif', color:'#34463d'},
    tooltip:{trigger:'axis', backgroundColor:'#17231d', borderWidth:0, textStyle:{color:'#fffdf8', fontSize:12}, padding:[9,12], confine:true},
    grid:{left:8, right:12, top:36, bottom:6, containLabel:true}
  };
}
function disposeChart(key){
  if(charts[key]){ charts[key].dispose(); delete charts[key]; }
}
function makeChart(key, elId, option){
  disposeChart(key);
  const el = document.getElementById(elId);
  if(!el) return;
  charts[key] = echarts.init(el);
  charts[key].setOption(option);
}
function renderTrend(p){
  const t = p.trend || [];
  const dates = t.map(x => (x.date || '').slice(5));
  const opt = chartBase();
  opt.legend = {top:0, right:0, itemWidth:10, itemHeight:10, icon:'roundRect', textStyle:{fontSize:11,color:'#7b837b'}, data:['阅读人数','发文篇数']};
  opt.xAxis = {type:'category', data:dates, boundaryGap:false, axisTick:{show:false}, axisLine:{lineStyle:{color:'#e5dfd2'}}, axisLabel:{color:'#8d938b', fontSize:10, interval:Math.max(0, Math.floor(dates.length/7)-1)}};
  opt.yAxis = [
    {type:'value', name:'阅读人数', nameTextStyle:{color:'#8d938b', fontSize:10, padding:[0,0,0,-20]}, splitLine:{lineStyle:{type:'dashed', color:'#e9e3d7'}}, axisLabel:{color:'#8d938b', fontSize:10, formatter:v => v>=10000 ? (v/10000).toFixed(1)+'w' : v}},
    {type:'value', splitLine:{show:false}, splitNumber:2, axisTick:{show:false}, axisLabel:{color:'#b3a999', fontSize:9.5, formatter:v => Number.isInteger(v) ? v : ''}, max: value => Math.max(2, Math.ceil((value.max || 1) * 1.9))}
  ];
  opt.series = [
    {name:'发文篇数', type:'bar', yAxisIndex:1, data:t.map(x => x.articles), barMaxWidth:5, itemStyle:{color:'#dd5837', borderRadius:[2,2,0,0], opacity:.48}, z:1},
    {name:'阅读人数', type:'line', data:t.map(x => x.reads), smooth:0.32, showSymbol:false, symbolSize:6, lineStyle:{width:2.4, color:'#1f4d3f'}, itemStyle:{color:'#1f4d3f'}, areaStyle:{color:new echarts.graphic.LinearGradient(0,0,0,1,[{offset:0,color:'rgba(31,77,63,.24)'},{offset:1,color:'rgba(31,77,63,.01)'}])}, z:3}
  ];
  makeChart('trend', 'chart-trend', opt);
}
function renderFollowers(p){
  const f = p.followers || [];
  if(!f.length){
    disposeChart('followers');
    const el = document.getElementById('chart-followers');
    el.innerHTML = '<div class="empty">暂无粉丝数据<br>同步时勾选「粉丝增长」后展示</div>';
    return;
  }
  const opt = chartBase();
  opt.tooltip.formatter = function(params){
    const it = params[0];
    const row = f[it.dataIndex];
    return '<b>' + row.date + '</b><br>累计粉丝：' + fmt(row.cumulate_user) + ' 人<br>当日净增：' + signed(row.netgain_user) + ' 人';
  };
  opt.grid = {left:4, right:14, top:18, bottom:6, containLabel:true};
  opt.xAxis = {type:'category', data:f.map(x => (x.date||'').slice(5)), boundaryGap:false, axisTick:{show:false}, axisLine:{lineStyle:{color:'#e5dfd2'}}, axisLabel:{color:'#8d938b', fontSize:10, interval:Math.max(0, Math.floor(f.length/4)-1)}};
  opt.yAxis = {type:'value', scale:true, splitLine:{lineStyle:{type:'dashed', color:'#e9e3d7'}}, axisLabel:{color:'#8d938b', fontSize:10, formatter:v => v>=10000 ? (v/10000).toFixed(1)+'w' : v}};
  opt.series = [{name:'累计粉丝', type:'line', data:f.map(x => x.cumulate_user), smooth:0.3, showSymbol:false, lineStyle:{width:2.4, color:'#c9973f'}, itemStyle:{color:'#c9973f'}, areaStyle:{color:new echarts.graphic.LinearGradient(0,0,0,1,[{offset:0,color:'rgba(201,151,63,.30)'},{offset:1,color:'rgba(201,151,63,.02)'}])}}];
  makeChart('followers', 'chart-followers', opt);
}
function renderChannels(p){
  const ch = p.channels || [];
  if(!ch.length){
    disposeChart('channels');
    document.getElementById('chart-channels').innerHTML = '<div class="empty">暂无渠道数据<br>同步时勾选「渠道趋势」后展示</div>';
    return;
  }
  const total = ch.reduce((s,x)=>s+x.reads,0) || 1;
  const opt = {
    color: COLORS,
    tooltip:{trigger:'item', backgroundColor:'#17231d', borderWidth:0, textStyle:{color:'#fffdf8', fontSize:12}, formatter: par => '<b>'+esc(par.name)+'</b><br>阅读人数：'+fmt(par.value)+'<br>占比：'+par.percent.toFixed(1)+'%'},
    legend:{bottom:0, left:'center', itemWidth:8, itemHeight:8, icon:'circle', itemGap:10, textStyle:{color:'#5f6b63', fontSize:11}, formatter: name => { const it = ch.find(x=>x.channel===name); return name + ' ' + Math.round((it?it.reads:0)/total*100) + '%'; }},
    series:[{type:'pie', radius:['46%','70%'], center:['50%','43%'], avoidLabelOverlap:true, itemStyle:{borderColor:'#fffdf8', borderWidth:3, borderRadius:4}, label:{show:false}, labelLine:{show:false}, emphasis:{scale:true, scaleSize:4, label:{show:true, fontFamily:'"Noto Serif SC","Songti SC",serif', fontSize:15, fontWeight:'bold', formatter:'{b}\n{d}%', color:'#17231d'}}, data:ch.map(x=>({name:x.channel, value:x.reads}))}]
  };
  makeChart('channels', 'chart-channels', opt);
}
function renderTop(p){
  const list = p.top_articles || [];
  const max = Math.max(...list.map(x=>x.reads||0), 1);
  document.getElementById('top-list').innerHTML = list.length ? list.map((x,i) =>
    '<div class="rank-row"><div class="rank-no">0'+(i+1)+'</div><div class="rank-body"><div class="rank-title" title="'+esc(x.title)+'">'+esc(x.title)+'</div><div class="rank-meta"><span>'+esc(x.publish_date)+'</span><span>完读率 '+(x.finish_read_rate==null?'—':pct(x.finish_read_rate,0))+'</span><span>互动率 '+(x.interaction_rate==null?'—':pct(x.interaction_rate,2))+'</span></div><div class="rank-bar"><i style="width:'+Math.max(4, (x.reads/max*100)).toFixed(1)+'%"></i></div></div><div class="rank-reads">'+fmt(x.reads)+'<small>阅读人数</small></div></div>'
  ).join('') : '<div class="empty">暂无文章数据</div>';
}
function renderScatter(p){
  const pts = (p.scatter || []).map(x => [x.finish, x.reads, x.title, x.publish_date, x.interactions, x.tag]);
  if(!pts.length){
    disposeChart('scatter');
    document.getElementById('chart-scatter').innerHTML = '<div class="empty">暂无同时具备阅读与完读率的数据</div>';
    return;
  }
  const readsArr = pts.map(x=>x[1]).sort((a,b)=>a-b);
  const finArr = pts.map(x=>x[0]).sort((a,b)=>a-b);
  const medR = readsArr[Math.floor(readsArr.length/2)];
  const medF = finArr[Math.floor(finArr.length/2)];
  const maxI = Math.max(...pts.map(x=>x[4]||1), 1);
  const opt = chartBase();
  opt.grid = {left:8, right:24, top:26, bottom:22, containLabel:true};
  opt.tooltip = {trigger:'item', backgroundColor:'#17231d', borderWidth:0, textStyle:{color:'#fffdf8', fontSize:12}, confine:true, formatter: par => '<b style="display:inline-block;max-width:260px;white-space:normal">'+esc(par.value[2])+'</b><br>'+par.value[3]+' · '+esc(par.value[5]||'未分类')+'<br>阅读人数：'+fmt(par.value[1])+' UV<br>完读率：'+pct(par.value[0])+'<br>互动数：'+fmt(par.value[4])};
  opt.xAxis = {type:'value', name:'完读率', nameLocation:'middle', nameGap:26, nameTextStyle:{color:'#8d938b', fontSize:11}, axisLabel:{color:'#8d938b', fontSize:10, formatter:v=>Math.round(v*100)+'%'}, splitLine:{lineStyle:{type:'dashed', color:'#e9e3d7'}}, axisLine:{show:false}};
  opt.yAxis = {type:'value', name:'阅读人数', nameTextStyle:{color:'#8d938b', fontSize:11}, axisLabel:{color:'#8d938b', fontSize:10, formatter:v=>v>=10000?(v/10000).toFixed(1)+'w':v}, splitLine:{lineStyle:{type:'dashed', color:'#e9e3d7'}}, axisLine:{show:false}};
  opt.series = [{
    type:'scatter', data:pts, symbolSize: d => 8 + Math.sqrt((d[4]||0)/maxI)*16,
    itemStyle:{color:'#1f4d3f', opacity:.72, borderColor:'#fffdf8', borderWidth:1},
    emphasis:{itemStyle:{color:'#dd5837', opacity:1}},
    markLine:{silent:true, symbol:'none', lineStyle:{type:'dashed', color:'#c9973f', width:1, opacity:.85}, label:{show:false}, data:[{yAxis:medR},{xAxis:medF}]}
  }];
  makeChart('scatter', 'chart-scatter', opt);
}
function renderTags(p){
  const tags = (p.tag_performance || []).slice().sort((a,b)=>a.reads_median-b.reads_median);
  const max = Math.max(...tags.map(x=>x.reads_median||0), 1);
  document.getElementById('tag-list').innerHTML = tags.length ? tags.map(x =>
    '<div class="tag-row"><div class="tag-name" title="'+esc(x.tag)+'">'+esc(x.tag)+'<em>'+x.count+'篇</em></div><div class="tag-track"><i style="width:'+Math.max(6, x.reads_median/max*100).toFixed(1)+'%"></i></div><div class="tag-val">'+fmt(x.reads_median)+'</div></div>'
  ).join('') + '<div class="card-sub" style="margin-top:8px">数值为该标签下文章阅读人数中位数；一篇文章可属于多个标签。</div>' : '<div class="empty">暂无标签数据</div>';
}
function renderTable(p){
  const rows = p.article_table || [];
  document.getElementById('table-sub').textContent = '当前范围内阅读人数前 ' + Math.min(12, rows.length) + ' 篇（共 ' + p.kpis.articles + ' 篇）';
  document.getElementById('table-body').innerHTML = rows.map((x,i) =>
    '<tr><td class="muted">'+(i+1)+'</td><td class="title" title="'+esc(x.title)+'">'+esc(x.title)+'</td><td class="muted">'+esc(x.publish_date)+'</td><td>'+((x.tags&&x.tags.length)?x.tags.map(t=>'<span class="pill">'+esc(t)+'</span>').join(''):'<span class="muted">未分类</span>')+(x.is_original?'<span class="pill orig">原创</span>':'')+'</td><td class="num"><b>'+fmt(x.reads)+'</b></td><td class="num">'+(x.finish_read_rate==null?'—':pct(x.finish_read_rate))+'</td><td class="num">'+fmt(x.share)+'</td><td class="num">'+(x.interaction_rate==null?'—':pct(x.interaction_rate,2))+'</td></tr>'
  ).join('') || '<tr><td colspan="8"><div class="empty">暂无文章数据</div></td></tr>';
}
function render(range){
  const p = PAYLOADS[String(range)] || PAYLOADS['90'] || PAYLOADS['0'];
  if(!p) return;
  currentRange = range;
  document.querySelectorAll('#range-tabs button').forEach(b => b.classList.toggle('active', b.getAttribute('data-range') === String(range)));
  const label = range === 0 ? '全部数据' : '近 ' + range + ' 天';
  document.getElementById('meta-line').textContent = '生成于 __GENERATED__ · 当前视图：' + label;
  renderKpis(p); renderInsightsSafe(p); renderTrend(p); renderFollowers(p); renderChannels(p); renderTop(p); renderScatter(p); renderTags(p); renderTable(p);
}
function renderInsightsSafe(p){
  document.getElementById('insight-grid').innerHTML = (p.insights || []).map(x =>
    '<div class="insight"><div class="kicker">'+esc(x.kicker)+'</div><h3>'+esc(x.title)+'</h3><p>'+esc(x.text)+'</p></div>'
  ).join('');
}
document.getElementById('range-tabs').addEventListener('click', function(e){
  const btn = e.target.closest('button'); if(!btn) return; render(Number(btn.getAttribute('data-range')));
});
let resizeTimer = null;
window.addEventListener('resize', function(){ clearTimeout(resizeTimer); resizeTimer = setTimeout(function(){ Object.keys(charts).forEach(k => charts[k].resize()); }, 180); });
render(90);
</script>
</body>
</html>
"""


def build_html_report(days: int = 90, today: date | None = None, generated_at: str | None = None) -> dict[str, Any]:
    today = today or date.today()
    generated_at = generated_at or datetime.now().strftime("%Y-%m-%d %H:%M")
    payloads: dict[str, Any] = {}
    for r in (30, 90, 0):
        payloads[str(r)] = processor.dashboard_payload(days=r, today=today)
    meta = payloads["90"]["meta"]
    title = meta.get("report_title") or "公众号运营数据看板"
    subtitle = (meta.get("account_name") or "我的公众号") + (" · " + meta["account_tagline"] if meta.get("account_tagline") else "")
    echarts_path = os.path.join(ROOT, "web", "vendor", "echarts.min.js")
    try:
        with open(echarts_path, encoding="utf-8") as f:
            echarts_js = f.read()
    except OSError:
        echarts_js = "/* ECharts 资源缺失，请重新下载 web/vendor/echarts.min.js */"
    data_json = json.dumps(payloads, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    doc = REPORT_TEMPLATE
    doc = doc.replace("__TITLE__", html.escape(title))
    doc = doc.replace("__SUBTITLE__", html.escape(subtitle))
    doc = doc.replace("__GENERATED__", html.escape(generated_at))
    doc = doc.replace("__ECHARTS__", echarts_js)
    doc = doc.replace("__PAYLOADS__", data_json)
    path = os.path.join(EXPORT_DIR, REPORT_FILE)
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)
    return {
        "name": REPORT_FILE,
        "kind": "html",
        "label": "独立 HTML 看板",
        "desc": "离线单文件，内置 30 天 / 90 天 / 全部三种视图，可分享、打印或存为 PDF",
        "rows": 0,
        "size": os.path.getsize(path),
        "download_url": f"/exports/{REPORT_FILE}",
        "preview_url": f"/exports/{REPORT_FILE}?v={int(datetime.now().timestamp())}",
        "_content": doc,  # 仅用于内存中打包 ZIP，不写入清单
    }


def _build_zip(csv_meta: list[dict[str, Any]], html_meta: dict[str, Any], generated_at: str) -> dict[str, Any]:
    path = os.path.join(EXPORT_DIR, ZIP_FILE)
    readme = (
        "观澜 · 公众号工作台 导出包\n"
        f"生成时间：{generated_at}\n\n"
        "文件说明\n"
        "--------\n"
        "summary.csv                  指标概览\n"
        "articles.csv                 文章总表（含派生指标）\n"
        "article_stats.csv            文章级统计明细\n"
        "daily_reads.csv              每日渠道阅读人数（宽表）\n"
        "user_growth.csv              每日粉丝增长\n"
        "daily_activity.csv           每日互动与发文\n"
        "article_channel_reads.csv    单篇渠道构成\n"
        "gzh_report.html              独立 HTML 看板（双击即可离线打开）\n\n"
        "口径说明\n"
        "--------\n"
        "1. 阅读人数为 UV 累计口径；列表页 read_num 仅作缺少统计时的回退，不混用。\n"
        "2. 完读率、送达阅读率、互动率在 CSV 中均以 0-1 小数保存，便于二次计算。\n"
        "3. 粉丝净增优先用累计粉丝差分；后台新增/取关字段可能存在口径差异。\n"
        "4. 当日新发内容可能因 T+1 出数暂无统计，属正常现象。\n"
        "5. CSV 使用 UTF-8 BOM 编码，可直接用 Excel / WPS 打开。\n"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for item in csv_meta:
            fp = os.path.join(EXPORT_DIR, item["name"])
            if os.path.exists(fp):
                zf.write(fp, item["name"])
        if html_meta.get("_content") is not None:
            zf.writestr(REPORT_FILE, html_meta["_content"].encode("utf-8"))
        else:
            zf.write(os.path.join(EXPORT_DIR, REPORT_FILE), REPORT_FILE)
        zf.writestr("README.txt", readme.encode("utf-8-sig"))
    return {
        "name": ZIP_FILE,
        "kind": "zip",
        "label": "全部导出打包",
        "desc": "全部 CSV + 独立 HTML 看板 + 口径说明，一次下载",
        "rows": len(csv_meta),
        "size": os.path.getsize(path),
        "download_url": f"/exports/{ZIP_FILE}",
    }


def build_all_exports(days: int = 90, today: date | None = None) -> dict[str, Any]:
    os.makedirs(EXPORT_DIR, exist_ok=True)
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    csv_meta = _build_csvs(today)
    html_meta = build_html_report(days=days, today=today, generated_at=generated_at)
    zip_meta = _build_zip(csv_meta, html_meta, generated_at)
    html_meta.pop("_content", None)
    files = csv_meta + [html_meta, zip_meta]
    manifest = {
        "version": EXPORT_VERSION,
        "generated_at": generated_at,
        "report_title": processor.build_overview(days=0, today=today)["meta"].get("report_title") or "公众号运营数据看板",
        "files": files,
    }
    with open(os.path.join(EXPORT_DIR, MANIFEST_FILE), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return manifest


def ensure_exports_built() -> dict[str, Any]:
    """如果导出物缺失则自动生成；已有且数据未变化时直接读取清单。"""
    manifest_path = os.path.join(EXPORT_DIR, MANIFEST_FILE)
    if os.path.exists(manifest_path):
        try:
            with open(manifest_path, encoding="utf-8") as f:
                manifest = json.load(f)
            if manifest.get("version") == EXPORT_VERSION and all(os.path.exists(os.path.join(EXPORT_DIR, item["name"])) for item in manifest.get("files", [])):
                return manifest
        except (OSError, ValueError, json.JSONDecodeError):
            pass
    return build_all_exports()


def get_export_manifest() -> dict[str, Any]:
    return ensure_exports_built()
