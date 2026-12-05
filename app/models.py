"""ORM 模型：ip_projects / ip_consents / ip_artifacts。"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _utcnow() -> datetime:
    return datetime.now(tz=UTC)


class Base(DeclarativeBase):
    pass


class CommonColumns:
    """工单统一约定：id(UUID) / org_id / site_id / 审计四列 / deleted_at 软删除。"""

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[str] = mapped_column(String(64), nullable=False, default="", index=True)
    site_id: Mapped[str] = mapped_column(String(64), nullable=False, default="", index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow, server_default=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IpProject(CommonColumns, Base):
    """个人 IP 内容项目：节目形态决定处理前需要哪些嘉宾授权。"""

    __tablename__ = "ip_projects"

    title: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    # interview 对谈 / lecture 讲座 / on_site 现场版
    show_type: Mapped[str] = mapped_column(String(16), nullable=False, default="interview")
    # 现场版的出镜嘉宾名单（对谈/讲座可留空，按已登记授权判定）
    guest_names: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # missing / partial / complete，由授权增删自动重算
    consent_status: Mapped[str] = mapped_column(String(16), nullable=False, default="missing", index=True)
    consent_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    consents: Mapped[list[IpConsent]] = relationship(
        back_populates="project", cascade="all, delete-orphan", lazy="selectin"
    )

    __table_args__ = (Index("ix_ip_projects_org_status", "org_id", "consent_status"),)


class IpConsent(CommonColumns, Base):
    """一位嘉宾一条授权记录；scopes 为 voice/portrait/episode/clips 多选。"""

    __tablename__ = "ip_consents"

    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("ip_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    guest_display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    # 归一键：NFKC + 空白压缩 + casefold，用于同一嘉宾比对
    guest_key: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    consent_doc_no: Mapped[str] = mapped_column(String(120), nullable=False)
    scopes: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_until: Mapped[date] = mapped_column(Date, nullable=False)
    attachment_key: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    attachment_filename: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    attachment_content_type: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    attachment_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    recorded_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")

    project: Mapped[IpProject] = relationship(back_populates="consents")

    __table_args__ = (
        # 同一项目内一位嘉宾只允许一条有效授权；软删除行不占用唯一键
        Index(
            "uq_ip_consents_project_guest",
            "project_id",
            "guest_key",
            unique=True,
            sqlite_where=text("deleted_at IS NULL"),
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_ip_consents_project_guest_live", "project_id", "guest_key", "valid_until"),
    )


class IpArtifact(CommonColumns, Base):
    """AI 处理产物：切片脚本（clips）与节目介绍（episode），授权不足时不允许落库。"""

    __tablename__ = "ip_artifacts"

    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("ip_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    consent_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)