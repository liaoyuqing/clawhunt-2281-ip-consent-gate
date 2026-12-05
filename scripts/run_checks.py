"""一键复跑全部检查（不含 PG16）：pytest + AC 证据 + HTTP 冒烟 + 日志归一化。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STEPS = [
    ("pytest", [sys.executable, "-m", "pytest", "-q"]),
    ("ac_matrix", [sys.executable, "scripts/ac_matrix.py"]),
    ("http_smoke", [sys.executable, "scripts/http_smoke.py"]),
    ("scrub_logs", [sys.executable, "scripts/scrub_logs.py"]),
]


def main() -> int:
    failed = 0
    for name, cmd in STEPS:
        result = subprocess.run(cmd, cwd=ROOT)
        status = "PASS" if result.returncode == 0 else "FAIL"
        print(f"[{status}] {name} exit_code={result.returncode}")
        failed += int(result.returncode != 0)
    print(f"STEPS={len(STEPS)} FAILED={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())