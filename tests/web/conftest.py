"""PostgreSQL thật cho test bản web: TEST_DATABASE_URL (CI), hoặc máy chủ tạm từ gói pixeltable-pgserver."""

import json
import os
import sys
import uuid
from pathlib import Path

import psycopg
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
os.environ.pop("FINCO_DB", None)
os.environ["FINCO_CRITIC"] = "0"

from finco.llm import ChatTurn, ToolCall  # noqa: E402
from finco.store import db, pg  # noqa: E402
from finco.types import Usage  # noqa: E402
from finco.web.repo import Repo, make_pool  # noqa: E402


@pytest.fixture(scope="session")
def server_url(tmp_path_factory):
    if url := os.getenv("TEST_DATABASE_URL"):
        yield url
        return
    import pixeltable_pgserver

    server = pixeltable_pgserver.get_server(tmp_path_factory.mktemp("pg"))
    yield server.get_uri()
    server.cleanup()


@pytest.fixture(scope="session")
def database(server_url):
    """Một database mới cho cả phiên test."""
    name = f"finco_test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(server_url, autocommit=True) as c:
        c.execute(f"CREATE DATABASE {name}")
    info = psycopg.conninfo.conninfo_to_dict(server_url)
    url = psycopg.conninfo.make_conninfo(**{**info, "dbname": name})
    os.environ["FINCO_DATABASE_URL"] = url
    assert pg.migrate() == ["001_init.sql", "002_token_details.sql", "003_workflow.sql", "004_documents.sql", "005_chat_threads.sql"]
    yield url
    os.environ.pop("FINCO_DATABASE_URL", None)
    with psycopg.connect(server_url, autocommit=True) as c:
        c.execute(f"DROP DATABASE {name} WITH (FORCE)")


@pytest.fixture(scope="session")
def bucket():
    """Kho chứng từ trên S3 giả (moto), nói chuyện qua HTTP như S3 thật."""
    from moto.server import ThreadedMotoServer

    from finco.web.documents import DocumentStore

    server = ThreadedMotoServer(port=0, verbose=False)
    server.start()
    host, port = server.get_host_and_port()
    old = {k: os.environ.get(k) for k in ("AWS_ENDPOINT_URL_S3", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_PROFILE")}
    os.environ.update(AWS_ENDPOINT_URL_S3=f"http://127.0.0.1:{port}", AWS_ACCESS_KEY_ID="x", AWS_SECRET_ACCESS_KEY="y")
    os.environ.pop("AWS_PROFILE", None)
    store = DocumentStore("finco-docs-test", "ap-south-1")
    store.client.create_bucket(Bucket=store.bucket, CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
    for k, v in old.items():
        os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    yield store
    server.stop()


@pytest.fixture
def repo(database):
    with psycopg.connect(database) as c:
        c.execute("TRUNCATE users, applications CASCADE")
    db.load_applications()
    pool = make_pool()
    pool.open(wait=True)
    r = Repo(pool)
    r.upsert_user("u1", "vuong", "officer")
    r.upsert_user("u2", "dat", "officer")
    yield r
    pool.close()


def new_run(repo, user="u1", kind="underwrite", app_id="APP-014", question=None, key=None, per_hour=100, cap=10**9):
    return repo.create_run(user=user, kind=kind, app_id=app_id, question=question, idempotency_key=key,
                           runs_per_hour=per_hour, daily_token_cap=cap)


def script(*turns):
    """LLM giả: mỗi phần tử là một lượt, gồm chuỗi trả lời, list[(tool, args)], hoặc exception."""
    queue = list(turns)
    calls = []

    def llm(messages, tools, model):
        calls.append((messages, tools))
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        usage = Usage(1, 100, 10, 100)
        if isinstance(item, str):
            return ChatTurn(content=item, tool_calls=[], usage=usage)
        return ChatTurn(content="", usage=usage, tool_calls=[
            ToolCall(id=f"c{i}", name=n, arguments=json.dumps({"thought": "t", **a})) for i, (n, a) in enumerate(item)])

    llm.calls = calls
    return llm
