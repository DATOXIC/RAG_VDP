"""API của FinCo. Chạy: uvicorn finco.web.api:create_app --factory

API không chạy agent: nó tạo dòng trong bảng `runs`, trả 202, và giao diện hỏi lại trạng thái định kỳ
(một lượt thẩm định có thể mất vài phút, dài hơn thời gian chờ của CloudFront).
"""

# Không dùng `from __future__ import annotations`: FastAPI cần annotation thật của các dependency cục bộ.
import hmac
import logging
import os
import re
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import date
from typing import Annotated, Any, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints

from finco import rules
from finco.types import Application, REASON_CODES_BY_DECISION
from finco.web import auth as auth_mod
from finco.web import queue as queue_mod
from finco.web.auth import AuthError, NoRole, User
from finco.web.repo import DecisionConflict, LimitExceeded, Repo, UnknownApplication, make_pool

log = logging.getLogger("finco.api")
_APP_ID = re.compile(r"\bAPP-\d+\b", re.IGNORECASE)
_SEEN_TTL = 300  # giây giữa hai lần cập nhật last_seen_at của cùng người dùng
_CREDIT_ROLES = ("officer", "manager", "council")


class QuestionIn(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
    app_id: Annotated[Optional[str], Field(pattern=r"^APP-\d+$")] = None


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject", "escalate", "need_info"]
    reason_codes: list[str] = Field(min_length=1, max_length=10)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""
    run_id: Optional[uuid.UUID] = None


def _row_to_application(row: dict[str, Any]) -> Application:
    submitted = row["submitted_date"]
    submitted_str = submitted.isoformat() if isinstance(submitted, date) else str(submitted)
    return Application(
        app_id=row["app_id"],
        applicant_name=row["applicant_name"],
        age=row["age"],
        product=row["product"],
        amount=row["amount"],
        term_months=row["term_months"],
        income_type=row["income_type"],
        monthly_income=row["monthly_income"],
        supplementary_income=row["supplementary_income"],
        existing_debt_monthly=row["existing_debt_monthly"],
        is_employee=row["is_employee"],
        overdue_30d_12m=row["overdue_30d_12m"],
        submitted_date=submitted_str,
        docs_submitted=list(row.get("docs_submitted") or []),
        note=row.get("note") or "",
    )


def _serialize_rule(rule: rules.RuleResult) -> dict[str, Any]:
    data = asdict(rule)
    data["reason_codes"] = list(rule.reason_codes)
    data["cited_docs"] = list(rule.cited_docs)
    data["missing_docs"] = list(rule.missing_docs)
    return data


def _serialize_cross_check(cc: rules.CrossCheckResult) -> dict[str, Any]:
    data = asdict(cc)
    data["rule_codes"] = list(cc.rule_codes)
    data["ai_codes"] = list(cc.ai_codes)
    return data


def create_app(repo: Optional[Repo] = None, queue: Any = None, auth: Any = None) -> FastAPI:
    pool = None if repo else make_pool()
    repo = repo or Repo(pool)
    queue = queue or queue_mod.from_env()
    auth = auth or auth_mod.from_env()
    origin_secret = os.getenv("ORIGIN_SECRET", "")
    runs_per_hour = int(os.getenv("FINCO_RUNS_PER_HOUR", "30"))
    daily_token_cap = int(os.getenv("FINCO_DAILY_TOKEN_CAP", "2000000"))
    seen: dict[tuple[str, str, str], float] = {}

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if isinstance(auth, auth_mod.DevAuth):
            log.warning("FINCO_AUTH=dev: KHÔNG kiểm tra đăng nhập. Không dùng cấu hình này trên Internet.")
        if pool:
            pool.open(wait=False)
        yield
        if pool:
            pool.close()

    app = FastAPI(title="FinCo API", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def only_from_cloudfront(request: Request, call_next):
        """CloudFront gắn header bí mật; request đi thẳng tới máy chủ thì không có."""
        if origin_secret and request.url.path != "/api/health":
            if not hmac.compare_digest(request.headers.get("x-origin-verify", "").encode(), origin_secret.encode()):
                return JSONResponse({"detail": "Không được phép"}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    def current_user(authorization: Annotated[str, Header()] = "") -> User:
        scheme, _, token = authorization.partition(" ")
        try:
            user = auth.authenticate(token.strip() if scheme.lower() == "bearer" else None)
        except AuthError as e:
            raise HTTPException(401, "Phiên đăng nhập không hợp lệ hoặc đã hết hạn.") from e
        except NoRole as e:
            raise HTTPException(403, "Tài khoản chưa được cấp vai trò. Hãy liên hệ quản trị viên.") from e
        key = (user.sub, user.username, user.role)
        if time.monotonic() - seen.get(key, -_SEEN_TTL) >= _SEEN_TTL:
            repo.upsert_user(*key)
            seen[key] = time.monotonic()
        return user

    def credit_user(user: Annotated[User, Depends(current_user)]) -> User:
        if user.role not in _CREDIT_ROLES:
            raise HTTPException(403, "Chức năng này chỉ dành cho chuyên viên, trưởng phòng hoặc hội đồng tín dụng.")
        return user

    def compliance_user(user: Annotated[User, Depends(current_user)]) -> User:
        if user.role != "compliance":
            raise HTTPException(403, "Chỉ bộ phận Tuân thủ mới được đọc nhật ký truy cập.")
        return user

    CreditUser = Annotated[User, Depends(credit_user)]
    ComplianceUser = Annotated[User, Depends(compliance_user)]
    IdemKey = Annotated[Optional[str], Header(alias="Idempotency-Key", max_length=100)]

    def start_run(user: User, kind: str, app_id: Optional[str], question: Optional[str], key: Optional[str]) -> dict:
        try:
            run, created = repo.create_run(user=user.sub, kind=kind, app_id=app_id, question=question, idempotency_key=key,
                                           runs_per_hour=runs_per_hour, daily_token_cap=daily_token_cap)
        except UnknownApplication as e:
            raise HTTPException(404, f"Không tìm thấy hồ sơ {e}.") from e
        except LimitExceeded as e:
            raise HTTPException(429, str(e)) from e
        if created:
            try:
                queue.send(str(run["id"]))
            except Exception:  # worker vẫn tìm thấy việc khi quét DB, chỉ chậm hơn
                log.exception("Không gửi được tin nhắn cho lượt chạy %s", run["id"])
        return {"run_id": run["id"], "status": run["status"], "created": created}

    # ---------------------------------------------------------------- công khai
    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/ready")
    def ready():
        try:
            repo.ping()
        except Exception as e:
            log.error("DB chưa sẵn sàng: %s", e)
            raise HTTPException(503, "Chưa sẵn sàng") from e
        return {"status": "ready"}

    @app.get("/api/config")
    def config():
        return {"auth": auth.public_config()}

    # ---------------------------------------------------------------- cần đăng nhập
    @app.get("/api/me")
    def me(user: Annotated[User, Depends(current_user)]):
        return {"username": user.username, "role": user.role}

    @app.get("/api/applications")
    def applications(_: CreditUser, q: Annotated[str, Query(max_length=100)] = "",
                     limit: Annotated[int, Query(ge=1, le=100)] = 50, offset: Annotated[int, Query(ge=0)] = 0):
        items, total = repo.list_applications(q.strip(), limit, offset)
        return {"items": items, "total": total}

    @app.get("/api/applications/{app_id}")
    def application(app_id: str, user: CreditUser):
        row = repo.get_application(app_id.upper())
        if row is None:
            raise HTTPException(404, f"Không tìm thấy hồ sơ {app_id}.")
        repo.log_access(actor_sub=user.sub, actor_role=user.role, action="view_application", app_id=row["app_id"])
        rule = rules.evaluate(_row_to_application(row))
        latest_ai = repo.latest_recommendation(row["app_id"])
        cross = (
            _serialize_cross_check(rules.compare_with_ai(rule, latest_ai["decision"], latest_ai["reason_codes"]))
            if latest_ai
            else None
        )
        return {
            **row,
            "runs": repo.list_runs(app_id=row["app_id"], kind="underwrite"),
            "decisions": repo.list_decisions(row["app_id"]),
            "rule_check": _serialize_rule(rule),
            "cross_check": cross,
        }

    @app.post("/api/applications/{app_id}/decisions", status_code=201)
    def decide(app_id: str, body: DecisionIn, user: CreditUser, response: Response, key: IdemKey = None):
        clean_codes = list(dict.fromkeys(c.strip().upper() for c in body.reason_codes if c.strip()))
        allowed_codes = REASON_CODES_BY_DECISION[body.decision]
        if not clean_codes or any(c not in allowed_codes for c in clean_codes):
            raise HTTPException(
                422,
                f"reason_codes không hợp lệ cho '{body.decision}'. Chọn trong: {', '.join(allowed_codes)}.",
            )

        row = repo.get_application(app_id.upper())
        if row is None:
            raise HTTPException(404, f"Không tìm thấy hồ sơ {app_id}.")

        rule = rules.evaluate(_row_to_application(row))
        verdict = rules.validate_human_decision(rule, user.role, body.decision)
        if not verdict.allowed:
            status = 403 if verdict.code in ("role_forbidden", "insufficient_authority") else 400
            raise HTTPException(status, verdict.reason)

        latest_ai = repo.latest_recommendation(row["app_id"])
        ai_decision = latest_ai["decision"] if latest_ai else None
        overrode_ai = bool(ai_decision is not None and body.decision != ai_decision)
        differs_from_rule = body.decision != rule.decision
        if (overrode_ai or differs_from_rule) and len(body.reason) < 5:
            raise HTTPException(
                422,
                "Quyết định khác với đề xuất của AI hoặc kết quả kiểm tra luật: bắt buộc nhập lý do tối thiểu 5 ký tự.",
            )

        try:
            saved, created = repo.create_decision(
                app_id=row["app_id"],
                decided_by=user.sub,
                actor_role=user.role,
                decision=body.decision,
                reason_codes=clean_codes,
                reason=body.reason,
                rule_decision=rule.decision,
                rule_codes=list(rule.reason_codes),
                required_approver=rule.required_approver,
                ai_decision=ai_decision,
                overrode_ai=overrode_ai,
                run_id=body.run_id,
                idempotency_key=key,
            )
        except UnknownApplication as e:
            raise HTTPException(404, f"Không tìm thấy hồ sơ {e}.") from e
        except DecisionConflict as e:
            raise HTTPException(409, str(e)) from e

        response.status_code = 201 if created else 200
        return {"decision": saved, "created": created}

    @app.post("/api/applications/{app_id}/runs", status_code=202)
    def underwrite(app_id: str, user: CreditUser, key: IdemKey = None):
        return start_run(user, "underwrite", app_id.upper(), None, key)

    @app.post("/api/questions", status_code=202)
    def ask(body: QuestionIn, user: CreditUser, key: IdemKey = None):
        # Tool chỉ đọc được đúng một hồ sơ: hồ sơ chỉ định, hoặc mã duy nhất nhắc trong câu hỏi.
        mentioned = {m.upper() for m in _APP_ID.findall(body.question)}
        if len(mentioned | ({body.app_id} if body.app_id else set())) > 1:
            raise HTTPException(422, "Mỗi câu hỏi chỉ được nhắc tới một hồ sơ.")
        return start_run(user, "question", body.app_id or next(iter(mentioned), None), body.question, key)

    @app.get("/api/questions")
    def my_questions(user: CreditUser):
        return {"items": repo.list_runs(user=user.sub, kind="question")}

    @app.get("/api/runs/{run_id}")
    def run_detail(run_id: uuid.UUID, user: CreditUser):
        run = repo.get_run(run_id)
        if run is None or (run["kind"] == "question" and run["requested_by"] != user.sub):
            raise HTTPException(404, "Không tìm thấy lượt chạy.")
        if run["kind"] == "underwrite" and run.get("app_id"):
            app_row = repo.get_application(run["app_id"])
            if app_row is not None:
                rule = rules.evaluate(_row_to_application(app_row))
                run["rule_check"] = _serialize_rule(rule)
                rec = run.get("recommendation")
                run["cross_check"] = (
                    _serialize_cross_check(rules.compare_with_ai(rule, rec["decision"], rec["reason_codes"]))
                    if rec
                    else None
                )
        return run

    @app.get("/api/access-log")
    def access_log(
        _: ComplianceUser,
        app_id: Annotated[Optional[str], Query(pattern=r"^[Aa][Pp][Pp]-\d+$")] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ):
        items, total = repo.list_access_log(app_id=app_id.upper() if app_id else None, limit=limit, offset=offset)
        return {"items": items, "total": total}

    return app
