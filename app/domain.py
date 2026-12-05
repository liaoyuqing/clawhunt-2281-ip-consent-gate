"""领域词表与纯函数：不依赖 ORM，便于模型层、服务层与测试共用。"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable

SHOW_TYPES: tuple[str, ...] = ("interview", "lecture", "on_site")
CONSENT_SCOPES: tuple[str, ...] = ("voice", "portrait", "episode", "clips")
CONSENT_STATUSES: tuple[str, ...] = ("missing", "partial", "complete")

#: 各节目形态「进入 AI 处理」时的最低授权范围（voice 声音 / portrait 肖像 / episode 节目 / clips 切片）
BASE_REQUIRED_SCOPES: dict[str, tuple[str, ...]] = {
    "interview": ("voice", "episode"),
    "lecture": ("voice", "episode"),
    "on_site": ("voice", "portrait", "episode"),
}

#: 处理阶段到授权范围的映射，调用方可用 stages 收窄本次所需范围
STAGE_REQUIRED_SCOPES: dict[str, tuple[str, ...]] = {
    "transcribe": ("voice",),
    "episode": ("episode",),
    "clips": ("clips",),
    "portrait": ("portrait",),
}

#: 产物到授权范围的映射（切片脚本必须 clips，节目介绍必须 episode）
ARTIFACT_REQUIRED_SCOPES: dict[str, tuple[str, ...]] = {
    "clips": ("clips",),
    "episode": ("episode",),
}

REASON_NO_CONSENT = "NO_CONSENT"
REASON_EXPIRED = "EXPIRED"
REASON_NOT_STARTED = "NOT_STARTED"
REASON_SCOPE_MISSING = "SCOPE_MISSING"
REASON_GUEST_LIST_EMPTY = "GUEST_LIST_EMPTY"

REASON_TEXT: dict[str, str] = {
    REASON_NO_CONSENT: "未登记授权",
    REASON_EXPIRED: "授权已过期",
    REASON_NOT_STARTED: "授权尚未生效",
    REASON_SCOPE_MISSING: "授权范围不含所需用途",
    REASON_GUEST_LIST_EMPTY: "现场版未填写出镜嘉宾名单",
}

ERR_PROJECT_NOT_FOUND = "PROJECT_NOT_FOUND"
ERR_CONSENT_NOT_FOUND = "CONSENT_NOT_FOUND"
ERR_CONSENT_DUPLICATE = "CONSENT_DUPLICATE"
ERR_GUEST_NOT_IN_CAST = "GUEST_NOT_IN_CAST"
ERR_CONSENT_GATE_BLOCKED = "CONSENT_GATE_BLOCKED"
ERR_CONSENT_SCOPE_DENIED = "CONSENT_SCOPE_DENIED"
ERR_UNSUPPORTED_ATTACHMENT_TYPE = "UNSUPPORTED_ATTACHMENT_TYPE"
ERR_ATTACHMENT_TOO_LARGE = "ATTACHMENT_TOO_LARGE"
ERR_ATTACHMENT_SIGNATURE = "ATTACHMENT_SIGNATURE_MISMATCH"
ERR_ATTACHMENT_METADATA = "ATTACHMENT_METADATA_INCOMPLETE"


def normalize_guest_key(raw: str | None) -> str:
    """把嘉宾名归一成匹配键：全角转半角、压缩空白、忽略大小写。"""
    normalized = unicodedata.normalize("NFKC", raw or "")
    return " ".join(normalized.split()).casefold()


def normalize_scopes(scopes: Iterable[str]) -> tuple[str, ...]:
    """校验并去重授权范围，未知范围直接报错，保持传入顺序。"""
    ordered: list[str] = []
    for scope in scopes:
        key = str(scope).strip().lower()
        if key not in CONSENT_SCOPES:
            raise ValueError(f"unknown consent scope: {scope}")
        if key not in ordered:
            ordered.append(key)
    return tuple(ordered)