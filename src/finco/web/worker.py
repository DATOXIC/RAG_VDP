"""Worker: nhận lượt chạy, chạy agent và lưu từng bước. Chạy: python -m finco.web.worker

Mỗi lượt mở một tiến trình MCP riêng (Agent.run làm sẵn) vì finco.tools giữ trạng thái toàn cục.
Nhận SIGTERM thì thôi nhận việc mới và chạy nốt việc dở; bị giết giữa chừng thì lease hết hạn và việc được nhận lại.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import signal
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

import httpx

from finco.agent import Agent, AgentRunResult
from finco.types import LogLine
from finco.web import queue as queue_mod
from finco.web.repo import LEASE_SECONDS, MAX_ATTEMPTS, LostLease, Repo, make_pool

log = logging.getLogger("finco.worker")

RUN_TIMEOUT = float(os.getenv("FINCO_RUN_TIMEOUT", "900"))
RETRY_DELAYS = (30, 120)  # giây chờ trước lần thử 2 và 3
RETRIEVAL_DOWN = "Error: truy xuất thất bại"  # tiền tố do finco.rag.retriever trả khi index/embedding lỗi
_HTTP_CODE = re.compile(r"(?:Error code: |HTTP )(\d{3})")


def classify(error: str) -> tuple[str, bool]:
    """(mã lỗi cho giao diện, có nên thử lại không) từ error_message của agent."""
    if "MAX_STEPS" in error:
        return "no_result", False
    m = _HTTP_CODE.search(error)
    code = int(m.group(1)) if m else None
    if code == 413:
        return "too_large", False
    if code in (400, 401, 403, 404, 422) or "Thiếu API Key" in error:
        return "llm_config", False
    if code is not None or "Lỗi gọi LLM" in error:
        return "llm_busy", True
    return "internal", True


# Có file này nghĩa là worker đã nối được DB và dịch vụ embedding; healthcheck trong deploy/compose.yml đọc nó.
READY_FILE = Path(tempfile.gettempdir()) / "finco-worker-ready"


class Worker:
    def __init__(self, repo: Repo, queue: Any, make_agent: Optional[Callable[[Callable[[LogLine], None]], Agent]] = None):
        self.repo, self.queue = repo, queue
        self.make_agent = make_agent or (lambda on_step: Agent(verbose=False, on_step=on_step))
        self.stopping = threading.Event()

    # ------------------------------------------------------------------ một lượt chạy
    def process(self, run: dict) -> None:
        started, steps, lost = time.monotonic(), 0, threading.Event()

        def on_step(line: LogLine) -> None:
            nonlocal steps
            if lost.is_set():
                raise LostLease(str(run["id"]))
            steps += 1
            self.repo.add_step(run, steps, line.tool, line.args, line.result)
            if line.tool == "search_policy" and line.result.startswith(RETRIEVAL_DOWN):
                raise RuntimeError(line.result[:300])  # hạ tầng hỏng: không để AI kết luận khi thiếu căn cứ

        agent = self.make_agent(on_step)
        env = {
            "FINCO_RUN_ID": str(run["id"]),
            "FINCO_RUN_ATTEMPT": str(run["attempt"]),
            "FINCO_SCOPE_APP_ID": run["app_id"] or "",
            "FINCO_MASK_PII": "1",
        }
        done = threading.Event()
        beat = threading.Thread(target=self._heartbeat, args=(run, done, lost), daemon=True)
        beat.start()
        history = self.repo.thread_history(run) if run["kind"] == "question" else []
        try:
            result = asyncio.run(asyncio.wait_for(agent.run(
                run["app_id"] or "Q", question=run["question"], question_id=str(run["id"]),
                underwrite=run["kind"] == "underwrite", env=env, history=history), RUN_TIMEOUT))
        except TimeoutError:
            result = AgentRunResult(app_id=run["app_id"] or "Q", success=False, error_message="timeout")
        finally:
            done.set()
            beat.join()

        if lost.is_set():
            log.warning("run=%s attempt=%s mất quyền xử lý, bỏ kết quả", run["id"], run["attempt"])
            return
        status, code = self._finish(run, result, agent.model)
        # Không ghi câu hỏi, câu trả lời hay thông tin hồ sơ vào log.
        log.info("run=%s kind=%s attempt=%s status=%s code=%s seconds=%.1f steps=%s llm_calls=%s tokens=%s",
                 run["id"], run["kind"], run["attempt"], status, code, time.monotonic() - started, steps,
                 result.usage.calls, result.usage.prompt_tokens + result.usage.completion_tokens)

    def _finish(self, run: dict, result: AgentRunResult, model: str) -> tuple[str, Optional[str]]:
        common = {"usage": result.usage, "model": model}
        if result.success and run["kind"] == "underwrite" and not self.repo.has_recommendation(run):
            result.success, result.error_message = False, "MAX_STEPS: agent kết thúc mà không ghi đề xuất"
        if result.success:
            self.repo.finish(run, status="succeeded", answer=result.final_answer, **common)
            return "succeeded", None

        error = result.error_message or "không rõ"
        code, retry = ("timeout", False) if error == "timeout" else classify(error)
        if retry and run["attempt"] < MAX_ATTEMPTS:
            delay = RETRY_DELAYS[min(run["attempt"], len(RETRY_DELAYS)) - 1]
            self.repo.finish(run, status="queued", error_code=code, error_detail=error, retry_in=delay, **common)
            self._notify(str(run["id"]), delay)
            return "queued", code
        self.repo.finish(run, status="failed", error_code=code, error_detail=error, **common)
        return "failed", code

    def _notify(self, run_id: str, delay: float) -> None:
        try:
            self.queue.send(run_id, delay)
        except Exception:
            log.exception("Không gửi được tin nhắn cho lượt chạy %s; sẽ được nhặt khi quét DB", run_id)

    def _heartbeat(self, run: dict, done: threading.Event, lost: threading.Event) -> None:
        while not done.wait(LEASE_SECONDS / 4):
            try:
                self.repo.heartbeat(run)
            except LostLease:
                lost.set()
                return
            except Exception:  # DB chập chờn: thử lại ở nhịp sau, lease còn dư 3 nhịp
                log.exception("Không gia hạn được lượt chạy %s", run["id"])

    # ------------------------------------------------------------------ vòng lặp
    def step(self) -> bool:
        """Nhận và chạy tối đa một việc. Trả True nếu có việc."""
        message = self.queue.receive()
        run = None
        if message:
            run_id, handle = message
            run = self.repo.claim(run_id)
            self.queue.ack(handle)  # đã nhận, hoặc việc không còn cần ai làm; DB giữ phần còn lại
        if run is None:
            self.repo.fail_exhausted()
            run = self.repo.claim(grace=self.queue.sweep_grace)
        if run is None:
            return False
        try:
            self.process(run)
        except LostLease:
            log.warning("run=%s attempt=%s mất quyền xử lý", run["id"], run["attempt"])
        return True

    def loop(self) -> None:
        while not self.stopping.is_set():
            try:
                self.step()
            except Exception:
                log.exception("Lỗi vòng lặp worker, thử lại sau 5 giây")
                self.stopping.wait(5)


def wait_for_embed(url: str, timeout: float = 300) -> None:
    """Chờ dịch vụ embedding nạp xong mô hình, để lượt chạy đầu tiên không lỗi truy xuất."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            httpx.get(f"{url.rstrip('/')}/health", timeout=5).raise_for_status()
            return
        except httpx.HTTPError:
            if time.monotonic() > deadline:
                raise
            time.sleep(2)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if url := os.getenv("FINCO_EMBED_URL"):
        wait_for_embed(url)
    concurrency = int(os.getenv("FINCO_WORKERS", "2"))
    pool = make_pool(max_size=concurrency * 2 + 2)
    pool.open(wait=True, timeout=60)
    worker = Worker(Repo(pool), queue_mod.from_env())
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: worker.stopping.set())
    threads = [threading.Thread(target=worker.loop, name=f"worker-{i}") for i in range(concurrency)]
    for t in threads:
        t.start()
    log.info("worker sẵn sàng, %s luồng", concurrency)
    READY_FILE.touch()
    for t in threads:
        while t.is_alive():  # join có timeout để tín hiệu được xử lý trên Windows
            t.join(1)
    pool.close()


if __name__ == "__main__":
    main()
