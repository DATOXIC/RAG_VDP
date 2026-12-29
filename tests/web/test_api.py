import time
import uuid

import httpx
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


class Http:
    """Cognito giả: trả email theo người giữ token; token của "khong-email" thì lỗi mạng."""

    def get(self, url, headers, timeout):
        assert url == "https://login.example/oauth2/userInfo"
        sub = jwt.decode(headers["Authorization"].removeprefix("Bearer "), options={"verify_signature": False})["sub"]
        if sub == "khong-email":
            raise httpx.ConnectError("mạng")
        return httpx.Response(200, json={"email": f"{sub}@finco.example"}, request=httpx.Request("GET", url))


AUTH = CognitoAuth("ap-southeast-1", "pool", "client", "https://login.example", keys=Keys(), http=Http())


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
                         ("POST", "/api/applications/APP-001/runs"), ("POST", "/api/questions"),
                         ("GET", "/api/questions"), ("GET", f"/api/runs/{uuid.uuid4()}")):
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
    assert api.post("/api/applications/APP-014/runs", headers=h()).status_code == 403  # chưa nhận hồ sơ
    api.post("/api/applications/APP-014/assign", headers=h(), json={})
    r = api.post("/api/applications/APP-014/runs", headers=h())
    assert r.status_code == 202 and r.json()["created"]
    again = api.post("/api/applications/APP-014/runs", headers=h()).json()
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
        c.post("/api/applications/APP-001/assign", headers=h(), json={})
        assert c.post("/api/applications/APP-001/runs", headers=h()).status_code == 202
    assert repo.claim()["app_id"] == "APP-001"


def test_rate_limit(repo, monkeypatch):
    monkeypatch.setenv("FINCO_RUNS_PER_HOUR", "1")
    with TestClient(create_app(repo, Queue(), AUTH)) as c:
        new_run(repo)
        c.post("/api/applications/APP-001/assign", headers=h(), json={})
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
