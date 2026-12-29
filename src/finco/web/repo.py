"""Truy vấn cho api và worker. Mọi trạng thái của lượt chạy nằm ở bảng `runs`.

Vòng đời: queued -> running -> succeeded | failed; lỗi tạm thời đưa running về queued với available_at muộn hơn.
Worker nhận việc bằng claim(): attempt tăng 1 và lease_until được đặt. Mọi lần ghi sau đó đều kèm attempt,
nên worker cũ (treo, mất mạng rồi sống lại) không ghi đè được lên lần chạy mới.
"""

from __future__ import annotations

import os
import uuid
from typing import Any, Optional

from psycopg import errors
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

LEASE_SECONDS = 120
MAX_ATTEMPTS = 3

RUN_COLUMNS = ("id, kind, app_id, question, requested_by, status, attempt, model, answer, error_code, llm_calls, "
               "prompt_tokens, completion_tokens, cached_tokens, reasoning_tokens, created_at, started_at, finished_at")


class LimitExceeded(Exception):
    """Vượt giới hạn sử dụng; str(e) là thông báo cho người dùng."""


class UnknownApplication(Exception):
    pass


class LostLease(Exception):
    """Lượt chạy đã được worker khác nhận lại: dừng, không ghi thêm."""


def make_pool(max_size: int = 8) -> ConnectionPool:
    return ConnectionPool(os.environ["FINCO_DATABASE_URL"], min_size=1, max_size=max_size, open=False,
                          kwargs={"row_factory": dict_row}, check=ConnectionPool.check_connection)


class Repo:
    def __init__(self, pool: ConnectionPool):
        self.pool = pool

    # ------------------------------------------------------------------ người dùng và hồ sơ
    def ping(self) -> None:
        with self.pool.connection(timeout=5) as c:
            c.execute("SELECT 1 FROM runs LIMIT 1")

    def upsert_user(self, sub: str, username: str, role: str) -> None:
        with self.pool.connection() as c:
            c.execute(
                "INSERT INTO users (sub, username, role) VALUES (%s, %s, %s) ON CONFLICT (sub) DO UPDATE "
                "SET username = excluded.username, role = excluded.role, last_seen_at = now()", (sub, username, role))

    def list_applications(self, search: str = "", limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
        """Danh sách hồ sơ kèm lượt thẩm định mới nhất và đề xuất của lượt đó."""
        pattern = "%" + search.replace("\\", r"\\").replace("%", r"\%").replace("_", r"\_") + "%"
        with self.pool.connection() as c:
            total = c.execute("SELECT count(*) AS n FROM applications WHERE app_id ILIKE %(p)s OR applicant_name ILIKE %(p)s",
                              {"p": pattern}).fetchone()["n"]
            rows = c.execute(
                """
                SELECT a.app_id, a.applicant_name, a.amount, a.term_months, a.income_type, a.submitted_date,
                       r.id AS run_id, r.status AS run_status, rec.decision
                FROM applications a
                LEFT JOIN LATERAL (SELECT id, status, attempt FROM runs WHERE app_id = a.app_id AND kind = 'underwrite'
                                   ORDER BY created_at DESC LIMIT 1) r ON true
                LEFT JOIN recommendations rec ON rec.run_id = r.id AND rec.attempt = r.attempt AND r.status = 'succeeded'
                WHERE a.app_id ILIKE %(p)s OR a.applicant_name ILIKE %(p)s
                ORDER BY a.app_id LIMIT %(limit)s OFFSET %(offset)s
                """, {"p": pattern, "limit": limit, "offset": offset}).fetchall()
        return rows, total

    def get_application(self, app_id: str) -> Optional[dict]:
        with self.pool.connection() as c:
            return c.execute("SELECT * FROM applications WHERE app_id = %s", (app_id,)).fetchone()

    # ------------------------------------------------------------------ tạo và đọc lượt chạy
    def create_run(self, *, user: str, kind: str, app_id: Optional[str], question: Optional[str],
                   idempotency_key: Optional[str], runs_per_hour: int, daily_token_cap: int) -> tuple[dict, bool]:
        """Tạo lượt chạy. Trả (lượt chạy, True nếu mới tạo).

        Cùng idempotency_key, hoặc hồ sơ đang có lượt thẩm định chưa xong: trả lại lượt cũ.
        """
        with self.pool.connection() as c:
            # Tuần tự hóa theo người dùng để đếm giới hạn không bị đua.
            c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (user,))
            if idempotency_key:
                old = c.execute(f"SELECT {RUN_COLUMNS} FROM runs WHERE requested_by = %s AND idempotency_key = %s",
                                (user, idempotency_key)).fetchone()
                if old:
                    return old, False
            if app_id and not c.execute("SELECT 1 FROM applications WHERE app_id = %s", (app_id,)).fetchone():
                raise UnknownApplication(app_id)
            if kind == "underwrite" and (old := self._active_run(c, app_id)):
                return old, False

            used = c.execute(
                """SELECT (SELECT count(*) FROM runs WHERE requested_by = %s AND created_at > now() - interval '1 hour') AS runs,
                          (SELECT coalesce(sum(prompt_tokens + completion_tokens), 0) FROM runs
                           WHERE created_at > now() - interval '24 hours') AS tokens""", (user,)).fetchone()
            if used["runs"] >= runs_per_hour:
                raise LimitExceeded(f"Bạn đã dùng hết {runs_per_hour} lượt chạy AI trong một giờ. Vui lòng thử lại sau.")
            if used["tokens"] >= daily_token_cap:
                raise LimitExceeded("Hệ thống đã dùng hết hạn mức AI trong 24 giờ qua. Vui lòng thử lại sau.")
            try:
                with c.transaction():
                    row = c.execute(
                        f"INSERT INTO runs (id, kind, app_id, question, requested_by, idempotency_key) "
                        f"VALUES (%s, %s, %s, %s, %s, %s) RETURNING {RUN_COLUMNS}",
                        (uuid.uuid4(), kind, app_id, question, user, idempotency_key)).fetchone()
            except errors.UniqueViolation:  # người khác vừa tạo lượt cho cùng hồ sơ
                if row := self._active_run(c, app_id):
                    return row, False
                raise
            return row, True

    @staticmethod
    def _active_run(c, app_id: Optional[str]) -> Optional[dict]:
        return c.execute(f"SELECT {RUN_COLUMNS} FROM runs WHERE app_id = %s AND kind = 'underwrite' "
                         "AND status IN ('queued', 'running')", (app_id,)).fetchone()

    def get_run(self, run_id: uuid.UUID) -> Optional[dict]:
        """Lượt chạy kèm các bước và đề xuất của lần thử mới nhất."""
        with self.pool.connection() as c:
            run = c.execute(f"SELECT {RUN_COLUMNS} FROM runs WHERE id = %s", (run_id,)).fetchone()
            if run is None:
                return None
            key = (run_id, run["attempt"])
            run["steps"] = c.execute("SELECT seq, tool, args, result, created_at FROM run_steps "
                                     "WHERE run_id = %s AND attempt = %s ORDER BY seq", key).fetchall()
            run["recommendation"] = c.execute(
                "SELECT decision, reason, cited_docs, reason_codes, decided_at FROM recommendations "
                "WHERE run_id = %s AND attempt = %s", key).fetchone() if run["status"] == "succeeded" else None
            return run

    def list_runs(self, *, app_id: Optional[str] = None, user: Optional[str] = None, kind: str, limit: int = 20) -> list[dict]:
        with self.pool.connection() as c:
            return c.execute(
                f"SELECT {RUN_COLUMNS} FROM runs WHERE kind = %s AND (%s::text IS NULL OR app_id = %s) "
                "AND (%s::text IS NULL OR requested_by = %s) ORDER BY created_at DESC LIMIT %s",
                (kind, app_id, app_id, user, user, limit)).fetchall()

    # ------------------------------------------------------------------ worker
    def claim(self, run_id: Optional[str] = None, grace: float = 0) -> Optional[dict]:
        """Nhận một việc đến hạn (hoặc đúng run_id). grace: chỉ lấy việc đã trễ hơn số giây này."""
        with self.pool.connection() as c:
            return c.execute(
                f"""
                UPDATE runs SET status = 'running', attempt = attempt + 1, started_at = coalesce(started_at, now()),
                                lease_until = now() + make_interval(secs => %(lease)s)
                WHERE id = (
                    SELECT id FROM runs
                    WHERE (%(id)s::uuid IS NULL OR id = %(id)s::uuid) AND attempt < %(max)s
                      AND ((status = 'queued' AND available_at <= now() - make_interval(secs => %(grace)s))
                           OR (status = 'running' AND lease_until < now()))
                    ORDER BY available_at LIMIT 1 FOR UPDATE SKIP LOCKED)
                RETURNING {RUN_COLUMNS}
                """, {"id": run_id, "max": MAX_ATTEMPTS, "lease": LEASE_SECONDS, "grace": grace}).fetchone()

    def fail_exhausted(self) -> int:
        """Đánh dấu lỗi cho lượt chạy làm worker chết đủ MAX_ATTEMPTS lần."""
        with self.pool.connection() as c:
            return c.execute("UPDATE runs SET status = 'failed', error_code = 'internal', finished_at = now(), "
                             "error_detail = 'worker dừng đột ngột ở mọi lần thử' "
                             "WHERE status = 'running' AND lease_until < now() AND attempt >= %s", (MAX_ATTEMPTS,)).rowcount

    def _owned(self, sql: str, params: dict[str, Any], run: dict) -> None:
        """Chạy câu ghi chỉ khi còn giữ lượt chạy (đúng attempt); mất quyền thì ném LostLease."""
        with self.pool.connection() as c:
            n = c.execute(sql, {**params, "id": run["id"], "attempt": run["attempt"]}).rowcount
        if n != 1:
            raise LostLease(f"{run['id']} lần {run['attempt']}")

    def heartbeat(self, run: dict) -> None:
        self._owned("UPDATE runs SET lease_until = now() + make_interval(secs => %(lease)s) "
                    "WHERE id = %(id)s AND attempt = %(attempt)s AND status = 'running'", {"lease": LEASE_SECONDS}, run)

    def add_step(self, run: dict, seq: int, tool: str, args: dict, result: str) -> None:
        self._owned("INSERT INTO run_steps (run_id, attempt, seq, tool, args, result) "
                    "SELECT id, attempt, %(seq)s, %(tool)s, %(args)s, %(result)s FROM runs "
                    "WHERE id = %(id)s AND attempt = %(attempt)s AND status = 'running'",
                    {"seq": seq, "tool": tool, "args": Jsonb(args), "result": result.replace("\x00", "")}, run)

    def has_recommendation(self, run: dict) -> bool:
        with self.pool.connection() as c:
            return c.execute("SELECT 1 FROM recommendations WHERE run_id = %s AND attempt = %s",
                             (run["id"], run["attempt"])).fetchone() is not None

    def finish(self, run: dict, *, status: str, usage: Any, model: str, answer: str = "",
               error_code: Optional[str] = None, error_detail: Optional[str] = None, retry_in: float = 0) -> None:
        """Kết thúc lần thử: succeeded, failed, hoặc queued (thử lại sau retry_in giây)."""
        clean = (error_detail or "").replace("\x00", "")[:4000] or None
        self._owned(
            """UPDATE runs SET status = %(status)s, model = %(model)s, answer = %(answer)s, lease_until = NULL,
                      error_code = %(code)s, error_detail = %(detail)s,
                      llm_calls = llm_calls + %(calls)s, prompt_tokens = prompt_tokens + %(prompt)s,
                      completion_tokens = completion_tokens + %(completion)s,
                      cached_tokens = cached_tokens + %(cached)s, reasoning_tokens = reasoning_tokens + %(reasoning)s,
                      available_at = now() + make_interval(secs => %(retry)s),
                      finished_at = CASE WHEN %(status)s = 'queued' THEN NULL ELSE now() END
               WHERE id = %(id)s AND attempt = %(attempt)s AND status = 'running'""",
            {"status": status, "model": model, "answer": answer.replace("\x00", "") or None, "code": error_code, "detail": clean,
             "calls": usage.calls, "prompt": usage.prompt_tokens, "completion": usage.completion_tokens,
             "cached": usage.cached_tokens, "reasoning": usage.reasoning_tokens, "retry": retry_in}, run)
