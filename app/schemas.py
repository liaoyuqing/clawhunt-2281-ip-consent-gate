"""接口出入参模型（Pydantic v2）。"""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain import CONSENT_SCOPES, normalize_scopes


class ProjectCreate(BaseModel):
    title: str = Field(default="未命名节目", max_length=200)
    show_type: Literal["interview", "lecture", "on_site"] = "interview"
    guest_names: list[str] = Field(default_factory=list)

    @field_validator("guest_names")
    @classmethod
    def _clean_names(cls, value: list[str]) -> list[str]:
        return [name.strip() for name in value if name and name.strip()]


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    org_id: str
    site_id: str
    title: str
    show_type: str
    guest_names: list[str]
    consent_status: str
    consent_checked_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ConsentCreate(BaseModel):
    guest_display_name: str = Field(min_length=1, max_length=120)
    consent_doc_no: str = Field(min_length=1, max_length=120)
    scopes: list[str] = Field(default_factory=list)
    valid_from: date
    valid_until: date
    # 已上传附件的存储键；走文件上传时由服务端回填
    attachment_key: str = Field(default="", max_length=255)
    recorded_by: str = Field(default="", max_length=64)

    @field_validator("scopes")
    @classmethod
    def _check_scopes(cls, value: list[str]) -> list[str]:
        normalized = normalize_scopes(value)
        if not normalized:
            raise ValueError("scopes 至少选择一项：" + " / ".join(CONSENT_SCOPES))
        return list(normalized)

    @field_validator("guest_display_name", "consent_doc_no")
    @classmethod
    def _strip(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("字段不能为空")
        return cleaned


class ConsentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    project_id: UUID
    guest_display_name: str
    consent_doc_no: str
    scopes: list[str]
    valid_from: date
    valid_until: date
    attachment_key: str
    attachment_filename: str
    attachment_content_type: str
    attachment_size: int
    recorded_by: str
    created_at: datetime
    updated_at: datetime


class ConsentListOut(BaseModel):
    items: list[ConsentOut]
    total: int
    consent_status: str


class ScopeBlockOut(BaseModel):
    guest_display_name: str
    guest_key: str
    missing_scopes: list[str]
    reasons: list[str]
    reason_text: list[str]


class ConsentStatusOut(BaseModel):
    project_id: UUID
    consent_status: str
    allowed: bool
    show_type: str
    required_scopes: list[str]
    checked_on: str
    missing: list[ScopeBlockOut]
    violations: list[str]
    not_in_cast: list[str]


class ProcessRequest(BaseModel):
    stages: list[Literal["transcribe", "episode", "clips", "portrait"]] = Field(default_factory=list)
    operator: str = Field(default="", max_length=64)


class ArtifactRequest(BaseModel):
    topic: str = Field(default="", max_length=200)
    duration_seconds: int = Field(default=60, ge=5, le=1800)