"""Truy vấn cho api và worker. Quyền xem hồ sơ nằm ở _SCOPE; mọi trạng thái của lượt chạy nằm ở bảng `runs`.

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

from finco import rules
from finco.store.pg import APP_COLUMNS, row_to_application
from finco.web import workflow
from finco.web.auth import User

LEASE_SECONDS = 120
MAX_ATTEMPTS = 3

RUN_COLUMNS = ("id, kind, app_id, question, requested_by, thread_id, status, attempt, model, answer, error_code, llm_calls, "
               "prompt_tokens, completion_tokens, cached_tokens, reasoning_tokens, created_at, started_at, finished_at")

# Hồ sơ mỗi vai trò được xem. Vai trò không có ở đây thì không xem được hồ sơ nào.
_SCOPE = {
    "officer": "(a.assigned_to = %(me)s OR (a.assigned_to IS NULL AND a.status <> 'draft'))",
    "manager": "a.status <> 'draft'",
    "council": "(a.status = 'council_review' OR EXISTS "
               "(SELECT 1 FROM decisions d WHERE d.app_id = a.app_id AND d.to_status = 'council_review'))",
}
# Các nhóm việc trên bảng của từng vai trò, theo thứ tự hiện.
BOARD = {
    "officer": ("mine", "need_info", "draft", "unassigned"),
    "manager": ("manager_review", "unassigned", "with_officer"),
    "council": ("council_review",),
}
_OPEN = "a.status NOT IN ('approved', 'rejected', 'draft')"
VIEWS = {
    "all": "true",
    "mine": "a.assigned_to = %(me)s AND a.status = 'officer_review'",
    "with_officer": "a.assigned_to IS NOT NULL AND a.status = 'officer_review'",
    "unassigned": f"a.assigned_to IS NULL AND {_OPEN}",
    "need_info": "a.status = 'need_info'",
    "draft": "a.status = 'draft'",
    "manager_review": "a.status = 'manager_review'",
    "council_review": "a.status = 'council_review'",
    "done": "a.status IN ('approved', 'rejected')",
}
# docs_submitted không nhập tay: chỉ đổi khi tải hoặc gỡ tệp.
EDITABLE = [c for c in APP_COLUMNS if c not in ("app_id", "product", "submitted_date", "docs_submitted")]
MAX_UPLOADS = 40  # số tệp tối đa từng tải cho một hồ sơ, kể cả tệp đã thay
_TODAY = "(now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date"  # ngày nộp quyết định phiên bản chính sách


def _evaluate(row: dict) -> Optional[rules.RuleResult]:
    """Kết quả của luật, hoặc None khi không có chính sách nào hiệu lực vào ngày nộp."""
    try:
        return rules.evaluate(row_to_application(row))
    except ValueError:
        return None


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

    def upsert_user(self, sub: str, username: str, role: str) -> Optional[str]:
        """Ghi nhận lần truy cập. Trả email đã lưu, hoặc None."""
        with self.pool.connection() as c:
            return c.execute(
                "INSERT INTO users (sub, username, role) VALUES (%s, %s, %s) ON CONFLICT (sub) DO UPDATE "
                "SET username = excluded.username, role = excluded.role, last_seen_at = now() RETURNING email",
                (sub, username, role)).fetchone()["email"]

    def set_email(self, sub: str, email: str) -> None:
        with self.pool.connection() as c:
            c.execute("UPDATE users SET email = %s WHERE sub = %s", (email, sub))

    def get_profile(self, sub: str) -> dict[str, Any]:
        """Thông tin hồ sơ cá nhân và thống kê hoạt động của người dùng đang đăng nhập."""
        with self.pool.connection() as c:
            u = c.execute("SELECT email, created_at, last_seen_at FROM users WHERE sub = %s", (sub,)).fetchone()
            stats = c.execute(
                """
                SELECT
                    (SELECT count(*)::int FROM applications WHERE assigned_to = %(sub)s) AS assigned_apps,
                    (SELECT count(*)::int FROM decisions WHERE decided_by = %(sub)s) AS decisions_made,
                    (SELECT count(*)::int FROM runs WHERE requested_by = %(sub)s AND kind = 'underwrite') AS ai_runs,
                    (SELECT count(*)::int FROM runs WHERE requested_by = %(sub)s AND kind = 'question') AS questions_asked
                """,
                {"sub": sub},
            ).fetchone()
        return {
            "email": u["email"] if u else None,
            "created_at": u["created_at"] if u else None,
            "last_seen_at": u["last_seen_at"] if u else None,
            "stats": stats,
        }

    def list_users(self, role: Optional[str] = None) -> list[dict]:
        with self.pool.connection() as c:
            return c.execute("SELECT sub, coalesce(email, username) AS name, role, created_at, last_seen_at FROM users "
                             "WHERE %(r)s::text IS NULL OR role = %(r)s ORDER BY role, name", {"r": role}).fetchall()

    def list_applications(self, user: User, *, view: str = "all", search: str = "", limit: int = 50,
                          offset: int = 0) -> tuple[list[dict], int]:
        """Hồ sơ người dùng được xem, kèm lượt thẩm định mới nhất và đề xuất còn giá trị của lượt đó."""
        pattern = "%" + search.replace("\\", r"\\").replace("%", r"\%").replace("_", r"\_") + "%"
        where = (f"{_SCOPE.get(user.role, 'false')} AND {VIEWS[view]} "
                 "AND (a.app_id ILIKE %(p)s OR a.applicant_name ILIKE %(p)s)")
        params = {"me": user.sub, "p": pattern, "limit": limit, "offset": offset}
        with self.pool.connection() as c:
            total = c.execute(f"SELECT count(*) AS n FROM applications a WHERE {where}", params).fetchone()["n"]
            rows = c.execute(
                f"""
                SELECT a.app_id, a.applicant_name, a.amount, a.term_months, a.income_type, a.submitted_date, a.status,
                       coalesce(u.email, u.username) AS assignee, r.id AS run_id, r.status AS run_status, rec.decision
                FROM applications a
                LEFT JOIN users u ON u.sub = a.assigned_to
                LEFT JOIN LATERAL (SELECT id, status, attempt FROM runs WHERE app_id = a.app_id AND kind = 'underwrite'
                                   AND created_at >= a.submitted_at ORDER BY created_at DESC LIMIT 1) r ON true
                LEFT JOIN recommendations rec ON rec.run_id = r.id AND rec.attempt = r.attempt AND r.status = 'succeeded'
                WHERE {where}
                ORDER BY a.created_at DESC, a.app_id LIMIT %(limit)s OFFSET %(offset)s
                """, params).fetchall()
        return rows, total

    def get_application(self, app_id: str) -> Optional[dict]:
        """Không kiểm quyền: chỉ dùng cho worker và test."""
        with self.pool.connection() as c:
            return c.execute("SELECT * FROM applications WHERE app_id = %s", (app_id,)).fetchone()

    def board_stats(self, user: User) -> dict[str, Any]:
        """Thống kê tổng quan trong phạm vi hồ sơ người dùng được phép xem."""
        scope = _SCOPE.get(user.role, "false")
        with self.pool.connection() as c:
            summary = c.execute(
                f"SELECT count(*)::int AS total_apps, coalesce(sum(a.amount), 0)::bigint AS total_amount "
                f"FROM applications a WHERE {scope}",
                {"me": user.sub},
            ).fetchone()
            status_rows = c.execute(
                f"SELECT a.status, count(*)::int AS n FROM applications a WHERE {scope} GROUP BY a.status",
                {"me": user.sub},
            ).fetchall()
            ai_runs = c.execute(
                f"SELECT count(*)::int AS n FROM runs r JOIN applications a ON a.app_id = r.app_id "
                f"WHERE r.kind = 'underwrite' AND r.status = 'succeeded' AND {scope}",
                {"me": user.sub},
            ).fetchone()["n"]
        return {
            "total_apps": summary["total_apps"],
            "total_amount": summary["total_amount"],
            "by_status": {r["status"]: r["n"] for r in status_rows},
            "ai_runs_total": ai_runs,
        }

    # ------------------------------------------------------------------ quy trình duyệt
    def _log(self, c, user: User, action: str, app_id: str, **detail: Any) -> None:
        c.execute("INSERT INTO access_log (actor, actor_role, action, app_id, detail) VALUES (%s, %s, %s, %s, %s)",
                  (user.sub, user.role, action, app_id, Jsonb(detail)))

    def _visible(self, c, user: User, app_id: str, lock: bool = False) -> dict:
        """Dòng hồ sơ nếu người dùng được xem; không thì ném UnknownApplication như khi hồ sơ không tồn tại."""
        row = c.execute(f"SELECT a.* FROM applications a WHERE a.app_id = %(id)s AND {_SCOPE.get(user.role, 'false')}"
                        + (" FOR UPDATE OF a" if lock else ""), {"id": app_id, "me": user.sub}).fetchone()
        if row is None:
            raise UnknownApplication(app_id)
        return row

    def _record_visit(self, c, user: User, action: str, app_id: str) -> None:
        """Ghi lượt xem hoặc lượt bị từ chối, tối đa một dòng mỗi 5 phút cho cùng người và hồ sơ."""
        c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 2))", (f"{user.sub} {app_id}",))  # hai yêu cầu cùng lúc
        c.execute(
            "INSERT INTO access_log (actor, actor_role, action, app_id) "
            "SELECT %(me)s, %(role)s, %(action)s, a.app_id FROM applications a WHERE a.app_id = %(id)s AND NOT EXISTS "
            "(SELECT 1 FROM access_log WHERE actor = %(me)s AND app_id = %(id)s AND action = %(action)s "
            "AND at > now() - interval '5 minutes')",
            {"me": user.sub, "role": user.role, "action": action, "id": app_id})

    def check_visible(self, user: User, app_id: str) -> None:
        """Kiểm quyền xem và ghi nhật ký. Bị từ chối cũng ghi lại."""
        with self.pool.connection() as c:
            try:
                self._visible(c, user, app_id)
            except UnknownApplication:
                self._record_visit(c, user, "denied", app_id)
                c.commit()
                raise
            self._record_visit(c, user, "view", app_id)

    @staticmethod
    def _history(c, app_id: str) -> list[dict]:
        return c.execute(
            "SELECT d.id, d.decided_by, coalesce(u.email, u.username) AS decided_by_name, d.level, d.decision, "
            "d.from_status, d.to_status, d.reason, d.differs, d.run_id, d.ai_decision, d.created_at "
            "FROM decisions d JOIN users u ON u.sub = d.decided_by WHERE d.app_id = %s ORDER BY d.id", (app_id,)).fetchall()

    @staticmethod
    def _advice(c, app: dict) -> Optional[dict]:
        """Đề xuất của lượt AI mới nhất kể từ lần nộp gần nhất; hồ sơ đã sửa sau đó thì đề xuất cũ không còn giá trị."""
        return c.execute(
            "SELECT r.id AS run_id, rec.decision, rec.reason_codes FROM "
            "(SELECT id, attempt, status FROM runs WHERE app_id = %s AND kind = 'underwrite' AND created_at >= %s "
            " ORDER BY created_at DESC LIMIT 1) r "
            "JOIN recommendations rec ON rec.run_id = r.id AND rec.attempt = r.attempt WHERE r.status = 'succeeded'",
            (app["app_id"], app["submitted_at"])).fetchone()

    def view_application(self, user: User, app_id: str) -> dict:
        """Hồ sơ kèm kết quả của luật, lịch sử quyết định và các thao tác người dùng được làm."""
        self.check_visible(user, app_id)
        with self.pool.connection() as c:
            app = self._visible(c, user, app_id)
            history, ai, rule = self._history(c, app_id), self._advice(c, app), _evaluate(app)
            documents = c.execute(
                "SELECT d.id, d.code, d.content_type, d.size, d.uploaded_at, coalesce(u.email, u.username) AS uploaded_by "
                "FROM documents d JOIN users u ON u.sub = d.uploaded_by WHERE d.app_id = %s AND d.removed_at IS NULL "
                "ORDER BY d.code", (app_id,)).fetchall()
            assignee = c.execute("SELECT coalesce(email, username) AS name FROM users WHERE sub = %s",
                                 (app["assigned_to"],)).fetchone()
        return {**{k: app[k] for k in (*APP_COLUMNS, "status", "version", "submitted_at")},
                "assignee": assignee and assignee["name"], "mine": app["assigned_to"] == user.sub,
                "rule": rule and rule.to_dict(), "ai": ai, "check": workflow.compare(ai, rule), "decisions": history,
                "actions": workflow.actions(user.sub, user.role, app, history, rule, ai),
                "documents": documents, "runs": self.list_runs(app_id=app_id, kind="underwrite")}

    def create_application(self, user: User, data: dict, key: Optional[str]) -> str:
        with self.pool.connection() as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 1))", (user.sub,))
            if key and (old := c.execute("SELECT app_id FROM applications WHERE created_by = %s AND idempotency_key = %s",
                                         (user.sub, key)).fetchone()):
                return old["app_id"]
            columns = ", ".join(EDITABLE)
            values = ", ".join(f"%({k})s" for k in EDITABLE)
            app_id = c.execute(
                f"INSERT INTO applications (app_id, product, submitted_date, status, created_by, assigned_to, idempotency_key, docs_submitted, {columns}) "
                f"VALUES ('APP-' || nextval('application_number'), 'FinCo Easy', {_TODAY}, 'draft', %(me)s, %(me)s, %(key)s, '[]', {values}) "
                "RETURNING app_id", {**{k: data[k] for k in EDITABLE}, "me": user.sub, "key": key}).fetchone()["app_id"]
            self._log(c, user, "create", app_id)
            return app_id

    @staticmethod
    def _expect(app: dict, version: int) -> None:
        if app["version"] != version:
            raise workflow.Conflict("Hồ sơ vừa được người khác thay đổi. Hãy tải lại rồi xem lại trước khi tiếp tục.")

    def _editable(self, c, user: User, app_id: str, version: Optional[int] = None) -> dict:
        app = self._visible(c, user, app_id, lock=True)
        if user.role != "officer" or app["assigned_to"] != user.sub:
            raise workflow.Denied("Chỉ chuyên viên phụ trách mới được sửa hồ sơ.")
        if app["status"] not in ("draft", "need_info"):
            raise workflow.Conflict("Chỉ sửa được hồ sơ nháp hoặc hồ sơ cần bổ sung.")
        if version is not None:
            self._expect(app, version)
        return app

    def update_application(self, user: User, app_id: str, data: dict, version: int) -> None:
        with self.pool.connection() as c:
            app = self._editable(c, user, app_id, version)
            changed = [k for k in EDITABLE if app[k] != data[k]]
            if changed:
                c.execute(f"UPDATE applications SET {', '.join(f'{k} = %({k})s' for k in EDITABLE)}, version = version + 1 "
                          "WHERE app_id = %(id)s", {**{k: data[k] for k in EDITABLE}, "id": app_id})
                self._log(c, user, "edit", app_id, fields=changed)

    def submit_application(self, user: User, app_id: str, version: int) -> None:
        with self.pool.connection() as c:
            app = self._editable(c, user, app_id, version)
            first = app["status"] == "draft"  # nộp bổ sung thì giữ ngày nộp cũ, để không đổi phiên bản chính sách
            c.execute(f"UPDATE applications SET status = 'officer_review', submitted_at = now(), version = version + 1, "
                      f"submitted_date = CASE WHEN %s THEN {_TODAY} ELSE submitted_date END WHERE app_id = %s", (first, app_id))
            self._log(c, user, "submit", app_id, first=first)

    # ------------------------------------------------------------------ tệp chứng từ
    def check_can_upload(self, user: User, app_id: str) -> None:
        """Kiểm trước khi nhận tệp, để không lưu tệp của người không có quyền."""
        with self.pool.connection() as c:
            self._editable(c, user, app_id)
            if c.execute("SELECT count(*) AS n FROM documents WHERE app_id = %s", (app_id,)).fetchone()["n"] >= MAX_UPLOADS:
                raise workflow.Conflict(f"Hồ sơ này đã tải đủ {MAX_UPLOADS} tệp.")

    def add_document(self, user: User, app_id: str, code: str, *, doc_id: uuid.UUID, key: str, content_type: str, size: int,
                     sha256: str) -> None:
        """Ghi tệp vừa lưu ở S3 và tính chứng từ là đã nộp. Tệp cũ cùng loại chuyển thành đã thay."""
        with self.pool.connection() as c:
            app = self._editable(c, user, app_id)  # kiểm lại: hồ sơ có thể vừa được nộp trong lúc tải
            self._drop_document(c, app_id, code)
            c.execute("INSERT INTO documents (id, app_id, code, s3_key, content_type, size, sha256, uploaded_by) "
                      "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)", (doc_id, app_id, code, key, content_type, size, sha256, user.sub))
            self._set_docs(c, app_id, sorted({*app["docs_submitted"], code}))
            self._log(c, user, "doc_add", app_id, code=code)

    def remove_document(self, user: User, app_id: str, code: str) -> None:
        with self.pool.connection() as c:
            app = self._editable(c, user, app_id)
            if not self._drop_document(c, app_id, code):
                raise workflow.Conflict("Chứng từ này không có tệp để gỡ.")
            self._set_docs(c, app_id, [d for d in app["docs_submitted"] if d != code])
            self._log(c, user, "doc_remove", app_id, code=code)

    @staticmethod
    def _drop_document(c, app_id: str, code: str) -> bool:
        return c.execute("UPDATE documents SET removed_at = now() WHERE app_id = %s AND code = %s AND removed_at IS NULL",
                         (app_id, code)).rowcount == 1

    @staticmethod
    def _set_docs(c, app_id: str, codes: list[str]) -> None:
        c.execute("UPDATE applications SET docs_submitted = %s, version = version + 1 WHERE app_id = %s", (Jsonb(codes), app_id))

    def open_document(self, user: User, app_id: str, code: str) -> Optional[str]:
        """Khóa S3 của tệp đang dùng, có ghi nhật ký; None nếu chứng từ chưa có tệp."""
        self.check_visible(user, app_id)
        with self.pool.connection() as c:
            row = c.execute("SELECT s3_key FROM documents WHERE app_id = %s AND code = %s AND removed_at IS NULL",
                            (app_id, code)).fetchone()
            if row:
                self._log(c, user, "doc_view", app_id, code=code)
            return row and row["s3_key"]

    def assign(self, user: User, app_id: str, assignee: str) -> None:
        """Chuyên viên tự nhận hồ sơ chưa ai nhận; trưởng phòng giao cho bất kỳ chuyên viên nào."""
        with self.pool.connection() as c:
            app = self._visible(c, user, app_id, lock=True)
            if user.role not in ("officer", "manager") or (user.role == "officer" and assignee != user.sub):
                raise workflow.Denied("Chỉ trưởng phòng được giao hồ sơ cho người khác.")
            if app["assigned_to"] == assignee:
                return
            if user.role == "officer" and app["assigned_to"] is not None:
                raise workflow.Conflict("Hồ sơ đã có người nhận.")
            if app["status"] in ("approved", "rejected"):
                raise workflow.Conflict("Hồ sơ đã có kết quả nên không phân công lại.")
            if not c.execute("SELECT 1 FROM users WHERE sub = %s AND role = 'officer'", (assignee,)).fetchone():
                raise workflow.Invalid("Người được giao phải là chuyên viên thẩm định.")
            c.execute("UPDATE applications SET assigned_to = %s WHERE app_id = %s", (assignee, app_id))
            self._log(c, user, "assign", app_id, to=assignee)

    def decide(self, user: User, app_id: str, *, decision: str, reason: str, version: int, key: Optional[str]) -> None:
        with self.pool.connection() as c:
            app = self._visible(c, user, app_id, lock=True)
            if key and c.execute("SELECT 1 FROM decisions WHERE decided_by = %s AND idempotency_key = %s",
                                 (user.sub, key)).fetchone():
                return
            self._expect(app, version)
            history, ai, rule = self._history(c, app_id), self._advice(c, app), _evaluate(app)
            out = workflow.decide(user=user.sub, role=user.role, app=app, history=history, rule=rule, ai=ai,
                                  decision=decision, reason=reason)
            facts = {k: app[k] for k in APP_COLUMNS if k != "applicant_name"}
            facts["submitted_date"] = facts["submitted_date"].isoformat()
            facts["documents"] = {d["code"]: d["sha256"] for d in c.execute(
                "SELECT code, sha256 FROM documents WHERE app_id = %s AND removed_at IS NULL", (app_id,))}
            c.execute(
                "INSERT INTO decisions (app_id, decided_by, level, decision, from_status, to_status, reason, differs, "
                "run_id, ai_decision, rule_result, facts, idempotency_key) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (app_id, user.sub, out["level"], decision, app["status"], out["to_status"], out["reason"], out["differs"],
                 ai and ai["run_id"], ai and ai["decision"], Jsonb(rule.to_dict()) if rule else None, Jsonb(facts), key))
            c.execute("UPDATE applications SET status = %s, version = version + 1 WHERE app_id = %s", (out["to_status"], app_id))
            self._log(c, user, "decide", app_id, decision=decision, to=out["to_status"], differs=out["differs"])

    def check_can_run(self, user: User, app_id: str) -> None:
        with self.pool.connection() as c:
            app = self._visible(c, user, app_id)
            if blocked := workflow.blocked_as_decider(user.sub, user.role, app, self._history(c, app_id)):
                raise workflow.Denied(blocked)

    def log(self, user: User, action: str, app_id: str) -> None:
        with self.pool.connection() as c:
            self._log(c, user, action, app_id)

    def access_log(self, *, app_id: Optional[str], action: Optional[str], before: Optional[int], limit: int) -> list[dict]:
        with self.pool.connection() as c:
            return c.execute(
                "SELECT l.id, l.at, coalesce(u.email, u.username) AS actor, l.actor_role, l.action, l.app_id, "
                "l.detail - 'to' || CASE WHEN l.action = 'assign' THEN jsonb_build_object('to', "
                "  (SELECT coalesce(email, username) FROM users WHERE sub = l.detail->>'to')) "
                "  WHEN l.detail ? 'to' THEN jsonb_build_object('to', l.detail->'to') ELSE '{}' END AS detail "
                "FROM access_log l JOIN users u ON u.sub = l.actor "
                "WHERE (%(app)s::text IS NULL OR l.app_id = %(app)s) AND (%(action)s::text IS NULL OR l.action = %(action)s) "
                "AND (%(before)s::bigint IS NULL OR l.id < %(before)s) ORDER BY l.id DESC LIMIT %(limit)s",
                {"app": app_id, "action": action, "before": before, "limit": limit}).fetchall()

    # ------------------------------------------------------------------ tạo và đọc lượt chạy
    def create_run(self, *, user: str, kind: str, app_id: Optional[str], question: Optional[str],
                   idempotency_key: Optional[str], runs_per_hour: int, daily_token_cap: int,
                   thread_id: Optional[uuid.UUID] = None) -> tuple[dict, bool]:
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
            if kind == "question" and thread_id is not None:
                # Không cho phép nối vào cuộc trò chuyện của người dùng khác.
                if c.execute("SELECT 1 FROM runs WHERE thread_id = %s AND requested_by <> %s LIMIT 1",
                             (thread_id, user)).fetchone():
                    raise workflow.Denied("Bạn không có quyền truy cập cuộc trò chuyện này.")

            used = c.execute(
                """SELECT (SELECT count(*) FROM runs WHERE requested_by = %s AND created_at > now() - interval '1 hour') AS runs,
                          (SELECT coalesce(sum(prompt_tokens + completion_tokens), 0) FROM runs
                           WHERE created_at > now() - interval '24 hours') AS tokens""", (user,)).fetchone()
            if used["runs"] >= runs_per_hour:
                raise LimitExceeded(f"Bạn đã dùng hết {runs_per_hour} lượt chạy AI trong một giờ. Vui lòng thử lại sau.")
            if used["tokens"] >= daily_token_cap:
                raise LimitExceeded("Hệ thống đã dùng hết hạn mức AI trong 24 giờ qua. Vui lòng thử lại sau.")
            run_id = uuid.uuid4()
            effective_thread = (thread_id or run_id) if kind == "question" else None
            try:
                with c.transaction():
                    row = c.execute(
                        f"INSERT INTO runs (id, kind, app_id, question, requested_by, thread_id, idempotency_key) "
                        f"VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING {RUN_COLUMNS}",
                        (run_id, kind, app_id, question, user, effective_thread, idempotency_key)).fetchone()
            except errors.UniqueViolation:  # người khác vừa tạo lượt cho cùng hồ sơ
                if row := self._active_run(c, app_id):
                    return row, False
                raise
            return row, True

    def thread_history(self, run: dict, limit: int = 8) -> list[tuple[str, str]]:
        """Các cặp (câu hỏi, câu trả lời) đã hoàn tất trước lượt hiện tại trong cùng cuộc trò chuyện."""
        tid = run.get("thread_id")
        if run.get("kind") != "question" or not tid:
            return []
        with self.pool.connection() as c:
            rows = c.execute(
                """
                SELECT question, answer FROM (
                    SELECT question, answer, created_at
                    FROM runs
                    WHERE kind = 'question' AND requested_by = %s AND thread_id = %s
                      AND id <> %s AND created_at <= %s
                      AND status = 'succeeded' AND question IS NOT NULL AND answer IS NOT NULL
                    ORDER BY created_at DESC LIMIT %s
                ) recent
                ORDER BY created_at ASC
                """, (run["requested_by"], tid, run["id"], run["created_at"], limit),
            ).fetchall()
        return [(r["question"], r["answer"][:2000]) for r in rows]

    def list_threads(self, user: str, limit: int = 30) -> list[dict]:
        """Danh sách các cuộc trò chuyện hỏi đáp của người dùng, mới nhất trước."""
        with self.pool.connection() as c:
            return c.execute(
                """
                SELECT coalesce(thread_id, id) AS thread_id,
                       (array_agg(question ORDER BY created_at ASC))[1] AS title,
                       max(created_at) AS last_at,
                       count(*)::int AS turns,
                       bool_or(status IN ('queued', 'running')) AS active
                FROM runs
                WHERE kind = 'question' AND requested_by = %s
                GROUP BY coalesce(thread_id, id)
                ORDER BY last_at DESC LIMIT %s
                """, (user, limit),
            ).fetchall()

    def get_thread(self, user: str, thread_id: uuid.UUID, limit: int = 50) -> list[dict]:
        """Toàn bộ các lượt hỏi đáp (kèm bước tra cứu) của một cuộc trò chuyện, theo thứ tự thời gian."""
        with self.pool.connection() as c:
            runs = c.execute(
                f"SELECT {RUN_COLUMNS} FROM runs "
                "WHERE kind = 'question' AND requested_by = %s AND coalesce(thread_id, id) = %s "
                "ORDER BY created_at ASC LIMIT %s",
                (user, thread_id, limit),
            ).fetchall()
            for r in runs:
                r["steps"] = c.execute(
                    "SELECT seq, tool, args, result, created_at FROM run_steps "
                    "WHERE run_id = %s AND attempt = %s ORDER BY seq",
                    (r["id"], r["attempt"]),
                ).fetchall()
                r["recommendation"] = None
            return runs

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
