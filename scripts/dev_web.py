"""Chạy cả bản web ở máy cá nhân, không cần Docker hay AWS.

    .venv-web/Scripts/python.exe scripts/dev_web.py        # Windows
    .venv-web/bin/python scripts/dev_web.py                # Linux/macOS

Mở PostgreSQL tạm (dữ liệu giữ ở .devdata/), dịch vụ embedding (dùng .venv của đồ án), api ở cổng 8000 và worker.
Chứng từ lưu ở S3 giả (moto) trong RAM: tắt là mất tệp, dù hồ sơ vẫn ghi đã nộp.
LLM lấy từ .env. KHÔNG kiểm tra đăng nhập. Giao diện chạy riêng: cd web && npm run dev
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import boto3
import pixeltable_pgserver

ROOT = Path(__file__).resolve().parents[1]
BIN = "Scripts/python.exe" if os.name == "nt" else "bin/python"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    data = ROOT / ".devdata"
    data.mkdir(exist_ok=True)
    pg = pixeltable_pgserver.get_server(data / "pg")
    env = {
        **os.environ, "PYTHONUTF8": "1", "PYTHONPATH": str(ROOT / "src"),
        "FINCO_DATABASE_URL": pg.get_uri(), "FINCO_EMBED_URL": "http://127.0.0.1:8100", "FINCO_AUTH": "dev",
        "FINCO_CRITIC": os.getenv("FINCO_CRITIC", "0"), "LLM_MAX_DAILY_WAIT": "0",
    }
    env.pop("FINCO_DB", None)
    py = sys.executable
    for action in ("migrate", "seed"):
        subprocess.run([py, "-m", "finco.store.pg", action], cwd=ROOT, env=env, check=True)

    # Khóa giả chỉ dành cho api: worker có thể cần quyền AWS thật để gọi Bedrock.
    s3 = {"AWS_ENDPOINT_URL_S3": "http://127.0.0.1:8300", "AWS_ACCESS_KEY_ID": "dev", "AWS_SECRET_ACCESS_KEY": "dev",
          "AWS_DEFAULT_REGION": "us-east-1", "FINCO_DOCS_BUCKET": "finco-docs-dev"}
    api_env = {k: v for k, v in env.items() if k != "AWS_PROFILE"} | s3
    commands = {
        "s3": [py, "-m", "moto.server", "-p", "8300"],
        "embed": [str(ROOT / ".venv" / BIN), "-m", "finco.embed_server"],
        "api": [py, "-m", "uvicorn", "finco.web.api:create_app", "--factory", "--port", "8000", "--log-level", "warning"],
        "worker": [py, "-m", "finco.web.worker"],
    }
    procs = {name: subprocess.Popen(cmd, cwd=ROOT, env=api_env if name == "api" else env) for name, cmd in commands.items()}
    boto3.client("s3", endpoint_url=s3["AWS_ENDPOINT_URL_S3"], region_name="us-east-1", aws_access_key_id="dev",
                 aws_secret_access_key="dev").create_bucket(Bucket=s3["FINCO_DOCS_BUCKET"])  # boto3 tự thử lại tới khi moto mở cổng
    print("API: http://127.0.0.1:8000  (Ctrl+C để dừng)", flush=True)
    try:
        while True:
            for name, p in procs.items():
                if p.poll() is not None:
                    raise SystemExit(f"{name} đã dừng với mã {p.returncode}")
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs.values():
            p.terminate()
        for p in procs.values():
            p.wait(30)
        pg.cleanup()


if __name__ == "__main__":
    main()
