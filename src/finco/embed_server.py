"""Dịch vụ embedding: giữ mô hình bge-m3 thường trực trong một tiến trình.

    python -m finco.embed_server            # nghe ở cổng 8100

Các tiến trình MCP (mỗi lượt chạy một tiến trình) đặt FINCO_EMBED_URL để gọi sang đây thay vì
tự nạp mô hình (~15 giây, ~2 GB RAM mỗi lần). Chỉ mở trong mạng nội bộ của Docker.

    POST /embed   {"texts": [...]}  -> float32 little-endian, header x-dim, x-model
    GET  /health  200 khi mô hình đã nạp xong
"""

import os
import threading
from contextlib import asynccontextmanager

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from finco.rag import dense

MAX_TEXTS = 16
MAX_CHARS = 20_000  # mỗi văn bản; chunk dài nhất của corpus ngắn hơn nhiều

_lock = threading.Lock()  # một lượt suy luận mỗi lúc: PyTorch đã dùng hết số luồng được cấp


def _encode(texts: list[str]):
    with _lock:
        return dense.embed(texts)


async def embed(request: Request) -> Response:
    try:
        texts = (await request.json())["texts"]
    except (ValueError, KeyError, TypeError):
        return JSONResponse({"error": "Cần JSON dạng {\"texts\": [...]}"}, status_code=400)
    if (
        not isinstance(texts, list)
        or not 1 <= len(texts) <= MAX_TEXTS
        or not all(isinstance(t, str) and len(t) <= MAX_CHARS for t in texts)
    ):
        return JSONResponse({"error": f"texts: 1-{MAX_TEXTS} chuỗi, mỗi chuỗi tối đa {MAX_CHARS} ký tự"}, status_code=400)

    vectors = await run_in_threadpool(_encode, texts)
    return Response(
        vectors.astype("<f4").tobytes(),
        media_type="application/octet-stream",
        headers={"x-dim": str(vectors.shape[1]), "x-model": dense.MODEL_NAME},
    )


async def health(_: Request) -> Response:
    return JSONResponse({"status": "ok", "model": dense.MODEL_NAME})


@asynccontextmanager
async def _lifespan(_: Starlette):
    os.environ.pop("FINCO_EMBED_URL", None)  # chính tiến trình này là dịch vụ: không gọi vòng lại mình
    await run_in_threadpool(_encode, ["khởi động"])  # nạp mô hình trước khi nhận request
    yield


app = Starlette(routes=[Route("/embed", embed, methods=["POST"]), Route("/health", health)], lifespan=_lifespan)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=os.getenv("EMBED_HOST", "127.0.0.1"), port=int(os.getenv("EMBED_PORT", "8100")), log_level="warning")
