"""匿名校验：不带任何凭据实测 codeload 归档与 raw README 可读性，并核对归档文件数。"""

from __future__ import annotations

import io
import os
import sys
import tarfile
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

OWNER = os.environ.get("IP_REPO_OWNER", "liaoyuqing")
REPO = os.environ.get("IP_REPO_NAME", "clawhunt-2281-ip-consent-gate")
BRANCH = os.environ.get("IP_REPO_BRANCH", "main")

CODELOAD = f"https://codeload.github.com/{OWNER}/{REPO}/tar.gz/refs/heads/{BRANCH}"
RAW_README = f"https://raw.githubusercontent.com/{OWNER}/{REPO}/{BRANCH}/README.md"


def fetch(url: str) -> tuple[int, bytes]:
    req = urllib.request.Request(url, method="GET")
    req.add_header("User-Agent", "clawhunt-anon-check/1.0")
    req.add_header("Accept", "*/*")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, b""


def main() -> int:
    failures = 0
    print("# 匿名访问实测（不带任何凭据，仅公网 GET）")
    print(f"repo = {OWNER}/{REPO}  branch = {BRANCH}")

    status, body = fetch(CODELOAD)
    print("codeload 归档 GET   " + CODELOAD)
    print(f"  HTTP {status}  bytes={len(body)}")
    files: list[str] = []
    if status == 200 and body:
        with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as tar:
            files = [m.name.split("/", 1)[1] for m in tar.getmembers() if m.isfile() and "/" in m.name]
        print(f"  归档内文件数 = {len(files)}")
        for name in sorted(files)[:8]:
            print(f"    {name}")
        tops = sorted({f.split("/")[0] for f in files})
        print(f"  归档内顶层目录 = {tops}")
        for name in ("README.md", "app/services/consent.py", "alembic/versions/0001_ip_consents.py"):
            ok = name in files
            print(f"  关键文件 {name} -> {'YES' if ok else 'NO'}")
            failures += 0 if ok else 1
    else:
        failures += 1

    raw_status, raw_body = fetch(RAW_README)
    text = raw_body.decode("utf-8", errors="replace")
    print("raw README GET      " + RAW_README)
    print(f"  HTTP {raw_status}  chars={len(text)}")
    if raw_status != 200:
        failures += 1
    else:
        for needle in ("clawhunt-2281-ip-consent-gate", "## 3. 规则表", "IP_TEST_PG=1"):
            hit = needle in text
            print(f"  含 {needle} -> {'YES' if hit else 'NO'}")
            failures += 0 if hit else 1

    verdict = "PASS" if failures == 0 else "FAIL"
    print(f"\nRESULT: {verdict}  FAILURES={failures}  FILES={len(files)}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())