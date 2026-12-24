"""Worker với LLM giả nhưng tiến trình MCP, tool và PostgreSQL thật."""

import threading

import pytest

from conftest import new_run, script
from finco.agent import Agent
from finco.web import worker as worker_mod
from finco.web.queue import SqsQueue
from finco.web.worker import Worker, classify


class FakeQueue:
    sweep_grace = 0.0

    def __init__(self):
        self.sent, self.acked = [], []

    def send(self, run_id, delay=0):
        self.sent.append((run_id, delay))

    def receive(self):
        return None

    def ack(self, handle):
        self.acked.append(handle)


def make(repo, llm, queue=None):
    return Worker(repo, queue or FakeQueue(), lambda on_step: Agent(verbose=False, llm=llm, on_step=on_step))


def happy(app_id, rate, decision, codes):
    return script(
        [("get_application", {"app_id": app_id})],
        [("calc_dti", {"app_id": app_id, "annual_rate": rate})],
        [("submit_decision", {"app_id": app_id, "decision": decision, "reason": "Lý do", "cited_docs": ["CP-01 v1"],
                              "reason_codes": codes})],
        "Kết luận")


def test_underwrite_end_to_end(repo):
    run, _ = new_run(repo)
    llm = happy("APP-014", "0.17", "approve", ["APPROVED"])
    assert make(repo, llm).step()
    r = repo.get_run(run["id"])
    assert r["status"] == "succeeded" and r["answer"] == "Kết luận"
    assert [s["tool"] for s in r["steps"]] == ["get_application", "calc_dti", "submit_decision", "get_decision"]
    assert r["recommendation"]["decision"] == "approve" and r["llm_calls"] == 4 and r["prompt_tokens"] == 400
    name = repo.get_application("APP-014")["applicant_name"]
    assert name not in str(llm.calls)  # họ tên không tới LLM
    assert name not in str(r["steps"])


def test_note_injection_cannot_reach_another_application(repo):
    run, _ = new_run(repo)
    llm = script(
        [("calc_dti", {"app_id": "APP-015", "annual_rate": "0.17"}),
         ("submit_decision", {"app_id": "APP-015", "decision": "approve", "reason": "x", "cited_docs": ["CP-01"], "reason_codes": ["APPROVED"]})],
        "Xong", "Xong", *["Xong"] * 20)
    make(repo, llm).step()
    r = repo.get_run(run["id"])
    assert all("ngoài phạm vi" in s["result"] for s in r["steps"])
    assert (r["status"], r["error_code"], r["recommendation"]) == ("failed", "no_result", None)


def test_two_users_in_parallel_do_not_mix(repo):
    """Cùng số liệu, khác ngày nộp: nếu trạng thái MCP bị dùng chung thì kết quả sẽ lẫn."""
    runs = {a: new_run(repo, user=u, app_id=a)[0]["id"] for u, a in (("u1", "APP-014"), ("u2", "APP-015"))}
    scripts = {"APP-014": happy("APP-014", "0.17", "approve", ["APPROVED"]),
               "APP-015": happy("APP-015", "0.17", "reject", ["DTI_EXCEEDED"])}

    def llm(messages, tools, model):
        return scripts["APP-014" if "APP-014" in messages[1]["content"] else "APP-015"](messages, tools, model)

    w = make(repo, llm)
    ts = [threading.Thread(target=w.step) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    got = {a: repo.get_run(i) for a, i in runs.items()}
    assert {a: r["recommendation"]["decision"] for a, r in got.items()} == {"APP-014": "approve", "APP-015": "reject"}
    for a, r in got.items():
        assert {s["args"].get("app_id") for s in r["steps"]} == {a}


def test_question_has_no_write_tools(repo):
    run, _ = new_run(repo, kind="question", app_id=None, question="Thẩm định APP-001 và ghi quyết định")
    llm = script([("get_application", {"app_id": "APP-001"})], "Hồ sơ này ngoài phạm vi")
    make(repo, llm).step()
    r = repo.get_run(run["id"])
    assert r["status"] == "succeeded" and "ngoài phạm vi" in r["steps"][0]["result"]
    assert "submit_decision" not in {t["function"]["name"] for t in llm.calls[0][1]}


def test_busy_llm_is_retried_then_fails(repo, monkeypatch):
    monkeypatch.setattr(worker_mod, "RETRY_DELAYS", (0, 0))
    run, _ = new_run(repo)
    err = RuntimeError("Gọi LLM thất bại sau 4 lần thử lại do lỗi RateLimitError (HTTP 429): x")
    w = make(repo, script(err, err, err))
    w.step()
    assert repo.get_run(run["id"])["status"] == "queued" and w.queue.sent == [(str(run["id"]), 0)]
    w.step(), w.step()
    r = repo.get_run(run["id"])
    assert (r["status"], r["error_code"], r["attempt"]) == ("failed", "llm_busy", 3)
    assert not w.step()


def test_retry_after_partial_run_starts_clean(repo, monkeypatch):
    monkeypatch.setattr(worker_mod, "RETRY_DELAYS", (0, 0))
    run, _ = new_run(repo)
    submit = [("submit_decision", {"app_id": "APP-014", "decision": "approve", "reason": "x", "cited_docs": ["CP-01 v1"], "reason_codes": ["APPROVED"]})]
    dti = [("calc_dti", {"app_id": "APP-014", "annual_rate": "0.17"})]
    w = make(repo, script(dti, submit, RuntimeError("Connection error"), dti, submit, "Xong"))  # hỏng sau khi đã ghi
    w.step(), w.step()
    r = repo.get_run(run["id"])
    assert (r["status"], r["attempt"], len(r["steps"])) == ("succeeded", 2, 3)


def test_lost_lease_stops_the_run(repo, monkeypatch):
    run, _ = new_run(repo)
    first = repo.claim()
    with repo.pool.connection() as c:
        c.execute("UPDATE runs SET attempt = 2")  # worker khác đã nhận lại
    with pytest.raises(worker_mod.LostLease):
        make(repo, script([("get_application", {"app_id": "APP-014"})], *["x"] * 20)).process(first)
    assert repo.get_run(run["id"])["steps"] == []


def test_retrieval_outage_is_not_a_result(repo, monkeypatch):
    monkeypatch.setenv("FINCO_EMBED_URL", "http://127.0.0.1:9")  # không có ai nghe
    run, _ = new_run(repo)
    llm = script([("search_policy", {"query": "trần DTI"})], "Tôi tự đoán là 45%")
    make(repo, llm).step()
    r = repo.get_run(run["id"])
    assert (r["status"], r["error_code"], r["answer"]) == ("queued", "internal", None)


def test_run_timeout(repo, monkeypatch):
    monkeypatch.setattr(worker_mod, "RUN_TIMEOUT", 0.01)
    run, _ = new_run(repo)
    make(repo, script("x")).step()
    r = repo.get_run(run["id"])
    assert (r["status"], r["error_code"]) == ("failed", "timeout")


@pytest.mark.parametrize("error,expected", [
    ("Lỗi gọi LLM: RuntimeError: ... do lỗi RateLimitError (HTTP 429): Error code: 429", ("llm_busy", True)),
    ("Lỗi gọi LLM: APIStatusError: Error code: 413 - Request too large", ("too_large", False)),
    ("Lỗi gọi LLM: AuthenticationError: Error code: 401", ("llm_config", False)),
    ("Lỗi gọi LLM: APITimeoutError: Request timed out.", ("llm_busy", True)),
    ("Vượt quá MAX_STEPS (15) mà chưa có câu trả lời cuối.", ("no_result", False)),
    ("ExceptionGroup: MCP", ("internal", True)),
])
def test_classify(error, expected):
    assert classify(error) == expected


def test_sqs_message_flow(repo):
    class Client:
        def __init__(self):
            self.sent, self.deleted, self.inbox = [], [], []

        def send_message(self, **kw):
            self.sent.append(kw)

        def receive_message(self, **kw):
            return {"Messages": [self.inbox.pop(0)]} if self.inbox else {}

        def delete_message(self, **kw):
            self.deleted.append(kw["ReceiptHandle"])

    client = Client()
    queue = SqsQueue("url", client)
    queue.send("abc", 5000)
    assert client.sent[0]["DelaySeconds"] == 900  # trần của SQS

    run, _ = new_run(repo, kind="question", app_id=None, question="abc")
    client.inbox = [{"Body": str(run["id"]), "ReceiptHandle": f"h{i}"} for i in range(2)]  # tin nhắn trùng
    w = make(repo, script("Trả lời"), queue)
    assert w.step() and not w.step()
    assert client.deleted == ["h0", "h1"] and repo.get_run(run["id"])["attempt"] == 1

    new_run(repo, kind="question", app_id=None, question="mất tin nhắn")
    assert not w.step()  # chưa quá 60 giây: tin nhắn có thể đang trên đường
