"""Test luồng API mới (rules.py cross-check, POST /decisions, access_log) không cần PostgreSQL.

Chạy từ thư mục gốc repo:
    py -3.13 -m pytest -q tests/test_workflow_api.py
"""

from __future__ import annotations

import json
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

from finco.web.api import create_app  # noqa: E402
from finco.web.auth import CognitoAuth  # noqa: E402
from finco.web.repo import DecisionConflict, UnknownApplication  # noqa: E402

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class _Keys:
    def get_signing_key_from_jwt(self, token):
        return type("K", (), {"key": KEY.public_key()})


AUTH = CognitoAuth("ap-south-1", "pool", "client", "https://login.example", keys=_Keys())


def _headers(sub: str = "u1", role: str = "officer", extra: Optional[dict[str, str]] = None) -> dict[str, str]:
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
    return {"Authorization": f"Bearer {tok}", **(extra or {})}


class _MemoryRepo:
    """Repo giả lập trong bộ nhớ để test logic API mà không phụ thuộc Postgres."""

    def __init__(self):
        raw = json.loads((ROOT / "data" / "applications.json").read_text(encoding="utf-8"))
        self.apps: dict[str, dict[str, Any]] = {
            a["app_id"]: {**a, "status": "pending_officer", "assigned_to": None} for a in raw
        }
        self.users: dict[str, dict[str, str]] = {}
        self.runs: dict[uuid.UUID, dict[str, Any]] = {}
        self.recs: dict[str, dict[str, Any]] = {}
        self.decisions: list[dict[str, Any]] = []
        self.logs: list[dict[str, Any]] = []

    def ping(self) -> None:
        return None

    def upsert_user(self, sub: str, username: str, role: str) -> None:
        self.users[sub] = {"sub": sub, "username": username, "role": role}

    def list_applications(self, search: str = "", limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
        items = [a for a in self.apps.values() if search.lower() in a["app_id"].lower() or search.lower() in a["applicant_name"].lower()]
        return items[offset : offset + limit], len(items)

    def get_application(self, app_id: str) -> Optional[dict]:
        row = self.apps.get(app_id)
        return dict(row) if row else None

    def list_runs(self, *, app_id: Optional[str] = None, user: Optional[str] = None, kind: str, limit: int = 20) -> list[dict]:
        out = [r for r in self.runs.values() if r["kind"] == kind and (app_id is None or r["app_id"] == app_id) and (user is None or r["requested_by"] == user)]
        return out[:limit]

    def get_run(self, run_id: uuid.UUID) -> Optional[dict]:
        r = self.runs.get(run_id)
        return dict(r) if r else None

    def latest_recommendation(self, app_id: str) -> Optional[dict]:
        return self.recs.get(app_id)

    def list_decisions(self, app_id: str, limit: int = 50) -> list[dict]:
        return [d for d in reversed(self.decisions) if d["app_id"] == app_id][:limit]

    def create_decision(self, **kw) -> tuple[dict, bool]:
        app_id = kw["app_id"]
        if app_id not in self.apps:
            raise UnknownApplication(app_id)
        key = kw.get("idempotency_key")
        if key:
            for d in self.decisions:
                if d["decided_by"] == kw["decided_by"] and d["idempotency_key"] == key:
                    return {**d, "application_status": self.apps[app_id]["status"]}, False
        if kw["decision"] == "approve":
            past = self.list_decisions(app_id, limit=1)
            if past and past[0]["decision"] == "escalate" and past[0]["decided_by"] == kw["decided_by"]:
                raise DecisionConflict("Người đã chuyển hồ sơ lên cấp trên không được tự duyệt ở cấp trên.")
        next_status = {
            "approve": "approved",
            "reject": "rejected",
            "need_info": "need_info",
            "escalate": "pending_council" if (kw["required_approver"] == "council" or kw["actor_role"] == "manager") else "pending_manager",
        }[kw["decision"]]
        row = {
            "id": uuid.uuid4(),
            "app_id": app_id,
            "run_id": kw.get("run_id"),
            "decided_by": kw["decided_by"],
            "decided_by_username": self.users.get(kw["decided_by"], {}).get("username", kw["decided_by"]),
            "actor_role": kw["actor_role"],
            "decision": kw["decision"],
            "reason_codes": kw["reason_codes"],
            "reason": kw["reason"],
            "rule_decision": kw["rule_decision"],
            "rule_codes": kw["rule_codes"],
            "ai_decision": kw["ai_decision"],
            "overrode_ai": kw["overrode_ai"],
            "idempotency_key": key,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "application_status": next_status,
        }
        self.decisions.append(row)
        self.apps[app_id]["status"] = next_status
        self.log_access(actor_sub=kw["decided_by"], actor_role=kw["actor_role"], action="create_decision",
                        app_id=app_id, detail={"decision_id": str(row["id"]), "decision": kw["decision"]})
        return row, True

    def log_access(self, *, actor_sub: str, actor_role: str, action: str, app_id: Optional[str] = None, detail: Optional[dict] = None) -> None:
        self.logs.append({
            "id": len(self.logs) + 1,
            "actor_sub": actor_sub,
            "actor_username": self.users.get(actor_sub, {}).get("username", actor_sub),
            "actor_role": actor_role,
            "action": action,
            "app_id": app_id,
            "detail": detail or {},
            "created_at": datetime.now(timezone.utc).isoformat(),
        })

    def list_access_log(self, *, app_id: Optional[str] = None, limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
        items = [x for x in reversed(self.logs) if app_id is None or x["app_id"] == app_id]
        return items[offset : offset + limit], len(items)


class _DummyQueue:
    def send(self, run_id: str, delay: float = 0) -> None:
        return None


@pytest.fixture
def env():
    repo = _MemoryRepo()
    with TestClient(create_app(repo, _DummyQueue(), AUTH)) as client:
        yield client, repo


def test_application_and_run_include_rule_check_and_cross_check(env):
    client, repo = env
    # Giả lập lỗi APP-008: AI (Qwen) duyệt nhầm khách 59 tuổi vượt trần 58
    run_id = uuid.uuid4()
    rec = {"run_id": run_id, "decision": "approve", "reason_codes": ["APPROVED"], "decided_at": "2026-12-29T00:00:00Z"}
    repo.recs["APP-008"] = rec
    repo.runs[run_id] = {
        "id": run_id, "kind": "underwrite", "app_id": "APP-008", "requested_by": "u1",
        "status": "succeeded", "attempt": 1, "steps": [], "recommendation": rec,
    }

    detail = client.get("/api/applications/APP-008", headers=_headers()).json()
    assert detail["rule_check"]["decision"] == "reject"
    assert detail["rule_check"]["reason_codes"] == ["AGE"]
    assert detail["cross_check"]["status"] == "decision_mismatch"

    run_body = client.get(f"/api/runs/{run_id}", headers=_headers()).json()
    assert run_body["rule_check"]["decision"] == "reject"
    assert run_body["cross_check"]["status"] == "decision_mismatch"


def test_code_mismatch_detected_for_employee_application(env):
    client, repo = env
    # Regression APP-018: AI ghi ESCALATE_COUNCIL thay vì ESCALATE_EMPLOYEE
    repo.recs["APP-018"] = {"run_id": uuid.uuid4(), "decision": "escalate", "reason_codes": ["ESCALATE_COUNCIL"], "decided_at": "2026-12-29T00:00:00Z"}
    detail = client.get("/api/applications/APP-018", headers=_headers()).json()
    assert detail["rule_check"]["reason_codes"] == ["ESCALATE_EMPLOYEE"]
    assert detail["cross_check"]["status"] == "code_mismatch"


def test_human_decision_hard_guards_and_override_reason(env):
    client, repo = env
    # 1. Không cấp nào được duyệt hồ sơ vượt trần DTI (APP-003) -> 400
    for role in ("officer", "manager", "council"):
        r = client.post("/api/applications/APP-003/decisions", headers=_headers(sub=f"u-{role}", role=role),
                        json={"decision": "approve", "reason_codes": ["APPROVED"], "reason": "Cố tình duyệt"})
        assert r.status_code == 400

    # 2. Chuyên viên duyệt hồ sơ đủ điều kiện nhưng chọn từ chối (khác luật) mà KHÔNG nhập lý do -> 422
    no_reason = client.post("/api/applications/APP-001/decisions", headers=_headers(),
                            json={"decision": "reject", "reason_codes": ["OVERDUE"], "reason": ""})
    assert no_reason.status_code == 422

    # 3. Nhập đủ lý do -> cho phép từ chối theo hướng chặt hơn -> 201
    with_reason = client.post("/api/applications/APP-001/decisions", headers=_headers(),
                              json={"decision": "reject", "reason_codes": ["OVERDUE"], "reason": "Phát hiện chứng từ sao kê không khớp"})
    assert with_reason.status_code == 201
    assert with_reason.json()["decision"]["application_status"] == "rejected"


def test_escalation_authority_and_no_self_approval(env):
    client, _ = env
    # APP-011 (350 triệu): officer bị chặn 403 nếu cố duyệt
    assert client.post("/api/applications/APP-011/decisions", headers=_headers(),
                       json={"decision": "approve", "reason_codes": ["APPROVED"]}).status_code == 403

    # Officer chuyển lên manager -> 201 + idempotent replay -> 200
    h1 = _headers(sub="u1", role="officer", extra={"Idempotency-Key": "k-esc"})
    r1 = client.post("/api/applications/APP-011/decisions", headers=h1,
                     json={"decision": "escalate", "reason_codes": ["ESCALATE_MANAGER"], "reason": "Vượt 200 triệu"})
    assert r1.status_code == 201 and r1.json()["decision"]["application_status"] == "pending_manager"
    r2 = client.post("/api/applications/APP-011/decisions", headers=h1,
                     json={"decision": "escalate", "reason_codes": ["ESCALATE_MANAGER"], "reason": "Vượt 200 triệu"})
    assert r2.status_code == 200 and not r2.json()["created"]

    # Cùng người u1 không được tự duyệt ở cấp manager -> 409
    self_app = client.post("/api/applications/APP-011/decisions", headers=_headers(sub="u1", role="manager"),
                           json={"decision": "approve", "reason_codes": ["APPROVED"], "reason": "Tự duyệt"})
    assert self_app.status_code == 409

    # Manager khác duyệt thành công -> 201
    ok = client.post("/api/applications/APP-011/decisions", headers=_headers(sub="mgr1", role="manager"),
                     json={"decision": "approve", "reason_codes": ["APPROVED"], "reason": "Đủ điều kiện theo CP-04"})
    assert ok.status_code == 201 and ok.json()["decision"]["application_status"] == "approved"


def test_access_log_only_for_compliance(env):
    client, _ = env
    assert client.get("/api/applications/APP-014", headers=_headers(sub="u1", role="officer")).status_code == 200

    # officer / manager / admin không được đọc access-log
    for role in ("officer", "manager", "council", "admin"):
        assert client.get("/api/access-log", headers=_headers(sub=f"x-{role}", role=role)).status_code == 403

    # compliance không được xem trực tiếp /api/applications hay ra quyết định, nhưng đọc được /api/access-log
    assert client.get("/api/applications", headers=_headers(sub="comp1", role="compliance")).status_code == 403
    logs = client.get("/api/access-log?app_id=app-014", headers=_headers(sub="comp1", role="compliance"))
    assert logs.status_code == 200
    body = logs.json()
    assert body["total"] == 1
    assert body["items"][0]["action"] == "view_application"
    assert body["items"][0]["app_id"] == "APP-014"
