"""接口层用例：逐条对齐验收标准 AC1..AC4。"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from tests.conftest import make_consent, make_project, project_of, status_of

TODAY = date.today()


def test_ac1_on_site_missing_third_guest_returns_409(client, hdr):
    """AC1：现场版 3 位嘉宾只登记 2 位，处理返回 409 且缺失清单列出第 3 位。"""
    project = make_project(
        client,
        hdr,
        title="会员空间 · 现场版 Vol.3",
        show_type="on_site",
        guest_names=["嘉宾甲", "嘉宾乙", "嘉宾丙"],
    )
    pid = project["id"]
    assert make_consent(client, hdr, pid, guest="嘉宾甲", doc_no="AUTH-2026-0001").status_code == 201
    assert make_consent(client, hdr, pid, guest="嘉宾乙", doc_no="AUTH-2026-0002").status_code == 201

    response = client.post(f"/api/ip/projects/{pid}/process", json={"stages": ["transcribe"]}, headers=hdr)

    assert response.status_code == 409, response.text
    body = response.json()["detail"]
    assert body["code"] == "CONSENT_GATE_BLOCKED"
    assert body["allowed"] is False
    assert body["consent_status"] == "partial"
    assert len(body["missing"]) == 1
    missing = body["missing"][0]
    assert missing["guest_display_name"] == "嘉宾丙"
    assert missing["missing_scopes"] == ["voice", "portrait", "episode"]
    assert missing["reasons"] == ["NO_CONSENT"]
    assert "未登记授权" in missing["reason_text"]
    assert project_of(client, hdr, pid)["consent_status"] == "partial"


def test_ac2_clips_blocked_when_scope_missing(client, hdr):
    """AC2：scopes 不含 clips 时切片生成被拒绝，含 clips 时放行。"""
    project = make_project(client, hdr, show_type="interview")
    pid = project["id"]
    assert (
        make_consent(client, hdr, pid, guest="嘉宾甲", scopes=["voice", "episode"]).status_code == 201
    )

    clips = client.post(f"/api/ip/projects/{pid}/artifacts/clips", json={"topic": "对谈切片"}, headers=hdr)
    assert clips.status_code == 409, clips.text
    detail = clips.json()["detail"]
    assert detail["code"] == "CONSENT_SCOPE_DENIED"
    assert detail["artifact_kind"] == "clips"
    assert detail["required_scopes"] == ["clips"]
    assert detail["scope_blocked_guests"] == ["嘉宾甲"]
    assert "不含 clips" in detail["message"]

    # 同一位嘉宾的节目介绍不受 clips 限制
    episode = client.post(
        f"/api/ip/projects/{pid}/artifacts/episode", json={"topic": "节目介绍"}, headers=hdr
    )
    assert episode.status_code == 200, episode.text

    # 补登 clips 后切片放行
    consent_id = client.get(f"/api/ip/projects/{pid}/consents", headers=hdr).json()["items"][0]["id"]
    assert client.delete(f"/api/ip/projects/{pid}/consents/{consent_id}", headers=hdr).status_code == 200
    assert (
        make_consent(
            client, hdr, pid, guest="嘉宾甲", scopes=["voice", "portrait", "episode", "clips"], doc_no="AUTH-2026-0009"
        ).status_code
        == 201
    )
    clips_ok = client.post(f"/api/ip/projects/{pid}/artifacts/clips", json={"topic": "对谈切片"}, headers=hdr)
    assert clips_ok.status_code == 200, clips_ok.text
    assert clips_ok.json()["payload"]["segments"]
    assert clips_ok.json()["consent_snapshot"]["required_scopes"] == ["clips"]


def test_ac3_expired_yesterday_is_not_valid(client, hdr):
    """AC3：valid_until 为昨天的授权不计为有效，处理返回 409。"""
    yesterday = (TODAY - timedelta(days=1)).isoformat()
    project = make_project(client, hdr, show_type="lecture", title="会员空间 · 讲座 Vol.2")
    pid = project["id"]
    created = make_consent(
        client,
        hdr,
        pid,
        guest="嘉宾丁",
        valid_from="2026-01-01",
        valid_until=yesterday,
        doc_no="AUTH-2025-0777",
    )
    assert created.status_code == 201, created.text
    assert created.json()["valid_until"] == yesterday

    response = client.post(f"/api/ip/projects/{pid}/process", json={"stages": []}, headers=hdr)
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["checked_on"] == TODAY.isoformat()
    assert detail["missing"][0]["reasons"] == ["EXPIRED"]
    assert detail["missing"][0]["reason_text"] == ["授权已过期"]
    assert detail["consent_status"] == "partial"

    status = status_of(client, hdr, pid)
    assert status["allowed"] is False
    assert status["consent_status"] == "partial"


def test_ac4_consent_status_transitions_on_add_and_delete(client, hdr):
    """AC4：新增/删除授权后 consent_status 依次为 missing → partial → complete → partial → missing。"""
    project = make_project(client, hdr, show_type="on_site", guest_names=["嘉宾甲", "嘉宾乙"])
    pid = project["id"]

    # 用例 1：空项目 = missing
    assert project["consent_status"] == "missing"
    assert status_of(client, hdr, pid)["consent_status"] == "missing"

    first = make_consent(client, hdr, pid, guest="嘉宾甲", doc_no="AUTH-2026-0001")
    assert first.status_code == 201
    # 用例 2：只覆盖 2 位中的 1 位 = partial
    assert project_of(client, hdr, pid)["consent_status"] == "partial"

    second = make_consent(client, hdr, pid, guest="嘉宾乙", doc_no="AUTH-2026-0002")
    assert second.status_code == 201
    # 用例 3：覆盖全部出镜嘉宾 = complete
    assert project_of(client, hdr, pid)["consent_status"] == "complete"

    # 删除一位后回落 partial
    deleted = client.delete(
        f"/api/ip/projects/{pid}/consents/{second.json()['id']}", headers=hdr
    )
    assert deleted.status_code == 200
    assert deleted.json()["consent_status"] == "partial"
    assert deleted.json()["remaining"] == 1
    assert project_of(client, hdr, pid)["consent_status"] == "partial"

    # 全部删除后回到 missing
    assert client.delete(f"/api/ip/projects/{pid}/consents/{first.json()['id']}", headers=hdr).status_code == 200
    assert project_of(client, hdr, pid)["consent_status"] == "missing"
    listed = client.get(f"/api/ip/projects/{pid}/consents", headers=hdr).json()
    assert listed["total"] == 0
    assert listed["consent_status"] == "missing"


def test_consent_status_complete_for_interview_with_one_guest(client, hdr):
    project = make_project(client, hdr, show_type="interview")
    pid = project["id"]
    assert make_consent(client, hdr, pid, guest="嘉宾甲").status_code == 201
    assert project_of(client, hdr, pid)["consent_status"] == "complete"
    accepted = client.post(f"/api/ip/projects/{pid}/process", json={"stages": ["transcribe"]}, headers=hdr)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["accepted"] is True
    assert accepted.json()["consent_status"] == "complete"


def test_duplicate_consent_for_same_guest_conflicts(client, hdr):
    project = make_project(client, hdr, show_type="interview")
    pid = project["id"]
    assert make_consent(client, hdr, pid, guest="嘉宾甲").status_code == 201
    again = make_consent(client, hdr, pid, guest=" 嘉宾甲 ", doc_no="AUTH-2026-0002")
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "CONSENT_DUPLICATE"


def test_on_site_rejects_guest_outside_cast(client, hdr):
    project = make_project(client, hdr, show_type="on_site", guest_names=["嘉宾甲"])
    pid = project["id"]
    response = make_consent(client, hdr, pid, guest="嘉宾戊")
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "GUEST_NOT_IN_CAST"


def test_unknown_scope_is_rejected(client, hdr):
    project = make_project(client, hdr, show_type="interview")
    pid = project["id"]
    response = make_consent(client, hdr, pid, scopes=["voice", "video"])
    assert response.status_code == 422


def test_empty_scopes_rejected(client, hdr):
    project = make_project(client, hdr, show_type="interview")
    pid = project["id"]
    assert make_consent(client, hdr, pid, scopes=[]).status_code == 422


def test_invalid_validity_window_rejected(client, hdr):
    project = make_project(client, hdr, show_type="interview")
    pid = project["id"]
    response = make_consent(
        client, hdr, pid, valid_from="2026-06-01", valid_until="2026-05-01"
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "INVALID_VALIDITY_WINDOW"


def test_project_isolation_between_orgs(client, hdr):
    project = make_project(client, hdr, show_type="interview")
    other = dict(hdr, **{"X-Org-Id": "org-other"})
    assert client.get(f"/api/ip/projects/{project['id']}", headers=other).status_code == 404


@pytest.mark.parametrize("show_type", ["interview", "lecture", "on_site"])
def test_process_without_any_consent_is_blocked(client, hdr, show_type):
    project = make_project(client, hdr, show_type=show_type, guest_names=["嘉宾甲"])
    response = client.post(f"/api/ip/projects/{project['id']}/process", json={}, headers=hdr)
    assert response.status_code == 409
    assert response.json()["detail"]["consent_status"] == "missing"

def test_episode_blocked_when_scope_missing(client, hdr):
    """规则：scopes 不含 episode 时禁止生成节目介绍。"""
    project = make_project(client, hdr, show_type="interview")
    pid = project["id"]
    assert (
        make_consent(client, hdr, pid, guest="嘉宾甲", scopes=["voice", "clips"]).status_code == 201
    )
    response = client.post(f"/api/ip/projects/{pid}/artifacts/episode", json={}, headers=hdr)
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert detail["required_scopes"] == ["episode"]
    assert detail["missing"][0]["missing_scopes"] == ["episode"]
    assert "不含 episode" in detail["message"]


def test_on_site_requires_portrait_scope_for_every_guest(client, hdr):
    """现场版每位出镜嘉宾都要覆盖 voice/portrait/episode，缺 portrait 时逐个点名。"""
    project = make_project(client, hdr, show_type="on_site", guest_names=["嘉宾甲", "嘉宾乙"])
    pid = project["id"]
    assert make_consent(client, hdr, pid, guest="嘉宾甲", scopes=["voice", "portrait", "episode"]).status_code == 201
    second = make_consent(
        client, hdr, pid, guest="嘉宾乙", scopes=["voice", "episode"], doc_no="AUTH-2026-0003"
    )
    assert second.status_code == 201
    response = client.post(f"/api/ip/projects/{pid}/process", json={"stages": ["transcribe"]}, headers=hdr)
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert [m["guest_display_name"] for m in detail["missing"]] == ["嘉宾乙"]
    assert detail["missing"][0]["missing_scopes"] == ["portrait"]
    assert "SCOPE_MISSING" in detail["missing"][0]["reasons"]


def test_process_with_clips_stage_requires_clips_for_all_guests(client, hdr):
    """处理阶段含 clips 时，处理前校验把 clips 纳入所需范围。"""
    project = make_project(client, hdr, show_type="on_site", guest_names=["嘉宾甲", "嘉宾乙"])
    pid = project["id"]
    for guest, doc in (("嘉宾甲", "AUTH-2026-0001"), ("嘉宾乙", "AUTH-2026-0002")):
        assert (
            make_consent(client, hdr, pid, guest=guest, scopes=["voice", "portrait", "episode"], doc_no=doc).status_code
            == 201
        )
    baseline = client.post(f"/api/ip/projects/{pid}/process", json={"stages": ["transcribe"]}, headers=hdr)
    assert baseline.status_code == 200, baseline.text
    with_clips = client.post(
        f"/api/ip/projects/{pid}/process", json={"stages": ["transcribe", "clips"]}, headers=hdr
    )
    assert with_clips.status_code == 409, with_clips.text
    detail = with_clips.json()["detail"]
    assert detail["required_scopes"] == ["voice", "portrait", "episode", "clips"]
    assert [m["missing_scopes"] for m in detail["missing"]] == [["clips"], ["clips"]]


def test_soft_deleted_guest_can_be_registered_again(client, hdr):
    """软删除后同一嘉宾可重新登记，唯一索引不阻塞。"""
    project = make_project(client, hdr, show_type="interview")
    pid = project["id"]
    first = make_consent(client, hdr, pid, guest="嘉宾甲")
    assert first.status_code == 201
    assert client.delete(f"/api/ip/projects/{pid}/consents/{first.json()['id']}", headers=hdr).status_code == 200
    second = make_consent(client, hdr, pid, guest="嘉宾甲", doc_no="AUTH-2026-0002")
    assert second.status_code == 201, second.text
    assert project_of(client, hdr, pid)["consent_status"] == "complete"

def test_delete_unknown_consent_returns_404(client, hdr):
    import uuid

    project = make_project(client, hdr, show_type="interview")
    missing = client.delete(
        f"/api/ip/projects/{project['id']}/consents/{uuid.uuid4()}", headers=hdr
    )
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "CONSENT_NOT_FOUND"


def test_unknown_project_returns_404(client, hdr):
    import uuid

    response = client.post(
        f"/api/ip/projects/{uuid.uuid4()}/process", json={}, headers=hdr
    )
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "PROJECT_NOT_FOUND"


def test_on_site_project_requires_guest_names(client, hdr):
    response = client.post(
        "/api/ip/projects", json={"title": "缺名单", "show_type": "on_site"}, headers=hdr
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "GUEST_LIST_REQUIRED"
