import time
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from conftest import new_run
from finco.types import Usage
from finco.web.api import create_app
from finco.web.auth import CognitoAuth, from_env

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class Keys:
    def get_signing_key_from_jwt(self, token):
        return type("K", (), {"key": KEY.public_key()})


AUTH = CognitoAuth("ap-southeast-1", "pool", "client", "https://login.example", keys=Keys())


def token(sub="u1", groups=("officer",), key=KEY, **over):
    claims = {"sub": sub, "username": sub, "iss": AUTH.issuer, "client_id": "client", "token_use": "access",
              "exp": time.time() + 600, "cognito:groups": list(groups), **over}
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm="RS256")


class Queue:
    def __init__(self, broken=False):
        self.sent, self.broken = [], broken

    def send(self, run_id, delay=0):
        if self.broken:
            raise OSError("SQS")
        self.sent.append(run_id)


@pytest.fixture
def api(repo):
    app = create_app(repo, Queue(), AUTH)
    with TestClient(app) as c:
        yield c


def h(**kw):
    return {"Authorization": f"Bearer {token(**kw)}"}


@pytest.mark.parametrize("bad", [
    None, "rac", token(key=OTHER), token(exp=time.time() - 60), token(iss="https://evil"), token(client_id="khac"),
    token(token_use="id"), token(exp=None),
])
def test_bad_tokens_are_401(api, bad):
    headers = {"Authorization": f"Bearer {bad}"} if bad else {}
    for method, path in (("GET", "/api/me"), ("GET", "/api/applications"), ("GET", "/api/applications/APP-001"),
                         ("POST", "/api/applications/APP-001/runs"), ("POST", "/api/applications/APP-001/decisions"),
                         ("POST", "/api/questions"), ("GET", "/api/questions"), ("GET", f"/api/runs/{uuid.uuid4()}"),
                         ("GET", "/api/access-log")):
        assert api.request(method, path, headers=headers).status_code == 401, path


def test_alg_none_is_rejected(api):
    forged = jwt.encode({"sub": "u1", "iss": AUTH.issuer, "client_id": "client", "token_use": "access",
                         "exp": time.time() + 99, "cognito:groups": ["officer"]}, None, algorithm="none")
    assert api.get("/api/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_roles(api):
    assert api.get("/api/me", headers=h(groups=())).status_code == 403
    assert api.get("/api/me", headers=h(groups=("admin",))).json()["role"] == "admin"
    assert api.get("/api/applications", headers=h(groups=("admin",))).status_code == 403


def test_public_endpoints(api):
    assert api.get("/api/health").status_code == api.get("/api/ready").status_code == 200
    assert api.get("/api/config").json()["auth"]["client_id"] == "client"
    assert api.get("/docs").status_code == api.get("/openapi.json").status_code == 404


def test_applications(api):
    body = api.get("/api/applications?limit=5&offset=20", headers=h()).json()
    assert body["total"] == 21 and len(body["items"]) == 1
    detail = api.get("/api/applications/app-014", headers=h()).json()
    assert detail["submitted_date"] == "2025-03-20" and detail["runs"] == []
    assert api.get("/api/applications/APP-999", headers=h()).status_code == 404
    assert api.get("/api/applications?limit=1000", headers=h()).status_code == 422


def test_start_and_poll_run(api, repo):
    r = api.post("/api/applications/APP-014/runs", headers=h())
    assert r.status_code == 202 and r.json()["created"]
    again = api.post("/api/applications/APP-014/runs", headers=h(sub="u2")).json()
    assert again["run_id"] == r.json()["run_id"] and not again["created"]
    run = repo.claim()
    repo.finish(run, status="failed", usage=Usage(1, 1, 1, 1), model="m", error_code="llm_config", error_detail="org_bimat")
    body = api.get(f"/api/runs/{run['id']}", headers=h())
    assert body.json()["error_code"] == "llm_config" and "org_bimat" not in body.text
    assert api.post("/api/applications/APP-999/runs", headers=h()).status_code == 404


def test_questions_are_private(api):
    r = api.post("/api/questions", headers={**h(), "Idempotency-Key": "k1"}, json={"question": " Trần DTI là bao nhiêu? "})
    assert r.status_code == 202
    same = api.post("/api/questions", headers={**h(), "Idempotency-Key": "k1"}, json={"question": "Trần DTI là bao nhiêu?"})
    assert same.json()["run_id"] == r.json()["run_id"]
    path = f"/api/runs/{r.json()['run_id']}"
    assert api.get(path, headers=h()).json()["question"] == "Trần DTI là bao nhiêu?"
    assert api.get(path, headers=h(sub="u2")).status_code == 404
    assert api.get("/api/questions", headers=h(sub="u2")).json()["items"] == []


def test_question_scope(api, repo):
    def ask(**body):
        return api.post("/api/questions", headers=h(), json=body)

    r = ask(question="DTI của app-003 là bao nhiêu?")
    assert repo.get_run(r.json()["run_id"])["app_id"] == "APP-003"
    assert ask(question="So sánh APP-001 với APP-002").status_code == 422
    assert ask(question="APP-001 thế nào", app_id="APP-002").status_code == 422
    assert ask(question="ab").status_code == ask(question="x" * 1001).status_code == 422
    assert ask(question="hồ sơ này", app_id="x' OR 1=1").status_code == 422


def test_queue_outage_does_not_lose_the_run(repo):
    with TestClient(create_app(repo, Queue(broken=True), AUTH)) as c:
        assert c.post("/api/applications/APP-001/runs", headers=h()).status_code == 202
    assert repo.claim()["app_id"] == "APP-001"


def test_rate_limit(repo, monkeypatch):
    monkeypatch.setenv("FINCO_RUNS_PER_HOUR", "1")
    with TestClient(create_app(repo, Queue(), AUTH)) as c:
        new_run(repo)
        r = c.post("/api/applications/APP-001/runs", headers=h())
        assert r.status_code == 429 and "một giờ" in r.json()["detail"]


def test_origin_secret(repo, monkeypatch):
    monkeypatch.setenv("ORIGIN_SECRET", "s3")
    with TestClient(create_app(repo, Queue(), AUTH)) as c:
        assert c.get("/api/config").status_code == 403
        assert c.get("/api/config", headers={"x-origin-verify": "s3"}).status_code == 200
        assert c.get("/api/health").status_code == 200


def test_auth_must_be_configured(monkeypatch):
    for n in ("COGNITO_REGION", "COGNITO_USER_POOL_ID", "COGNITO_CLIENT_ID", "COGNITO_DOMAIN", "FINCO_AUTH"):
        monkeypatch.delenv(n, raising=False)
    with pytest.raises(RuntimeError, match="Thiếu cấu hình đăng nhập"):
        from_env()


def test_decisions_rules_guard_and_access_log(api, repo):
    # Chuyên viên xem hồ sơ -> trả kèm rule_check và ghi access_log
    detail = api.get("/api/applications/APP-014", headers=h()).json()
    assert detail["rule_check"]["decision"] == "approve"
    assert detail["decisions"] == []

    # Không cấp nào (kể cả council) được duyệt hồ sơ vượt trần DTI (APP-003)
    bad_dti = api.post("/api/applications/APP-003/decisions", headers=h(sub="c1", groups=("council",)),
                       json={"decision": "approve", "reason_codes": ["APPROVED"], "reason": "Cố duyệt"})
    assert bad_dti.status_code == 400

    # Hồ sơ 350 triệu (APP-011): officer không được duyệt (403), phải escalate lên manager
    assert api.post("/api/applications/APP-011/decisions", headers=h(),
                    json={"decision": "approve", "reason_codes": ["APPROVED"]}).status_code == 403
    esc = api.post("/api/applications/APP-011/decisions", headers={**h(), "Idempotency-Key": "dec-1"},
                   json={"decision": "escalate", "reason_codes": ["ESCALATE_MANAGER"], "reason": "Vượt 200 triệu"})
    assert esc.status_code == 201 and esc.json()["created"]
    assert esc.json()["decision"]["application_status"] == "pending_manager"

    # Idempotency replay -> 200 và không tạo bản ghi mới
    replay = api.post("/api/applications/APP-011/decisions", headers={**h(), "Idempotency-Key": "dec-1"},
                      json={"decision": "escalate", "reason_codes": ["ESCALATE_MANAGER"], "reason": "Vượt 200 triệu"})
    assert replay.status_code == 200 and not replay.json()["created"]
    assert replay.json()["decision"]["id"] == esc.json()["decision"]["id"]

    # Người chuyển cấp (u1) không được tự duyệt dù có quyền manager (409)
    assert api.post("/api/applications/APP-011/decisions", headers=h(sub="u1", groups=("manager",)),
                    json={"decision": "approve", "reason_codes": ["APPROVED"], "reason": "Tự duyệt"}).status_code == 409

    # Trưởng phòng khác (m1) duyệt thành công -> 201, status = approved
    ok = api.post("/api/applications/APP-011/decisions", headers=h(sub="m1", groups=("manager",)),
                  json={"decision": "approve", "reason_codes": ["APPROVED"], "reason": "Đủ điều kiện duyệt"})
    assert ok.status_code == 201 and ok.json()["decision"]["application_status"] == "approved"

    # Hồ sơ nhân viên FinCo (APP-018): chỉ council được duyệt
    assert api.post("/api/applications/APP-018/decisions", headers=h(sub="m1", groups=("manager",)),
                    json={"decision": "approve", "reason_codes": ["APPROVED"], "reason": "Duyệt"}).status_code == 403
    assert api.post("/api/applications/APP-018/decisions", headers=h(sub="c1", groups=("council",)),
                    json={"decision": "approve", "reason_codes": ["APPROVED"], "reason": "Hội đồng duyệt"}).status_code == 201

    # Chỉ vai trò compliance được đọc access-log
    assert api.get("/api/access-log", headers=h()).status_code == 403
    logs = api.get("/api/access-log?app_id=APP-011", headers=h(sub="comp1", groups=("compliance",)))
    assert logs.status_code == 200 and logs.json()["total"] == 2
