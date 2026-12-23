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
from typing import Annotated, Any, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints

from finco.web import auth as auth_mod
from finco.web import queue as queue_mod
from finco.web.auth import AuthError, NoRole, User
from finco.web.repo import LimitExceeded, Repo, UnknownApplication, make_pool

log = logging.getLogger("finco.api")
_APP_ID = re.compile(r"\bAPP-\d+\b", re.IGNORECASE)
_SEEN_TTL = 300  # giây giữa hai lần cập nhật last_seen_at của cùng người dùng


class QuestionIn(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
    app_id: Annotated[Optional[str], Field(pattern=r"^APP-\d+$")] = None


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

    def officer(user: Annotated[User, Depends(current_user)]) -> User:
        # M1 chỉ có luồng của chuyên viên; quyền cho các vai trò khác thêm ở M2.
        if user.role != "officer":
            raise HTTPException(403, "Chức năng này chỉ dành cho chuyên viên thẩm định.")
        return user

    Officer = Annotated[User, Depends(officer)]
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
    def applications(_: Officer, q: Annotated[str, Query(max_length=100)] = "",
                     limit: Annotated[int, Query(ge=1, le=100)] = 50, offset: Annotated[int, Query(ge=0)] = 0):
        items, total = repo.list_applications(q.strip(), limit, offset)
        return {"items": items, "total": total}

    @app.get("/api/applications/{app_id}")
    def application(app_id: str, _: Officer):
        row = repo.get_application(app_id.upper())
        if row is None:
            raise HTTPException(404, f"Không tìm thấy hồ sơ {app_id}.")
        return {**row, "runs": repo.list_runs(app_id=row["app_id"], kind="underwrite")}

    @app.post("/api/applications/{app_id}/runs", status_code=202)
    def underwrite(app_id: str, user: Officer, key: IdemKey = None):
        return start_run(user, "underwrite", app_id.upper(), None, key)

    @app.post("/api/questions", status_code=202)
    def ask(body: QuestionIn, user: Officer, key: IdemKey = None):
        # Tool chỉ đọc được đúng một hồ sơ: hồ sơ chỉ định, hoặc mã duy nhất nhắc trong câu hỏi.
        mentioned = {m.upper() for m in _APP_ID.findall(body.question)}
        if len(mentioned | ({body.app_id} if body.app_id else set())) > 1:
            raise HTTPException(422, "Mỗi câu hỏi chỉ được nhắc tới một hồ sơ.")
        return start_run(user, "question", body.app_id or next(iter(mentioned), None), body.question, key)

    @app.get("/api/questions")
    def my_questions(user: Officer):
        return {"items": repo.list_runs(user=user.sub, kind="question")}

    @app.get("/api/runs/{run_id}")
    def run_detail(run_id: uuid.UUID, user: Officer):
        run = repo.get_run(run_id)
        if run is None or (run["kind"] == "question" and run["requested_by"] != user.sub):
            raise HTTPException(404, "Không tìm thấy lượt chạy.")
        return run

    return app
