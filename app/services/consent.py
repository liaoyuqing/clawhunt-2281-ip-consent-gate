"""授权判定核心：纯函数式评估 + 项目 consent_status 重算。

规则表（README 同步）：
  1. 对谈 interview / 讲座 lecture：至少 1 位嘉宾授权「窗口有效且范围覆盖所需」；
  2. 现场版 on_site：guest_names 中每位出镜嘉宾都必须满足；名单为空直接判不通过；
  3. valid_until 早于业务当天即失效（当天仍有效）；valid_from 晚于当天视为尚未生效；
  4. 所需范围由节目形态基础范围 + 本次处理阶段范围合并，缺项逐条落到 missing 清单。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from app.domain import (
    ARTIFACT_REQUIRED_SCOPES,
    BASE_REQUIRED_SCOPES,
    CONSENT_SCOPES,
    REASON_EXPIRED,
    REASON_GUEST_LIST_EMPTY,
    REASON_NO_CONSENT,
    REASON_NOT_STARTED,
    REASON_SCOPE_MISSING,
    REASON_TEXT,
    STAGE_REQUIRED_SCOPES,
    normalize_guest_key,
)
from app.models import IpConsent, IpProject


@dataclass
class GuestConsentState:
    """单个出镜嘉宾的授权状态。"""

    guest_display_name: str
    guest_key: str
    consent_id: str | None = None
    consent_doc_no: str | None = None
    scopes: list[str] = field(default_factory=list)
    valid_from: str | None = None
    valid_until: str | None = None
    reasons: list[str] = field(default_factory=list)
    missing_scopes: list[str] = field(default_factory=list)

    @property
    def satisfied(self) -> bool:
        return not self.reasons

    def as_dict(self) -> dict:
        return {
            "guest_display_name": self.guest_display_name,
            "guest_key": self.guest_key,
            "consent_id": self.consent_id,
            "consent_doc_no": self.consent_doc_no,
            "scopes": list(self.scopes),
            "valid_from": self.valid_from,
            "valid_until": self.valid_until,
            "satisfied": self.satisfied,
            "reasons": list(self.reasons),
            "missing_scopes": list(self.missing_scopes),
        }


@dataclass
class GateResult:
    """一次处理前校验的完整结论，可直接作为 409 响应体。"""

    allowed: bool
    consent_status: str
    show_type: str
    required_scopes: list[str]
    guests: list[GuestConsentState]
    missing: list[dict]
    violations: list[str] = field(default_factory=list)
    not_in_cast: list[str] = field(default_factory=list)
    checked_on: str = ""
    checked_at: str = ""

    def as_dict(self) -> dict:
        return {
            "allowed": self.allowed,
            "consent_status": self.consent_status,
            "show_type": self.show_type,
            "required_scopes": list(self.required_scopes),
            "checked_on": self.checked_on,
            "checked_at": self.checked_at,
            "missing": self.missing,
            "violations": list(self.violations),
            "not_in_cast": list(self.not_in_cast),
            "guests": [g.as_dict() for g in self.guests],
        }


def required_scopes_for(show_type: str, stages: list[str] | tuple[str, ...] = ()) -> list[str]:
    """按节目形态与本次处理阶段求所需授权范围（保持 voice/portrait/episode/clips 顺序）。"""
    required = set(BASE_REQUIRED_SCOPES.get(show_type, ()))
    for stage in stages or ():
        key = str(stage).strip().lower()
        required.update(STAGE_REQUIRED_SCOPES.get(key, ()))
    return [scope for scope in CONSENT_SCOPES if scope in required]


def cast_of(project: IpProject, consents: list[IpConsent]) -> list[tuple[str, str]]:
    """返回需要授权的嘉宾名单 [(display_name, guest_key)]。

    现场版以 guest_names 为准（登记超出名单的授权不算数）；对谈/讲座优先用 guest_names，
    名单为空时退化为已登记授权的嘉宾集合。
    """
    names = [str(name) for name in (project.guest_names or []) if str(name).strip()]
    if not names and project.show_type != "on_site":
        names = [c.guest_display_name for c in consents if c.deleted_at is None]
    seen: dict[str, str] = {}
    for name in names:
        key = normalize_guest_key(name)
        if key and key not in seen:
            seen[key] = name.strip()
    return [(display, key) for key, display in seen.items()]


def evaluate_gate(
    project: IpProject,
    consents: list[IpConsent],
    as_of: date,
    stages: list[str] | tuple[str, ...] = (),
    now: datetime | None = None,
) -> GateResult:
    """处理前校验：窗口、范围、名单三件事一起算，输出逐嘉宾缺失清单。"""
    live = [c for c in consents if c.deleted_at is None]
    required = required_scopes_for(project.show_type, stages)
    cast = cast_of(project, live)
    by_key = {c.guest_key: c for c in live}

    guests: list[GuestConsentState] = []
    for display, key in cast:
        state = GuestConsentState(guest_display_name=display, guest_key=key)
        consent = by_key.get(key)
        if consent is None:
            state.reasons.append(REASON_NO_CONSENT)
            state.missing_scopes = list(required)
        else:
            state.consent_id = str(consent.id)
            state.consent_doc_no = consent.consent_doc_no
            state.scopes = [s for s in (consent.scopes or []) if s in CONSENT_SCOPES]
            state.valid_from = consent.valid_from.isoformat()
            state.valid_until = consent.valid_until.isoformat()
            if consent.valid_until < as_of:
                state.reasons.append(REASON_EXPIRED)
            if consent.valid_from > as_of:
                state.reasons.append(REASON_NOT_STARTED)
            state.missing_scopes = [s for s in required if s not in state.scopes]
            if state.missing_scopes:
                state.reasons.append(REASON_SCOPE_MISSING)
        guests.append(state)

    satisfied = [g for g in guests if g.satisfied]
    registered = [g for g in guests if g.consent_id is not None]
    violations: list[str] = []

    if not cast:
        violations.append(REASON_GUEST_LIST_EMPTY)
        allowed = False
    elif project.show_type == "on_site":
        allowed = len(satisfied) == len(guests)
        if not allowed:
            violations.append("ON_SITE_CAST_INCOMPLETE")
    else:
        allowed = len(satisfied) >= 1
        if not allowed:
            violations.append("NO_VALID_CONSENT")

    if allowed:
        status = "complete"
    elif registered:
        status = "partial"
    else:
        status = "missing"

    missing = []
    for state in guests:
        if state.satisfied:
            continue
        missing.append(
            {
                "guest_display_name": state.guest_display_name,
                "guest_key": state.guest_key,
                "missing_scopes": state.missing_scopes,
                "reasons": state.reasons,
                "reason_text": [REASON_TEXT.get(r, r) for r in state.reasons],
            }
        )

    cast_keys = {key for _, key in cast}
    not_in_cast = sorted(c.guest_display_name for c in live if c.guest_key not in cast_keys)
    moment = now if now is not None else datetime.now(tz=UTC)

    return GateResult(
        allowed=allowed,
        consent_status=status,
        show_type=project.show_type,
        required_scopes=required,
        guests=guests,
        missing=missing,
        violations=violations,
        not_in_cast=not_in_cast,
        checked_on=as_of.isoformat(),
        checked_at=moment.isoformat(),
    )


def recompute_status(
    project: IpProject,
    consents: list[IpConsent],
    as_of: date,
    now: datetime | None = None,
) -> GateResult:
    """新增/删除授权后调用：把最新结论写回 ip_projects.consent_status 并返回评估结果。"""
    result = evaluate_gate(project, consents, as_of, now=now)
    project.consent_status = result.consent_status
    project.consent_checked_at = now if now is not None else datetime.now(tz=UTC)
    return result

def evaluate_artifact(
    project: IpProject,
    consents: list[IpConsent],
    as_of: date,
    artifact_kind: str,
    now: datetime | None = None,
) -> GateResult:
    """产物级校验：只要求产物对应的那一项范围（clips 切片脚本 / episode 节目介绍）。

    与处理前校验分开，避免「不含 episode 但允许切片」这种合法组合被基础范围误挡。
    """
    live = [c for c in consents if c.deleted_at is None]
    required = list(ARTIFACT_REQUIRED_SCOPES.get(artifact_kind, ()))
    cast = cast_of(project, live)
    by_key = {c.guest_key: c for c in live}

    guests: list[GuestConsentState] = []
    for display, key in cast:
        state = GuestConsentState(guest_display_name=display, guest_key=key)
        consent = by_key.get(key)
        if consent is None:
            state.reasons.append(REASON_NO_CONSENT)
            state.missing_scopes = list(required)
        else:
            state.consent_id = str(consent.id)
            state.consent_doc_no = consent.consent_doc_no
            state.scopes = [s for s in (consent.scopes or []) if s in CONSENT_SCOPES]
            state.valid_from = consent.valid_from.isoformat()
            state.valid_until = consent.valid_until.isoformat()
            if consent.valid_until < as_of:
                state.reasons.append(REASON_EXPIRED)
            if consent.valid_from > as_of:
                state.reasons.append(REASON_NOT_STARTED)
            state.missing_scopes = [s for s in required if s not in state.scopes]
            if state.missing_scopes:
                state.reasons.append(REASON_SCOPE_MISSING)
        guests.append(state)

    blocked = [g for g in guests if not g.satisfied]
    if not cast:
        violations = [REASON_GUEST_LIST_EMPTY]
    elif project.show_type == "on_site":
        violations = ["ON_SITE_CAST_INCOMPLETE"] if blocked else []
    else:
        violations = [] if len(blocked) < len(guests) else ["NO_VALID_CONSENT"]
    allowed = not blocked and bool(cast)
    registered = [g for g in guests if g.consent_id is not None]
    status = "complete" if allowed else ("partial" if registered else "missing")

    missing = [
        {
            "guest_display_name": g.guest_display_name,
            "guest_key": g.guest_key,
            "missing_scopes": g.missing_scopes,
            "reasons": g.reasons,
            "reason_text": [REASON_TEXT.get(r, r) for r in g.reasons],
        }
        for g in blocked
    ]
    cast_keys = {key for _, key in cast}
    moment = now if now is not None else datetime.now(tz=UTC)
    return GateResult(
        allowed=allowed,
        consent_status=status,
        show_type=project.show_type,
        required_scopes=required,
        guests=guests,
        missing=missing,
        violations=violations,
        not_in_cast=sorted(c.guest_display_name for c in live if c.guest_key not in cast_keys),
        checked_on=as_of.isoformat(),
        checked_at=moment.isoformat(),
    )
