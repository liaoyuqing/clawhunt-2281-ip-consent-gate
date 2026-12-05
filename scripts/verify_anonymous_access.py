"""匿名校验：不带任何凭据实测 codeload 归档与 raw README 可读性，并核对归档文件数。"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parents[1]
LOG_PATH = ROOT / "docs" / "checks" / "anonymous-access.log"
LINES: list[str] = []


def say(text: str = "") -> None:
    """同时打印到控制台并留档到 docs/checks/anonymous-access.log（UTF-8）。"""
    LINES.append(text)
    print(text)

OWNER = os.environ.get("IP_REPO_OWNER", "liaoyuqing")
REPO = os.environ.get("IP_REPO_NAME", "clawhunt-2281-ip-consent-gate")
BRANCH = os.environ.get("IP_REPO_BRANCH", "main")

CODELOAD = f"https://codeload.github.com/{OWNER}/{REPO}/tar.gz/refs/heads/{BRANCH}"
RAW_README = f"https://raw.githubusercontent.com/{OWNER}/{REPO}/{BRANCH}/README.md"


def fetch(url: str, tries: int = 4) -> tuple[int, bytes]:
    """不带凭据取一次；TLS 会话偶发被重置，重试几轮，仍失败则返回状态 0。"""
    last = 0
    for attempt in range(1, tries + 1):
        req = urllib.request.Request(url, method="GET")
        req.add_header("User-Agent", "clawhunt-anon-check/1.0")
        req.add_header("Accept", "*/*")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, b""
        except (urllib.error.URLError, OSError) as exc:
            last = 0
            say(f"  第 {attempt}/{tries} 次连接失败：{exc}")
            time.sleep(3 * attempt)
    return last, b""


def fetch_via_curl(url: str) -> tuple[int, bytes]:
    """回退通道：python 的 TLS 会话被重置时改用系统 curl（同样不带任何凭据）。"""
    try:
        out = subprocess.run(
            ["curl.exe", "-sS", "-L", "--max-time", "60", "-w", "\n__HTTP__%{http_code}", url],
            capture_output=True,
            check=False,
            timeout=90,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        say(f"  curl 回退不可用：{exc}")
        return 0, b""
    body, _, tail = out.stdout.rpartition(b"\n__HTTP__")
    code = int(tail.strip() or b"0") if tail.strip().isdigit() else 0
    return code, body if code == 200 else b""


def main() -> int:
    failures = 0
    say("# 匿名访问实测（不带任何凭据，仅公网 GET）")
    say(f"repo = {OWNER}/{REPO}  branch = {BRANCH}")

    status, body = fetch(CODELOAD)
    say("codeload 归档 GET   " + CODELOAD)
    say(f"  HTTP {status}")
    files: list[str] = []
    if status == 200 and body:
        with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as tar:
            files = [m.name.split("/", 1)[1] for m in tar.getmembers() if m.isfile() and "/" in m.name]
        say(f"  归档内文件数 = {len(files)}")
        for name in sorted(files)[:8]:
            say(f"    {name}")
        tops = sorted({f.split("/")[0] for f in files})
        say(f"  归档内顶层目录 = {tops}")
        for name in ("README.md", "app/services/consent.py", "alembic/versions/0001_ip_consents.py"):
            ok = name in files
            say(f"  关键文件 {name} -> {'YES' if ok else 'NO'}")
            failures += 0 if ok else 1
    else:
        failures += 1

    raw_status, raw_body = fetch(RAW_README, tries=2)
    if raw_status != 200:
        say("  python TLS 通道失败，改用系统 curl 重取")
        raw_status, raw_body = fetch_via_curl(RAW_README)
    text = raw_body.decode("utf-8", errors="replace")
    say("raw README GET      " + RAW_README)
    say(f"  HTTP {raw_status}")
    if raw_status != 200:
        failures += 1
    else:
        for needle in ("clawhunt-2281-ip-consent-gate", "## 3. 规则表", "IP_TEST_PG=1"):
            hit = needle in text
            say(f"  含 {needle} -> {'YES' if hit else 'NO'}")
            failures += 0 if hit else 1

    verdict = "PASS" if failures == 0 else "FAIL"
    say(f"\nRESULT: {verdict}  FAILURES={failures}  FILES={len(files)}")
    if os.environ.get("IP_ANON_LOG", "1") == "1":
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        LOG_PATH.write_text("\n".join(LINES) + "\n", encoding="utf-8")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())