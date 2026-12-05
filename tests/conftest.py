"""测试夹具：每个用例独立 SQLite 文件库 + 独立附件目录，环境变量隔离。"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import URL

from app.config import Settings
from app.main import create_app
from app.models import Base

BUSINESS_TZ = "Asia/Shanghai"


def _postgres_url() -> str | None:
    """从环境变量拼 PostgreSQL 连接串（口令来自 PG_PASSWORD，绝不写进代码或仓库）。"""
    if os.environ.get("IP_TEST_PG") != "1":
        return None
    required = ("PG_HOST", "PG_PORT", "PG_PASSWORD")
    missing = [key for key in required if not os.environ.get(key)]
    if missing:
        raise RuntimeError("IP_TEST_PG=1 时必须提供环境变量：" + ", ".join(missing))
    return URL.create(
        "postgresql+psycopg",
        username=os.environ.get("PG_USER", "postgres"),
        password=os.environ["PG_PASSWORD"],
        host=os.environ["PG_HOST"],
        port=int(os.environ["PG_PORT"]),
        database=os.environ.get("PG_DATABASE", "ip_consents_2281"),
    ).render_as_string(hide_password=False)


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    """默认 SQLite 文件库；IP_TEST_PG=1 时改跑真实 PostgreSQL 16。"""
    url = _postgres_url() or f"sqlite+pysqlite:///{tmp_path / 'ip.sqlite3'}"
    return Settings(
        database_url=url,
        attachment_dir=str(tmp_path / "attachments"),
        business_tz=BUSINESS_TZ,
        max_attachment_bytes=10 * 1024 * 1024,
    )


@pytest.fixture()
def client(settings: Settings) -> Iterator[TestClient]:
    app = create_app(settings=settings, create_schema=True)
    with TestClient(app) as test_client:
        yield test_client
    # 真库复跑时清空三张表，保证各用例互不影响
    with app.state.engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())


@pytest.fixture()
def hdr() -> dict[str, str]:
    """多租户请求头：org/site/操作人由网关注入，测试里显式带上。"""
    return {"X-Org-Id": "org-demo", "X-Site-Id": "site-demo", "X-Actor-Id": "qa-operator"}


def make_project(client: TestClient, hdr: dict[str, str], **overrides) -> dict:
    payload = {"title": "会员空间 · 产业对谈 Vol.1", "show_type": "interview", "guest_names": []}
    payload.update(overrides)
    response = client.post("/api/ip/projects", json=payload, headers=hdr)
    assert response.status_code == 201, response.text
    return response.json()


def make_consent(
    client: TestClient,
    hdr: dict[str, str],
    project_id: str,
    guest: str = "嘉宾甲",
    scopes: list[str] | None = None,
    valid_from: str = "2026-01-01",
    valid_until: str = "2030-12-31",
    doc_no: str = "AUTH-2026-0001",
):
    payload = {
        "guest_display_name": guest,
        "consent_doc_no": doc_no,
        "scopes": scopes if scopes is not None else ["voice", "portrait", "episode", "clips"],
        "valid_from": valid_from,
        "valid_until": valid_until,
        "recorded_by": "qa-operator",
    }
    return client.post(f"/api/ip/projects/{project_id}/consents", json=payload, headers=hdr)


def status_of(client: TestClient, hdr: dict[str, str], project_id: str) -> dict:
    response = client.get(f"/api/ip/projects/{project_id}/consents/status", headers=hdr)
    assert response.status_code == 200, response.text
    return response.json()


def project_of(client: TestClient, hdr: dict[str, str], project_id: str) -> dict:
    response = client.get(f"/api/ip/projects/{project_id}", headers=hdr)
    assert response.status_code == 200, response.text
    return response.json()