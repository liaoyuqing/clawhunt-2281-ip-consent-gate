"""证据日志后处理：统一转 UTF-8，并把本机绝对路径替换成 <repo> 标记。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
LOGDIR = ROOT / "docs" / "checks"


def read_text(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    for encoding in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def main() -> int:
    roots = {str(ROOT), str(ROOT).replace("\\", "/")}
    changed = 0
    for path in sorted(LOGDIR.glob("*.log")):
        text = read_text(path)
        original = text
        for needle in roots:
            text = text.replace(needle, "<repo>")
        text = text.replace("\\", "/")
        if text != original:
            path.write_text(text, encoding="utf-8", newline="\n")
            changed += 1
        print(f"normalized {path.name} chars={len(text)}")
    print(f"FILES_CHANGED={changed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())