"""FastAPI 依赖：数据库会话、配置与多租户上下文。"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.config import Settings


@dataclass(frozen=True)
class TenantContext:
    """多租户上下文：org_id / site_id / 操作人一律由请求头带入，便于后续接 SSO。"""

    org_id: str
    site_id: str
    actor: str


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_session(request: Request) -> Iterator[Session]:
    factory = request.app.state.session_factory
    session: Session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_tenant(
    x_org_id: str = Header(default="org-demo"),
    x_site_id: str = Header(default="site-demo"),
    x_actor_id: str = Header(default="system"),
) -> TenantContext:
    return TenantContext(org_id=x_org_id, site_id=x_site_id, actor=x_actor_id)


SessionDep = Depends(get_session)
SettingsDep = Depends(get_settings)
TenantDep = Depends(get_tenant)