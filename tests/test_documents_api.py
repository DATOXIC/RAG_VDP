"""Unit và API test cho chức năng upload/xem/xóa chứng từ S3 (Presigned URL).

Chạy từ thư mục gốc repo:
    py -3.13 -m pytest -q tests/test_documents_api.py
"""

from __future__ import annotations

import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from finco.web import workflow  # noqa: E402
from finco.web.api import create_app  # noqa: E402
from finco.web.auth import CognitoAuth, User  # noqa: E402
from finco.web.repo import UnknownApplication  # noqa: E402
from finco.web.storage import ObjectMissing, PresignedUpload, make_s3_key, sanitize_filename  # noqa: E402

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
SHA = "a" * 64


class _Keys:
    def get_signing_key_from_jwt(self, token):
        return type("K", (), {"key": KEY.public_key()})


AUTH = CognitoAuth("ap-south-1", "pool", "client", "https://login.example", keys=_Keys())


def _headers(sub: str = "u1", role: str = "officer") -> dict[str, str]:
    tok = jwt.encode(
        {
            "sub": sub,
            "username": sub,
            "iss": AUTH.issuer,
            "client_id": "client",
            "token_use": "access",
            "exp": time.time() + 600,
            "cognito:groups": [role],
        },
        KEY,
        algorithm="RS256",
    )
    return {"Authorization": f"Bearer {tok}"}


class _FakeStorage:
    def __init__(self):
        self.objects: dict[str, int] = {}

    def presign_upload(self, app_id: str, doc_type: str, content_type: str) -> PresignedUpload:
        doc_id = uuid.uuid4()
        key = make_s3_key(app_id, doc_type, doc_id, content_type)
        return PresignedUpload(doc_id, key, f"https://s3.example/{key}?sig=put", {"Content-Type": content_type}, 300)

    def verify_object(self, s3_key: str) -> int:
        if s3_key not in self.objects:
            raise ObjectMissing("Chưa tìm thấy file trên S3.")
        return self.objects[s3_key]

    def presign_download(self, s3_key: str, filename: str, content_type: str) -> str:
        return f"https://s3.example/{s3_key}?sig=get&name={sanitize_filename(filename)}"

    def delete_object(self, s3_key: str) -> None:
        self.objects.pop(s3_key, None)


class _FakeRepo:
    def __init__(self):
        self.apps: dict[str, dict[str, Any]] = {
            "APP-1001": {
                "app_id": "APP-1001", "applicant_name": "Nguyễn A", "age": 30, "product": "FinCo Easy",
                "amount": 100_000_000, "term_months": 24, "income_type": "salary", "monthly_income": 25_000_000,
                "supplementary_income": 0, "existing_debt_monthly": 0, "is_employee": False, "overdue_30d_12m": False,
                "docs_submitted": ["CCCD"], "submitted_date": "2025-05-01", "note": "", "status": "draft",
                "assigned_to": "u1", "version": 1, "submitted_at": "2025-05-01T00:00:00Z",
            },
            "APP-1002": {
                "app_id": "APP-1002", "applicant_name": "Trần B", "age": 32, "product": "FinCo Easy",
                "amount": 100_000_000, "term_months": 24, "income_type": "salary", "monthly_income": 25_000_000,
                "supplementary_income": 0, "existing_debt_monthly": 0, "is_employee": False, "overdue_30d_12m": False,
                "docs_submitted": ["CCCD"], "submitted_date": "2025-05-01", "note": "", "status": "officer_review",
                "assigned_to": "u1", "version": 1, "submitted_at": "2025-05-01T00:00:00Z",
            },
        }
        self.docs: dict[uuid.UUID, dict[str, Any]] = {}
        self.logs: list[tuple[str, str, str]] = []

    def upsert_user(self, sub: str, username: str, role: str) -> str:
        return f"{username}@example.com"

    def set_email(self, sub: str, email: str) -> None:
        return None

    def check_can_edit_docs(self, user: User, app_id: str) -> None:
        app = self.apps.get(app_id)
        if not app:
            raise UnknownApplication(app_id)
        if user.role != "officer" or app["assigned_to"] != user.sub:
            raise workflow.Denied("Chỉ chuyên viên phụ trách mới được tải hoặc xóa chứng từ.")
        if app["status"] not in ("draft", "need_info"):
            raise workflow.Conflict("Chỉ tải hoặc xóa chứng từ khi hồ sơ đang nháp hoặc cần bổ sung.")

    def add_document(self, user: User, app_id: str, **kw) -> dict:
        self.check_can_edit_docs(user, app_id)
        row = {**kw, "app_id": app_id, "uploaded_by_name": user.username, "uploaded_at": datetime.now(timezone.utc).isoformat()}
        self.docs[kw["doc_id"]] = row
        app = self.apps[app_id]
        if kw["doc_type"] not in app["docs_submitted"]:
            app["docs_submitted"].append(kw["doc_type"])
            app["version"] += 1
        self.logs.append((user.sub, "upload_doc", app_id))
        return row

    def get_document(self, user: User, app_id: str, doc_id: uuid.UUID) -> Optional[dict]:
        if app_id not in self.apps:
            raise UnknownApplication(app_id)
        doc = self.docs.get(doc_id)
        if doc and doc["app_id"] == app_id:
            self.logs.append((user.sub, "view_doc", app_id))
            return doc
        return None

    def delete_document(self, user: User, app_id: str, doc_id: uuid.UUID) -> Optional[str]:
        self.check_can_edit_docs(user, app_id)
        doc = self.docs.get(doc_id)
        if not doc or doc["app_id"] != app_id:
            return None
        del self.docs[doc_id]
        if not any(d["app_id"] == app_id and d["doc_type"] == doc["doc_type"] for d in self.docs.values()):
            self.apps[app_id]["docs_submitted"] = [x for x in self.apps[app_id]["docs_submitted"] if x != doc["doc_type"]]
        self.logs.append((user.sub, "delete_doc", app_id))
        return doc["s3_key"]

    def view_application(self, user: User, app_id: str) -> dict:
        app = self.apps[app_id]
        docs = [d for d in self.docs.values() if d["app_id"] == app_id]
        return {**app, "documents": docs}


class _DummyQueue:
    def send(self, run_id: str, delay: float = 0) -> None:
        return None


def test_storage_helpers_sanitize_and_validate():
    assert sanitize_filename("../../etc/passwd\r\n.pdf") == "passwd_.pdf"
    assert sanitize_filename("   ") == "document"
    uid = uuid.uuid4()
    assert make_s3_key("APP-1001", "HDLD", uid, "application/pdf") == f"docs/APP-1001/HDLD/{uid}.pdf"
    with pytest.raises(ValueError):
        make_s3_key("APP-1001", "HDLD", uid, "application/x-msdownload")


def test_presign_confirm_view_and_delete_flow():
    repo, store = _FakeRepo(), _FakeStorage()
    with TestClient(create_app(repo, _DummyQueue(), AUTH, storage=store)) as client:
        # 1. Presign upload thành công cho hồ sơ nháp
        pre = client.post(
            "/api/applications/APP-1001/documents/presign",
            headers=_headers(),
            json={"doc_type": "HDLD", "filename": "hop_dong.pdf", "content_type": "application/pdf", "size_bytes": 1024, "sha256": SHA},
        )
        assert pre.status_code == 200
        body = pre.json()
        assert body["s3_key"].startswith("docs/APP-1001/HDLD/")

        # 2. Chưa PUT lên S3 mà gọi confirm -> 422 ObjectMissing
        missing = client.post(
            "/api/applications/APP-1001/documents",
            headers=_headers(),
            json={**body, "doc_type": "HDLD", "filename": "hop_dong.pdf", "content_type": "application/pdf", "size_bytes": 1024, "sha256": SHA},
        )
        assert missing.status_code == 422

        # 3. Giả lập trình duyệt đã PUT file lên S3 -> confirm thành công -> tự thêm HDLD vào docs_submitted
        store.objects[body["s3_key"]] = 1024
        ok = client.post(
            "/api/applications/APP-1001/documents",
            headers=_headers(),
            json={"doc_id": body["doc_id"], "s3_key": body["s3_key"], "doc_type": "HDLD",
                  "filename": "hop_dong.pdf", "content_type": "application/pdf", "size_bytes": 1024, "sha256": SHA},
        )
        assert ok.status_code == 201
        assert "HDLD" in ok.json()["docs_submitted"]
        assert len(ok.json()["documents"]) == 1

        # 4. Cố tình tráo s3_key sang hồ sơ khác -> 422
        tamper = client.post(
            "/api/applications/APP-1001/documents",
            headers=_headers(),
            json={"doc_id": body["doc_id"], "s3_key": "docs/APP-9999/HDLD/other.pdf", "doc_type": "HDLD",
                  "filename": "hop_dong.pdf", "content_type": "application/pdf", "size_bytes": 1024, "sha256": SHA},
        )
        assert tamper.status_code == 422

        # 5. Trưởng phòng và Tuân thủ đều xin được presigned URL để xem chứng từ
        for role in ("manager", "compliance"):
            url_res = client.get(f"/api/applications/APP-1001/documents/{body['doc_id']}/url", headers=_headers(sub=f"u-{role}", role=role))
            assert url_res.status_code == 200 and "sig=get" in url_res.json()["url"]

        # 6. Xóa chứng từ -> xóa khỏi S3 và gỡ HDLD khỏi docs_submitted
        deleted = client.delete(f"/api/applications/APP-1001/documents/{body['doc_id']}", headers=_headers())
        assert deleted.status_code == 200
        assert "HDLD" not in deleted.json()["docs_submitted"]
        assert body["s3_key"] not in store.objects


def test_document_upload_guards_and_unconfigured_storage():
    repo, store = _FakeRepo(), _FakeStorage()
    with TestClient(create_app(repo, _DummyQueue(), AUTH, storage=store)) as client:
        # Hồ sơ đã nộp (officer_review) -> không cho tải thêm (409)
        r_conflict = client.post(
            "/api/applications/APP-1002/documents/presign",
            headers=_headers(),
            json={"doc_type": "HDLD", "filename": "a.pdf", "content_type": "application/pdf", "size_bytes": 500, "sha256": SHA},
        )
        assert r_conflict.status_code == 409

        # Vai trò khác officer -> 403
        r_role = client.post(
            "/api/applications/APP-1001/documents/presign",
            headers=_headers(sub="m1", role="manager"),
            json={"doc_type": "HDLD", "filename": "a.pdf", "content_type": "application/pdf", "size_bytes": 500, "sha256": SHA},
        )
        assert r_role.status_code == 403

        # File vượt 10 MB hoặc sai định dạng -> 422
        assert client.post(
            "/api/applications/APP-1001/documents/presign",
            headers=_headers(),
            json={"doc_type": "HDLD", "filename": "big.pdf", "content_type": "application/pdf", "size_bytes": 11 * 1024 * 1024, "sha256": SHA},
        ).status_code == 422
        assert client.post(
            "/api/applications/APP-1001/documents/presign",
            headers=_headers(),
            json={"doc_type": "HDLD", "filename": "virus.exe", "content_type": "application/x-msdownload", "size_bytes": 100, "sha256": SHA},
        ).status_code == 422

    # Khi chưa cấu hình DOCS_BUCKET -> trả 503 rõ ràng
    with TestClient(create_app(repo, _DummyQueue(), AUTH, storage=None)) as client:
        assert client.post(
            "/api/applications/APP-1001/documents/presign",
            headers=_headers(),
            json={"doc_type": "HDLD", "filename": "a.pdf", "content_type": "application/pdf", "size_bytes": 500, "sha256": SHA},
        ).status_code == 503
