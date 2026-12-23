"""LLM giả tương thích OpenAI, để thử giao diện và test tải mà không tốn tiền. KHÔNG phải AI.

    python scripts/fake_llm.py            # cổng 8200; đặt GROQ_BASE_URL=http://127.0.0.1:8200/v1
    FAKE_LLM_DELAY=2 FAKE_LLM_429=0.2     # độ trễ mỗi lần gọi (giây), tỷ lệ trả lỗi quá tải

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


app = Starlette(routes=[Route("/v1/chat/completions", chat, methods=["POST"])])

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8200, log_level="warning")
