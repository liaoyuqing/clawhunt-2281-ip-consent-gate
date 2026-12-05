"""HTTP 链路冒烟：经 ASGI 传输层（不经真实套接字）跑完 FastAPI 路由、依赖与异常处理。

输出固定格式的一行一条记录（方法 / 路径 / 状态码 / 关键字段），写 docs/checks/http-smoke.log，
用于人工与机器核对 409 拦截与放行分支。
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

HDR = {"X-Org-Id": "org-demo", "X-Site-Id": "site-demo", "X-Actor-Id": "qa-operator"}
ROWS: list[str] = []


def log(method: str, path: str, status: int, snippet: str) -> None:
    ROWS.append(f"{method:<6} {path:<58} -> {status}  {snippet}")


def main() -> int:
    today = date.today()
    root = Path(__file__).resolve().parents[1]
    workdir = root / "var" / "smoke"
    workdir.mkdir(parents=True, exist_ok=True)
    db_file = workdir / "smoke.sqlite3"
    if db_file.exists():
        db_file.unlink()
    settings = Settings(
        database_url=f"sqlite+pysqlite:///{db_file}",
        attachment_dir=str(workdir / "attachments"),
    )
    app = create_app(settings=settings, create_schema=True)
    failures = 0

    with TestClient(app, headers=HDR) as api:
        p = api.post(
            "/api/ip/projects",
            json={"title": "现场版冒烟", "show_type": "on_site", "guest_names": ["嘉宾甲", "嘉宾乙", "嘉宾丙"]},
        )
        log("POST", "/api/ip/projects", p.status_code, f"consent_status={p.json()['consent_status']}")
        failures += int(p.status_code != 201)
        pid = p.json()["id"]

        for guest, doc in (("嘉宾甲", "AUTH-1001"), ("嘉宾乙", "AUTH-1002")):
            c = api.post(
                f"/api/ip/projects/{pid}/consents",
                json={
                    "guest_display_name": guest,
                    "consent_doc_no": doc,
                    "scopes": ["voice", "portrait", "episode", "clips"],
                    "valid_from": "2026-01-01",
                    "valid_until": "2030-12-31",
                    "recorded_by": "qa-operator",
                },
            )
            log("POST", f"/api/ip/projects/{{id}}/consents [{guest}]", c.status_code, f"scopes={c.json()['scopes']}")
            failures += int(c.status_code != 201)

        dup = api.post(
            f"/api/ip/projects/{pid}/consents",
            json={
                "guest_display_name": "嘉宾甲",
                "consent_doc_no": "AUTH-1009",
                "scopes": ["voice"],
                "valid_from": "2026-01-01",
                "valid_until": "2030-12-31",
            },
        )
        log("POST", "/api/ip/projects/{id}/consents [重复]", dup.status_code, dup.json()["detail"]["code"])
        failures += int(dup.status_code != 409)

        proc = api.post(f"/api/ip/projects/{pid}/process", json={"stages": ["transcribe"]})
        detail = proc.json()["detail"]
        log(
            "POST",
            "/api/ip/projects/{id}/process",
            proc.status_code,
            f"missing={[m['guest_display_name'] for m in detail['missing']]} status={detail['consent_status']}",
        )
        failures += int(proc.status_code != 409)

        listing = api.get(f"/api/ip/projects/{pid}/consents")
        log("GET", "/api/ip/projects/{id}/consents", listing.status_code, f"total={listing.json()['total']}")
        failures += int(listing.status_code != 200)

        clips = api.post(f"/api/ip/projects/{pid}/artifacts/clips", json={"topic": "冒烟切片"})
        log("POST", "/api/ip/projects/{id}/artifacts/clips", clips.status_code, clips.json()["detail"]["code"])
        failures += int(clips.status_code != 409)

        expired = api.post("/api/ip/projects", json={"title": "过期冒烟", "show_type": "lecture"}).json()
        yesterday = (today - timedelta(days=1)).isoformat()
        api.post(
            f"/api/ip/projects/{expired['id']}/consents",
            json={
                "guest_display_name": "嘉宾丁",
                "consent_doc_no": "AUTH-1003",
                "scopes": ["voice", "episode"],
                "valid_from": "2026-01-01",
                "valid_until": yesterday,
            },
        )
        exp = api.post(f"/api/ip/projects/{expired['id']}/process", json={})
        log(
            "POST",
            "/api/ip/projects/{id}/process [昨日到期]",
            exp.status_code,
            f"reasons={exp.json()['detail']['missing'][0]['reasons']}",
        )
        failures += int(exp.status_code != 409)

        fixed = api.post(
            f"/api/ip/projects/{pid}/consents",
            json={
                "guest_display_name": "嘉宾丙",
                "consent_doc_no": "AUTH-1004",
                "scopes": ["voice", "portrait", "episode", "clips"],
                "valid_from": "2026-01-01",
                "valid_until": "2030-12-31",
                "recorded_by": "qa-operator",
            },
        )
        log("POST", "/api/ip/projects/{id}/consents [补齐第三位]", fixed.status_code, "补齐出镜名单")
        failures += int(fixed.status_code != 201)

        ready = api.post(f"/api/ip/projects/{pid}/process", json={"stages": ["transcribe"]})
        log("POST", "/api/ip/projects/{id}/process [齐全]", ready.status_code, f"accepted={ready.json()['accepted']}")
        failures += int(ready.status_code != 200)

        clips_ok = api.post(f"/api/ip/projects/{pid}/artifacts/clips", json={"topic": "冒烟切片"})
        log(
            "POST",
            "/api/ip/projects/{id}/artifacts/clips [齐全]",
            clips_ok.status_code,
            f"segments={len(clips_ok.json()['payload']['segments'])}",
        )
        failures += int(clips_ok.status_code != 200)

    header = ["# HTTP 链路冒烟（ASGI 传输层，SQLite 临时库，虚构数据）", ""]
    footer = ["", f"ROWS={len(ROWS)} FAILURES={failures}"]
    text = "\n".join(header + ROWS + footer) + "\n"
    target = root / "docs" / "checks" / "http-smoke.log"
    target.write_text(text, encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(text)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())