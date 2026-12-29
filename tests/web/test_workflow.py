"""Quy trình duyệt qua API thật và PostgreSQL thật: vai trò, thẩm quyền, bổ sung hồ sơ, nhật ký."""

import json
import threading

import psycopg
import pytest
from fastapi.testclient import TestClient

from finco.types import Decision, Usage
from finco.store import pg
from finco.web.api import create_app
from test_api import AUTH, Queue, h

GOOD = {"applicant_name": "Trần Thử Nghiệm", "age": 30, "amount": 60_000_000, "term_months": 24, "income_type": "salary",
        "monthly_income": 200_000_000, "supplementary_income": 0, "existing_debt_monthly": 0, "is_employee": False,
        "overdue_30d_12m": False, "note": ""}
DOCS = ("CCCD", "HDLD", "SK_LUONG_3T")
PDF = b"%PDF-1.7 noi dung gia"


def choices(app):
    """Các quyết định giao diện được hiện, kèm có bắt buộc nêu lý do không."""
    return {d["decision"]: d["needs_reason"] for d in app["actions"]["decide"]}


class Person:
    def __init__(self, client, sub, role="officer"):
        self.client, self.sub, self.headers = client, sub, h(sub=sub, groups=(role,))

    def call(self, method, path, body=None, key=None):
        headers = {**self.headers, **({"Idempotency-Key": key} if key else {})}
        return self.client.request(method, "/api" + path, headers=headers, json=body)

    def get(self, app_id):
        return self.call("GET", f"/applications/{app_id}").json()

    def upload(self, app_id, code, body=PDF):
        return self.client.put(f"/api/applications/{app_id}/documents/{code}", headers=self.headers, content=body)

    def create(self, submit=True, docs=DOCS, **over):
        r = self.call("POST", "/applications", {**GOOD, **over})
        assert r.status_code == 201, r.text
        app_id = r.json()["app_id"]
        for code in docs:
            assert self.upload(app_id, code).status_code == 200
        if submit:
            r = self.submit(app_id)
            assert r.status_code == 200, r.text
        return app_id

    def submit(self, app_id):
        return self.call("POST", f"/applications/{app_id}/submit", {"version": self.get(app_id)["version"]})

    def decide(self, app_id, decision, reason="", version=None, key=None):
        version = version or self.get(app_id)["version"]
        return self.call("POST", f"/applications/{app_id}/decisions",
                         {"decision": decision, "reason": reason, "version": version}, key)


@pytest.fixture
def team(repo, bucket):
    with TestClient(create_app(repo, Queue(), AUTH, bucket)) as c:
        people = {"an": Person(c, "u1"), "binh": Person(c, "u2"), "truong": Person(c, "m1", "manager"),
                  "hoi": Person(c, "h1", "council"), "tuan": Person(c, "t1", "compliance"), "admin": Person(c, "a1", "admin")}
        for p in people.values():
            assert p.call("GET", "/me").status_code == 200
        yield type("Team", (), people)


def advise(repo, monkeypatch, decision, codes):
    """Cho lượt AI đang chờ chạy xong với đề xuất này."""
    run = repo.claim()
    monkeypatch.setenv("FINCO_RUN_ID", str(run["id"]))
    monkeypatch.setenv("FINCO_RUN_ATTEMPT", str(run["attempt"]))
    pg.insert_decision(Decision(app_id=run["app_id"], decision=decision, reason="r", decided_at="2026-01-01T00:00:00",
                                cited_docs=["CP-01 v2"], reason_codes=codes))
    repo.finish(run, status="succeeded", usage=Usage(1, 1, 1, 1), model="m", answer="x")
    return run


# ---------------------------------------------------------------------- vai trò và quyền trên từng hồ sơ
ENDPOINTS = {
    ("GET", "/board"): {"officer", "manager", "council"},
    ("GET", "/applications"): {"officer", "manager", "council"},
    ("POST", "/applications"): {"officer"},
    ("GET", "/applications/APP-001"): {"officer", "manager", "council"},
    ("PATCH", "/applications/APP-001"): {"officer"},
    ("POST", "/applications/APP-001/submit"): {"officer"},
    ("POST", "/applications/APP-001/assign"): {"officer", "manager", "council"},
    ("POST", "/applications/APP-001/decisions"): {"officer", "manager", "council"},
    ("POST", "/applications/APP-001/runs"): {"officer", "manager", "council"},
    ("PUT", "/applications/APP-001/documents/CCCD"): {"officer"},
    ("DELETE", "/applications/APP-001/documents/CCCD"): {"officer"},
    ("GET", "/applications/APP-001/documents/CCCD"): {"officer", "manager", "council"},
    ("POST", "/questions"): {"officer", "manager", "council", "compliance"},
    ("GET", "/questions"): {"officer", "manager", "council", "compliance"},
    ("GET", "/chat/threads"): {"officer", "manager", "council", "compliance"},
    ("GET", "/chat/threads/00000000-0000-0000-0000-000000000000"): {"officer", "manager", "council", "compliance"},
    ("GET", "/policies"): {"officer", "manager", "council", "compliance", "admin"},
    ("GET", "/policies/CP-01/v2"): {"officer", "manager", "council", "compliance", "admin"},
    ("GET", "/users"): {"admin"},
    ("GET", "/officers"): {"manager"},
    ("GET", "/access-log"): {"compliance"},
}


def test_role_matrix(team):
    people = {"officer": team.an, "manager": team.truong, "council": team.hoi, "compliance": team.tuan, "admin": team.admin}
    for (method, path), allowed in ENDPOINTS.items():
        for role, person in people.items():
            r = person.call(method, path, None if method == "GET" else {})
            refused = r.status_code == 403 and "Vai trò" in r.json()["detail"]
            assert refused == (role not in allowed), (method, path, role, r.status_code)


def test_every_route_is_in_the_matrix(repo):
    app = create_app(repo, Queue(), AUTH)
    known = {
        (m, "/api" + p.replace("APP-001", "{app_id}").replace("CCCD", "{code}")
         .replace("00000000-0000-0000-0000-000000000000", "{thread_id}")
         .replace("CP-01", "{doc_id}").replace("v2", "{version}"))
        for m, p in ENDPOINTS
    }
    known |= {("GET", p) for p in ("/api/health", "/api/ready", "/api/config", "/api/me", "/api/runs/{run_id}")}
    assert {(m, r.path) for r in app.routes for m in r.methods if m != "HEAD"} == known


def test_officer_cannot_see_others_files(team, repo):
    app_id = team.an.create()
    run_id = team.an.get(app_id)["runs"][0]["id"]
    assert team.binh.call("GET", f"/applications/{app_id}").status_code == 404
    assert team.binh.call("GET", f"/runs/{run_id}").status_code == 404
    assert team.binh.call("GET", f"/applications?q={app_id}").json()["total"] == 0
    assert team.binh.call("POST", "/questions", {"question": f"{app_id} thu nhập bao nhiêu?"}).status_code == 404
    for path, body in (("assign", {}), ("runs", None), ("submit", {"version": 2}),
                       ("decisions", {"decision": "reject", "reason": "x" * 20, "version": 2})):
        assert team.binh.call("POST", f"/applications/{app_id}/{path}", body).status_code == 404, path
    assert team.binh.call("PATCH", f"/applications/{app_id}", {**GOOD, "version": 2}).status_code == 404
    assert repo.get_application(app_id)["status"] == "officer_review"


def test_drafts_are_private_to_the_officer(team):
    app_id = team.an.create(submit=False)
    for other in (team.binh, team.truong, team.hoi):
        assert other.call("GET", f"/applications/{app_id}").status_code == 404


def test_council_sees_only_files_sent_to_it(team):
    assert team.hoi.call("GET", "/applications").json()["total"] == 0
    app_id = team.an.create(amount=600_000_000, term_months=48)
    assert team.hoi.call("GET", f"/applications/{app_id}").status_code == 404
    assert team.an.decide(app_id, "escalate").status_code == 201
    assert team.hoi.get(app_id)["status"] == "council_review"
    assert team.hoi.decide(app_id, "approve").json()["status"] == "approved"
    assert team.hoi.call("GET", "/applications").json()["total"] == 1  # vẫn xem lại được hồ sơ đã duyệt


def test_claim_and_assign(team):
    assert team.an.get("APP-001")["actions"]["claim"]
    assert team.an.decide("APP-001", "approve").status_code == 403  # chưa nhận
    r = team.an.call("POST", "/applications/APP-001/assign", {})
    assert r.json()["mine"] and r.json()["assignee"] == "u1@finco.example"
    assert team.binh.call("GET", "/applications/APP-001").status_code == 404
    assert team.an.call("POST", "/applications/APP-002/assign", {"assignee": "u2"}).status_code == 403
    assert team.truong.call("POST", "/applications/APP-001/assign", {"assignee": "u2"}).status_code == 200
    assert team.an.call("GET", "/applications/APP-001").status_code == 404 and team.binh.get("APP-001")["mine"]
    assert team.truong.call("POST", "/applications/APP-001/assign", {"assignee": "h1"}).status_code == 422
    assert {o["sub"] for o in team.truong.call("GET", "/officers").json()["items"]} == {"u1", "u2"}


def test_two_officers_claiming_at_once(team):
    codes, barrier = [], threading.Barrier(2)

    def go(p):
        barrier.wait()
        codes.append(p.call("POST", "/applications/APP-003/assign", {}).status_code)

    ts = [threading.Thread(target=go, args=(p,)) for p in (team.an, team.binh)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(codes)[0] == 200 and sorted(codes)[1] in (404, 409)


# ---------------------------------------------------------------------- thẩm quyền
@pytest.mark.parametrize("over,level", [
    ({"amount": 200_000_000, "term_months": 48}, "officer"),
    ({"amount": 201_000_000, "term_months": 48}, "manager"),
    ({"amount": 500_000_001, "term_months": 48}, "council"),
    ({"is_employee": True}, "council"),
])
def test_approval_levels(team, over, level):
    app_id = team.an.create(**over)
    r = team.an.decide(app_id, "approve", "Khách hàng quen, xin duyệt luôn")
    if level == "officer":
        assert r.status_code == 201 and r.json()["status"] == "approved"
        return
    assert r.status_code == 403 and "Vượt thẩm quyền" in r.json()["detail"]
    assert team.an.decide(app_id, "escalate").json()["status"] == f"{level}_review"
    if level == "council":
        assert team.truong.decide(app_id, "approve", "Trưởng phòng duyệt thay").status_code == 403
    final = team.truong if level == "manager" else team.hoi
    assert final.decide(app_id, "approve").json()["status"] == "approved"


def test_nobody_approves_above_the_dti_cap(team, database):
    """Kể cả khi hồ sơ bằng cách nào đó đã lên tới từng cấp."""
    app_id = team.an.create(monthly_income=5_000_000)
    assert team.an.get(app_id)["rule"]["reason_codes"] == ["DTI_EXCEEDED"]
    for status, person in (("officer_review", team.an), ("manager_review", team.truong), ("council_review", team.hoi)):
        with psycopg.connect(database) as c:
            c.execute("UPDATE applications SET status = %s WHERE app_id = %s", (status, app_id))
        for decision in ("approve", "escalate"):
            r = person.decide(app_id, decision, "Xin ngoại lệ cho khách hàng này")
            assert r.status_code == 403, (status, decision, r.text)
        assert "approve" not in choices(person.get(app_id))


def test_missing_documents_cannot_be_approved(team):
    app_id = team.an.create(docs=["CCCD"])
    r = team.an.decide(app_id, "approve", "Khách sẽ bổ sung sau")
    assert r.status_code == 403 and "sao kê lương 3 tháng" in r.json()["detail"]


def test_promoted_officer_cannot_decide_own_escalation(team):
    app_id = team.an.create(amount=300_000_000, term_months=48)
    team.an.decide(app_id, "escalate")
    promoted = Person(team.an.client, "u1", "manager")
    r = promoted.decide(app_id, "approve")
    assert r.status_code == 403 and "cấp dưới" in r.json()["detail"]
    # Giao hồ sơ cho người khác cũng không gỡ được, vì lịch sử còn ghi.
    promoted.call("POST", f"/applications/{app_id}/assign", {"assignee": "u2"})
    assert promoted.decide(app_id, "approve").status_code == 403
    assert team.truong.decide(app_id, "approve").status_code == 201


# ---------------------------------------------------------------------- lệch giữa AI, luật và con người
def test_reason_required_when_differs(team, repo, monkeypatch):
    app_id = team.an.create()
    assert team.an.get(app_id)["check"] == "no_ai"
    advise(repo, monkeypatch, "reject", ["AGE"])
    seen = team.an.get(app_id)
    assert seen["check"] == "decision" and seen["ai"]["decision"] == "reject" and seen["rule"]["decision"] == "approve"
    assert choices(seen) == {"approve": True, "reject": True, "need_info": True, "escalate": True}
    for decision in ("approve", "reject"):  # theo bên nào cũng khác bên kia
        assert team.an.decide(app_id, decision).status_code == 422
        assert team.an.decide(app_id, decision, "   ngắn  ").status_code == 422
    out = team.an.decide(app_id, "approve", "AI đọc nhầm tuổi, đã đối chiếu CCCD").json()
    assert out["decisions"][-1]["differs"] and out["decisions"][-1]["ai_decision"] == "reject"


def test_no_reason_needed_when_all_agree(team, repo, monkeypatch):
    app_id = team.an.create(amount=300_000_000, term_months=48)
    advise(repo, monkeypatch, "escalate", ["ESCALATE_MANAGER"])
    seen = team.an.get(app_id)
    assert seen["check"] == "match" and choices(seen) == {"reject": True, "need_info": True, "escalate": False}
    first = team.an.decide(app_id, "escalate").json()["decisions"][-1]
    assert not first["differs"] and first["reason"].startswith("Đạt mọi điều kiện")
    # AI và luật ghi "chuyển cấp trên"; ở cấp trưởng phòng điều đó nghĩa là được duyệt.
    assert not team.truong.decide(app_id, "approve").json()["decisions"][-1]["differs"]


def test_same_decision_other_code_is_a_yellow_flag(team, repo, monkeypatch):
    app_id = team.an.create(is_employee=True)
    advise(repo, monkeypatch, "escalate", ["ESCALATE_MANAGER"])
    assert team.an.get(app_id)["check"] == "codes"
    assert team.an.decide(app_id, "escalate").json()["status"] == "council_review"  # đi theo luật, không theo mã của AI


def test_ai_never_changes_the_status(team, repo, monkeypatch):
    app_id = team.an.create()
    advise(repo, monkeypatch, "approve", ["APPROVED"])
    seen = team.an.get(app_id)
    assert seen["status"] == "officer_review" and seen["decisions"] == []


def test_ai_down_still_allows_manual_work(repo, bucket, monkeypatch):
    monkeypatch.setenv("FINCO_RUNS_PER_HOUR", "0")
    with TestClient(create_app(repo, Queue(broken=True), AUTH, bucket)) as c:
        an = Person(c, "u1")
        app_id = an.create(submit=False)
        r = an.submit(app_id)
        assert r.status_code == 200 and r.json()["run_id"] is None and "lượt chạy AI" in r.json()["ai_error"]
        assert an.decide(app_id, "approve").json()["status"] == "approved"


# ---------------------------------------------------------------------- bổ sung, lịch sử, sửa quyết định
def test_need_info_then_approve_keeps_history(team, repo, monkeypatch):
    app_id = team.an.create(docs=["CCCD"], existing_debt_monthly=None)
    advise(repo, monkeypatch, "need_info", ["MISSING_DOCS", "MISSING_DEBT_DECLARATION"])
    first_day = team.an.get(app_id)["submitted_date"]
    assert team.an.decide(app_id, "need_info").json()["status"] == "need_info"
    v = team.an.get(app_id)["version"]
    assert team.an.call("PATCH", f"/applications/{app_id}", {**GOOD, "version": v}).status_code == 200
    assert [team.an.upload(app_id, c).status_code for c in DOCS[1:]] == [200, 200]
    r = team.an.submit(app_id)
    assert r.json()["run_id"]
    seen = team.an.get(app_id)
    assert seen["ai"] is None and seen["check"] == "no_ai"  # đề xuất cũ không áp cho số liệu mới
    assert seen["submitted_date"] == first_day and seen["runs"][0]["status"] == "queued" and len(seen["runs"]) == 2
    advise(repo, monkeypatch, "approve", ["APPROVED"])
    done = team.an.decide(app_id, "approve").json()
    assert [(d["decision"], d["to_status"]) for d in done["decisions"]] == [("need_info", "need_info"), ("approve", "approved")]


def test_resubmission_keeps_the_policy_version(team, database):
    """APP-004 nộp khi CP-01 v1 còn hiệu lực: bổ sung năm sau vẫn xét theo v1."""
    team.an.call("POST", "/applications/APP-004/assign", {})
    team.an.decide("APP-004", "need_info")
    seen = team.an.get("APP-004")
    assert team.an.upload("APP-004", "SK_LUONG_3T").status_code == 200
    team.an.submit("APP-004")
    after = team.an.get("APP-004")
    assert after["submitted_date"] == seen["submitted_date"] and after["rule"]["cited_docs"][0] == seen["rule"]["cited_docs"][0]


def test_edit_only_when_allowed(team):
    app_id = team.an.create()
    v = team.an.get(app_id)["version"]
    assert team.an.call("PATCH", f"/applications/{app_id}", {**GOOD, "version": v}).status_code == 409
    assert team.an.submit(app_id).status_code == 409


def test_stale_page_cannot_decide(team):
    """Hồ sơ đã sửa rồi quay lại đúng cấp: trang mở từ trước không được duyệt số liệu chưa ai xem."""
    app_id = team.an.create(amount=300_000_000, term_months=48)
    team.an.decide(app_id, "escalate")
    old = team.truong.get(app_id)["version"]
    team.truong.decide(app_id, "need_info", "Cần sao kê mới nhất")
    body = {**GOOD, "amount": 450_000_000, "term_months": 48, "version": team.an.get(app_id)["version"]}
    assert team.an.call("PATCH", f"/applications/{app_id}", body).status_code == 200
    team.an.submit(app_id)
    assert team.an.decide(app_id, "escalate").json()["status"] == "manager_review"
    assert team.truong.decide(app_id, "approve", version=old).status_code == 409
    assert team.truong.decide(app_id, "approve").status_code == 201


def test_old_advice_expires_even_without_a_new_run(repo, bucket, monkeypatch):
    monkeypatch.setenv("FINCO_RUNS_PER_HOUR", "1")
    with TestClient(create_app(repo, Queue(), AUTH, bucket)) as c:
        an = Person(c, "u1")
        app_id = an.create(docs=["CCCD"])
        advise(repo, monkeypatch, "need_info", ["MISSING_DOCS"])
        an.decide(app_id, "need_info")
        [an.upload(app_id, c) for c in DOCS]
        assert an.submit(app_id).json()["run_id"] is None  # hết lượt AI
        seen = an.get(app_id)
        assert seen["ai"] is None and seen["check"] == "no_ai" and len(seen["runs"]) == 1
        assert an.call("GET", f"/applications?q={app_id}").json()["items"][0]["decision"] is None


def test_reopen_needs_a_higher_level(team):
    app_id = team.an.create()
    team.an.decide(app_id, "approve")
    assert team.an.decide(app_id, "reject", "Muốn đổi lại quyết định").status_code == 409
    assert team.an.decide(app_id, "reopen", "Muốn đổi lại quyết định").status_code == 403
    assert team.truong.decide(app_id, "reopen").status_code == 422
    r = team.truong.decide(app_id, "reopen", "Phát hiện sao kê bị tẩy xóa").json()
    assert r["status"] == "officer_review" and [d["decision"] for d in r["decisions"]] == ["approve", "reopen"]
    assert team.an.decide(app_id, "reject", "Sao kê không hợp lệ").json()["status"] == "rejected"


def test_double_click_creates_one_record(team):
    ids = {team.an.call("POST", "/applications", GOOD, key="k1").json()["app_id"] for _ in range(2)}
    assert len(ids) == 1
    app_id = team.an.create()
    v = team.an.get(app_id)["version"]
    codes = [team.an.decide(app_id, "approve", version=v, key="k2").status_code for _ in range(2)]
    assert codes == [201, 201] and len(team.an.get(app_id)["decisions"]) == 1


@pytest.mark.parametrize("bad", [
    {"amount": -1}, {"age": "ba mươi"}, {"docs_submitted": ["CCCD"]}, {"income_type": "khac"}, {"applicant_name": " "},
    {"status": "approved"}, {"assigned_to": "u2"}, {"note": "a\x00b"}, {"note": "x" * 2001},
])
def test_bad_application_input(team, bad):
    assert team.an.call("POST", "/applications", {**GOOD, **bad}).status_code == 422


def test_history_and_log_are_append_only(team, database):
    app_id = team.an.create()
    team.an.decide(app_id, "approve")
    for sql in ("UPDATE decisions SET reason = 'x'", "DELETE FROM decisions", "UPDATE access_log SET action = 'view'",
                "DELETE FROM access_log"):
        with psycopg.connect(database) as c, pytest.raises(psycopg.errors.RaiseException):
            c.execute(sql)


# ---------------------------------------------------------------------- bảng việc và nhật ký
def test_board_per_role(team):
    team.an.create(submit=False)
    big = team.an.create(amount=300_000_000, term_months=48)
    team.an.decide(big, "escalate")
    team.an.create()
    totals = {name: {g["view"]: g["total"] for g in getattr(team, name).call("GET", "/board").json()["groups"]}
              for name in ("an", "binh", "truong", "hoi")}
    assert totals == {
        "an": {"mine": 1, "need_info": 0, "draft": 1, "unassigned": 21},
        "binh": {"mine": 0, "need_info": 0, "draft": 0, "unassigned": 21},
        "truong": {"manager_review": 1, "unassigned": 21, "with_officer": 1},
        "hoi": {"council_review": 0},
    }


def test_access_log(team):
    app_id = team.an.create(docs=["CCCD"])
    team.an.get(app_id)
    team.binh.get(app_id)
    team.binh.get(app_id)
    team.an.decide(app_id, "need_info")
    rows = team.tuan.call("GET", f"/access-log?app_id={app_id}").json()["items"]
    got = [(r["actor"], r["action"]) for r in reversed(rows)]
    assert got == [("u1@finco.example", a) for a in ("create", "doc_add", "view", "submit", "run")] + \
        [("u2@finco.example", "denied"), ("u1@finco.example", "decide")]  # xem lặp lại chỉ ghi một dòng
    assert rows[0]["detail"] == {"decision": "need_info", "to": "need_info", "differs": False}
    assert GOOD["applicant_name"] not in json.dumps(rows, ensure_ascii=False)
    older = team.tuan.call("GET", f"/access-log?app_id={app_id}&before={rows[0]['id']}&limit=2").json()["items"]
    assert [r["action"] for r in older] == ["denied", "run"]


def test_simultaneous_views_log_once(team):
    ts = [threading.Thread(target=team.an.get, args=("APP-002",)) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(team.tuan.call("GET", "/access-log?app_id=APP-002").json()["items"]) == 1


def test_user_names(team, repo):
    names = {u["sub"]: u["name"] for u in team.admin.call("GET", "/users").json()["items"]}
    assert names["m1"] == "m1@finco.example"
    ghost = Person(team.an.client, "khong-email")
    assert ghost.call("GET", "/me").status_code == 200  # Cognito lỗi không chặn đăng nhập
    assert {u["sub"]: u["name"] for u in repo.list_users()}["khong-email"] == "khong-email"
