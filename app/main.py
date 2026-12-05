"""应用装配：建表（开发/测试）或依赖迁移（生产），挂载路由。"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.ip import router as ip_router
from app.config import Settings
from app.db import build_engine, build_session_factory
from app.models import Base


def create_app(settings: Settings | None = None, create_schema: bool | None = None) -> FastAPI:
    resolved = settings or Settings.from_env()
    engine = build_engine(resolved.database_url)
    factory = build_session_factory(engine)
    auto_create = create_schema
    if auto_create is None:
        auto_create = os.environ.get("IP_AUTO_CREATE_SCHEMA", "1") == "1"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if auto_create:
            Base.metadata.create_all(bind=engine)
        yield
        engine.dispose()

    app = FastAPI(
        title="个人 IP 内容助手 · 嘉宾授权登记与处理拦截",
        version="1.0.0",
        description="录音进入 AI 处理前登记嘉宾授权，并按节目形态与授权范围做拦截。",
        lifespan=lifespan,
    )
    app.state.settings = resolved
    app.state.engine = engine
    app.state.session_factory = factory
    app.include_router(ip_router)
    return app


app = create_app()