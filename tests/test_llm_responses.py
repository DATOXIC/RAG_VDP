"""LLM_API=responses (GPT-5.x) và LLM_PROVIDER=bedrock: đổi định dạng, giữ phần suy luận, ký yêu cầu bằng quyền AWS."""
import io
import json
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
from openai import BadRequestError, RateLimitError
from openai.types.responses import Response

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from finco import llm  # noqa: E402
from finco.types import Usage  # noqa: E402

ENV = {"LLM_PROVIDER": "", "LLM_API": "responses", "LLM_REASONING": "", "FINCO_CRITIC_PROVIDER": "",
       "FINCO_CRITIC_BASE_URL": "", "FINCO_CRITIC_API_KEY": "", "FINCO_CRITIC_MODEL": ""}
MSGS = [{"role": "system", "content": "luật"}, {"role": "user", "content": "xin chào"}]
TOOLS = [{"type": "function", "function": {"name": "t", "description": "d", "parameters": {"type": "object", "properties": {}}}}]
REASONING = {"id": "rs_1", "type": "reasoning", "summary": [], "encrypted_content": "enc"}
CALL = {"id": "fc_1", "type": "function_call", "status": "completed", "call_id": "call_1", "name": "t", "arguments": '{"a": 1}'}


def text_item(text):
    return {"id": "m", "type": "message", "role": "assistant", "status": "completed",
            "content": [{"type": "output_text", "text": text, "annotations": []}]}


def response(*output, status="completed", **kw):
    """Response thật của SDK, để bắt được sai khác tên trường."""
    return Response.model_validate({
        "id": "r", "object": "response", "created_at": 0, "model": "m", "status": status, "output": list(output),
        "tool_choice": "auto", "tools": [], "parallel_tool_calls": True,
        "usage": {"input_tokens": 100, "input_tokens_details": {"cached_tokens": 60, "cache_write_tokens": 0}, "output_tokens": 50,
                  "output_tokens_details": {"reasoning_tokens": 30}, "total_tokens": 150}, **kw})


class Base(unittest.TestCase):
    env: dict = {}

    def setUp(self):
        for p in (patch.dict("os.environ", {**ENV, **self.env}), patch("finco.llm.time.sleep"),
                  patch.object(llm, "_CLIENT", None), patch.object(llm, "_CRITIC_CLIENT", None)):
            p.start()
            self.addCleanup(p.stop)

    def call(self, *outcomes, messages=MSGS, tools=TOOLS, **kw):
        self.client = MagicMock()
        self.client.responses.create.side_effect = list(outcomes)
        with patch("finco.llm.get_client", return_value=self.client), redirect_stderr(io.StringIO()):
            return llm.call_llm(messages, tools, **kw)

    def sent(self):
        return self.client.responses.create.call_args.kwargs


class TestRequest(Base):
    def test_request_fits_reasoning_model(self):
        self.call(response(text_item("ok")), max_tokens=500, model="m-test", timeout=7.0)
        sent = self.sent()
        self.assertNotIn("temperature", sent)
        self.assertIs(sent["store"], False)
        self.assertEqual(sent["reasoning"], {"effort": "low"})
        self.assertEqual(sent["max_output_tokens"], 500 + llm.REASONING_RESERVE)
        self.assertEqual((sent["model"], sent["timeout"]), ("m-test", 7.0))
        self.assertEqual(sent["tools"], [{"type": "function", "strict": False, **TOOLS[0]["function"]}])
        self.client.chat.completions.create.assert_not_called()

    def test_no_reserve_when_reasoning_is_off(self):
        with patch.dict("os.environ", {"LLM_REASONING": "none"}):
            self.call(response(text_item("ok")), max_tokens=500)
        self.assertEqual(self.sent()["max_output_tokens"], 500)

    def test_bad_settings_fail_clearly(self):
        for name in ("LLM_REASONING", "LLM_API"):
            with self.subTest(name), patch.dict("os.environ", {name: "sai"}), self.assertRaisesRegex(ValueError, name):
                self.call(response(text_item("ok")))

    def test_chat_is_still_the_default(self):
        with patch.dict("os.environ", {"LLM_API": ""}):
            self.assertEqual(llm.llm_api(), "chat")

    def test_critic_with_own_endpoint_keeps_chat(self):
        self.assertEqual(llm.llm_api("critic"), "responses")
        with patch.dict("os.environ", {"FINCO_CRITIC_BASE_URL": "http://h/v1", "FINCO_CRITIC_API_KEY": "k"}):
            self.assertEqual(llm.llm_api("critic"), "chat")


class TestResponse(Base):
    def test_tool_call_and_usage(self):
        turn = self.call(response(REASONING, CALL))
        self.assertEqual([(c.id, c.name, c.args) for c in turn.tool_calls], [("call_1", "t", {"a": 1})])
        self.assertEqual(turn.usage, Usage(1, 100, 50, 100, cached_tokens=60, reasoning_tokens=30))
        self.assertEqual(turn.finish_reason, "tool_calls")

    def test_reasoning_is_replayed_next_turn(self):
        turn = self.call(response(REASONING, CALL))
        history = [*MSGS, turn.to_assistant_message(), {"role": "tool", "tool_call_id": "call_1", "content": "kết quả"}]
        self.call(response(text_item("xong")), messages=history)
        self.assertEqual(self.sent()["input"], [
            *MSGS, REASONING, CALL, {"type": "function_call_output", "call_id": "call_1", "output": "kết quả"}])

    def test_history_from_chat_api_is_converted(self):
        old = llm.ChatTurn(content="nghĩ", tool_calls=[llm.ToolCall(id="c9", name="t", arguments='{"a": 1}')])
        self.call(response(text_item("ok")), messages=[*MSGS, old.to_assistant_message()])
        self.assertEqual(self.sent()["input"][2:], [
            {"role": "assistant", "content": "nghĩ"},
            {"type": "function_call", "call_id": "c9", "name": "t", "arguments": '{"a": 1}'}])

    def test_refusal_is_returned_as_text(self):
        item = text_item("")
        item["content"] = [{"type": "refusal", "refusal": "Tôi không thể trả lời."}]
        self.assertEqual(self.call(response(item)).content, "Tôi không thể trả lời.")

    def test_cut_during_reasoning_is_an_error_with_hint(self):
        with self.assertRaisesRegex(llm.EmptyResponseError, "LLM_REASONING_RESERVE"):
            self.call(response(REASONING, status="incomplete", incomplete_details={"reason": "max_output_tokens"}))

    def test_half_written_tool_call_is_never_run(self):
        half = {**CALL, "status": "incomplete", "arguments": '{"a'}
        with self.assertRaises(llm.EmptyResponseError):
            self.call(response(REASONING, half, status="incomplete", incomplete_details={"reason": "max_output_tokens"}))

    def test_failed_response_is_an_error(self):
        with self.assertRaisesRegex(llm.EmptyResponseError, "quá tải"):
            self.call(response(status="failed", error={"code": "server_error", "message": "quá tải"}))

    def test_retries_throttling_but_not_bad_request(self):
        def err(cls, code):
            return cls("lỗi", response=httpx.Response(code, request=httpx.Request("POST", "http://x")), body=None)
        self.assertEqual(self.call(err(RateLimitError, 429), response(text_item("ok"))).content, "ok")
        with self.assertRaises(BadRequestError):
            self.call(err(BadRequestError, 400), response(text_item("ok")))


class TestReasoningTag(Base):
    """Bedrock trả phần suy luận của gpt-oss lẫn trong nội dung của Chat Completions."""
    env = {"LLM_API": "chat"}

    def chat(self, content):
        message = SimpleNamespace(content=content, tool_calls=None)
        self.client = MagicMock()
        self.client.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason="stop")], usage=None)
        with patch("finco.llm.get_client", return_value=self.client), redirect_stderr(io.StringIO()):
            return llm.call_llm(MSGS).content

    def test_reasoning_is_removed(self):
        self.assertEqual(self.chat("<reasoning>We\nneed</reasoning>Tối đa 60 tuổi."), "Tối đa 60 tuổi.")
        self.assertEqual(self.chat("Tối đa 60 tuổi."), "Tối đa 60 tuổi.")

    def test_reasoning_alone_is_not_an_answer(self):
        for content in ("<reasoning>xong</reasoning>", "<reasoning>bị cắt"):
            with self.assertRaises(llm.EmptyResponseError):
                self.chat(content)


class TestBedrockClient(Base):
    env = {"LLM_PROVIDER": "bedrock", "GROQ_API_KEY": "khoa-groq", "AWS_BEARER_TOKEN_BEDROCK": "khoa-ngan-han",
           "BEDROCK_REGION": "", "AWS_REGION": "", "AWS_DEFAULT_REGION": "", "AWS_BEDROCK_BASE_URL": ""}

    def test_default_region_and_no_sdk_retries(self):
        client = llm.get_client()
        self.assertEqual(str(client.base_url).rstrip("/"), "https://bedrock-runtime.ap-south-1.amazonaws.com/openai/v1")
        self.assertEqual(client.max_retries, 0)

    def test_region_can_differ_from_server_region(self):
        with patch.dict("os.environ", {"AWS_REGION": "ap-south-1", "BEDROCK_REGION": "ap-northeast-1"}):
            self.assertIn("ap-northeast-1", str(llm.get_client().base_url))


try:
    import botocore.session  # noqa: F401
    HAS_BOTOCORE = True
except ImportError:
    HAS_BOTOCORE = False


@unittest.skipUnless(HAS_BOTOCORE, "cần botocore")
class TestBedrockSigning(Base):
    env = {**TestBedrockClient.env, "AWS_BEARER_TOKEN_BEDROCK": ""}

    def test_request_is_signed_with_aws_credentials(self):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        seen = {}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.update(path=self.path, auth=self.headers["Authorization"], token=self.headers["X-Amz-Security-Token"],
                            body=json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                data = response(text_item("ok")).model_dump_json().encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        creds = {"AWS_ACCESS_KEY_ID": "AKIDTEST", "AWS_SECRET_ACCESS_KEY": "s", "AWS_SESSION_TOKEN": "phien",
                 "AWS_BEDROCK_BASE_URL": f"http://127.0.0.1:{server.server_port}/openai/v1"}
        with patch.dict("os.environ", creds):
            self.assertEqual(llm.call_llm(MSGS, model="luna").content, "ok")
        self.assertEqual(seen["path"], "/openai/v1/responses")
        self.assertRegex(seen["auth"], r"^AWS4-HMAC-SHA256 Credential=AKIDTEST/\d+/ap-south-1/bedrock/aws4_request")
        self.assertEqual(seen["token"], "phien")
        self.assertEqual(seen["body"]["model"], "luna")

    def test_not_logged_in_is_explained(self):
        with patch("botocore.session.Session", return_value=SimpleNamespace(get_credentials=lambda: None)):
            with self.assertRaisesRegex(ValueError, "aws login"):
                llm.get_client()


if __name__ == "__main__":
    unittest.main()
