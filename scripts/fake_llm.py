"""LLM giả tương thích OpenAI, để thử giao diện và test tải mà không tốn tiền. KHÔNG phải AI.

    python scripts/fake_llm.py            # cổng 8200; đặt GROQ_API_KEY=fake GROQ_BASE_URL=http://127.0.0.1:8200/v1
    FAKE_LLM_DELAY=2 FAKE_LLM_429=0.2     # độ trễ mỗi lần gọi (giây), tỷ lệ trả lỗi quá tải

Có cả hai kiểu API. Kiểu Responses (LLM_API=responses) từ chối những gì mô hình suy luận từ chối: có temperature,
hoặc gửi lại lời gọi tool mà thiếu phần suy luận đi kèm. Để thử cả đường Bedrock: LLM_PROVIDER=bedrock và
AWS_BEDROCK_BASE_URL=http://127.0.0.1:8200/v1.

Thẩm định: đi đúng trình tự tool rồi kết luận bằng cách so DTI với trần đọc được trong CP-01 (chỉ xét DTI).
Hỏi đáp: tra một lần rồi chép lại đoạn đầu tiên.
"""

import asyncio
import json
import os
import random
import re
import uuid

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

DELAY = float(os.getenv("FAKE_LLM_DELAY", "1"))
ERROR_RATE = float(os.getenv("FAKE_LLM_429", "0"))


def next_turn(messages: list[dict], tools: set[str]) -> tuple[str, dict] | str:
    """Tool kế tiếp (tên, tham số), hoặc câu trả lời cuối."""
    question = next(m["content"] for m in messages if m["role"] == "user")
    results = [m["content"] for m in messages if m["role"] == "tool"]
    if "submit_decision" not in tools:
        if not results:
            return "search_policy", {"query": question, "top_k": 3}
        return "**Trả lời từ LLM giả**, chép lại đoạn chính sách đầu tiên:\n\n" + results[0].split("\n\n[CP")[0]

    app_id = re.search(r"APP-\d+", question).group(0)
    n = len(results)
    date = re.search(r"Ngày nộp hồ sơ: (\S+)", results[0]).group(1) if n else ""
    if n == 0:
        return "get_application", {"app_id": app_id}
    if n == 1:
        return "search_policy", {"query": "Điều kiện vay, tỷ lệ nợ trên thu nhập (DTI) tối đa", "as_of_date": date}
    if n == 2:
        return "search_policy", {"query": "Biểu lãi suất FinCo Easy: lãi suất theo kỳ hạn vay", "as_of_date": date}
    if n == 3:
        term = int(re.search(r"Kỳ hạn vay: (\d+)", results[0]).group(1))
        rate = 0.14 if term <= 12 else 0.155 if term <= 24 else 0.17 if term <= 36 else 0.185
        return "calc_dti", {"app_id": app_id, "annual_rate": str(rate)}
    version = re.search(r"\[CP-01 (v\d+)", results[1])
    cap = re.search(r"\*\*(\d+)%\*\*", results[1])
    dti = re.search(r"\(([\d.]+)%\)", results[3])
    if n == 4:
        if not (version and cap and dti):
            return "submit_decision", {"app_id": app_id, "decision": "need_info", "reason": "LLM giả không đủ dữ liệu để kết luận.",
                                       "cited_docs": ["CP-02 v1"], "reason_codes": ["MISSING_DOCS"]}
        ok = float(dti.group(1)) <= float(cap.group(1))
        return "submit_decision", {
            "app_id": app_id, "decision": "approve" if ok else "reject",
            "reason": f"DTI {dti.group(1)}% {'không vượt' if ok else 'vượt'} trần {cap.group(1)}% của CP-01 {version.group(1)}.",
            "cited_docs": [f"CP-01 {version.group(1)}", "CP-03 v1", "CP-05 v1"], "reason_codes": ["APPROVED" if ok else "DTI_EXCEEDED"]}
    return "Đã ghi đề xuất và đọc lại khớp với nội dung đã gửi. (LLM giả)"


async def chat(request: Request) -> JSONResponse:
    body = await request.json()
    await asyncio.sleep(DELAY)
    if random.random() < ERROR_RATE:
        return JSONResponse({"error": {"message": "Rate limit reached", "type": "tokens"}}, 429, {"retry-after": "1"})
    turn = next_turn(body["messages"], {t["function"]["name"] for t in body.get("tools", [])})
    message = {"role": "assistant", "content": turn if isinstance(turn, str) else None}
    if not isinstance(turn, str):
        name, args = turn
        message["tool_calls"] = [{"id": f"call_{uuid.uuid4().hex[:8]}", "type": "function",
                                  "function": {"name": name, "arguments": json.dumps({"thought": "kịch bản", **args}, ensure_ascii=False)}}]
    prompt = sum(len(str(m.get("content") or "")) for m in body["messages"]) // 3
    return JSONResponse({
        "id": uuid.uuid4().hex, "object": "chat.completion", "created": 0, "model": body["model"],
        "choices": [{"index": 0, "message": message, "finish_reason": "stop" if isinstance(turn, str) else "tool_calls"}],
        "usage": {"prompt_tokens": prompt, "completion_tokens": 50, "total_tokens": prompt + 50}})


def check_responses(body: dict) -> str | None:
    """Lý do từ chối yêu cầu, hoặc None nếu hợp lệ."""
    if "temperature" in body or "top_p" in body:
        return "Unsupported parameter: 'temperature' is not supported with this model."
    if body.get("store") is not False:
        return "store phải là false"
    calls, thinking = set(), False
    for item in body["input"]:
        kind = item.get("type", "message")
        if kind == "reasoning":
            if not str(item.get("encrypted_content", "")).startswith("enc_"):
                return "reasoning thiếu encrypted_content"
            thinking = True
        elif kind == "function_call":
            if not thinking:
                return "function_call was provided without its required 'reasoning' item"
            calls.add(item["call_id"])
        elif kind == "function_call_output":
            if item["call_id"] not in calls:
                return f"No tool call found for function call output with call_id {item['call_id']}."
            thinking = False
    return None


async def responses(request: Request) -> JSONResponse:
    body = await request.json()
    await asyncio.sleep(DELAY)
    if random.random() < ERROR_RATE:
        return JSONResponse({"error": {"message": "Too many tokens, please wait before trying again."}}, 429, {"retry-after": "1"})
    if problem := check_responses(body):
        return JSONResponse({"error": {"message": problem, "type": "invalid_request_error"}}, 400)
    messages = [{"role": "tool", "content": i["output"]} if i.get("type") == "function_call_output" else i
                for i in body["input"] if i.get("role") or i.get("type") == "function_call_output"]
    turn = next_turn(messages, {t["name"] for t in body.get("tools", [])})
    uid = uuid.uuid4().hex[:8]
    if isinstance(turn, str):
        item = {"id": f"msg_{uid}", "type": "message", "role": "assistant", "status": "completed",
                "content": [{"type": "output_text", "text": turn, "annotations": []}]}
    else:
        name, args = turn
        item = {"id": f"fc_{uid}", "type": "function_call", "status": "completed", "call_id": f"call_{uid}", "name": name,
                "arguments": json.dumps({"thought": "kịch bản", **args}, ensure_ascii=False)}
    prompt = sum(len(str(m.get("content") or "")) for m in messages) // 3
    return JSONResponse({
        "id": f"resp_{uid}", "object": "response", "created_at": 0, "model": body["model"], "status": "completed", "error": None,
        "incomplete_details": None, "tool_choice": "auto", "tools": [], "parallel_tool_calls": True,
        "output": [{"id": f"rs_{uid}", "type": "reasoning", "summary": [], "encrypted_content": f"enc_{uid}"}, item],
        "usage": {"input_tokens": prompt, "input_tokens_details": {"cached_tokens": prompt // 2}, "output_tokens": 80,
                  "output_tokens_details": {"reasoning_tokens": 30}, "total_tokens": prompt + 80}})


app = Starlette(routes=[Route("/v1/chat/completions", chat, methods=["POST"]),
                        Route("/v1/responses", responses, methods=["POST"])])

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8200, log_level="warning")
