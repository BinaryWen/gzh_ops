# -*- coding: utf-8 -*-
"""SQLite 存储层：文章、统计、粉丝、渠道、草稿与同步记录。"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterator

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.environ.get("GZH_DATA_DIR") or os.path.join(ROOT, "data")
EXPORT_DIR = os.path.join(DATA_DIR, "exports")
DB_PATH = os.path.join(DATA_DIR, "workbench.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS articles (
    msgid TEXT PRIMARY KEY,
    appmsgid TEXT,
    idx INTEGER DEFAULT 1,
    title TEXT NOT NULL DEFAULT '',
    digest TEXT DEFAULT '',
    link TEXT DEFAULT '',
    cover TEXT DEFAULT '',
    author TEXT DEFAULT '',
    is_original INTEGER DEFAULT 0,
    publish_ts INTEGER,
    publish_date TEXT,
    publish_datetime TEXT,
    sent_status INTEGER DEFAULT 0,
    del_type INTEGER DEFAULT 0,
    read_num INTEGER,
    like_num INTEGER,
    old_like_num INTEGER,
    comment_num INTEGER,
    share_num INTEGER,
    reward_money REAL DEFAULT 0,
    copyright_type INTEGER,
    ptype INTEGER DEFAULT 0,
    tags TEXT DEFAULT '[]',
    note TEXT DEFAULT '',
    created_at TEXT,
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_articles_date ON articles(publish_date);

CREATE TABLE IF NOT EXISTS article_stats (
    msgid TEXT NOT NULL,
    ref_date TEXT NOT NULL DEFAULT '',
    ptype INTEGER NOT NULL DEFAULT 0,
    title TEXT DEFAULT '',
    read_user INTEGER,
    share_user INTEGER,
    read_subscribe_user INTEGER,
    finish_read_rate REAL,
    read_rate REAL,
    audio_listen_uv INTEGER,
    raw TEXT,
    PRIMARY KEY (msgid, ref_date, ptype)
);

CREATE TABLE IF NOT EXISTS user_growth (
    date TEXT PRIMARY KEY,
    new_user INTEGER,
    netgain_user INTEGER,
    cancel_user INTEGER,
    cumulate_user INTEGER,
    raw TEXT
);

CREATE TABLE IF NOT EXISTS daily_reads (
    date TEXT NOT NULL,
    channel TEXT NOT NULL,
    reads INTEGER,
    PRIMARY KEY (date, channel)
);

CREATE TABLE IF NOT EXISTS daily_activity (
    date TEXT PRIMARY KEY,
    share_user INTEGER,
    read_original INTEGER,
    favorite INTEGER,
    publish_count INTEGER
);

CREATE TABLE IF NOT EXISTS article_channel_reads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT,
    pubdate TEXT,
    title TEXT,
    reads INTEGER,
    pct REAL
);

CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT DEFAULT '',
    digest TEXT DEFAULT '',
    author TEXT DEFAULT '',
    tags TEXT DEFAULT '[]',
    body_md TEXT DEFAULT '',
    theme TEXT DEFAULT 'ink',
    status TEXT DEFAULT 'draft',
    planned_date TEXT DEFAULT '',
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS sync_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT,
    finished_at TEXT,
    status TEXT,
    mode TEXT,
    scope TEXT,
    message TEXT,
    counts TEXT
);
"""


def _connect() -> sqlite3.Connection:
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(EXPORT_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=20, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def get_db() -> Iterator[sqlite3.Connection]:
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_db() as conn:
        conn.executescript(SCHEMA)
        cur = conn.execute("SELECT COUNT(*) AS n FROM meta WHERE key='initialized'")
        if cur.fetchone()["n"] == 0:
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            conn.executemany(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                [
                    ("initialized", "1"),
                    ("account_name", "我的公众号"),
                    ("account_tagline", "内容与数据工作台"),
                    ("report_title", "公众号运营数据看板"),
                    ("data_source", "none"),
                    ("last_sync_at", ""),
                    ("last_sync_mode", ""),
                ],
            )
            # 首次初始化时间仅用于设置页展示，不参与业务口径
            conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('created_at', ?)", (now,))


def get_meta(key: str, default: str = "") -> str:
    with get_db() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row and row["value"] is not None else default


def get_meta_all() -> dict[str, str]:
    with get_db() as conn:
        rows = conn.execute("SELECT key, value FROM meta").fetchall()
    return {r["key"]: (r["value"] or "") for r in rows}


def set_meta(key: str, value: Any) -> None:
    with get_db() as conn:
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (key, "" if value is None else str(value)))


def set_meta_many(values: dict[str, Any]) -> None:
    with get_db() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
            [(k, "" if v is None else str(v)) for k, v in values.items()],
        )


def record_sync_start(mode: str, scope: str) -> int:
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO sync_runs(started_at, status, mode, scope, message, counts) VALUES(?,?,?,?,?,?)",
            (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "running", mode, scope, "", "{}"),
        )
        return int(cur.lastrowid)


def record_sync_finish(run_id: int, status: str, message: str, counts: dict[str, Any] | None = None) -> None:
    with get_db() as conn:
        conn.execute(
            "UPDATE sync_runs SET finished_at=?, status=?, message=?, counts=? WHERE id=?",
            (
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                status,
                message[:600],
                json.dumps(counts or {}, ensure_ascii=False),
                run_id,
            ),
        )


def table_counts() -> dict[str, int]:
    tables = ["articles", "article_stats", "user_growth", "daily_reads", "daily_activity", "drafts"]
    out: dict[str, int] = {}
    with get_db() as conn:
        for t in tables:
            out[t] = int(conn.execute(f"SELECT COUNT(*) AS n FROM {t}").fetchone()["n"])
    return out
