from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, List, Optional, Sequence

from common.logger import get_logger


logger = get_logger("repository")


class Repository:
    def __init__(self, db_path: str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _ensure_column(self, cur: sqlite3.Cursor, table: str, col: str, col_type: str) -> None:
        cur.execute(f"PRAGMA table_info({table})")
        columns = [row[1] for row in cur.fetchall()]
        if col not in columns:
            cur.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")

    def _init_db(self) -> None:
        with self._connect() as conn:
            cur = conn.cursor()

            # user 表
            cur.execute("""
                CREATE TABLE IF NOT EXISTS user (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT,
                    image TEXT,
                    utype TEXT,
                    role TEXT,
                    register_mode TEXT,
                    ctime TEXT,
                    features TEXT,
                    finger_id INTEGER
                )
            """)

            # 如果是旧库，自动补字段
            self._ensure_column(cur, "user", "username", "TEXT")
            self._ensure_column(cur, "user", "image", "TEXT")
            self._ensure_column(cur, "user", "utype", "TEXT")
            self._ensure_column(cur, "user", "role", "TEXT")
            self._ensure_column(cur, "user", "register_mode", "TEXT")
            self._ensure_column(cur, "user", "ctime", "TEXT")
            self._ensure_column(cur, "user", "features", "TEXT")
            self._ensure_column(cur, "user", "finger_id", "INTEGER")

            # device_state 表
            cur.execute("""
                CREATE TABLE IF NOT EXISTS device_state (
                    id INTEGER PRIMARY KEY,
                    red INTEGER DEFAULT 0,
                    yellow INTEGER DEFAULT 0,
                    green INTEGER DEFAULT 0,
                    door INTEGER DEFAULT 0,
                    fan INTEGER DEFAULT 0,
                    buzzer INTEGER DEFAULT 0
                )
            """)

            # 初始化默认设备状态
            cur.execute("SELECT COUNT(*) FROM device_state")
            count = cur.fetchone()[0]
            if count == 0:
                cur.execute("""
                    INSERT INTO device_state (
                        id, red, yellow, green, door, fan, buzzer
                    ) VALUES (1, 0, 0, 0, 0, 0, 0)
                """)

            conn.commit()

    def execute(self, sql: str, params: Sequence[Any] = ()) -> None:
        with self._connect() as conn:
            conn.execute(sql, params)
            conn.commit()

    def execute_insert(self, sql: str, params: Sequence[Any] = ()) -> int:
        with self._connect() as conn:
            cursor = conn.execute(sql, params)
            conn.commit()
            return int(cursor.lastrowid)

    def fetch_one(self, sql: str, params: Sequence[Any] = ()) -> Optional[sqlite3.Row]:
        with self._connect() as conn:
            cursor = conn.execute(sql, params)
            return cursor.fetchone()

    def fetch_all(self, sql: str, params: Sequence[Any] = ()) -> List[sqlite3.Row]:
        with self._connect() as conn:
            cursor = conn.execute(sql, params)
            return cursor.fetchall()
