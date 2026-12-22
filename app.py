# -*- coding: utf-8 -*-
"""观澜 · 公众号工作台 —— 本地服务入口。

启动：
    python app.py                 # http://127.0.0.1:8765
    python app.py --port 9000 --no-browser
"""
from __future__ import annotations

import argparse
import json
import os
import threading
import time
import uuid
import webbrowser
from datetime import date, datetime
from typing import Any

from flask import Flask, jsonify, request, send_from_directory

from core import cdp, collector, db, exporter, processor, sample_data

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(ROOT, "web")

app = Flask(__name__, static_folder=WEB_DIR, static_url_path="/static")
app.config["JSON_AS_ASCII"] = False
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
app.json.ensure_ascii = False

SESSION: collector.Session | None = None
SESSION_LOCK = threading.Lock()
JOBS: dict[str, dict[str, Any]] = {}
JOBS_LOCK = threading.Lock()
ACTIVE_JOB: str | None = None
STATUS_VALUES = ("idea", "draft", "ready", "published")
THEMES = ("ink", "tech", "warm")


# --------------------------------------------------------------------------
# 工具函数
# --------------------------------------------------------------------------
def _today() -> date:
    return date.today()


def _parse_days(raw: Any, default: int = 90) -> int:
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return default
    return v if v in (0, 30, 90, 180, 365) or v > 0 else default


def _parse_int_in_range(raw: Any, lo: int, hi: int) -> int | None:
    if raw is None or str(raw).strip() == "":
        return None
    try:
        v = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return v if lo <= v <= hi else None


def _parse_iso_date(raw: Any) -> date | None:
    if raw is None or str(raw).strip() == "":
        return None
    try:
        return date.fromisoformat(str(raw).strip()[:10])
    except ValueError:
        return None


def _sync_scope(days: int, start_date: date | None = None, end_date: date | None = None) -> str:
    if start_date and end_date:
        return start_date.isoformat() if start_date == end_date else f"{start_date.isoformat()} 至 {end_date.isoformat()}"
    return f"近{days}天" if days else "全部"


def _job_public(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": job["id"],
        "mode": job["mode"],
        "status": job["status"],
        "progress": job["progress"],
        "stage": job["stage"],
        "logs": job["logs"][-120:],
        "error": job.get("error"),
        "warnings": job.get("warnings", []),
        "counts": job.get("counts"),
        "exports_generated_at": job.get("exports_generated_at"),
        "created_at": job["created_at"],
        "finished_at": job.get("finished_at"),
    }


def _job_log(job: dict[str, Any], msg: str, pct: int | None = None, stage: str | None = None) -> None:
    with JOBS_LOCK:
        if pct is not None:
            job["progress"] = max(0, min(100, int(pct)))
        if stage:
            job["stage"] = stage
        ts = datetime.now().strftime("%H:%M:%S")
        job["logs"].append({"time": ts, "text": msg})
        if len(job["logs"]) > 200:
            job["logs"] = job["logs"][-200:]


def _current_session() -> collector.Session | None:
    with SESSION_LOCK:
        return SESSION


def _set_session(s: collector.Session | None) -> None:
    global SESSION
    with SESSION_LOCK:
        SESSION = s


def _set_active_job(job_id: str | None) -> None:
    global ACTIVE_JOB
    with JOBS_LOCK:
        ACTIVE_JOB = job_id


def _get_active_job() -> str | None:
    with JOBS_LOCK:
        return ACTIVE_JOB


def _public_meta() -> dict[str, Any]:
    return db.get_meta_all()


def _api_error(message: str, status: int = 400, **extra: Any):
    payload = {"ok": False, "error": message}
    payload.update(extra)
    return jsonify(payload), status


# --------------------------------------------------------------------------
# 页面与健康检查
# --------------------------------------------------------------------------
@app.get("/")
def index():
    return send_from_directory(WEB_DIR, "index.html")


@app.get("/api/health")
def health():
    counts = db.table_counts()
    return jsonify({"ok": True, "counts": counts, "today": _today().isoformat()})


@app.errorhandler(404)
def not_found(_err):
    if request.path.startswith("/api/"):
        return _api_error("接口不存在", 404)
    return jsonify({"ok": False, "error": "页面不存在"}), 404


@app.errorhandler(500)
def server_error(_err):
    if request.path.startswith("/api/"):
        return _api_error("服务内部出现异常，请稍后重试或查看启动终端日志。", 500)
    return "Internal Server Error", 500


# --------------------------------------------------------------------------
# 总览与内容库
# --------------------------------------------------------------------------
@app.get("/api/overview")
def api_overview():
    days = _parse_days(request.args.get("days"), 90)
    data = processor.build_overview(days=days, today=_today())
    data["session"] = _current_session().public() if _current_session() else {"connected": False}
    data["exports"] = exporter.get_export_manifest() if db.table_counts().get("articles", 0) > 0 else {"files": []}
    active = _get_active_job()
    data["sync_running"] = bool(active)
    return jsonify({"ok": True, "data": data})


@app.get("/api/articles")
def api_articles():
    days = _parse_days(request.args.get("days"), 0)
    q = (request.args.get("q") or "").strip()[:80]
    tag = (request.args.get("tag") or "").strip()[:40]
    original = (request.args.get("original") or "").strip()
    year = _parse_int_in_range(request.args.get("year"), 2000, 2100)
    month = _parse_int_in_range(request.args.get("month"), 1, 12)
    day = _parse_int_in_range(request.args.get("day"), 1, 31)
    if day and not month:
        day = None
    sort = (request.args.get("sort") or "latest").strip()
    if sort not in ("latest", "reads", "interaction", "finish", "shares"):
        sort = "latest"
    try:
        page = max(1, int(request.args.get("page") or 1))
        page_size = max(1, min(50, int(request.args.get("page_size") or 10)))
    except ValueError:
        page, page_size = 1, 10
    data = processor.list_articles(
        days=days,
        q=q,
        tag=tag,
        original=original,
        sort=sort,
        page=page,
        page_size=page_size,
        today=_today(),
        year=year,
        month=month,
        day=day,
    )
    return jsonify({"ok": True, "data": data})


@app.get("/api/articles/<path:msgid>")
def api_article_detail(msgid: str):
    with db.get_db() as conn:
        items = processor.get_articles_with_metrics(conn, 0, _today())
    item = next((a for a in items if a["msgid"] == msgid), None)
    if not item:
        return _api_error("文章不存在", 404)
    return jsonify({"ok": True, "data": item})


@app.put("/api/articles/<path:msgid>/meta")
def api_article_meta(msgid: str):
    body = request.get_json(silent=True) or {}
    tags_in = body.get("tags", [])
    if not isinstance(tags_in, list):
        return _api_error("标签格式不正确。")
    tags: list[str] = []
    for t in tags_in:
        s = str(t).strip().replace("#", "")[:20]
        if s and s not in tags:
            tags.append(s)
    if len(tags) > 8:
        return _api_error("每篇文章最多添加 8 个标签。")
    note = str(body.get("note", "") or "")[:2000]
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db.get_db() as conn:
        cur = conn.execute(
            "UPDATE articles SET tags=?, note=?, updated_at=? WHERE msgid=?",
            (json.dumps(tags, ensure_ascii=False), note, now, msgid),
        )
        if cur.rowcount == 0:
            return _api_error("文章不存在", 404)
        row = conn.execute("SELECT * FROM articles WHERE msgid=?", (msgid,)).fetchone()
    return jsonify({"ok": True, "data": {"msgid": msgid, "tags": tags, "note": note, "updated_at": now}})


# --------------------------------------------------------------------------
# 会话接入
# --------------------------------------------------------------------------
@app.get("/api/session/status")
def api_session_status():
    s = _current_session()
    return jsonify({"ok": True, "data": s.public() if s else {"connected": False}})


@app.post("/api/session/connect")
def api_session_connect():
    body = request.get_json(silent=True) or {}
    mode = (body.get("mode") or "cdp").strip()
    try:
        if mode == "cdp":
            browser = (body.get("browser") or "chrome").strip().lower()
            bs = cdp.read_browser_session(browser=browser)
            sess = collector.session_from_browser(bs)
            source_text = f"已通过 {sess.browser} 读取已登录标签页会话"
        elif mode == "manual":
            token, cookie = collector.parse_manual_credentials(str(body.get("token") or ""), str(body.get("cookie") or ""))
            sess = collector.session_from_manual(token, cookie)
            source_text = "已解析手动粘贴的会话"
        else:
            return _api_error("不支持的连接方式。")
        # 真实探测一次，确认会话可用
        probe = collector.WxClient(sess, delay=0.8).probe()
        _set_session(sess)
        pub = sess.public()
        pub["probe"] = probe
        return jsonify(
            {
                "ok": True,
                "data": pub,
                "message": f"{source_text}，连通性校验通过（最新一页读取到 {probe.get('sample_count', 0)} 篇文章）。",
            }
        )
    except cdp.MpTabNotFound as exc:
        return _api_error(str(exc), 400, hint="chrome_tab")
    except cdp.BrowserNotConnected as exc:
        return _api_error(str(exc), 400, hint="chrome_debug")
    except collector.CollectorError as exc:
        return _api_error(str(exc), 400)
    except Exception as exc:  # 不把内部细节（可能含凭证）返回前端
        return _api_error("连接会话时出现异常，请确认浏览器调试开关已开启并保持公众号后台登录后重试。", 500)


@app.post("/api/session/disconnect")
def api_session_disconnect():
    _set_session(None)
    return jsonify({"ok": True, "message": "已断开当前会话，内存中的 Cookie 已清除。"})


# --------------------------------------------------------------------------
# 同步任务
# --------------------------------------------------------------------------
def _build_exports_safe(job: dict[str, Any], days: int) -> None:
    _job_log(job, "正在生成 CSV 与独立 HTML 看板…", 97, "export")
    manifest = exporter.build_all_exports(days=days if days in (30, 90) else 90, today=_today())
    job["exports_generated_at"] = manifest.get("generated_at")
    _job_log(job, "CSV、HTML 看板与 ZIP 打包已生成。", 99, "export")


def _run_live_job(
    job_id: str,
    session: collector.Session,
    days: int,
    include_trend: bool,
    include_growth: bool,
    delay: float,
    start_date: date | None = None,
    end_date: date | None = None,
) -> None:
    with JOBS_LOCK:
        job = JOBS[job_id]
    scope = _sync_scope(days, start_date, end_date)
    run_id = db.record_sync_start("live", scope)
    try:
        def progress(stage: str, pct: int, msg: str) -> None:
            job["stage"] = stage
            _job_log(job, msg, pct, stage)

        payload = collector.sync_live(
            session,
            days=days,
            include_trend=include_trend,
            include_growth=include_growth,
            progress=progress,
            delay=delay,
            start_date=start_date,
            end_date=end_date,
        )
        with JOBS_LOCK:
            job["warnings"] = payload.get("warnings", [])
        progress("save", 97, "正在写入本地数据库…")
        counts = collector.save_live_payload(payload)
        with JOBS_LOCK:
            job["counts"] = counts
        _build_exports_safe(job, days)
        msg = f"同步完成：{counts['articles']} 篇文章，{counts['article_stats']} 条统计，{counts['user_growth']} 天粉丝数据。"
        if payload.get("warnings"):
            msg += " 有 " + str(len(payload["warnings"])) + " 条提示，请查看日志。"
        db.record_sync_finish(run_id, "success", msg, counts)
        with JOBS_LOCK:
            job["status"] = "success"
            job["progress"] = 100
            job["stage"] = "done"
            job["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _job_log(job, msg, 100, "done")
    except collector.AuthError as exc:
        _set_session(None)
        db.record_sync_finish(run_id, "failed", str(exc), {})
        with JOBS_LOCK:
            job["status"] = "failed"
            job["error"] = str(exc)
            job["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _job_log(job, "同步中止：" + str(exc), None, "error")
    except collector.RateLimitError as exc:
        db.record_sync_finish(run_id, "failed", str(exc), {})
        with JOBS_LOCK:
            job["status"] = "failed"
            job["error"] = str(exc)
            job["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _job_log(job, "同步中止：" + str(exc), None, "error")
    except collector.CollectorError as exc:
        db.record_sync_finish(run_id, "failed", str(exc), {})
        with JOBS_LOCK:
            job["status"] = "failed"
            job["error"] = str(exc)
            job["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _job_log(job, "同步失败：" + str(exc), None, "error")
    except Exception:
        msg = "同步过程中出现未预期的异常，请稍后重试；若多次失败，可改用后台「下载数据」导出后分析。"
        db.record_sync_finish(run_id, "failed", msg, {})
        with JOBS_LOCK:
            job["status"] = "failed"
            job["error"] = msg
            job["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _job_log(job, msg, None, "error")
    finally:
        _set_active_job(None)


def _run_demo_job(job_id: str) -> None:
    with JOBS_LOCK:
        job = JOBS[job_id]
    try:
        _job_log(job, "准备演示数据：一家产品/阅读类公众号的 72 篇内容与 183 天运营记录…", 12, "prepare")
        time.sleep(0.25)
        _job_log(job, "正在生成文章列表与文章级统计…", 35, "articles")
        time.sleep(0.3)
        counts = sample_data.load_demo_data()
        with JOBS_LOCK:
            job["counts"] = counts
        _job_log(job, f"已写入 {counts['articles']} 篇文章、{counts['article_stats']} 条统计。", 55, "articles")
        time.sleep(0.25)
        _job_log(job, f"已生成 {counts['user_growth']} 天粉丝增长与 {counts['daily_reads']} 条渠道日数据。", 72, "trend")
        time.sleep(0.25)
        _build_exports_safe(job, 90)
        msg = "演示数据已载入，可直接体验总览、内容库与导出看板。"
        with JOBS_LOCK:
            job["status"] = "success"
            job["progress"] = 100
            job["stage"] = "done"
            job["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _job_log(job, msg, 100, "done")
    except Exception:
        msg = "演示数据载入失败，请检查 data 目录写入权限后重试。"
        with JOBS_LOCK:
            job["status"] = "failed"
            job["error"] = msg
            job["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        _job_log(job, msg, None, "error")
    finally:
        _set_active_job(None)


@app.post("/api/sync")
def api_sync():
    body = request.get_json(silent=True) or {}
    mode = (body.get("mode") or "live").strip()
    days = _parse_days(body.get("days"), 90)
    include_trend = bool(body.get("include_trend", True))
    include_growth = bool(body.get("include_growth", True))
    start_date: date | None = None
    end_date: date | None = None
    if mode == "live" and (body.get("start_date") or body.get("end_date")):
        start_date = _parse_iso_date(body.get("start_date"))
        end_date = _parse_iso_date(body.get("end_date"))
        if start_date is None or end_date is None:
            return _api_error("请完整选择开始与结束日期的年、月、日。", 400)
        if start_date > end_date:
            return _api_error("开始日期不能晚于结束日期。", 400)
        if end_date > _today():
            return _api_error("结束日期不能晚于今天。", 400)
        if start_date < date(2018, 1, 1):
            return _api_error("开始日期不能早于 2018 年 1 月 1 日。", 400)
    try:
        delay = max(1.0, min(5.0, float(body.get("delay") or 1.2)))
    except (TypeError, ValueError):
        delay = 1.2

    if _get_active_job():
        return _api_error("已有同步任务正在运行，请等待完成。", 409)

    session = _current_session()
    if mode == "live" and session is None:
        return _api_error("尚未连接公众号后台会话。请先在「数据采集」中连接 Chrome 或填写会话。", 400)

    job_id = uuid.uuid4().hex[:12]
    job: dict[str, Any] = {
        "id": job_id, "mode": mode, "status": "running", "progress": 0, "stage": "queued", "logs": [],
        "error": None, "warnings": [], "counts": None,
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "finished_at": None, "exports_generated_at": None,
    }
    with JOBS_LOCK:
        JOBS[job_id] = job
        # 清理历史任务，避免无限增长
        if len(JOBS) > 30:
            for old_id in sorted(JOBS.keys(), key=lambda k: JOBS[k]["created_at"])[: len(JOBS) - 30]:
                if JOBS[old_id]["status"] != "running":
                    JOBS.pop(old_id, None)
    _set_active_job(job_id)

    if mode == "demo":
        _job_log(job, "开始载入演示数据（会覆盖当前文章与统计数据，草稿在为空时写入示例）。", 6, "queued")
        t = threading.Thread(target=_run_demo_job, args=(job_id,), daemon=True)
    elif mode == "live":
        scope_txt = _sync_scope(days, start_date, end_date)
        _job_log(job, f"开始同步：范围 {scope_txt}；来源 {session.browser}（{session.mode}）。", 2, "queued")
        _job_log(job, "采集过程会按 1.0–1.5 秒/次限速，避免触发后台频率限制。", 3, "queued")
        t = threading.Thread(
            target=_run_live_job,
            args=(job_id, session, days, include_trend, include_growth, delay, start_date, end_date),
            daemon=True,
        )
    else:
        _set_active_job(None)
        return _api_error("不支持的同步模式。")
    t.start()
    return jsonify({"ok": True, "job_id": job_id, "message": "同步任务已启动"}), 202


@app.get("/api/sync/status/<job_id>")
def api_sync_status(job_id: str):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return _api_error("同步任务不存在或已过期。", 404)
        return jsonify({"ok": True, "data": _job_public(job)})


@app.get("/api/sync/history")
def api_sync_history():
    with db.get_db() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT 12").fetchall()]
    for r in rows:
        try:
            r["counts"] = json.loads(r.get("counts") or "{}")
        except (TypeError, ValueError):
            r["counts"] = {}
    return jsonify({"ok": True, "data": rows})


# --------------------------------------------------------------------------
# 内容工坊：草稿
# --------------------------------------------------------------------------
def _draft_public(row: Any) -> dict[str, Any]:
    d = dict(row)
    try:
        d["tags"] = json.loads(d.get("tags") or "[]")
    except (TypeError, ValueError):
        d["tags"] = []
    d["word_count"] = len("".join((d.get("body_md") or "").split()))
    return d


@app.get("/api/drafts")
def api_drafts():
    with db.get_db() as conn:
        rows = conn.execute("SELECT * FROM drafts ORDER BY updated_at DESC, id DESC").fetchall()
    return jsonify({"ok": True, "data": [_draft_public(r) for r in rows]})


@app.post("/api/drafts")
def api_draft_create():
    body = request.get_json(silent=True) or {}
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    title = str(body.get("title") or "未命名草稿")[:120]
    tags = body.get("tags") if isinstance(body.get("tags"), list) else []
    status = body.get("status") if body.get("status") in STATUS_VALUES else "draft"
    theme = body.get("theme") if body.get("theme") in THEMES else "ink"
    with db.get_db() as conn:
        cur = conn.execute(
            "INSERT INTO drafts(title, digest, author, tags, body_md, theme, status, planned_date, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                title, str(body.get("digest") or "")[:240], str(body.get("author") or "")[:40],
                json.dumps([str(t).strip()[:20] for t in tags if str(t).strip()][:8], ensure_ascii=False),
                str(body.get("body_md") or ""), theme, status, str(body.get("planned_date") or "")[:10], now, now,
            ),
        )
        row = conn.execute("SELECT * FROM drafts WHERE id=?", (cur.lastrowid,)).fetchone()
    return jsonify({"ok": True, "data": _draft_public(row), "message": "草稿已创建"}), 201


@app.put("/api/drafts/<int:draft_id>")
def api_draft_update(draft_id: int):
    body = request.get_json(silent=True) or {}
    fields: dict[str, Any] = {}
    if "title" in body:
        fields["title"] = str(body.get("title") or "")[:120]
    if "digest" in body:
        fields["digest"] = str(body.get("digest") or "")[:240]
    if "author" in body:
        fields["author"] = str(body.get("author") or "")[:40]
    if "tags" in body:
        tags = body.get("tags") if isinstance(body.get("tags"), list) else []
        fields["tags"] = json.dumps([str(t).strip()[:20] for t in tags if str(t).strip()][:8], ensure_ascii=False)
    if "body_md" in body:
        fields["body_md"] = str(body.get("body_md") or "")[:100000]
    if "theme" in body:
        fields["theme"] = body.get("theme") if body.get("theme") in THEMES else "ink"
    if "status" in body:
        fields["status"] = body.get("status") if body.get("status") in STATUS_VALUES else "draft"
    if "planned_date" in body:
        fields["planned_date"] = str(body.get("planned_date") or "")[:10]
    if not fields:
        return _api_error("没有可保存的内容。")
    fields["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    sets = ", ".join(f"{k}=?" for k in fields)
    with db.get_db() as conn:
        cur = conn.execute(f"UPDATE drafts SET {sets} WHERE id=?", (*fields.values(), draft_id))
        if cur.rowcount == 0:
            return _api_error("草稿不存在", 404)
        row = conn.execute("SELECT * FROM drafts WHERE id=?", (draft_id,)).fetchone()
    return jsonify({"ok": True, "data": _draft_public(row), "message": "已保存"})


@app.delete("/api/drafts/<int:draft_id>")
def api_draft_delete(draft_id: int):
    with db.get_db() as conn:
        cur = conn.execute("DELETE FROM drafts WHERE id=?", (draft_id,))
        if cur.rowcount == 0:
            return _api_error("草稿不存在", 404)
    return jsonify({"ok": True, "message": "草稿已删除"})


# --------------------------------------------------------------------------
# 导出
# --------------------------------------------------------------------------
@app.get("/api/exports")
def api_exports():
    if db.table_counts().get("articles", 0) == 0:
        return jsonify({"ok": True, "data": {"generated_at": None, "files": []}})
    return jsonify({"ok": True, "data": exporter.get_export_manifest()})


@app.post("/api/exports/build")
def api_exports_build():
    if db.table_counts().get("articles", 0) == 0:
        return _api_error("当前没有可导出的数据，请先同步或载入演示数据。")
    manifest = exporter.build_all_exports(today=_today())
    return jsonify({"ok": True, "data": manifest, "message": "CSV、HTML 看板与 ZIP 已重新生成。"})


@app.get("/exports/<path:filename>")
def serve_export(filename: str):
    if filename.startswith("_") or filename.startswith("."):
        return ("Not found", 404)
    resp = send_from_directory(exporter.EXPORT_DIR, filename)
    if filename.endswith(".html"):
        resp.headers["Cache-Control"] = "no-store"
    if request.args.get("dl") == "1":
        resp.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


# --------------------------------------------------------------------------
# 设置
# --------------------------------------------------------------------------
@app.get("/api/settings")
def api_settings_get():
    meta = _public_meta()
    return jsonify(
        {
            "ok": True,
            "data": {
                "account_name": meta.get("account_name") or "我的公众号",
                "account_tagline": meta.get("account_tagline") or "",
                "report_title": meta.get("report_title") or "公众号运营数据看板",
            },
        }
    )


@app.put("/api/settings")
def api_settings_update():
    body = request.get_json(silent=True) or {}
    updates: dict[str, str] = {}
    if "account_name" in body:
        name = str(body.get("account_name") or "").strip()[:40]
        if not name:
            return _api_error("公众号名称不能为空。")
        updates["account_name"] = name
    if "account_tagline" in body:
        updates["account_tagline"] = str(body.get("account_tagline") or "").strip()[:80]
    if "report_title" in body:
        title = str(body.get("report_title") or "").strip()[:60]
        if not title:
            return _api_error("看板标题不能为空。")
        updates["report_title"] = title
    if updates:
        db.set_meta_many(updates)
        if db.table_counts().get("articles", 0) > 0:
            exporter.build_all_exports(today=_today())
    meta = _public_meta()
    return jsonify(
        {
            "ok": True,
            "message": "设置已保存，看板已同步更新。",
            "data": {
                "account_name": meta.get("account_name"),
                "account_tagline": meta.get("account_tagline"),
                "report_title": meta.get("report_title"),
            },
        }
    )


# --------------------------------------------------------------------------
# 启动初始化
# --------------------------------------------------------------------------
def bootstrap() -> None:
    db.init_db()
    counts = db.table_counts()
    if counts.get("articles", 0) == 0:
        # 首次启动自动载入演示数据，保证打开即可看到完整面板
        sample_data.load_demo_data()
        exporter.build_all_exports(days=90, today=_today())
    else:
        exporter.ensure_exports_built()


def main() -> None:
    parser = argparse.ArgumentParser(description="观澜 · 公众号工作台")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    bootstrap()
    url = f"http://{args.host}:{args.port}"
    print("=" * 58)
    print("  观澜 · 公众号工作台")
    print(f"  管理面板：{url}")
    print(f"  独立看板：{url}/exports/gzh_report.html")
    print("  数据与导出文件仅保存在本机 data/ 目录；Cookie 只驻留内存。")
    print("=" * 58)
    if not args.no_browser:
        threading.Timer(0.9, lambda: webbrowser.open(url)).start()
    app.run(host=args.host, port=args.port, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
