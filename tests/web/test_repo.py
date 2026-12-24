import threading
import uuid

import psycopg
import pytest

from conftest import new_run
from finco.store import db, pg
from finco.types import Decision, Usage
from finco.web.auth import User
from finco.web.repo import MAX_ATTEMPTS, LimitExceeded, LostLease, UnknownApplication

U = Usage(2, 100, 50, 60)
U1 = User("u1", "vuong", "officer")


def sql(database, q, *p):
    with psycopg.connect(database) as c:
        cur = c.execute(q, p)
        return cur.fetchall() if cur.description else cur.rowcount


def test_migrate_twice_is_noop(repo):
    assert pg.migrate() == []


def test_seed_matches_json_and_is_idempotent(repo):
    import json

    raw = json.loads(db.APPLICATIONS_JSON.read_text(encoding="utf-8"))
    assert [vars(a) for a in db.list_applications()] == sorted(raw, key=lambda a: a["app_id"])
    assert db.load_applications() == 0
    assert db.get_application("APP-014").applicant_name == next(a["applicant_name"] for a in raw if a["app_id"] == "APP-014")


def test_sandbox_db_wins_over_postgres(repo, monkeypatch, tmp_path):
    monkeypatch.setenv("FINCO_DB", str(tmp_path / "x.db"))
    db.init_db()
    assert db.list_applications() == []


def test_one_active_underwrite_per_application(repo):
    a, created = new_run(repo)
    b, again = new_run(repo, user="u2")
    assert created and not again and a["id"] == b["id"]
    c, other = new_run(repo, app_id="APP-015")
    assert other and c["id"] != a["id"]


def test_concurrent_creation_yields_one_run(repo):
    repo.upsert_user("u3", "x", "officer")
    out, barrier = [], threading.Barrier(6)

    def go(i):
        barrier.wait()
        out.append(new_run(repo, user=f"u{i % 3 + 1}"))

    ts = [threading.Thread(target=go, args=(i,)) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(out) == 6 and len({r["id"] for r, _ in out}) == 1 and sum(c for _, c in out) == 1


def test_idempotency_key_is_per_user(repo):
    a, _ = new_run(repo, kind="question", app_id=None, question="abc", key="k")
    b, created = new_run(repo, kind="question", app_id=None, question="abc", key="k")
    c, other = new_run(repo, user="u2", kind="question", app_id=None, question="abc", key="k")
    assert a["id"] == b["id"] and not created and other and c["id"] != a["id"]


def test_limits(repo, database):
    new_run(repo, per_hour=1)
    with pytest.raises(LimitExceeded, match="một giờ"):
        new_run(repo, app_id="APP-015", per_hour=1)
    new_run(repo, user="u2", app_id="APP-015", per_hour=1)
    sql(database, "UPDATE runs SET prompt_tokens = 500")
    with pytest.raises(LimitExceeded, match="hạn mức"):
        new_run(repo, app_id="APP-001", cap=1000)
    with pytest.raises(UnknownApplication):
        new_run(repo, app_id="APP-999")


def test_claim_is_exclusive(repo):
    for n in range(1, 6):
        new_run(repo, app_id=f"APP-00{n}")
    got, barrier = [], threading.Barrier(5)

    def go():
        barrier.wait()
        while r := repo.claim():
            got.append(r["id"])

    ts = [threading.Thread(target=go) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(got) == len(set(got)) == 5


def test_expired_lease_is_reclaimed_and_old_worker_is_fenced(repo, database):
    run, _ = new_run(repo)
    old = repo.claim(str(run["id"]))
    assert repo.claim() is None  # còn lease
    repo.add_step(old, 1, "get_application", {}, "cũ")
    sql(database, "UPDATE runs SET lease_until = now() - interval '1 second'")
    new = repo.claim()
    assert (old["attempt"], new["attempt"]) == (1, 2)
    for write in (lambda: repo.heartbeat(old), lambda: repo.add_step(old, 2, "x", {}, "y"),
                  lambda: repo.finish(old, status="succeeded", usage=U, model="m")):
        with pytest.raises(LostLease):
            write()
    assert repo.get_run(run["id"])["steps"] == []  # chỉ hiện bước của lần thử mới nhất


def test_crashing_run_fails_after_max_attempts(repo, database):
    run, _ = new_run(repo)
    for _ in range(MAX_ATTEMPTS):
        assert repo.claim()
        sql(database, "UPDATE runs SET lease_until = now() - interval '1 second'")
    assert repo.claim() is None and repo.fail_exhausted() == 1
    assert repo.get_run(run["id"])["status"] == "failed"
    assert new_run(repo)[1]  # hồ sơ không bị khóa mãi


def test_retry_delay_and_grace(repo):
    new_run(repo)
    r = repo.claim()
    assert repo.claim(grace=60) is None
    repo.finish(r, status="queued", usage=U, model="m", retry_in=60)
    assert repo.claim() is None
    detail = repo.get_run(r["id"])
    assert detail["status"] == "queued" and detail["prompt_tokens"] == 100 and detail["finished_at"] is None


def test_recommendation_needs_the_live_run(repo, monkeypatch):
    run, _ = new_run(repo)
    r = repo.claim()

    def dec(app="APP-014"):
        return Decision(app, "approve", "ok\x00", "", ["CP-01 v1"], ["APPROVED"])

    with pytest.raises(db.InvalidDecision):
        db.insert_decision(dec())  # không gắn lượt chạy
    monkeypatch.setenv("FINCO_RUN_ID", str(run["id"]))
    monkeypatch.setenv("FINCO_RUN_ATTEMPT", "2")
    with pytest.raises(db.InvalidDecision):
        db.insert_decision(dec())  # sai lần thử
    monkeypatch.setenv("FINCO_RUN_ATTEMPT", "1")
    with pytest.raises(db.InvalidDecision):
        db.insert_decision(dec("APP-015"))  # hồ sơ khác
    db.insert_decision(dec())
    with pytest.raises(db.DecisionExists):
        db.insert_decision(dec())
    assert db.get_decision("APP-014").reason_codes == ["APPROVED"]
    assert repo.get_run(run["id"])["recommendation"] is None  # chưa xong thì chưa hiện
    repo.finish(r, status="succeeded", usage=U, model="m", answer="xong")
    assert repo.get_run(run["id"])["recommendation"]["decision"] == "approve"
    assert next(a for a in repo.list_applications(U1)[0] if a["app_id"] == "APP-014")["decision"] == "approve"


def test_search_escapes_wildcards(repo):
    assert repo.list_applications(U1, search="app-01")[1] == 10
    assert repo.list_applications(U1, search="%")[1] == 0 and repo.list_applications(U1, search="_")[1] == 0
    assert repo.get_run(uuid.uuid4()) is None
