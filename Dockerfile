# Hai image từ một file:
#   docker build --target web   -t finco-web .     api, worker và migration (không có PyTorch)
#   docker build --target embed -t finco-embed .   dịch vụ embedding, kèm sẵn mô hình bge-m3 (~2,3 GB)

FROM python:3.13-slim AS base
ENV PYTHONUTF8=1 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src
WORKDIR /app
RUN useradd --uid 10001 --create-home app


FROM base AS web
COPY requirements-web.txt .
RUN pip install -r requirements-web.txt
# Tải sẵn bảng mã tokenizer: finco.rag.chunker cần nó ngay khi import, mỗi lượt chạy là một tiến trình mới.
ENV TIKTOKEN_CACHE_DIR=/app/tiktoken
RUN python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')" && chmod -R a+rX /app/tiktoken
COPY src src
COPY prompts prompts
COPY data/applications.json data/
COPY data/policies data/policies
COPY data/index data/index
# Chạy thử phần nạp index lúc build: index lệch với chính sách thì dừng ở đây, không phải lúc có người dùng.
RUN python -c "from finco.rag import retriever; retriever._load_engines(); import finco.web.api, finco.web.worker, finco.mcp_server"
USER app
EXPOSE 8000
CMD ["uvicorn", "finco.web.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]


FROM base AS embed
ARG MODEL_REVISION=5617a9f61b028005a4858fdac845db406aefb181
ENV HF_HOME=/app/hf
RUN pip install torch==2.14.1 --index-url https://download.pytorch.org/whl/cpu
COPY requirements-embed.txt .
RUN pip install -r requirements-embed.txt
# Ghim đúng bản mô hình đã dựng index. Tải theo mã commit không tạo refs/main nên phải tự ghi,
# nếu không SentenceTransformer sẽ không thấy bản đã tải khi chạy ngoại tuyến.
RUN python -c "from huggingface_hub import snapshot_download as d; d('BAAI/bge-m3', revision='${MODEL_REVISION}', allow_patterns=['*.json', '1_Pooling/*', 'sentencepiece.bpe.model', 'pytorch_model.bin'], ignore_patterns=['onnx/*'])" \
    && mkdir -p $HF_HOME/hub/models--BAAI--bge-m3/refs \
    && printf '%s' "$MODEL_REVISION" > $HF_HOME/hub/models--BAAI--bge-m3/refs/main \
    && chmod -R a+rX $HF_HOME
ENV HF_HUB_OFFLINE=1 EMBED_HOST=0.0.0.0 EMBED_PORT=8100
COPY src src
USER app
EXPOSE 8100
CMD ["python", "-m", "finco.embed_server"]
