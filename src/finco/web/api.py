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
from typing import Annotated, Any, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from finco.web import auth as auth_mod
from finco.web import queue as queue_mod
from finco.web import storage as storage_mod
from finco.web import workflow
from finco.web.auth import AuthError, NoRole, User
from finco.web.repo import BOARD, VIEWS, LimitExceeded, Repo, UnknownApplication, make_pool
from finco.web.storage import ALLOWED_CONTENT_TYPES, MAX_DOC_BYTES, ObjectMissing, StorageUnavailable, make_s3_key, sanitize_filename

log = logging.getLogger("finco.api")
_APP_ID = re.compile(r"\bAPP-\d+\b", re.IGNORECASE)
_SEEN_TTL = 300  # giây giữa hai lần cập nhật last_seen_at của cùng người dùng


class QuestionIn(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
    app_id: Annotated[Optional[str], Field(pattern=r"^APP-\d+$")] = None


def _no_nul(text: str) -> str:
    if "\x00" in text:  # PostgreSQL không lưu được ký tự này
        raise ValueError("nội dung chứa ký tự không hợp lệ")
    return text


def _unique(items: list) -> list:
    return list(dict.fromkeys(items))


Money = Annotated[int, Field(ge=0, le=10**12)]
DocCode = Literal["CCCD", "HDLD", "SK_LUONG_3T", "DKKD", "SK_TK_6T"]


class ApplicationIn(BaseModel):
    """Số liệu hồ sơ. Chỉ chặn giá trị vô lý; đạt hay không đạt điều kiện vay là việc của rules.py."""
    model_config = ConfigDict(extra="forbid")

    applicant_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120), AfterValidator(_no_nul)]
    age: Annotated[int, Field(ge=1, le=120)]
    amount: Annotated[int, Field(ge=1, le=10**12)]
    term_months: Annotated[int, Field(ge=1, le=600)]
    income_type: Literal["salary", "self_employed"]
    monthly_income: Money
    supplementary_income: Money = 0
    existing_debt_monthly: Optional[Money]
    is_employee: bool
    overdue_30d_12m: bool
    docs_submitted: Annotated[list[DocCode], Field(max_length=10), AfterValidator(_unique)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000), AfterValidator(_no_nul)] = ""


class VersionIn(BaseModel):
    version: int  # bản hồ sơ người gửi đang nhìn thấy


class ApplicationEdit(ApplicationIn, VersionIn):
    pass


class AssignIn(BaseModel):
    assignee: Optional[str] = None  # bỏ trống = tự nhận


class DecisionIn(VersionIn):
    decision: Literal[workflow.DECISIONS]
    reason: Annotated[str, StringConstraints(max_length=2000), AfterValidator(_no_nul)] = ""


class PresignDocIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_type: DocCode
    filename: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200), AfterValidator(_no_nul)]
    content_type: Literal["application/pdf", "image/jpeg", "image/png", "image/webp"]
    size_bytes: Annotated[int, Field(ge=1, le=MAX_DOC_BYTES)]
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class ConfirmDocIn(PresignDocIn):
    doc_id: uuid.UUID
    s3_key: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300), AfterValidator(_no_nul)]


APP_ID = r"^(?i:APP)-\d{1,9}$"
AppId = Annotated[str, Path(pattern=APP_ID)]
View = Literal[tuple(VIEWS)]


def create_app(repo: Optional[Repo] = None, queue: Any = None, auth: Any = None, storage: Any = None) -> FastAPI:
    pool = None if repo else make_pool()
    repo = repo or Repo(pool)
    queue = queue or queue_mod.from_env()
    auth = auth or auth_mod.from_env()
    docs_storage = storage if storage is not None else storage_mod.from_env()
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

    def problem(status: int):
        return lambda _, e: JSONResponse({"detail": str(e)}, status_code=status)

    app.add_exception_handler(workflow.Denied, problem(403))
    app.add_exception_handler(workflow.Conflict, problem(409))
    app.add_exception_handler(workflow.Invalid, problem(422))
    app.add_exception_handler(ObjectMissing, problem(422))
    app.add_exception_handler(StorageUnavailable, problem(503))
    app.add_exception_handler(UnknownApplication, lambda _, e: JSONResponse(
        {"detail": f"Không tìm thấy hồ sơ {e}, hoặc bạn không được xem hồ sơ này."}, status_code=404))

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
            if repo.upsert_user(*key) is None and (email := auth.email(token.strip())):
                repo.set_email(user.sub, email)
            seen[key] = time.monotonic()
        return user

    CurrentUser = Annotated[User, Depends(current_user)]

    def only(*roles: str):
        def check(user: CurrentUser) -> User:
            if user.role not in roles:
                raise HTTPException(403, "Vai trò của bạn không dùng được chức năng này.")
            return user
        return Annotated[User, Depends(check)]

    Officer, Manager, Reviewer = only("officer"), only("manager"), only("officer", "manager", "council")
    Compliance, Admin = only("compliance"), only("admin")
    Asker = only("officer", "manager", "council", "compliance")
    IdemKey = Annotated[Optional[str], Header(alias="Idempotency-Key", max_length=100)]

    def start_run(user: User, kind: str, app_id: Optional[str], question: Optional[str], key: Optional[str]) -> dict:
        try:
            run, created = repo.create_run(user=user.sub, kind=kind, app_id=app_id, question=question, idempotency_key=key,
                                           runs_per_hour=runs_per_hour, daily_token_cap=daily_token_cap)
        except LimitExceeded as e:
            raise HTTPException(429, str(e)) from e
        if created:
            try:
                queue.send(str(run["id"]))
            except Exception:  # worker vẫn tìm thấy việc khi quét DB, chỉ chậm hơn
                log.exception("Không gửi được tin nhắn cho lượt chạy %s", run["id"])
            if app_id:
                repo.log(user, "run" if kind == "underwrite" else "question", app_id)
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
    def me(user: CurrentUser):
        return {"username": user.username, "role": user.role}

    @app.get("/api/board")
    def board(user: Reviewer):
        """Việc cần làm theo vai trò: vài hồ sơ đầu và tổng số của mỗi nhóm."""
        groups = []
        for view in BOARD[user.role]:
            items, total = repo.list_applications(user, view=view, limit=5)
            groups.append({"view": view, "items": items, "total": total})
        return {"groups": groups}

    @app.get("/api/applications")
    def applications(user: Reviewer, q: Annotated[str, Query(max_length=100)] = "", view: View = "all",
                     limit: Annotated[int, Query(ge=1, le=100)] = 50, offset: Annotated[int, Query(ge=0)] = 0):
        items, total = repo.list_applications(user, view=view, search=q.strip(), limit=limit, offset=offset)
        return {"items": items, "total": total}

    @app.post("/api/applications", status_code=201)
    def create(body: ApplicationIn, user: Officer, key: IdemKey = None):
        return {"app_id": repo.create_application(user, body.model_dump(), key)}

    @app.get("/api/applications/{app_id}")
    def application(app_id: AppId, user: Reviewer):
        return repo.view_application(user, app_id.upper())

    @app.patch("/api/applications/{app_id}")
    def update(app_id: AppId, body: ApplicationEdit, user: Officer):
        repo.update_application(user, app_id.upper(), body.model_dump(exclude={"version"}), body.version)
        return repo.view_application(user, app_id.upper())

    @app.post("/api/applications/{app_id}/submit")
    def submit(app_id: AppId, body: VersionIn, user: Officer):
        """Nộp hồ sơ và tự chạy AI. AI không chạy được thì hồ sơ vẫn được nộp để thẩm định tay."""
        repo.submit_application(user, app_id.upper(), body.version)
        try:
            return {"run_id": start_run(user, "underwrite", app_id.upper(), None, None)["run_id"], "ai_error": None}
        except HTTPException as e:
            return {"run_id": None, "ai_error": e.detail}

    @app.post("/api/applications/{app_id}/assign")
    def assign(app_id: AppId, body: AssignIn, user: Reviewer):
        repo.assign(user, app_id.upper(), body.assignee or user.sub)
        return repo.view_application(user, app_id.upper())

    @app.post("/api/applications/{app_id}/decisions", status_code=201)
    def decide(app_id: AppId, body: DecisionIn, user: Reviewer, key: IdemKey = None):
        repo.decide(user, app_id.upper(), decision=body.decision, reason=body.reason, version=body.version, key=key)
        return repo.view_application(user, app_id.upper())

    def require_storage():
        if docs_storage is None:
            raise StorageUnavailable("Chức năng tải chứng từ lên S3 chưa được cấu hình trên máy chủ.")
        return docs_storage

    @app.post("/api/applications/{app_id}/documents/presign")
    def presign_document(app_id: AppId, body: PresignDocIn, user: Officer):
        store = require_storage()
        clean_id = app_id.upper()
        repo.check_can_edit_docs(user, clean_id)
        if body.content_type not in ALLOWED_CONTENT_TYPES:
            raise HTTPException(422, "Chỉ chấp nhận file PDF, JPG, PNG hoặc WebP.")
        up = store.presign_upload(clean_id, body.doc_type, body.content_type)
        return {
            "doc_id": up.doc_id,
            "s3_key": up.s3_key,
            "upload_url": up.upload_url,
            "headers": up.headers,
            "expires_in": up.expires_in,
        }

    @app.post("/api/applications/{app_id}/documents", status_code=201)
    def confirm_document(app_id: AppId, body: ConfirmDocIn, user: Officer):
        store = require_storage()
        clean_id = app_id.upper()
        expected_key = make_s3_key(clean_id, body.doc_type, body.doc_id, body.content_type)
        if body.s3_key != expected_key:
            raise HTTPException(422, "Khóa S3 không khớp với hồ sơ hoặc loại chứng từ.")
        repo.check_can_edit_docs(user, clean_id)
        actual_size = store.verify_object(body.s3_key)
        repo.add_document(
            user,
            clean_id,
            doc_id=body.doc_id,
            doc_type=body.doc_type,
            filename=sanitize_filename(body.filename),
            content_type=body.content_type,
            size_bytes=actual_size,
            sha256=body.sha256,
            s3_key=body.s3_key,
        )
        return repo.view_application(user, clean_id)

    @app.get("/api/applications/{app_id}/documents/{doc_id}/url")
    def document_url(app_id: AppId, doc_id: uuid.UUID, user: Asker):
        store = require_storage()
        clean_id = app_id.upper()
        doc = repo.get_document(user, clean_id, doc_id)
        if doc is None:
            raise HTTPException(404, "Không tìm thấy chứng từ.")
        return {
            "url": store.presign_download(doc["s3_key"], doc["filename"], doc["content_type"]),
            "expires_in": storage_mod.PRESIGN_EXPIRES,
        }

    @app.delete("/api/applications/{app_id}/documents/{doc_id}")
    def delete_document(app_id: AppId, doc_id: uuid.UUID, user: Officer):
        store = require_storage()
        clean_id = app_id.upper()
        s3_key = repo.delete_document(user, clean_id, doc_id)
        if s3_key is None:
            raise HTTPException(404, "Không tìm thấy chứng từ.")
        store.delete_object(s3_key)
        return repo.view_application(user, clean_id)

    @app.post("/api/applications/{app_id}/runs", status_code=202)
    def underwrite(app_id: AppId, user: Reviewer, key: IdemKey = None):
        repo.check_can_run(user, app_id.upper())
        return start_run(user, "underwrite", app_id.upper(), None, key)

    @app.post("/api/questions", status_code=202)
    def ask(body: QuestionIn, user: Asker, key: IdemKey = None):
        # Tool chỉ đọc được đúng một hồ sơ: hồ sơ chỉ định, hoặc mã duy nhất nhắc trong câu hỏi.
        mentioned = {m.upper() for m in _APP_ID.findall(body.question)}
        if len(mentioned | ({body.app_id} if body.app_id else set())) > 1:
            raise HTTPException(422, "Mỗi câu hỏi chỉ được nhắc tới một hồ sơ.")
        app_id = body.app_id or next(iter(mentioned), None)
        if app_id:
            repo.check_visible(user, app_id)
        return start_run(user, "question", app_id, body.question, key)

    @app.get("/api/questions")
    def my_questions(user: Asker):
        return {"items": repo.list_runs(user=user.sub, kind="question")}

    @app.get("/api/runs/{run_id}")
    def run_detail(run_id: uuid.UUID, user: Asker):
        run = repo.get_run(run_id)
        if run is None or (run["kind"] == "question" and run["requested_by"] != user.sub):
            raise HTTPException(404, "Không tìm thấy lượt chạy.")
        if run["app_id"]:
            repo.check_visible(user, run["app_id"])
        return run

    @app.get("/api/users")
    def users(_: Admin):
        return {"items": repo.list_users()}

    @app.get("/api/officers")
    def officers(_: Manager):
        return {"items": [{"sub": u["sub"], "name": u["name"]} for u in repo.list_users("officer")]}

    @app.get("/api/access-log")
    def access_log(_: Compliance, app_id: Annotated[Optional[str], Query(pattern=APP_ID)] = None,
                   action: Annotated[Optional[str], Query(max_length=20)] = None,
                   before: Annotated[Optional[int], Query(ge=1)] = None, limit: Annotated[int, Query(ge=1, le=200)] = 50):
        return {"items": repo.access_log(app_id=app_id and app_id.upper(), action=action or None, before=before, limit=limit)}

    return app
