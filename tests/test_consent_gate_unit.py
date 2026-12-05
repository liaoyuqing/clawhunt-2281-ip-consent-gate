"""纯函数层用例：窗口判定、范围合并、名单覆盖与 consent_status 三态。"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

from app.domain import (
    REASON_EXPIRED,
    REASON_GUEST_LIST_EMPTY,
    REASON_NO_CONSENT,
    REASON_NOT_STARTED,
    REASON_SCOPE_MISSING,
    normalize_guest_key,
    normalize_scopes,
)
from app.services.consent import evaluate_artifact, evaluate_gate, required_scopes_for

AS_OF = date(2026, 12, 5)


def _project(show_type: str = "interview", guest_names: list[str] | None = None):
    return SimpleNamespace(
        id=uuid.uuid4(),
        show_type=show_type,
        guest_names=guest_names or [],
        title="虚构节目",
        consent_status="missing",
        consent_checked_at=None,
    )


def _consent(
    guest: str,
    scopes: list[str],
    valid_from: date = date(2026, 1, 1),
    valid_until: date = date(2030, 12, 31),
    deleted: bool = False,
    doc_no: str = "AUTH-2026-0001",
):
    return SimpleNamespace(
        id=uuid.uuid4(),
        guest_display_name=guest,
        guest_key=normalize_guest_key(guest),
        consent_doc_no=doc_no,
        scopes=scopes,
        valid_from=valid_from,
        valid_until=valid_until,
        deleted_at=datetime(2026, 12, 1, tzinfo=UTC) if deleted else None,
    )


def test_required_scopes_merge_show_type_and_stage():
    assert required_scopes_for("interview") == ["voice", "episode"]
    assert required_scopes_for("lecture") == ["voice", "episode"]
    assert required_scopes_for("on_site") == ["voice", "portrait", "episode"]
    assert required_scopes_for("on_site", ["clips"]) == ["voice", "portrait", "episode", "clips"]
    assert required_scopes_for("interview", ["transcribe"]) == ["voice", "episode"]


def test_interview_passes_with_one_valid_guest():
    project = _project("interview")
    consents = [_consent("嘉宾甲", ["voice", "episode"])]
    result = evaluate_gate(project, consents, AS_OF)
    assert result.allowed is True
    assert result.consent_status == "complete"
    assert result.missing == []


def test_interview_blocked_when_no_consent():
    project = _project("interview", ["嘉宾甲"])
    result = evaluate_gate(project, [], AS_OF)
    assert result.allowed is False
    assert result.consent_status == "missing"
    assert result.missing[0]["guest_display_name"] == "嘉宾甲"
    assert REASON_NO_CONSENT in result.missing[0]["reasons"]


def test_on_site_requires_every_guest_in_cast():
    project = _project("on_site", ["嘉宾甲", "嘉宾乙", "嘉宾丙"])
    consents = [
        _consent("嘉宾甲", ["voice", "portrait", "episode"]),
        _consent("嘉宾乙", ["voice", "portrait", "episode"]),
    ]
    result = evaluate_gate(project, consents, AS_OF)
    assert result.allowed is False
    assert result.consent_status == "partial"
    assert [m["guest_display_name"] for m in result.missing] == ["嘉宾丙"]
    assert result.missing[0]["missing_scopes"] == ["voice", "portrait", "episode"]


def test_expired_yesterday_is_invalid():
    project = _project("interview")
    consents = [
        _consent("嘉宾甲", ["voice", "episode"], valid_until=AS_OF - timedelta(days=1)),
    ]
    result = evaluate_gate(project, consents, AS_OF)
    assert result.allowed is False
    assert result.missing[0]["reasons"] == [REASON_EXPIRED]


def test_valid_until_today_still_valid_boundary():
    project = _project("interview")
    consents = [_consent("嘉宾甲", ["voice", "episode"], valid_until=AS_OF)]
    assert evaluate_gate(project, consents, AS_OF).allowed is True


def test_not_started_consent_is_invalid():
    project = _project("interview")
    consents = [
        _consent("嘉宾甲", ["voice", "episode"], valid_from=AS_OF + timedelta(days=1)),
    ]
    result = evaluate_gate(project, consents, AS_OF)
    assert result.allowed is False
    assert result.missing[0]["reasons"] == [REASON_NOT_STARTED]


def test_scope_missing_is_reported_per_guest():
    project = _project("interview")
    consents = [_consent("嘉宾甲", ["voice"])]
    result = evaluate_gate(project, consents, AS_OF)
    assert result.allowed is False
    assert result.missing[0]["missing_scopes"] == ["episode"]
    assert REASON_SCOPE_MISSING in result.missing[0]["reasons"]


def test_on_site_empty_cast_is_blocked():
    project = _project("on_site", [])
    result = evaluate_gate(project, [], AS_OF)
    assert result.allowed is False
    assert REASON_GUEST_LIST_EMPTY in result.violations


def test_soft_deleted_consent_does_not_count():
    project = _project("interview")
    consents = [_consent("嘉宾甲", ["voice", "episode"], deleted=True)]
    result = evaluate_gate(project, consents, AS_OF)
    assert result.allowed is False
    assert result.consent_status == "missing"


def test_interview_without_cast_uses_registered_guests():
    project = _project("interview", [])
    consents = [_consent("嘉宾甲", ["voice", "episode"])]
    result = evaluate_gate(project, consents, AS_OF)
    assert result.allowed is True
    assert [g.guest_display_name for g in result.guests] == ["嘉宾甲"]


def test_artifact_gate_only_requires_its_own_scope():
    project = _project("interview")
    # 只有 voice + episode，没有 clips：切片必须被拒，节目介绍允许
    consents = [_consent("嘉宾甲", ["voice", "episode"])]
    clips = evaluate_artifact(project, consents, AS_OF, "clips")
    episode = evaluate_artifact(project, consents, AS_OF, "episode")
    assert clips.allowed is False
    assert clips.required_scopes == ["clips"]
    assert clips.missing[0]["missing_scopes"] == ["clips"]
    assert episode.allowed is True


def test_artifact_gate_rejects_expired_consent():
    project = _project("interview")
    consents = [
        _consent("嘉宾甲", ["voice", "episode", "clips"], valid_until=AS_OF - timedelta(days=1)),
    ]
    assert evaluate_artifact(project, consents, AS_OF, "clips").allowed is False


def test_guest_key_normalization_handles_width_and_case():
    assert normalize_guest_key("  Ｌｉｓａ   Chen ") == normalize_guest_key("lisa chen")
    assert normalize_guest_key("嘉宾甲") == "嘉宾甲"


def test_normalize_scopes_rejects_unknown():
    assert normalize_scopes(["voice", "clips", "voice"]) == ("voice", "clips")
    try:
        normalize_scopes(["video"])
    except ValueError as exc:
        assert "unknown consent scope" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("未知范围应报错")

def test_artifact_gate_without_any_consent_lists_all_missing():
    project = _project("on_site", ["嘉宾甲", "嘉宾乙"])
    result = evaluate_artifact(project, [], AS_OF, "clips")
    assert result.allowed is False
    assert result.consent_status == "missing"
    assert [g["guest_display_name"] for g in result.missing] == ["嘉宾甲", "嘉宾乙"]
    assert all(g["missing_scopes"] == ["clips"] for g in result.missing)


def test_artifact_gate_on_site_passes_when_every_guest_has_scope():
    project = _project("on_site", ["嘉宾甲", "嘉宾乙"])
    consents = [
        _consent("嘉宾甲", ["voice", "portrait", "episode", "clips"]),
        _consent("嘉宾乙", ["voice", "portrait", "episode", "clips"]),
    ]
    result = evaluate_artifact(project, consents, AS_OF, "clips")
    assert result.allowed is True
    assert result.violations == []


def test_artifact_gate_on_site_flags_partial_cast():
    project = _project("on_site", ["嘉宾甲", "嘉宾乙"])
    consents = [_consent("嘉宾甲", ["voice", "portrait", "episode", "clips"])]
    result = evaluate_artifact(project, consents, AS_OF, "clips")
    assert result.allowed is False
    assert "ON_SITE_CAST_INCOMPLETE" in result.violations


def test_artifact_gate_rejects_not_yet_started_consent():
    project = _project("lecture")
    consents = [
        _consent("嘉宾甲", ["voice", "episode", "clips"], valid_from=AS_OF + timedelta(days=3)),
    ]
    result = evaluate_artifact(project, consents, AS_OF, "clips")
    assert result.allowed is False
    assert REASON_NOT_STARTED in result.missing[0]["reasons"]


def test_artifact_gate_empty_cast_is_blocked():
    project = _project("interview", [])
    result = evaluate_artifact(project, [], AS_OF, "clips")
    assert result.allowed is False
    assert REASON_GUEST_LIST_EMPTY in result.violations
