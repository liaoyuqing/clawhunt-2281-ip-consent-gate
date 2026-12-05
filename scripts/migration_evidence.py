"""迁移证据：清空 PostgreSQL schema -> alembic upgrade head -> 结构核对，日志写 UTF-8。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import psycopg
from sqlalchemy.engine import URL

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "docs" / "checks" / "alembic-pg16.log"


def build_url() -> str:
    return URL.create(
        "postgresql+psycopg",
        username=os.environ.get("PG_USER", "postgres"),
        password=os.environ["PG_PASSWORD"],
        host=os.environ["PG_HOST"],
        port=int(os.environ["PG_PORT"]),
        database=os.environ.get("PG_DATABASE", "ip_consents_2281"),
    ).render_as_string(hide_password=False)


def reset_schema() -> None:
    with psycopg.connect(
        host=os.environ["PG_HOST"],
        port=int(os.environ["PG_PORT"]),
        user=os.environ.get("PG_USER", "postgres"),
        password=os.environ["PG_PASSWORD"],
        dbname=os.environ.get("PG_DATABASE", "ip_consents_2281"),
        autocommit=True,
    ) as conn:
        conn.execute("drop schema public cascade")
        conn.execute("create schema public")


def main() -> int:
    reset_schema()
    env = dict(os.environ)
    env["IP_DATABASE_URL"] = build_url()
    env["PYTHONIOENCODING"] = "utf-8"
    lines = ["# Alembic 迁移在 PostgreSQL 16 上的实跑输出", "", "$ alembic upgrade head"]
    upgrade = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    lines.append(upgrade.stdout.strip() or upgrade.stderr.strip())
    lines.append(f"exit_code={upgrade.returncode}")
    verify = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "verify_pg.py")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    lines.append("")
    lines.append("$ python scripts/verify_pg.py")
    lines.append(verify.stdout.strip())
    lines.append(f"exit_code={verify.returncode}")
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("\n".join(lines))
    return 0 if upgrade.returncode == 0 and verify.returncode == 0 else 1


if __name__ == "__main__":
    sys.exit(main())