"""Tệp chứng từ: ai được tải, ai được xem, loại tệp, và ảnh hưởng tới việc duyệt."""

import hashlib

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from finco.web import documents, repo as repo_mod
from finco.web.api import create_app
from test_api import AUTH, Queue
from test_workflow import DOCS, PDF, Person, team  # noqa: F401 (fixture)

JPG, PNG = b"\xff\xd8\xff\xe0 anh", b"\x89PNG\r\n\x1a\n anh"


def link(person, app_id, code="CCCD"):
    return person.call("GET", f"/applications/{app_id}/documents/{code}")


def test_upload_then_view(team):  # noqa: F811
    app_id = team.an.create(submit=False, docs=[])
    assert team.an.get(app_id)["rule"]["missing_docs"] == list(DOCS)
    for code, body, kind in (("CCCD", JPG, "image/jpeg"), ("HDLD", PDF, "application/pdf"), ("SK_LUONG_3T", PNG, "image/png")):
        assert team.an.upload(app_id, code, body).status_code == 200
        got = httpx.get(link(team.an, app_id, code).json()["url"])
        assert got.content == body and got.headers["content-type"] == kind
    seen = team.an.get(app_id)
    assert {d["code"]: (d["size"], d["uploaded_by"]) for d in seen["documents"]}["HDLD"] == (len(PDF), "u1@finco.example")
    assert seen["docs_submitted"] == sorted(DOCS) and seen["rule"]["decision"] == "approve"
    assert "s3_key" not in str(seen)


def test_link_is_signed_and_short_lived(team, bucket):  # noqa: F811
    app_id = team.an.create(submit=False, docs=["CCCD"])
    url = httpx.URL(link(team.an, app_id).json()["url"])
    assert url.params["X-Amz-Expires"] == "300" and url.params["X-Amz-Signature"]
    assert url.params["response-content-disposition"] == "inline"
    assert url.path.startswith(f"/{bucket.bucket}/applications/{app_id}/")


@pytest.mark.parametrize("body,status", [
    (b"<html><script>alert(1)</script>", 415), (b"MZ\x90 exe", 415), (b"", 415), (b"  %PDF-1.7", 415),
    (PDF + b"x" * documents.MAX_BYTES, 413),
])
def test_bad_files_are_refused(team, database, body, status):  # noqa: F811
    app_id = team.an.create(submit=False, docs=[])
    assert team.an.upload(app_id, "CCCD", body).status_code == status
    assert team.an.get(app_id)["docs_submitted"] == []


def test_largest_allowed_file(team):  # noqa: F811
    app_id = team.an.create(submit=False, docs=[])
    assert team.an.upload(app_id, "CCCD", PDF.ljust(documents.MAX_BYTES, b"x")).status_code == 200


def test_unknown_document_code(team):  # noqa: F811
    app_id = team.an.create(submit=False, docs=[])
    assert team.an.upload(app_id, "HACK").status_code == 422


def test_only_the_assigned_officer_uploads(team, bucket):  # noqa: F811
    app_id = team.an.create(submit=False, docs=["CCCD"])
    before = bucket.client.list_objects_v2(Bucket=bucket.bucket)["KeyCount"]
    assert team.binh.upload(app_id, "CCCD").status_code == 404
    assert team.truong.upload(app_id, "CCCD").status_code == 403
    assert team.binh.call("DELETE", f"/applications/{app_id}/documents/CCCD").status_code == 404
    team.an.submit(app_id)
    assert team.an.upload(app_id, "HDLD").status_code == 409  # đã nộp thì không đổi được chứng từ
    assert team.an.call("DELETE", f"/applications/{app_id}/documents/CCCD").status_code == 409
    assert bucket.client.list_objects_v2(Bucket=bucket.bucket)["KeyCount"] == before  # bị từ chối thì không lưu gì


def test_who_can_view(team):  # noqa: F811
    app_id = team.an.create(amount=600_000_000, term_months=48)
    assert link(team.truong, app_id).status_code == 200
    for person, status in ((team.binh, 404), (team.hoi, 404), (team.tuan, 403), (team.admin, 403)):
        assert link(person, app_id).status_code == status
    team.an.decide(app_id, "escalate")
    assert link(team.hoi, app_id).status_code == 200
    log = team.tuan.call("GET", f"/access-log?app_id={app_id}").json()["items"]
    assert [(r["actor"], r["detail"]) for r in log if r["action"] == "doc_view"] == [
        ("h1@finco.example", {"code": "CCCD"}), ("m1@finco.example", {"code": "CCCD"})]


def test_replace_keeps_the_old_file(team, database):  # noqa: F811
    app_id = team.an.create(submit=False, docs=["CCCD"])
    assert team.an.upload(app_id, "CCCD", JPG).status_code == 200
    assert [d["content_type"] for d in team.an.get(app_id)["documents"]] == ["image/jpeg"]
    assert httpx.get(link(team.an, app_id).json()["url"]).content == JPG
    with psycopg.connect(database) as c:
        rows = c.execute("SELECT sha256, removed_at IS NULL FROM documents WHERE app_id = %s ORDER BY uploaded_at", (app_id,)).fetchall()
    assert rows == [(hashlib.sha256(PDF).hexdigest(), False), (hashlib.sha256(JPG).hexdigest(), True)]


def test_removed_file_blocks_approval(team):  # noqa: F811
    app_id = team.an.create(submit=False)
    assert team.an.call("DELETE", f"/applications/{app_id}/documents/HDLD").status_code == 200
    assert team.an.call("DELETE", f"/applications/{app_id}/documents/HDLD").status_code == 409
    assert link(team.an, app_id, "HDLD").status_code == 404
    team.an.submit(app_id)
    assert team.an.decide(app_id, "approve", "Khách sẽ bổ sung sau").status_code == 403


def test_decision_records_which_files_were_seen(team, database):  # noqa: F811
    app_id = team.an.create()
    team.an.decide(app_id, "approve")
    with psycopg.connect(database) as c:
        facts = c.execute("SELECT facts FROM decisions WHERE app_id = %s", (app_id,)).fetchone()[0]
    assert facts["documents"] == {code: hashlib.sha256(PDF).hexdigest() for code in DOCS}
    assert "applicant_name" not in facts


def test_sample_files_have_no_document(team):  # noqa: F811
    """Hồ sơ mẫu chỉ khai chứng từ, không kèm tệp: vẫn tính là đã nộp nhưng không có gì để mở."""
    seen = team.an.get("APP-001")
    assert seen["documents"] == [] and len(seen["docs_submitted"]) == 3 and seen["rule"]["decision"] == "approve"
    assert link(team.an, "APP-001").status_code == 404


def test_upload_limit(team, monkeypatch):  # noqa: F811
    monkeypatch.setattr(repo_mod, "MAX_UPLOADS", 2)
    app_id = team.an.create(submit=False, docs=["CCCD", "HDLD"])
    assert team.an.upload(app_id, "CCCD").status_code == 409


def test_storage_down_or_missing(repo, monkeypatch):
    class Broken:
        def put(self, *a):
            raise OSError("S3")

    for store, text in ((Broken(), "Chưa lưu được tệp"), (None, "chưa được cấu hình")):
        monkeypatch.delenv("FINCO_DOCS_BUCKET", raising=False)
        with TestClient(create_app(repo, Queue(), AUTH, store)) as c:
            an = Person(c, "u1")
            app_id = an.create(submit=False, docs=[])
            r = an.upload(app_id, "CCCD")
            assert r.status_code == 503 and text in r.json()["detail"]
            assert an.get(app_id)["docs_submitted"] == []
