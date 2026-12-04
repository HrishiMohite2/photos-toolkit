"""History of exported reports."""
from __future__ import annotations

import sqlite3


def record(conn: sqlite3.Connection, *, created_at: str, fmt: str, path: str, run_id: int | None,
           groups: int, files_removable: int, bytes_reclaimable: int, file_bytes: int) -> int:
    return int(conn.execute(
        "INSERT INTO reports (created_at, format, path, run_id, groups, files_removable, bytes_reclaimable, "
        "file_bytes) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (created_at, fmt, path, run_id, groups, files_removable, bytes_reclaimable, file_bytes),
    ).lastrowid)


def latest(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM reports ORDER BY id DESC LIMIT 1").fetchone()