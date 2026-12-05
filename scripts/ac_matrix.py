"""AC 机器可读证据：固定字段 AC / 状态项 / 期望值 / 实测值 / 证据文件 / 结论。

直接驱动 FastAPI 应用（TestClient），不依赖外部服务；输出同时写 docs/checks/ac-states.log。
"""

from __future__ import annotations

import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

HDR = {"X-Org-Id": "org-demo", "X-Site-Id": "site-demo", "X-Actor-Id": "qa-operator"}
EVIDENCE = "docs/checks/ac-states.log"
FULL = ["voice", "portrait", "episode"]
ROWS: list[tuple[str, str, str, str, str, str]] = []


def record(ac: str, item: str, expected: str, actual: str) -> None:
    ok = "PASS" if expected == actual else "FAIL"
    ROWS.append((ac, item, expected, actual, EVIDENCE, ok))


def make_project(client: TestClient, **body) -> dict:
    body.setdefault("title", "证据项目")
    response = client.post("/api/ip/projects", json=body, headers=HDR)
    assert response.status_code == 201, response.text
    return response.json()


def consent(
    client: TestClient,
    pid: str,
    guest: str,
    scopes: list[str],
    valid_until: str,
    doc_no: str,
):
    return client.post(
        f"/api/ip/projects/{pid}/consents",
        json={
            "guest_display_name": guest,
            "consent_doc_no": doc_no,
            "scopes": scopes,
            "valid_from": "2026-01-01",
            "valid_until": valid_until,
            "recorded_by": "qa-operator",
        },
        headers=HDR,
    )


def status_of(client: TestClient, pid: str) -> str:
    return client.get(f"/api/ip/projects/{pid}", headers=HDR).json()["consent_status"]


def case_ac1(client: TestClient) -> None:
    """现场版 3 位嘉宾只登记 2 位：处理 409，缺失清单点名第 3 位。"""
    project = make_project(
        client,
        title="现场版三分支验证",
        show_type="on_site",
        guest_names=["嘉宾甲", "嘉宾乙", "嘉宾丙"],
    )
    pid = project["id"]
    first = consent(client, pid, "嘉宾甲", FULL, "2030-12-31", "AUTH-0001")
    second = consent(client, pid, "嘉宾乙", FULL, "2030-12-31", "AUTH-0002")
    record("AC1", "登记前两位嘉宾 HTTP 状态", "201,201", f"{first.status_code},{second.status_code}")
    response = client.post(
        f"/api/ip/projects/{pid}/process", json={"stages": ["transcribe"]}, headers=HDR
    )
    detail = response.json()["detail"]
    missing = detail["missing"]
    record("AC1", "处理接口 HTTP 状态", "409", str(response.status_code))
    record("AC1", "缺失清单嘉宾数", "1", str(len(missing)))
    record("AC1", "缺失清单点名的嘉宾", "嘉宾丙", missing[0]["guest_display_name"])
    record("AC1", "缺失清单缺失用途", "voice,portrait,episode", ",".join(missing[0]["missing_scopes"]))
    record("AC1", "项目 consent_status", "partial", detail["consent_status"])


def case_ac2(client: TestClient) -> None:
    """scopes 不含 clips：切片生成被拒，节目介绍不受影响。"""
    project = make_project(client, title="对谈切片验证", show_type="interview")
    pid = project["id"]
    created = consent(client, pid, "嘉宾甲", ["voice", "episode"], "2030-12-31", "AUTH-0003")
    record("AC2", "登记 voice+episode 授权 HTTP 状态", "201", str(created.status_code))
    clips = client.post(f"/api/ip/projects/{pid}/artifacts/clips", json={}, headers=HDR)
    detail = clips.json()["detail"]
    record("AC2", "生成切片脚本 HTTP 状态", "409", str(clips.status_code))
    record("AC2", "拒绝原因代码", "CONSENT_SCOPE_DENIED", detail["code"])
    record("AC2", "被拦嘉宾", "嘉宾甲", ",".join(detail["scope_blocked_guests"]))
    episode = client.post(f"/api/ip/projects/{pid}/artifacts/episode", json={}, headers=HDR)
    record("AC2", "同一授权下生成节目介绍 HTTP 状态", "200", str(episode.status_code))


def case_ac3(client: TestClient) -> None:
    """valid_until 为昨天：不计为有效。"""
    today = date.today()
    yesterday = (today - timedelta(days=1)).isoformat()
    project = make_project(client, title="讲座过期验证", show_type="lecture")
    pid = project["id"]
    created = consent(client, pid, "嘉宾丁", ["voice", "episode"], yesterday, "AUTH-0004")
    record("AC3", "登记昨日到期授权 HTTP 状态", "201", str(created.status_code))
    response = client.post(f"/api/ip/projects/{pid}/process", json={}, headers=HDR)
    detail = response.json()["detail"]
    record("AC3", "处理接口 HTTP 状态", "409", str(response.status_code))
    record("AC3", "失效原因代码", "EXPIRED", detail["missing"][0]["reasons"][0])
    record("AC3", "校验日期 checked_on", today.isoformat(), detail["checked_on"])


def case_ac4(client: TestClient) -> None:
    """consent_status 在增删授权后按三个用例变化。"""
    project = make_project(
        client,
        title="状态机验证",
        show_type="on_site",
        guest_names=["嘉宾甲", "嘉宾乙"],
    )
    pid = project["id"]
    record("AC4", "用例一 · 新建项目状态", "missing", project["consent_status"])
    first = consent(client, pid, "嘉宾甲", FULL, "2030-12-31", "AUTH-0005")
    record("AC4", "用例二 · 登记 1/2 位后状态", "partial", status_of(client, pid))
    second = consent(client, pid, "嘉宾乙", FULL, "2030-12-31", "AUTH-0006")
    record("AC4", "用例三 · 登记 2/2 位后状态", "complete", status_of(client, pid))
    after_delete = client.delete(
        f"/api/ip/projects/{pid}/consents/{second.json()['id']}", headers=HDR
    )
    record("AC4", "删除一位后状态", "partial", after_delete.json()["consent_status"])
    client.delete(f"/api/ip/projects/{pid}/consents/{first.json()['id']}", headers=HDR)
    record("AC4", "删除全部后状态", "missing", status_of(client, pid))


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(
            database_url=f"sqlite+pysqlite:///{Path(tmp) / 'ac.sqlite3'}",
            attachment_dir=str(Path(tmp) / "attachments"),
        )
        app = create_app(settings=settings, create_schema=True)
        with TestClient(app) as client:
            case_ac1(client)
            case_ac2(client)
            case_ac3(client)
            case_ac4(client)

    lines = ["AC | 状态项 | 期望值 | 实测值 | 证据文件 | 结论"]
    lines += [" | ".join(row) for row in ROWS]
    failed = [row for row in ROWS if row[-1] != "PASS"]
    lines.append("")
    lines.append(f"TOTAL={len(ROWS)} PASS={len(ROWS) - len(failed)} FAIL={len(failed)}")
    output = "\n".join(lines)
    target = Path(__file__).resolve().parents[1] / "docs" / "checks" / "ac-states.log"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(output + "\n", encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(output)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())