import json
import os
import random
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv
from openai import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    NotFoundError,
    OpenAI,
    PermissionDeniedError,
    RateLimitError,
)

from finco.types import Usage

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env")

PROMPTS_DIR = REPO_ROOT / "prompts"
DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
DEFAULT_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "2000"))  # hạ xuống khi server có ngữ cảnh nhỏ (vLLM 8k)
DEFAULT_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "60"))  # giây cho một lần gọi, để một lần treo không làm treo cả lượt
DEFAULT_BEDROCK_REGION = "ap-south-1"
# Chỉ dùng với LLM_API=responses: token suy luận tính chung vào giới hạn đầu ra nên phải chừa thêm chỗ.
REASONING_RESERVE = int(os.getenv("LLM_REASONING_RESERVE", "6000"))
REASONING_EFFORTS = ("none", "low", "medium", "high", "xhigh", "max")
MAX_RETRY_AFTER = 60.0    # Retry-After lớn hơn mức này thì chỉ chờ tối đa bằng mức này
# Hết hạn mức TOKEN/NGÀY (TPD): thử lại sau vài giây vô ích. Server báo rõ "try again in 9m15s" nên chờ
# đúng thời gian đó (không đốt lần retry), nhưng không chờ quá MAX_DAILY_WAIT: lâu hơn thì dừng ngay.
MAX_DAILY_WAIT = float(os.getenv("LLM_MAX_DAILY_WAIT", "1800"))
MAX_DAILY_WAITS = 12
_TRY_AGAIN = re.compile(r"try again in\s+((?:\d+h)?(?:\d+m(?!s))?(?:[\d.]+s(?!\w))?(?:[\d.]+ms)?)", re.IGNORECASE)

_RETRY = (RateLimitError, APITimeoutError, APIConnectionError, InternalServerError)
_NO_RETRY = (AuthenticationError, BadRequestError, PermissionDeniedError, NotFoundError)
_CLIENT: Optional[OpenAI] = None



class EmptyResponseError(RuntimeError):
    """LLM trả về phản hồi không dùng được (không có choices, hoặc nội dung rỗng)."""

def _extra_content(raw_tool_call: Any) -> Optional[dict]:
    """Lấy extra_content nếu sử dụng model khác (Gemini cần gửi lại để chạy tốt cùng OpenAI)"""

    extra = getattr(raw_tool_call, "model_extra", None)
    if isinstance(extra, dict) and extra.get("extra_content") is not None:
        return extra["extra_content"]
    return getattr(raw_tool_call, "extra_content", None)


def _parse_args(raw: str) -> tuple[dict, str]:
    """Parse chuỗi JSON tham số: trả (dict, '') hoặc ({}, 'Error: ...')."""
    try:
        args = json.loads((raw or "").strip() or "{}")
        if not isinstance(args, dict):
            return {}, 'Error: Tham số gọi tool phải là một đối tượng JSON dạng {"tên": giá_trị}.'
        return args, ""
    except json.JSONDecodeError as e:
        return {}, f"Error: Tham số gọi tool không phải JSON hợp lệ ({e})."


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str = "{}"                                         # Chuỗi thô (để tương thích test)
    args: dict = field(default_factory=dict, compare=False)      # Dict đã parse (cho agent)
    error: Optional[str] = field(default=None, compare=False)    # Báo lỗi nếu JSON hỏng
    #TRƯỜNG LẠ
    extra_content: Optional[dict] = field(default=None, compare=False)

    # Tự parse khi khởi tạo CLASS
    def __post_init__(self):
        """Tự động parse arguments sang args và error nếu chưa có."""
        if not self.args and not self.error and self.arguments:
            parsed, err = _parse_args(self.arguments)
            self.args = parsed
            self.error = err or None

@dataclass
class ChatTurn:
    """Một lượt trả lời của model: văn bản và/hoặc các lời gọi tool, kèm Usage của lần gọi."""
    
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=lambda: Usage(0, 0, 0, 0))
    finish_reason: Optional[str] = None
    # Nguyên các mục model trả về (chỉ với Responses API), gồm phần suy luận đã mã hóa phải gửi lại ở lượt sau.
    response_items: Optional[list[dict[str, Any]]] = None

    def __iter__(self):
        """Cho phép unpack kiểu tuple: content, usage = call_llm(...) khi chat văn bản."""
        return iter((self.content, self.usage))
    
    def to_assistant_message(self) -> dict[str, Any]:
        """Tự biến thành dict OpenAI để append thẳng vào messages của Agent."""
        msg: dict[str, Any] = {"role": "assistant", "content": self.content or None}
        if self.tool_calls:
            msg["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.name,
                        "arguments": json.dumps(tc.args, ensure_ascii=False) if not tc.error else "{}"
                    },
                    **({"extra_content": tc.extra_content} if tc.extra_content else {}),
                }
                for tc in self.tool_calls
            ]
        if self.response_items:
            msg["response_items"] = self.response_items
        return msg
    
_CRITIC_CLIENT: Optional[OpenAI] = None

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GEMINI_DEFAULT_MODEL = "gemini-3.5-flash"


def critic_endpoint() -> Optional[tuple[str, str]]:
    """(api_key, base_url) riêng cho Critic, hoặc None nếu dùng chung endpoint với Actor.
    """
    if os.getenv("FINCO_CRITIC_PROVIDER", "").strip().lower() == "gemini":
        key = os.getenv("GEMINI_API_KEY")
        if not key:
            raise ValueError("FINCO_CRITIC_PROVIDER=gemini nhưng thiếu GEMINI_API_KEY trong .env.")
        return key, os.getenv("FINCO_CRITIC_BASE_URL") or GEMINI_BASE_URL

    base, key = os.getenv("FINCO_CRITIC_BASE_URL"), os.getenv("FINCO_CRITIC_API_KEY")

    if base and key:
        return key, base
    return None


def critic_default_model() -> Optional[str]:
    """Model mặc định của Critic khi gọi với profile='critic' (None = dùng LLM_MODEL như Actor)."""
    m = os.getenv("FINCO_CRITIC_MODEL")
    if m:
        return m

    if os.getenv("FINCO_CRITIC_PROVIDER", "").strip().lower() == "gemini":
        return GEMINI_DEFAULT_MODEL

    return None


def llm_api(profile: Optional[str] = None) -> str:
    """Kiểu API để gọi: 'chat' (Chat Completions, mặc định) hoặc 'responses'. Critic có endpoint riêng luôn dùng 'chat'."""
    if profile == "critic" and critic_endpoint() is not None:
        return "chat"
    api = os.getenv("LLM_API", "").strip().lower() or "chat"
    if api not in ("chat", "responses"):
        raise ValueError(f"LLM_API phải là 'chat' hoặc 'responses', không phải {api!r}.")
    return api


def _bedrock_client() -> OpenAI:
    """Client gọi Amazon Bedrock. SDK ký từng yêu cầu bằng quyền AWS của máy (phiên đăng nhập hoặc IAM role),
    nên không có khóa nào để lưu hay hết hạn. Có AWS_BEARER_TOKEN_BEDROCK thì SDK dùng khóa đó."""
    from openai.providers import bedrock

    region = (os.getenv("BEDROCK_REGION") or os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")
              or DEFAULT_BEDROCK_REGION)
    options: dict[str, Any] = {}
    if not os.getenv("AWS_BEARER_TOKEN_BEDROCK"):
        try:
            from botocore.exceptions import BotoCoreError
            from botocore.session import Session
        except ImportError:
            raise ValueError('LLM_PROVIDER=bedrock cần botocore: pip install "openai[bedrock]".') from None
        try:
            credentials = Session().get_credentials()
        except BotoCoreError as e:
            raise ValueError(f"Không lấy được quyền AWS ({e}). Đăng nhập lại bằng `aws login`.") from e
        if credentials is None:
            raise ValueError("Chưa đăng nhập AWS: chạy `aws login` và đặt AWS_PROFILE (xem deploy/HUONG_DAN.md).")
        options["credential_provider"] = lambda: credentials  # botocore tự làm mới khi gần hết hạn

    return OpenAI(provider=bedrock(endpoint="runtime", region=region, **options), max_retries=0, timeout=DEFAULT_TIMEOUT)


def get_client(profile: Optional[str] = None) -> OpenAI:
    """profile='critic': client riêng cho Critic nếu có cấu hình (critic_endpoint), không thì dùng chung."""
    global _CLIENT, _CRITIC_CLIENT
    if profile == "critic":
        ep = critic_endpoint()
        if ep is not None:
            if _CRITIC_CLIENT is None:
                _CRITIC_CLIENT = OpenAI(api_key=ep[0], base_url=ep[1], max_retries=0, timeout=DEFAULT_TIMEOUT)
            return _CRITIC_CLIENT

    if _CLIENT is None and os.getenv("LLM_PROVIDER", "").strip().lower() == "bedrock":
        _CLIENT = _bedrock_client()

    if _CLIENT is None:
        api_key = os.getenv("GROQ_API_KEY") or os.getenv("OPENAI_API_KEY")
        base_url = os.getenv("GROQ_BASE_URL") or os.getenv("OPENAI_BASE_URL") or DEFAULT_BASE_URL
        if not api_key:
            raise ValueError("Thiếu API Key! Vui lòng cấu hình GROQ_API_KEY hoặc OPENAI_API_KEY trong file .env.")

        _CLIENT = OpenAI(
            api_key=api_key,
            base_url=base_url,
            max_retries=0,
            timeout=DEFAULT_TIMEOUT
        )
        
    return _CLIENT

def merge_usage(*usages: Usage) -> Usage:
    """
    Gộp usage lại. Có thể truyền nhiều phần tử
    """
    return Usage(
        calls=sum(u.calls for u in usages),
        prompt_tokens=sum(u.prompt_tokens for u in usages),
        completion_tokens=sum(u.completion_tokens for u in usages),
        max_prompt=max((u.max_prompt for u in usages), default=0),
        cached_tokens=sum(u.cached_tokens for u in usages),
        reasoning_tokens=sum(u.reasoning_tokens for u in usages),
    )

def load_prompt(filename: str) -> str:
    """Nội dung file prompt trong thư mục prompts/."""
    path = PROMPTS_DIR / filename

    if not path.exists():
        raise FileNotFoundError(f"Không tìm thấy file prompt: {path}")
    return path.read_text(encoding="utf-8").strip()

def _daily_quota_wait(e: Exception) -> Optional[float]:
    """Số giây server yêu cầu chờ nếu lỗi là hết hạn mức token/NGÀY; None nếu không phải lỗi đó."""
    msg = str(e)
    if "per day" not in msg and "(TPD)" not in msg:
        return None

    m = _TRY_AGAIN.search(msg)
    if not m or not m.group(1):
        return float("inf")  # hết hạn mức ngày nhưng không biết bao giờ hồi

    total = 0.0
    for num, unit in re.findall(r"([\d.]+)(ms|h|m|s)", m.group(1)):
        total += float(num) * {"h": 3600, "m": 60, "s": 1, "ms": 0.001}[unit]

    return total

def _err_name(e: Exception) -> str:
    """Trả về tên lỗi kèm mã HTTP (ví dụ: 'RateLimitError (HTTP 429)')."""

    status = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)
    # type(e).__name__ : Tên loại lỗi
    return f"{type(e).__name__} (HTTP {status})" if status else type(e).__name__

def _create_with_retry(
    request: dict[str, Any],
    max_retries: int = 4,
    initial_delay: float = 1.0,
    max_delay: float = 20.0,
    profile: Optional[str] = None,
    api: str = "chat",
):
    # Khởi tạo Client LLM
    client = get_client(profile) if profile else get_client()
    # Delay
    delay = initial_delay

    attempt = 0
    daily_waits = 0

    while attempt <= max_retries:

        try:
            return client.responses.create(**request) if api == "responses" else client.chat.completions.create(**request)
        
        # Lỗi UnRetry
        except _NO_RETRY as e:
            
            # Lấy loại lỗi
            err_name = _err_name(e)
            print(f"[llm] Lỗi cố định {err_name}: {e}. Dừng ngay!", file=sys.stderr)
            raise
        
        # Có thể Retry
        except _RETRY as e:
            
            # Lấy loại lỗi
            err_name = _err_name(e)
            # Lấy delay
            daily = _daily_quota_wait(e)

            if daily is not None:

                # Chờ quá lâu HOẶC Chờ quá nhiều
                if daily > MAX_DAILY_WAIT or daily_waits >= MAX_DAILY_WAITS:
                    shown = "không rõ" if daily == float("inf") else f"{daily / 60:.0f} phút"
                    print(f"[llm] Hết hạn mức token/ngày, cần chờ {shown} (> {MAX_DAILY_WAIT / 60:.0f} phút): dừng.", file=sys.stderr)
                    raise RuntimeError(f"Gọi LLM thất bại: hết hạn mức token/ngày ({err_name}), cần chờ {shown}: {e}") from e
                
                daily_waits += 1
                wait = daily + random.uniform(1.0, 3.0)
                print(f"[llm] Hết hạn mức token/ngày. Chờ đúng {wait:.0f}s rồi thử lại (không tính vào số lần retry)...", file=sys.stderr)
                time.sleep(wait)
                continue  # không tăng attempt: chờ đủ lâu thì lần này là lần thử "mới"
            
            # Đủ n lần thử
            if attempt == max_retries:
                print(f"[llm] Đã thử lại {max_retries} lần nhưng vẫn thất bại: {e}", file=sys.stderr)
                raise RuntimeError(f"Gọi LLM thất bại sau {max_retries} lần thử lại do lỗi {err_name}: {e}") from e

            # Tìm thời gian chờ được Request
            headers = getattr(getattr(e, "response", None), "headers", None) or {}

            try:
                retry_after = float(headers.get("retry-after", -1))
            except (ValueError, TypeError):
                retry_after = -1.0

            base = min(retry_after, MAX_RETRY_AFTER) if retry_after >= 0 else min(max_delay, delay)
            wait = base + random.uniform(0.1, 0.5)

            print(f"[llm] Gặp lỗi tạm thời {err_name}. Chờ {wait:.2f}s...", file=sys.stderr)
            time.sleep(wait)
            delay = min(max_delay, delay * 2.0)
            attempt += 1

    raise RuntimeError("Gọi LLM thất bại: vòng lặp kết thúc bất thường.")


def _detail(usage: Any, group: str, name: str) -> int:
    return getattr(getattr(usage, group, None), name, 0) or 0


# --------------------------------------------------------------------------- Responses API
def _to_responses_input(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Đổi lịch sử hội thoại kiểu Chat Completions sang các mục đầu vào của Responses API."""
    items: list[dict[str, Any]] = []
    for m in messages:
        if m["role"] == "tool":
            items.append({"type": "function_call_output", "call_id": m["tool_call_id"], "output": m["content"]})
        elif m.get("response_items"):
            items.extend(m["response_items"])
        else:
            if m.get("content"):
                items.append({"role": m["role"], "content": m["content"]})
            for tc in m.get("tool_calls") or []:
                items.append({"type": "function_call", "call_id": tc["id"],
                              "name": tc["function"]["name"], "arguments": tc["function"]["arguments"]})
    return items


def _to_responses_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # strict=False: giữ cách kiểm tra tham số như Chat Completions (mặc định của Responses là strict).
    return [{"type": "function", "strict": False, **t["function"]} for t in tools]


def _call_responses(
    messages: list[dict[str, Any]],
    tools: Optional[list[dict[str, Any]]],
    model: str,
    max_tokens: int,
    timeout: float,
    **retry: Any,
) -> ChatTurn:
    """Một lượt gọi qua Responses API. Không gửi temperature: mô hình suy luận từ chối tham số này."""
    effort = os.getenv("LLM_REASONING", "").strip().lower() or "low"
    if effort not in REASONING_EFFORTS:
        raise ValueError(f"LLM_REASONING phải là một trong {', '.join(REASONING_EFFORTS)}, không phải {effort!r}.")

    request: dict[str, Any] = {
        "model": model,
        "input": _to_responses_input(messages),
        "max_output_tokens": max_tokens + (0 if effort == "none" else REASONING_RESERVE),
        "reasoning": {"effort": effort},
        "store": False,  # mặc định của API là lưu nội dung 30 ngày
        "include": ["reasoning.encrypted_content"],
        "timeout": timeout,
    }
    if tools:
        request["tools"] = _to_responses_tools(tools)
        request["tool_choice"] = "auto"

    response = _create_with_retry(request, api="responses", **retry)

    if response.status == "failed":
        raise EmptyResponseError(f"LLM báo lỗi khi đang trả lời: {getattr(response.error, 'message', 'không rõ')}")

    reason = getattr(response.incomplete_details, "reason", None) if response.status == "incomplete" else None
    cut = reason == "max_output_tokens"
    if cut:
        print("[llm] Cảnh báo: phản hồi bị cắt do hết giới hạn token đầu ra.", file=sys.stderr)

    texts, tool_calls = [], []
    for item in response.output:
        if item.type == "message":
            texts += [getattr(part, "text", None) or getattr(part, "refusal", None) or "" for part in item.content]
        elif item.type == "function_call" and item.status != "incomplete":  # lời gọi bị cắt dở không dùng được
            tool_calls.append(ToolCall(id=item.call_id, name=item.name, arguments=item.arguments or "{}"))
    content = "".join(texts).strip()

    if not content and not tool_calls:
        hint = " (bị cắt, hãy tăng LLM_MAX_TOKENS hoặc LLM_REASONING_RESERVE)" if cut else ""
        raise EmptyResponseError(f"LLM trả về nội dung rỗng, trạng thái {response.status!r}, lý do {reason!r}{hint}.")

    u = response.usage
    prompt = getattr(u, "input_tokens", 0) or 0
    return ChatTurn(
        content=content,
        tool_calls=tool_calls,
        usage=Usage(
            calls=1, prompt_tokens=prompt, completion_tokens=getattr(u, "output_tokens", 0) or 0, max_prompt=prompt,
            cached_tokens=_detail(u, "input_tokens_details", "cached_tokens"),
            reasoning_tokens=_detail(u, "output_tokens_details", "reasoning_tokens"),
        ),
        finish_reason="length" if cut else reason or ("tool_calls" if tool_calls else "stop"),
        response_items=[i.model_dump(mode="json", exclude_none=True) for i in response.output
                        if getattr(i, "status", None) != "incomplete"],
    )


# Bedrock trả phần suy luận của gpt-oss ngay trong nội dung, bọc bằng thẻ này. Thẻ không đóng = bị cắt giữa lúc suy luận.
_REASONING_TAG = re.compile(r"<reasoning>.*?(?:</reasoning>|\Z)", re.DOTALL)


def call_llm(
    messages: list[dict[str, Any]],            
    tools: Optional[list[dict[str, Any]]] = None, 
    model: Optional[str] = None,               
    temperature: float = 0.0,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    timeout: float = DEFAULT_TIMEOUT,
    max_retries: int = 4,
    initial_delay: float = 1.0,
    max_delay: float = 20.0,
    stop: Optional[list[str]] = None,
    profile: Optional[str] = None,
) -> ChatTurn:

    # Chế độ Critic
    if profile == "critic" and not model and critic_endpoint() is not None:
        model = critic_default_model()

    model = model or os.getenv("LLM_MODEL") or DEFAULT_MODEL

    if llm_api(profile) == "responses":
        if stop:
            raise ValueError("Responses API không hỗ trợ tham số stop.")
        return _call_responses(
            messages, tools, model, max_tokens, timeout,
            max_retries=max_retries, initial_delay=initial_delay, max_delay=max_delay, profile=profile,
        )

    request: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "timeout": timeout,
    }

    if stop:
        request["stop"] = stop

    if tools:
        request["tools"] = tools
        request["tool_choice"] = "auto"

    # Gọi LLM
    response = _create_with_retry(
        request, max_retries=max_retries, initial_delay=initial_delay, max_delay=max_delay, profile=profile
    )

    if not getattr(response, "choices", None):
        raise EmptyResponseError("LLM trả về phản hồi không có choices.")
    
    choice = response.choices[0]
    message = choice.message
    content = _REASONING_TAG.sub("", message.content or "").strip()

    if getattr(choice, "finish_reason", None) == "length":
        print("[llm] Cảnh báo: phản hồi bị cắt do max_tokens (finish_reason='length').", file=sys.stderr)

    raw_tool_calls = getattr(message, "tool_calls", None) or []
    
    # Không có Content + Không có tool_class ==> Lỗi
    if not content and not raw_tool_calls:
        hint = " (bị cắt do max_tokens, hãy tăng max_tokens)" if choice.finish_reason == "length" else ""
        raise EmptyResponseError(f"LLM trả về nội dung rỗng, finish_reason={choice.finish_reason!r}{hint}.")

    
    tool_calls: list[ToolCall] = [
        ToolCall(
            id=getattr(tc, "id", "") or f"call_{i}",
            name=tc.function.name,
            arguments=tc.function.arguments or "{}",
            extra_content=_extra_content(tc),
        )
        for i, tc in enumerate(raw_tool_calls)
    ]

    u = getattr(response, "usage", None)
    prompt = getattr(u, "prompt_tokens", 0) if u else 0
    completion = getattr(u, "completion_tokens", 0) if u else 0
    usage = Usage(calls=1, prompt_tokens=prompt, completion_tokens=completion, max_prompt=prompt,
                  cached_tokens=_detail(u, "prompt_tokens_details", "cached_tokens"),
                  reasoning_tokens=_detail(u, "completion_tokens_details", "reasoning_tokens"))

    return ChatTurn(
        content=content,
        tool_calls=tool_calls,
        usage=usage,
        finish_reason=getattr(choice, "finish_reason", None)
    )

call_llm_tools = call_llm

if __name__ == "__main__":

    query = "Xin chào"

    messages = [{"role": "user", "content": query}]
    response = call_llm(messages)
    print(response.content)