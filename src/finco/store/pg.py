"""Lớp PostgreSQL cho bản web. store/db.py chuyển sang đây khi có FINCO_DATABASE_URL.

Khác SQLite ở một điểm nghiệp vụ: insert_decision ghi vào bảng `recommendations` của lượt chạy hiện tại
(FINCO_RUN_ID, FINCO_RUN_ATTEMPT do worker đặt). AI chỉ đề xuất, không tạo quyết định chính thức.

    python -m finco.store.pg migrate        # áp các migration còn thiếu
    python -m finco.store.pg seed           # nạp hồ sơ mẫu (bỏ qua hồ sơ đã có)
"""

import os
import sys
from dataclasses import asdict, fields
from pathlib import Path
from typing import Any, Iterable

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from finco.store.db import AppNotFound, DecisionExists, DecisionNotFound, InvalidDecision
from finco.types import Application, Decision

MIGRATIONS = Path(__file__).resolve().parent / "migrations"
_MIGRATION_LOCK = 7201
APP_COLUMNS = [f.name for f in fields(Application)]


def connect() -> psycopg.Connection:
    return psycopg.connect(os.environ["FINCO_DATABASE_URL"], row_factory=dict_row, connect_timeout=10)


def migrate() -> list[str]:
    """Áp các file migrations/*.sql theo thứ tự tên, mỗi file một transaction. Trả tên file vừa áp."""
    applied = []
    with psycopg.connect(os.environ["FINCO_DATABASE_URL"], autocommit=True, connect_timeout=10) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (_MIGRATION_LOCK,))  # hai bản deploy chạy cùng lúc
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations "
                     "(name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())")
        done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if path.name in done:
                continue
            with conn.transaction():
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
            applied.append(path.name)
    return applied


def row_to_application(row: dict[str, Any]) -> Application:
    data = {k: row[k] for k in APP_COLUMNS}
    data["submitted_date"] = data["submitted_date"].isoformat()
    return Application(**data)


def insert_applications(apps: Iterable[Application]) -> int:
    sql = (f"INSERT INTO applications ({', '.join(APP_COLUMNS)}) "
           f"VALUES ({', '.join(f'%({c})s' for c in APP_COLUMNS)}) ON CONFLICT (app_id) DO NOTHING")
    with connect() as conn:
        return sum(conn.execute(sql, {**asdict(a), "docs_submitted": Jsonb(a.docs_submitted)}).rowcount for a in apps)


def get_application(app_id: str) -> Application:
    with connect() as conn:
        row = conn.execute("SELECT * FROM applications WHERE app_id = %s", (app_id,)).fetchone()
    if row is None:
        raise AppNotFound(app_id)
    return row_to_application(row)


def list_applications(limit: int | None = None) -> list[Application]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM applications ORDER BY app_id LIMIT %s", (limit,)).fetchall()
    return [row_to_application(r) for r in rows]


def _current_run() -> tuple[str, int]:
    run_id, attempt = os.environ.get("FINCO_RUN_ID"), os.environ.get("FINCO_RUN_ATTEMPT")
    if not run_id or not attempt:
        raise InvalidDecision("thiếu FINCO_RUN_ID/FINCO_RUN_ATTEMPT: đề xuất phải gắn với một lượt chạy")
    return run_id, int(attempt)


def insert_decision(decision: Decision) -> Decision:
    run_id, attempt = _current_run()
    with connect() as conn:
        # Khóa dòng để lượt chạy không bị worker khác nhận lại giữa chừng.
        run = conn.execute(
            "SELECT 1 FROM runs WHERE id = %s AND attempt = %s AND app_id = %s AND kind = 'underwrite' "
            "AND status = 'running' FOR UPDATE", (run_id, attempt, decision.app_id),
        ).fetchone()
        if run is None:
            raise InvalidDecision("lượt chạy không còn hiệu lực hoặc không thuộc hồ sơ này")
        try:
            conn.execute(
                "INSERT INTO recommendations (run_id, attempt, app_id, decision, reason, cited_docs, reason_codes, decided_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (run_id, attempt, decision.app_id, decision.decision, decision.reason.replace("\x00", ""),
                 Jsonb(decision.cited_docs), Jsonb(decision.reason_codes), decision.decided_at),
            )
        except psycopg.errors.UniqueViolation:
            raise DecisionExists(decision.app_id) from None
    return decision


def get_decision(app_id: str) -> Decision:
    run_id, attempt = _current_run()
    with connect() as conn:
        row = conn.execute(
            "SELECT app_id, decision, reason, decided_at, cited_docs, reason_codes FROM recommendations "
            "WHERE run_id = %s AND attempt = %s AND app_id = %s", (run_id, attempt, app_id),
        ).fetchone()
    if row is None:
        raise DecisionNotFound(app_id)
    return Decision(**row)


if __name__ == "__main__":
    from finco.store import db

    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "migrate":
        print("Đã áp:", ", ".join(migrate()) or "không có migration mới")
    elif command == "seed":
        print("Thêm mới:", db.load_applications(), "hồ sơ")
    else:
        raise SystemExit(__doc__)
