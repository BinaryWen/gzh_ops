# -*- coding: utf-8 -*-
"""本地模拟的微信公众号后台，用于自动化测试采集器（不访问真实微信服务）。"""
from __future__ import annotations

import io
import json
import threading
from datetime import date, datetime, time as dtime, timedelta

from flask import Flask, jsonify, request, make_response
from werkzeug.serving import make_server

TOKEN = "123456789"
COOKIE_OK = "slave_sid=test-cookie"


def _dt(days_ago: int, hour: int = 9, minute: int = 30) -> datetime:
    d = date.today() - timedelta(days=days_ago)
    return datetime.combine(d, dtime(hour, minute))


def build_articles() -> list[dict]:
    # 18 篇在近 90 天内（含 3 篇近 7 天），7 篇在 100–170 天前
    offsets = [1, 3, 5, 8, 12, 16, 21, 27, 33, 40, 48, 56, 64, 71, 78, 84, 87, 89, 100, 112, 125, 138, 150, 160, 170]
    titles = [
        "测试文章：AI 产品如何做出差异", "测试文章：一次内容复盘", "测试文章：效率工具清单", "测试文章：用户访谈的方法",
        "测试文章：从零搭建数据看板", "测试文章：公众号运营的节奏", "测试文章：读《小而美》", "测试文章：周末随笔",
        "测试文章：产品定价的思考", "测试文章：Agent 工作流", "测试文章：内容日历模板", "测试文章：如何写标题",
        "测试文章：搜索技巧", "测试文章：增长实验记录", "测试文章：读书笔记", "测试文章：慢下来的生活",
        "测试文章：数据口径说明", "测试文章：新功能上线复盘", "旧文章：一年前的复盘", "旧文章：早期随笔",
        "旧文章：旧版工具", "旧文章：旧版产品思考", "旧文章：旧书评", "旧文章：旧运营记录", "旧文章：旧效率清单",
    ]
    out = []
    for i, off in enumerate(offsets):
        ts = _dt(off, 9 + (i % 8), (i * 7) % 60)
        out.append(
            {
                "appmsgid": str(2247485000 + i),
                "idx": 1,
                "msgid": f"{2247485000 + i}_1",
                "title": titles[i],
                "digest": f"这是第 {i + 1} 篇测试文章的摘要，用于验证采集、清洗与导出。",
                "link": f"https://mp.weixin.qq.com/s/mock_{i}",
                "cover": "",
                "author": "测试作者",
                "is_original": 1 if i % 3 != 0 else 0,
                "ts": int(ts.timestamp()),
                "publish_date": ts.strftime("%Y-%m-%d"),
                "read_user": 600 + i * 37 if i < 18 else 200 + i * 5,
                "share_user": 20 + i * 2,
                "finish": round(0.36 + (i % 7) * 0.035, 4),
                "read_rate": round(0.08 + (i % 5) * 0.012, 4),
                "ptype": 0 if i % 2 == 0 else 1,
            }
        )
    return out


def build_tendency_xls() -> bytes:
    import xlwt

    wb = xlwt.Workbook(encoding="utf-8")
    ws = wb.add_sheet("每日趋势")
    ws.write(0, 1, "每日数据")
    ws.write(1, 1, "日期")
    ws.write(1, 5, "日期")
    ws.write(1, 11, "传播渠道")
    channels = ["公众号消息", "朋友圈", "推荐"]
    act_dates = [date.today() - timedelta(days=k) for k in range(9, -1, -1)]
    row = 3
    for d in act_dates:
        for idx, ch in enumerate(channels):
            ds = d.isoformat()
            ws.write(row, 1, ds)
            ws.write(row, 2, ch)
            ws.write(row, 3, 100 + (row - 3) * 3 + idx * 11)
            row += 1
    for j, d in enumerate(act_dates):
        r = 3 + j
        ws.write(r, 5, d.isoformat())
        ws.write(r, 6, 10 + j)
        ws.write(r, 7, 3 + j)
        ws.write(r, 8, 20 + j)
        ws.write(r, 9, 1 if j % 3 == 0 else 0)
    for j, ch in enumerate(channels):
        r = 3 + j
        ws.write(r, 11, ch)
        ws.write(r, 12, act_dates[-1].isoformat())
        ws.write(r, 13, f"测试文章：渠道 {ch}")
        ws.write(r, 14, 120 + j * 30)
        ws.write(r, 15, 0.5 - j * 0.1)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


ARTICLES = build_articles()
TENDENCY = build_tendency_xls()

app = Flask(__name__)


def _auth_fail():
    cookie = request.headers.get("Cookie", "")
    if "rate_limited=1" in cookie:
        return jsonify({"base_resp": {"ret": 200013, "err_msg": "rate limit"}})
    token = request.args.get("token", "")
    if token != TOKEN:
        return jsonify({"base_resp": {"ret": 200003, "err_msg": "invalid token"}})
    if COOKIE_OK not in cookie:
        return jsonify({"base_resp": {"ret": 200003, "err_msg": "invalid cookie"}})
    return None


@app.get("/mock-login")
def mock_login():
    resp = make_response("<!doctype html><html><head><title>公众号后台</title></head><body><h1>模拟公众号后台</h1><p>已登录</p></body></html>")
    resp.set_cookie("slave_sid", "test-cookie", path="/")
    resp.set_cookie("bizuin", "123456", path="/")
    return resp


@app.get("/cgi-bin/appmsgpublish")
def appmsgpublish():
    fail = _auth_fail()
    if fail is not None:
        return fail
    try:
        begin = int(request.args.get("begin", "0"))
        count = min(int(request.args.get("count", "20")), 20)
    except ValueError:
        begin, count = 0, 20
    items = []
    for a in ARTICLES[begin : begin + count]:
        info = {
            "sent_info": {"time": a["ts"], "is_send_all": 1 if a["ptype"] == 0 else 0},
            "sent_status": {"succ": 3200 if a["ptype"] == 0 else 0},
            "msgid": a["msgid"],
            "appmsgex": [
                {
                    "appmsgid": a["appmsgid"],
                    "itemidx": a["idx"],
                    "title": a["title"],
                    "digest": a["digest"],
                    "link": a["link"],
                    "cover": a["cover"],
                    "author": a["author"],
                    "create_time": a["ts"],
                    "update_time": a["ts"],
                    "copyright_stat": 1 if a["is_original"] else 0,
                    "copyright_type": 1 if a["is_original"] else 2,
                    "read_num": a["read_user"] + 150,
                    "like_num": 12,
                    "old_like_num": 25,
                    "comment_num": 3,
                    "share_num": a["share_user"],
                    "del_type": 0,
                }
            ],
        }
        items.append({"publish_info": json.dumps(info, ensure_ascii=False)})
    page = {"publish_list": items, "total_count": len(ARTICLES)}
    return jsonify({"base_resp": {"ret": 0}, "publish_page": json.dumps(page, ensure_ascii=False), "is_admin": 1})


@app.get("/misc/appmsganalysis")
def appmsganalysis():
    fail = _auth_fail()
    if fail is not None:
        return fail
    action = request.args.get("action", "")
    if action == "get_article_total":
        try:
            begin_ts = int(request.args.get("begin_timestamp", "0"))
            end_ts = int(request.args.get("end_timestamp", "0") or 0)
            offset = int(request.args.get("offset", "0"))
            size = min(int(request.args.get("size", "20")), 20)
            ptype = int(request.args.get("publish_list_type", "0"))
        except ValueError:
            begin_ts, end_ts, offset, size, ptype = 0, 0, 0, 20, 0
        matched = [
            a for a in ARTICLES
            if a["ts"] >= begin_ts and (end_ts <= 0 or a["ts"] <= end_ts) and a["ptype"] == ptype
        ]
        rows = matched[offset : offset + size]
        lines = []
        for a in rows:
            fields = [
                {"key": "ref_date", "value": a["publish_date"]},
                {"key": "msgid", "value": a["msgid"]},
                {"key": "title", "value": a["title"]},
                {"key": "read_user", "value": str(a["read_user"])},
                {"key": "share_user", "value": str(a["share_user"])},
                {"key": "read_subscribe_user", "value": str(int(a["read_user"] * 0.55))},
                {"key": "finish_read_rate", "value": str(a["finish"])},
                {"key": "read_rate", "value": str(a["read_rate"])},
                {"key": "audio_listen_uv", "value": "0"},
            ]
            lines.append({"fields": fields})
        return jsonify({"base_resp": {"ret": 0}, "body": {"tables": [{"lines": lines}]}})
    if action == "download_summary_tendency":
        resp = make_response(TENDENCY)
        resp.headers["Content-Type"] = "application/vnd.ms-excel"
        return resp
    return jsonify({"base_resp": {"ret": 1, "err_msg": "unknown action"}})


@app.get("/misc/useranalysis")
def useranalysis():
    fail = _auth_fail()
    if fail is not None:
        return fail
    rows = []
    cum = 10000
    for i in range(30):
        d = date.today() - timedelta(days=29 - i)
        net = 20 + (i % 4)
        cum += net
        rows.append({"date": d.isoformat(), "new_user": net + 10, "cancel_user": 10, "netgain_user": net, "cumulate_user": cum})
    begin = (request.args.get("begin_date") or "").strip()[:10]
    end = (request.args.get("end_date") or "").strip()[:10]
    rows = [r for r in rows if (not begin or r["date"] >= begin) and (not end or r["date"] <= end)]
    return jsonify({"base_resp": {"ret": 0}, "category_list": [{"name": "粉丝", "list": rows}]})


class MockWxServer:
    def __init__(self):
        self.server = make_server("127.0.0.1", 0, app, threaded=True)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.server.shutdown()
        self.thread.join(timeout=3)


if __name__ == "__main__":
    srv = MockWxServer().start()
    print("Mock WeChat backend at", srv.base_url)
    try:
        while True:
            threading.Event().wait(1)
    except KeyboardInterrupt:
        srv.stop()
