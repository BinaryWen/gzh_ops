# -*- coding: utf-8 -*-
"""采集器、解析器与同步落库的自动化测试（基于本地模拟后台，不访问真实微信）。"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, datetime, time as dtime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
TESTS = os.path.dirname(os.path.abspath(__file__))
if TESTS not in sys.path:
    sys.path.insert(0, TESTS)

from mock_wx import MockWxServer, TOKEN, build_tendency_xls  # noqa: E402

from core import collector, db, exporter, processor  # noqa: E402


class CollectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        cls.server = MockWxServer().start()
        cls.orig = (db.DB_PATH, db.DATA_DIR, db.EXPORT_DIR, exporter.EXPORT_DIR)
        cls.tmp = tempfile.mkdtemp(prefix="gzh_test_")
        db.DATA_DIR = cls.tmp
        db.EXPORT_DIR = os.path.join(cls.tmp, "exports")
        db.DB_PATH = os.path.join(cls.tmp, "workbench.db")
        exporter.EXPORT_DIR = db.EXPORT_DIR
        os.makedirs(db.EXPORT_DIR, exist_ok=True)
        db.init_db()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        db.DB_PATH, db.DATA_DIR, db.EXPORT_DIR, exporter.EXPORT_DIR = cls.orig
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _session(self, token=TOKEN, cookie="slave_sid=test-cookie; bizuin=123456"):
        tk, ck = collector.parse_manual_credentials(token, cookie)
        return collector.session_from_manual(tk, ck)

    def test_parse_manual_credentials(self):
        tk, ck = collector.parse_manual_credentials("https://mp.weixin.qq.com/cgi-bin/home?t=home/index&lang=zh_CN&token=987654321", "Cookie: a=1; b=2")
        self.assertEqual(tk, "987654321")
        self.assertEqual(ck, "a=1; b=2")
        tk2, ck2 = collector.parse_manual_credentials("12345678", "curl 'https://x' -H 'cookie: slave_sid=abc; bizuin=1' --data ''")
        self.assertEqual(tk2, "12345678")
        self.assertIn("slave_sid=abc", ck2)
        with self.assertRaises(collector.CollectorError):
            collector.parse_manual_credentials("not-a-token", "a=1")
        with self.assertRaises(collector.CollectorError):
            collector.parse_manual_credentials("12345678", "")

    def test_probe_and_auth_errors(self):
        s = self._session()
        probe = collector.WxClient(s, delay=0.05, base_url=self.server.base_url).probe()
        self.assertTrue(probe["ok"])
        self.assertEqual(probe["sample_count"], 5)
        with self.assertRaises(collector.AuthError):
            collector.WxClient(self._session(token="000000"), delay=0.05, base_url=self.server.base_url).probe()
        with self.assertRaises(collector.RateLimitError):
            collector.WxClient(self._session(cookie="slave_sid=test-cookie; rate_limited=1"), delay=0.05, base_url=self.server.base_url).probe()

    def test_publish_pagination_and_cutoff(self):
        client = collector.WxClient(self._session(), delay=0.05, base_url=self.server.base_url)
        resp = client.fetch_publish_page(begin=0, count=20)
        entries, raw, total = client.parse_publish_page(resp)
        self.assertEqual(raw, 20)
        self.assertEqual(total, 25)
        self.assertEqual(len(entries), 20)
        self.assertEqual(entries[0]["title"], "测试文章：AI 产品如何做出差异")
        self.assertIn("_1", entries[0]["msgid"])
        self.assertIn("mock_0", entries[0]["link"])
        cutoff = int(datetime.combine(date.today() - timedelta(days=89), dtime.min).timestamp())
        kept, scanned = client.fetch_publish_articles(cutoff_ts=cutoff)
        self.assertEqual(len(kept), 18)
        self.assertLessEqual(scanned, 20)  # 第一页出现超期文章即停止翻页
        self.assertTrue(all(a["publish_date"] >= (date.today() - timedelta(days=89)).isoformat() for a in kept))

    def test_tendency_xls_parse(self):
        parsed = collector.parse_tendency_xls(build_tendency_xls())
        self.assertEqual(len(parsed["daily_reads"]), 30)
        self.assertEqual(len(parsed["daily_activity"]), 10)
        self.assertEqual(len(parsed["article_channel_reads"]), 3)
        self.assertTrue(all(set(r.keys()) >= {"date", "channel", "reads"} for r in parsed["daily_reads"]))
        with self.assertRaises(collector.TendencyParseError):
            collector.parse_tendency_xls(b"<html>not an xls</html>")

    def test_trend_fallback_without_daily_rows(self):
        """真实同步未带回渠道日数据（daily_reads 为空）时，总览趋势回退到文章发布日。"""
        today = date.today()
        d2, d5 = (today - timedelta(days=2)).isoformat(), (today - timedelta(days=5)).isoformat()
        items = [
            {"publish_date": d2, "reads": 120},
            {"publish_date": d2, "reads": 30},
            {"publish_date": d5, "reads": 50},
            {"publish_date": (today - timedelta(days=1)).isoformat(), "reads": None},
        ]

        class _EmptyConn:
            def execute(self, *args, **kwargs):
                class _Cur:
                    def fetchall(self_inner):
                        return []

                return _Cur()

        trend, fallback = processor._trend(_EmptyConn(), today - timedelta(days=29), today, items)
        self.assertTrue(fallback)
        self.assertTrue(trend)
        self.assertEqual(trend[-1]["date"], d2)  # 截到最后有数据的文章日期
        by_date = {r["date"]: r for r in trend}
        self.assertEqual(by_date[d2]["reads"], 150)
        self.assertEqual(by_date[d2]["articles"], 2)
        self.assertEqual(by_date[d5]["reads"], 50)
        # 只有「全部」渠道或完全没有趋势数据时都不应抛异常
        trend_empty, fallback_empty = processor._trend(_EmptyConn(), today - timedelta(days=29), today, [])
        self.assertTrue(fallback_empty)
        self.assertEqual(len(trend_empty), 30)
        self.assertTrue(all(r["reads"] == 0 for r in trend_empty))

    def test_custom_date_range_sync(self):
        s = self._session()
        today = date.today()
        sd, ed = today - timedelta(days=6), today - timedelta(days=2)
        payload = collector.sync_live(
            s, include_trend=False, delay=0.05, base_url=self.server.base_url, start_date=sd, end_date=ed
        )
        expected = sorted((today - timedelta(days=k)).isoformat() for k in (3, 5))
        self.assertEqual(sorted(a["publish_date"] for a in payload["articles"]), expected)
        self.assertEqual(payload["scope"], f"{sd.isoformat()} 至 {ed.isoformat()}")
        self.assertEqual(payload["days"], 0)
        self.assertEqual(payload["start_date"], sd.isoformat())
        self.assertEqual(payload["end_date"], ed.isoformat())
        msgids = {a["msgid"] for a in payload["articles"]}
        self.assertTrue(payload["article_stats"])
        self.assertTrue(all(r["msgid"] in msgids for r in payload["article_stats"]))
        self.assertTrue(all(sd.isoformat() <= r["date"] <= ed.isoformat() for r in payload["user_growth"]))
        self.assertEqual(len(payload["user_growth"]), 5)

        # 单日范围：起止相同
        day = today - timedelta(days=3)
        one = collector.sync_live(
            s, include_trend=False, delay=0.05, base_url=self.server.base_url, start_date=day, end_date=day
        )
        self.assertEqual([a["publish_date"] for a in one["articles"]], [day.isoformat()])
        self.assertEqual(one["scope"], day.isoformat())

        # 可采集默认「近 90 天」之外的历史区间（offset=100 的文章）
        old_sd, old_ed = today - timedelta(days=105), today - timedelta(days=95)
        old = collector.sync_live(
            s, include_trend=False, include_growth=False, delay=0.05, base_url=self.server.base_url, start_date=old_sd, end_date=old_ed
        )
        self.assertEqual(sorted(a["publish_date"] for a in old["articles"]), [(today - timedelta(days=100)).isoformat()])

        # 非法区间
        with self.assertRaises(collector.CollectorError):
            collector.sync_live(s, delay=0.02, base_url=self.server.base_url, start_date=ed, end_date=sd)
        with self.assertRaises(collector.CollectorError):
            collector.sync_live(s, delay=0.02, base_url=self.server.base_url, start_date=sd, end_date=today + timedelta(days=1))
        with self.assertRaises(collector.CollectorError):
            collector.sync_live(s, delay=0.02, base_url=self.server.base_url, start_date=date(2017, 12, 31), end_date=today)
        with self.assertRaises(collector.CollectorError):
            collector.sync_live(s, delay=0.02, base_url=self.server.base_url, start_date=sd, end_date=None)

    def test_full_sync_save_and_exports(self):
        s = self._session()
        progress_calls = []
        payload = collector.sync_live(s, days=90, delay=0.05, base_url=self.server.base_url, progress=lambda st, p, m: progress_calls.append((st, p)))
        self.assertEqual(len(payload["articles"]), 18)
        self.assertEqual(len(payload["article_stats"]), 18)
        self.assertEqual(len(payload["user_growth"]), 30)
        self.assertEqual(len(payload["tendency"]["daily_reads"]), 30)
        self.assertFalse(payload["warnings"])
        self.assertTrue(any(st == "export" or st == "save" for st, _ in progress_calls))

        counts = collector.save_live_payload(payload)
        self.assertEqual(counts["articles"], 18)
        self.assertEqual(counts["article_stats"], 18)
        self.assertEqual(db.get_meta("data_source"), "live")
        self.assertEqual(db.get_meta("account_name"), "我的公众号")

        with db.get_db() as conn:
            row = conn.execute("SELECT tags, title FROM articles WHERE title LIKE '%AI%'").fetchone()
            self.assertIn("AI 观察", row["tags"])
            row2 = conn.execute("SELECT tags FROM articles WHERE title LIKE '%读《小而美》%'").fetchone()
            self.assertIn("读书笔记", row2["tags"])

        ov = processor.build_overview(days=90)
        self.assertEqual(ov["kpis"]["articles"], 18)
        self.assertEqual(ov["kpis"]["articles_with_stats"], 18)
        self.assertFalse(ov["trend_fallback"])
        self.assertGreater(ov["kpis"]["reads_total"], 0)
        self.assertTrue(ov["channels"])
        self.assertTrue(ov["followers"])
        self.assertTrue(ov["insights"])

        # 编辑标签后重新生成导出，标签与备注保留
        with db.get_db() as conn:
            old = json.loads(conn.execute("SELECT tags FROM articles WHERE msgid=(SELECT msgid FROM articles ORDER BY publish_ts DESC LIMIT 1)").fetchone()["tags"])
        manifest = exporter.build_all_exports(today=date.today())
        names = {f["name"] for f in manifest["files"]}
        self.assertIn("gzh_report.html", names)
        self.assertIn("gzh_export_bundle.zip", names)
        self.assertIn("articles.csv", names)
        self.assertTrue(os.path.exists(os.path.join(exporter.EXPORT_DIR, "gzh_report.html")))
        with open(os.path.join(exporter.EXPORT_DIR, "gzh_report.html"), encoding="utf-8") as f:
            html = f.read()
        self.assertIn("我的公众号", html)
        self.assertIn("const PAYLOADS =", html)
        self.assertGreater(len(html), 900_000)

        # 局部数据：时间范围截断
        ov30 = processor.build_overview(days=30)
        self.assertLess(ov30["kpis"]["articles"], 18)
        self.assertGreater(ov30["kpis"]["articles"], 0)

        # 发表日期筛选：年 / 月 / 日逐级过滤
        with db.get_db() as conn:
            row = conn.execute(
                "SELECT publish_date, COUNT(*) AS n FROM articles GROUP BY publish_date ORDER BY publish_date ASC LIMIT 1"
            ).fetchone()
        oldest = row["publish_date"]
        y, m, d = [int(x) for x in oldest.split("-")]
        day_all = processor.list_articles(year=y, month=m, day=d, page_size=50)
        self.assertTrue(day_all["date_filtered"])
        self.assertEqual(day_all["total"], row["n"])
        self.assertTrue(all(a["publish_date"] == oldest for a in day_all["items"]))
        # 选定日期后忽略顶部 days 截断，结果保持一致
        day_ignores_range = processor.list_articles(year=y, month=m, day=d, days=30, page_size=50)
        self.assertEqual(day_ignores_range["total"], row["n"])
        month_all = processor.list_articles(year=y, month=m, page_size=50)
        self.assertTrue(all(a["publish_date"][:7] == f"{y}-{m:02d}" for a in month_all["items"]))
        self.assertGreaterEqual(month_all["total"], day_all["total"])
        year_all = processor.list_articles(year=y, page_size=50)
        self.assertTrue(all(a["publish_date"][:4] == str(y) for a in year_all["items"]))
        self.assertGreaterEqual(year_all["total"], month_all["total"])
        self.assertIn(y, year_all["date_years"])
        # 仅选月不选年，跨年份匹配该月；仅选日会被忽略
        month_only = processor.list_articles(month=m, page_size=50)
        self.assertTrue(all(int(a["publish_date"][5:7]) == m for a in month_only["items"]))
        self.assertGreaterEqual(month_only["total"], month_all["total"])
        none = processor.list_articles(year=1999, month=1, day=1)
        self.assertEqual(none["total"], 0)
        self.assertEqual(none["items"], [])

    def test_auto_tags(self):
        self.assertEqual(collector.auto_tags("用了三个月 AI 编程后，我的工作方式变了"), ["AI 观察"])
        self.assertEqual(collector.auto_tags("读《小而美》：小团队如何做出好生意"), ["读书笔记"])
        self.assertEqual(collector.auto_tags("一个完全不匹配的标题"), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
