"""API của FinCo. Chạy: uvicorn finco.web.api:create_app --factory

API không chạy agent: nó tạo dòng trong bảng `runs`, trả 202, và giao diện hỏi lại trạng thái định kỳ
(một lượt thẩm định có thể mất vài phút, dài hơn thời gian chờ của CloudFront).
"""

# Không dùng `from __future__ import annotations`: FastAPI cần annotation thật của các dependency cục bộ.
import asyncio
import hashlib
import hmac
import logging
import os
import re
import time
import uuid
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path as FsPath
from typing import Annotated, Any, Literal, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from finco.rag.loader import load_all_policies
from finco.types import Document

from finco.web import auth as auth_mod
from finco.web import documents as documents_mod
from finco.web import queue as queue_mod
from finco.web import workflow
from finco.web.auth import AuthError, NoRole, User
from finco.web.repo import BOARD, VIEWS, LimitExceeded, Repo, UnknownApplication, make_pool

log = logging.getLogger("finco.api")
_APP_ID = re.compile(r"\bAPP-\d+\b", re.IGNORECASE)
UPLOAD_SECONDS = 120
_SEEN_TTL = 300  # giây giữa hai lần cập nhật last_seen_at của cùng người dùng


class QuestionIn(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]
    app_id: Annotated[Optional[str], Field(pattern=r"^APP-\d+$")] = None
    thread_id: Optional[uuid.UUID] = None


def _no_nul(text: str) -> str:
    if "\x00" in text:  # PostgreSQL không lưu được ký tự này
        raise ValueError("nội dung chứa ký tự không hợp lệ")
    return text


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


APP_ID = r"^(?i:APP)-\d{1,9}$"
AppId = Annotated[str, Path(pattern=APP_ID)]
PolicyId = Annotated[str, Path(pattern=r"^(?i:CP)-\d{1,4}$")]
PolicyVer = Annotated[str, Path(pattern=r"^(?i:v)\d{1,3}$")]
View = Literal[tuple(VIEWS)]

_POLICIES_DIR = FsPath(__file__).resolve().parents[3] / "data" / "policies"


@lru_cache(maxsize=1)
def _load_policies() -> tuple[Document, ...]:
    docs = load_all_policies(_POLICIES_DIR)
    # Sắp xếp theo mã CP tăng dần, phiên bản mới hơn đứng trước (v2 trước v1).
    def _sort_key(d: Document) -> tuple[int, str, int]:
        num = int(d.doc_id.split("-")[1]) if "-" in d.doc_id and d.doc_id.split("-")[1].isdigit() else 999
        ver = int(d.version.lstrip("vV")) if d.version.lstrip("vV").isdigit() else 0
        return (num, d.doc_id, -ver)

    return tuple(sorted(docs, key=_sort_key))


def _policy_summary(d: Document) -> dict[str, Any]:
    return {
        "doc_id": d.doc_id,
        "version": d.version,
        "title": d.title,
        "effective_date": d.effective_date,
        "expiry_date": d.expiry_date,
        "owner": d.owner,
        "status": d.status or "active",
        "supersedes": d.supersedes,
    }


def create_app(repo: Optional[Repo] = None, queue: Any = None, auth: Any = None, documents: Any = None) -> FastAPI:
    pool = None if repo else make_pool()
    repo = repo or Repo(pool)
    queue = queue or queue_mod.from_env()
    auth = auth or auth_mod.from_env()
    documents = documents or documents_mod.from_env()
    uploads = asyncio.Semaphore(4)  # mỗi tệp nằm trọn trong RAM lúc tải: chặn số tệp nhận cùng lúc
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

    def start_run(user: User, kind: str, app_id: Optional[str], question: Optional[str], key: Optional[str],
                  thread_id: Optional[uuid.UUID] = None) -> dict:
        try:
            run, created = repo.create_run(user=user.sub, kind=kind, app_id=app_id, question=question, idempotency_key=key,
                                           runs_per_hour=runs_per_hour, daily_token_cap=daily_token_cap, thread_id=thread_id)
        except LimitExceeded as e:
            raise HTTPException(429, str(e)) from e
        if created:
            try:
                queue.send(str(run["id"]))
            except Exception:  # worker vẫn tìm thấy việc khi quét DB, chỉ chậm hơn
                log.exception("Không gửi được tin nhắn cho lượt chạy %s", run["id"])
            if app_id:
                repo.log(user, "run" if kind == "underwrite" else "question", app_id)
        out: dict[str, Any] = {"run_id": run["id"], "status": run["status"], "created": created}
        if run.get("thread_id") is not None:
            out["thread_id"] = run["thread_id"]
        return out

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
        extra = repo.get_profile(user.sub) if hasattr(repo, "get_profile") else {}
        return {"sub": user.sub, "username": user.username, "role": user.role, **extra}

    @app.get("/api/board")
    def board(user: Reviewer):
        """Việc cần làm theo vai trò kèm thống kê tổng quan."""
        groups = []
        for view in BOARD[user.role]:
            items, total = repo.list_applications(user, view=view, limit=6)
            groups.append({"view": view, "items": items, "total": total})
        return {"groups": groups, "stats": repo.board_stats(user)}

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

    @app.put("/api/applications/{app_id}/documents/{code}")
    async def upload(app_id: AppId, code: DocCode, request: Request, user: Officer):
        """Thân yêu cầu là nội dung tệp. Loại tệp nhận ra từ nội dung, không tin tên hay Content-Type."""
        app_id = app_id.upper()
        if documents is None:
            raise HTTPException(503, "Kho chứng từ chưa được cấu hình. Hãy báo quản trị viên.")
        await run_in_threadpool(repo.check_can_upload, user, app_id)
        async with uploads:
            body = bytearray()
            try:
                async with asyncio.timeout(UPLOAD_SECONDS):
                    async for chunk in request.stream():
                        body += chunk
                        if len(body) > documents_mod.MAX_BYTES:
                            raise HTTPException(413, "Tệp lớn hơn 10 MB. Hãy giảm dung lượng rồi tải lại.")
            except TimeoutError as e:
                raise HTTPException(408, "Mạng quá chậm nên tải tệp chưa xong. Hãy thử lại.") from e
            data = bytes(body)
            kind = documents_mod.sniff(data)
            if kind is None:
                raise HTTPException(415, "Chỉ nhận tệp PDF, JPG hoặc PNG.")
            doc_id = uuid.uuid4()
            key = f"applications/{app_id}/{doc_id}.{kind[1]}"
            try:
                await run_in_threadpool(documents.put, key, data, kind[0])
            except Exception as e:
                log.exception("Không lưu được chứng từ của %s", app_id)
                raise HTTPException(503, "Chưa lưu được tệp. Hãy thử lại sau ít phút.") from e
        await run_in_threadpool(lambda: repo.add_document(user, app_id, code, doc_id=doc_id, key=key, content_type=kind[0],
                                                          size=len(data), sha256=hashlib.sha256(data).hexdigest()))
        return {"id": doc_id}

    @app.delete("/api/applications/{app_id}/documents/{code}")
    def remove_document(app_id: AppId, code: DocCode, user: Officer):
        repo.remove_document(user, app_id.upper(), code)
        return {"removed": code}

    @app.get("/api/applications/{app_id}/documents/{code}")
    def open_document(app_id: AppId, code: DocCode, user: Reviewer):
        """Đường dẫn xem tệp, hết hạn sau vài phút."""
        key = repo.open_document(user, app_id.upper(), code)
        if key is None or documents is None:
            raise HTTPException(404, "Chứng từ này chưa có tệp.")
        return {"url": documents.url(key)}

    @app.post("/api/applications/{app_id}/assign")
    def assign(app_id: AppId, body: AssignIn, user: Reviewer):
        repo.assign(user, app_id.upper(), body.assignee or user.sub)
        return repo.view_application(user, app_id.upper())

    @app.post("/api/applications/{app_id}/decisions", status_code=201)
    def decide(app_id: AppId, body: DecisionIn, user: Reviewer, key: IdemKey = None):
        repo.decide(user, app_id.upper(), decision=body.decision, reason=body.reason, version=body.version, key=key)
        return repo.view_application(user, app_id.upper())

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
        return start_run(user, "question", app_id, body.question, key, thread_id=body.thread_id)

    @app.get("/api/questions")
    def my_questions(user: Asker):
        return {"items": repo.list_runs(user=user.sub, kind="question")}

    @app.get("/api/chat/threads")
    def chat_threads(user: Asker):
        return {"items": repo.list_threads(user.sub)}

    @app.get("/api/chat/threads/{thread_id}")
    def chat_thread(thread_id: uuid.UUID, user: Asker):
        messages = repo.get_thread(user.sub, thread_id)
        if not messages:
            raise HTTPException(404, "Không tìm thấy cuộc trò chuyện.")
        return {"thread_id": thread_id, "messages": messages}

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

    @app.get("/api/policies")
    def policies(_: CurrentUser, q: Annotated[str, Query(max_length=100)] = "",
                 status: Literal["all", "active", "superseded"] = "all"):
        needle = q.strip().lower()
        items = []
        for doc in _load_policies():
            doc_status = doc.status or "active"
            if status != "all" and doc_status != status:
                continue
            if needle and needle not in f"{doc.doc_id} {doc.version} {doc.title} {doc.owner} {doc.body}".lower():
                continue
            items.append(_policy_summary(doc))
        return {"items": items, "total": len(items)}

    @app.get("/api/policies/{doc_id}/{version}")
    def policy_detail(doc_id: PolicyId, version: PolicyVer, _: CurrentUser):
        want_id, want_ver = doc_id.upper(), version.lower()
        for doc in _load_policies():
            if doc.doc_id.upper() == want_id and doc.version.lower() == want_ver:
                return {**_policy_summary(doc), "body": doc.body}
        raise HTTPException(404, f"Không tìm thấy chính sách {want_id} {want_ver}.")

    return app
