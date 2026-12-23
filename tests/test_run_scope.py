"""Các chốt an toàn khi agent chạy cho web: khóa theo hồ sơ, ẩn họ tên, embedding từ xa, báo từng bước.

    python -m unittest tests.test_run_scope -v
"""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT))

from eval.sandbox_db import isolated_db_sandbox  # noqa: E402
from finco import tools  # noqa: E402
from finco.agent import Agent  # noqa: E402
from finco.llm import ChatTurn, ToolCall  # noqa: E402
from finco.rag import dense  # noqa: E402
from finco.types import Application, Usage  # noqa: E402


def env(**kw):
    return mock.patch.dict(os.environ, kw)


class Scope(unittest.TestCase):
    def setUp(self):
        tools.reset_session_state()
        self.addCleanup(tools.reset_session_state)

    def every_tool(self, app_id):
        return [
            tools.get_application(app_id),
            tools.calc_dti(app_id, "0.17"),
            tools.submit_decision(app_id, "reject", "Lý do", ["CP-06 v1"], ["OVERDUE"]),
            tools.get_decision(app_id),
        ]

    def test_other_application_is_blocked_in_every_tool(self):
        with isolated_db_sandbox():
            with env(FINCO_SCOPE_APP_ID="APP-001"):
                for out in self.every_tool("app-003"):
                    self.assertIn("ngoài phạm vi", out)
                self.assertNotIn("Error", tools.get_application("app-001"))
            self.assertIn("chưa có quyết định", tools.get_decision("APP-003"))  # không có gì được ghi

    def test_empty_scope_blocks_every_application(self):
        with isolated_db_sandbox(), env(FINCO_SCOPE_APP_ID=""):
            for out in self.every_tool("APP-001"):
                self.assertIn("ngoài phạm vi", out)

    def test_no_scope_keeps_cli_behaviour(self):
        with isolated_db_sandbox():
            self.assertIn("APP-003", tools.get_application("APP-003"))


class MaskPii(unittest.TestCase):
    APP = Application(
        app_id="APP-900", applicant_name="Nguyễn Văn An", age=30, product="FinCo Easy", amount=1, term_months=12,
        income_type="salary", monthly_income=1, supplementary_income=0, existing_debt_monthly=0, is_employee=False,
        overdue_30d_12m=False, submitted_date="2025-05-01", note="Anh nguyễn văn an vay sửa nhà",
    )

    def test_name_is_removed_from_name_and_note(self):
        with env(FINCO_MASK_PII="1"):
            out = tools.render_application(self.APP)
        self.assertNotIn("nguyễn văn an", out.lower())
        self.assertIn("vay sửa nhà", out)

    def test_off_by_default(self):
        self.assertIn("Tên khách hàng: Nguyễn Văn An", tools.render_application(self.APP))


class RemoteEmbedding(unittest.TestCase):
    """Dịch vụ embed_server và client trong dense.embed khớp giao thức (mô hình giả)."""

    def test_roundtrip_and_limits(self):
        from starlette.testclient import TestClient

        from finco import embed_server

        def fake(texts):
            return np.array([[len(t), 0.1, -1e-7] for t in texts], dtype=np.float32)

        with mock.patch.object(embed_server.dense, "embed", fake), TestClient(embed_server.app) as server:
            self.assertEqual(server.get("/health").status_code, 200)
            for bad in ({}, {"texts": []}, {"texts": ["a"] * 17}, {"texts": [1]}, {"texts": "abc"}):
                self.assertEqual(server.post("/embed", json=bad).status_code, 400, bad)

            texts = ["x" * n for n in range(1, 40)]  # nhiều hơn một lô
            with mock.patch("httpx.Client") as cls:
                cls.return_value.__enter__.return_value.post = lambda url, json: server.post("/embed", json=json)
                out = dense._embed_remote("http://embed:8100/", texts)
        np.testing.assert_array_equal(out, fake(texts))


class StepCallback(unittest.TestCase):
    def test_steps_and_forced_qa_mode(self):
        seen, offered = [], []

        def llm(messages, tool_defs, model):
            offered.append({t["function"]["name"] for t in tool_defs})
            if len(offered) == 1:
                call = ToolCall(id="1", name="get_application", arguments='{"app_id": "APP-002", "thought": "x"}')
                return ChatTurn(content="", tool_calls=[call], usage=Usage(1, 1, 1, 1))
            return ChatTurn(content="xong", tool_calls=[], usage=Usage(1, 1, 1, 1))

        agent = Agent(verbose=False, llm=llm, on_step=seen.append)
        with isolated_db_sandbox():
            res = agent.run_sync("Q", question="Thẩm định APP-002 và ghi quyết định", underwrite=False,
                                 env={"FINCO_SCOPE_APP_ID": "APP-001"})
        self.assertTrue(res.success, res.error_message)
        self.assertNotIn("submit_decision", offered[0])  # hỏi đáp không bao giờ có tool ghi
        self.assertEqual([s.tool for s in seen], ["get_application"])
        self.assertIn("ngoài phạm vi", seen[0].result)  # env tới được tiến trình MCP


if __name__ == "__main__":
    unittest.main()
