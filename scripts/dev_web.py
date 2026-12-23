"""Chạy cả bản web ở máy cá nhân, không cần Docker hay AWS.

    .venv-web/Scripts/python.exe scripts/dev_web.py        # Windows
    .venv-web/bin/python scripts/dev_web.py                # Linux/macOS

Mở PostgreSQL tạm (dữ liệu giữ ở .devdata/), dịch vụ embedding (dùng .venv của đồ án), api ở cổng 8000 và worker.
LLM lấy từ .env. KHÔNG kiểm tra đăng nhập. Giao diện chạy riêng: cd web && npm run dev
"""

import os
import subprocess
import sys
import time
from pathlib import Path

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

    commands = {
        "embed": [str(ROOT / ".venv" / BIN), "-m", "finco.embed_server"],
        "api": [py, "-m", "uvicorn", "finco.web.api:create_app", "--factory", "--port", "8000", "--log-level", "warning"],
        "worker": [py, "-m", "finco.web.worker"],
    }
    procs = {name: subprocess.Popen(cmd, cwd=ROOT, env=env) for name, cmd in commands.items()}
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
