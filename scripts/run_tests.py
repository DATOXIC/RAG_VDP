"""Chạy unittest song song, mỗi nhóm một tiến trình và một DB sandbox riêng.

    python scripts/run_tests.py                 # toàn bộ tests/test_*.py
    python scripts/run_tests.py test_agent      # chỉ các file có tên khớp
    python scripts/run_tests.py -j 2            # số tiến trình song song (mặc định: nửa số nhân, tối đa 6)

Cùng bộ test với `python run.py test`, chỉ khác cách chạy. Mã thoát 1 nếu có nhóm nào trượt.
"""

from __future__ import annotations

import argparse
import ast
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SLOW = {"test_agent"}  # mỗi test mở một tiến trình MCP: chạy riêng từng test; các file khác chạy nguyên file


def jobs(filters: list[str]) -> list[str]:
    out = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        if filters and not any(f in path.stem for f in filters):
            continue
        if path.stem in SLOW:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
                out += [f"tests.{path.stem}.{cls.name}.{m.name}" for m in cls.body
                        if isinstance(m, ast.FunctionDef) and m.name.startswith("test")]
        else:
            out.append(f"tests.{path.stem}")
    return out


def run(index: int, target: str) -> tuple[str, int, float, str]:
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", FINCO_SANDBOX_SUFFIX=f"_t{index}",
               PYTHONPATH=os.pathsep.join([str(ROOT / "src"), str(ROOT)]))
    start = time.time()
    p = subprocess.run([sys.executable, "-m", "unittest", target], cwd=ROOT, env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return target, p.returncode, time.time() - start, p.stderr


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("filters", nargs="*")
    ap.add_argument("-j", type=int, default=max(1, min(6, (os.cpu_count() or 2) // 2)))
    args = ap.parse_args()

    targets = jobs(args.filters)
    if not targets:
        print("Không có file test nào khớp.")
        return 1
    failed = 0
    with ThreadPoolExecutor(args.j) as pool:
        for target, code, secs, err in pool.map(run, range(len(targets)), targets):
            ran = next((ln for ln in err.splitlines() if ln.startswith("Ran ")), "không chạy được")
            print(f"{'OK  ' if code == 0 else 'LỖI '} {secs:5.1f}s  {target}  ({ran})", flush=True)
            if code:
                failed += 1
                print(err[-4000:])
    print(f"\n{len(targets) - failed}/{len(targets)} nhóm đạt")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
