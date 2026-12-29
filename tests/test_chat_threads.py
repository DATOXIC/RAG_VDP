"""Test luồng chat đa lượt (thread_id, privacy giữa user, và nạp history vào Agent).

Chạy từ thư mục gốc repo:
    py -3.13 -m pytest -v tests/test_chat_threads.py
"""

from __future__ import annotations

import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from finco.web import workflow  # noqa: E402
from finco.web.api import create_app  # noqa: E402
from finco.web.auth import CognitoAuth  # noqa: E402

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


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


class _ChatRepo:
    def __init__(self):
        self.runs: list[dict[str, Any]] = []

    def upsert_user(self, sub: str, username: str, role: str) -> str:
        return f"{username}@example.com"

    def set_email(self, sub: str, email: str) -> None:
        return None

    def create_run(self, *, user: str, kind: str, app_id: Optional[str], question: Optional[str],
                   idempotency_key: Optional[str], runs_per_hour: int, daily_token_cap: int,
                   thread_id: Optional[uuid.UUID] = None) -> tuple[dict, bool]:
        if thread_id is not None:
            if any(r["thread_id"] == thread_id and r["requested_by"] != user for r in self.runs):
                raise workflow.Denied("Bạn không có quyền truy cập cuộc trò chuyện này.")
        rid = uuid.uuid4()
        tid = (thread_id or rid) if kind == "question" else None
        row = {
            "id": rid, "kind": kind, "app_id": app_id, "question": question, "requested_by": user,
            "thread_id": tid, "status": "queued", "attempt": 0, "answer": None, "error_code": None,
            "created_at": datetime.now(timezone.utc).isoformat(), "started_at": None, "finished_at": None,
            "steps": [], "recommendation": None,
        }
        self.runs.append(row)
        return row, True

    def list_threads(self, user: str, limit: int = 30) -> list[dict]:
        grouped: dict[uuid.UUID, list[dict]] = {}
        for r in self.runs:
            if r["kind"] == "question" and r["requested_by"] == user:
                grouped.setdefault(r["thread_id"] or r["id"], []).append(r)
        return [
            {
                "thread_id": tid,
                "title": items[0]["question"],
                "last_at": items[-1]["created_at"],
                "turns": len(items),
                "active": any(x["status"] in ("queued", "running") for x in items),
            }
            for tid, items in grouped.items()
        ][:limit]

    def get_thread(self, user: str, thread_id: uuid.UUID, limit: int = 50) -> list[dict]:
        return [
            r for r in self.runs
            if r["kind"] == "question" and r["requested_by"] == user and (r["thread_id"] or r["id"]) == thread_id
        ][:limit]


class _DummyQueue:
    def send(self, run_id: str, delay: float = 0) -> None:
        return None


def test_multi_turn_chat_threads_and_privacy():
    repo = _ChatRepo()
    with TestClient(create_app(repo, _DummyQueue(), AUTH)) as client:
        # Lượt 1: tạo cuộc trò chuyện mới
        r1 = client.post("/api/questions", headers=_headers("u1"), json={"question": "DTI tối đa hiện nay là bao nhiêu?"})
        assert r1.status_code == 202
        tid = r1.json()["thread_id"]
        assert tid is not None

        # Lượt 2: hỏi nối tiếp trong cùng thread_id
        r2 = client.post("/api/questions", headers=_headers("u1"), json={"question": "Còn bản v1 thì sao?", "thread_id": tid})
        assert r2.status_code == 202
        assert r2.json()["thread_id"] == tid

        # Danh sách thread gom 2 lượt vào 1 cuộc trò chuyện
        threads = client.get("/api/chat/threads", headers=_headers("u1")).json()["items"]
        assert len(threads) == 1
        assert threads[0]["turns"] == 2
        assert threads[0]["title"] == "DTI tối đa hiện nay là bao nhiêu?"

        # Đọc chi tiết thread trả đúng 2 lượt theo thứ tự
        detail = client.get(f"/api/chat/threads/{tid}", headers=_headers("u1")).json()
        assert len(detail["messages"]) == 2
        assert detail["messages"][1]["question"] == "Còn bản v1 thì sao?"

        # Người dùng khác (u2) không được đọc (404) và không được nối vào (403) thread của u1
        assert client.get(f"/api/chat/threads/{tid}", headers=_headers("u2")).status_code == 404
        assert client.post("/api/questions", headers=_headers("u2"),
                           json={"question": "Hỏi ké", "thread_id": tid}).status_code == 403


def test_policies_list_filter_and_detail():
    repo = _ChatRepo()
    with TestClient(create_app(repo, _DummyQueue(), AUTH)) as client:
        # Chưa đăng nhập -> 401
        assert client.get("/api/policies").status_code == 401

        # Danh sách đầy đủ (18 văn bản CP-01..CP-17, gồm cả v1 và v2 của CP-01)
        all_res = client.get("/api/policies", headers=_headers("u1"))
        assert all_res.status_code == 200
        body = all_res.json()
        assert body["total"] == 18
        assert body["items"][0]["doc_id"] == "CP-01" and body["items"][0]["version"] == "v2"
        assert "body" not in body["items"][0]

        # Lọc theo trạng thái superseded và tìm kiếm
        sup = client.get("/api/policies?status=superseded", headers=_headers("u1")).json()
        assert sup["total"] == 1 and sup["items"][0]["doc_id"] == "CP-01" and sup["items"][0]["version"] == "v1"

        found = client.get("/api/policies?q=lãi suất", headers=_headers("u1", role="admin")).json()
        assert found["total"] >= 1

        # Đọc toàn văn 1 chính sách
        detail = client.get("/api/policies/cp-01/v2", headers=_headers("u1"))
        assert detail.status_code == 200
        assert "45%" in detail.json()["body"]

        # Sai định dạng -> 422, không tồn tại -> 404
        assert client.get("/api/policies/BAD/v1", headers=_headers("u1")).status_code == 422
        assert client.get("/api/policies/CP-99/v1", headers=_headers("u1")).status_code == 404
