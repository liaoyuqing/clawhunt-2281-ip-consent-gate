"""initial schema: ip_projects / ip_consents / ip_artifacts

Revision ID: 0001_ip_consents
Revises:
Create Date: 2026-12-05
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0001_ip_consents"
down_revision = None
branch_labels = None
depends_on = None


def _common_columns() -> list[sa.Column]:
    """统一业务列：id/org_id/site_id/created_at/created_by/updated_at/deleted_at。"""
    return [
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("site_id", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "ip_projects",
        *_common_columns(),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("show_type", sa.String(length=16), nullable=False),
        sa.Column("guest_names", sa.JSON(), nullable=False),
        sa.Column("consent_status", sa.String(length=16), nullable=False),
        sa.Column("consent_checked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_ip_projects_org_id", "ip_projects", ["org_id"])
    op.create_index("ix_ip_projects_site_id", "ip_projects", ["site_id"])
    op.create_index("ix_ip_projects_consent_status", "ip_projects", ["consent_status"])
    op.create_index("ix_ip_projects_org_status", "ip_projects", ["org_id", "consent_status"])

    op.create_table(
        "ip_consents",
        *_common_columns(),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("guest_display_name", sa.String(length=120), nullable=False),
        sa.Column("guest_key", sa.String(length=120), nullable=False),
        sa.Column("consent_doc_no", sa.String(length=120), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_until", sa.Date(), nullable=False),
        sa.Column("attachment_key", sa.String(length=255), nullable=False),
        sa.Column("attachment_filename", sa.String(length=255), nullable=False),
        sa.Column("attachment_content_type", sa.String(length=80), nullable=False),
        sa.Column("attachment_size", sa.Integer(), nullable=False),
        sa.Column("recorded_by", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["ip_projects.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_ip_consents_project_id", "ip_consents", ["project_id"])
    op.create_index("ix_ip_consents_org_id", "ip_consents", ["org_id"])
    op.create_index("ix_ip_consents_site_id", "ip_consents", ["site_id"])
    op.create_index("ix_ip_consents_guest_key", "ip_consents", ["guest_key"])
    op.create_index(
        "uq_ip_consents_project_guest",
        "ip_consents",
        ["project_id", "guest_key"],
        unique=True,
        sqlite_where=sa.text("deleted_at IS NULL"),
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_ip_consents_project_guest_live",
        "ip_consents",
        ["project_id", "guest_key", "valid_until"],
    )

    op.create_table(
        "ip_artifacts",
        *_common_columns(),
        sa.Column("project_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("consent_snapshot", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["ip_projects.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_ip_artifacts_project_id", "ip_artifacts", ["project_id"])
    op.create_index("ix_ip_artifacts_org_id", "ip_artifacts", ["org_id"])
    op.create_index("ix_ip_artifacts_site_id", "ip_artifacts", ["site_id"])


def downgrade() -> None:
    op.drop_index("ix_ip_artifacts_site_id", table_name="ip_artifacts")
    op.drop_index("ix_ip_artifacts_org_id", table_name="ip_artifacts")
    op.drop_index("ix_ip_artifacts_project_id", table_name="ip_artifacts")
    op.drop_table("ip_artifacts")
    op.drop_index("ix_ip_consents_project_guest_live", table_name="ip_consents")
    op.drop_index("uq_ip_consents_project_guest", table_name="ip_consents")
    op.drop_index("ix_ip_consents_guest_key", table_name="ip_consents")
    op.drop_index("ix_ip_consents_site_id", table_name="ip_consents")
    op.drop_index("ix_ip_consents_org_id", table_name="ip_consents")
    op.drop_index("ix_ip_consents_project_id", table_name="ip_consents")
    op.drop_table("ip_consents")
    op.drop_index("ix_ip_projects_org_status", table_name="ip_projects")
    op.drop_index("ix_ip_projects_consent_status", table_name="ip_projects")
    op.drop_index("ix_ip_projects_site_id", table_name="ip_projects")
    op.drop_index("ix_ip_projects_org_id", table_name="ip_projects")
    op.drop_table("ip_projects")