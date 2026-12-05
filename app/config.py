"""运行期配置：连接串、存储目录与业务时区一律取自环境变量。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

DEFAULT_DATABASE_URL = "sqlite+pysqlite:///./var/ip_consents.sqlite3"
DEFAULT_ATTACHMENT_DIR = "./var/attachments"
DEFAULT_BUSINESS_TZ = "Asia/Shanghai"
DEFAULT_MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024


@dataclass(frozen=True)
class Settings:
    """应用配置；密钥只从环境变量读取，不落盘、不写日志。"""

    database_url: str = DEFAULT_DATABASE_URL
    attachment_dir: str = DEFAULT_ATTACHMENT_DIR
    business_tz: str = DEFAULT_BUSINESS_TZ
    max_attachment_bytes: int = DEFAULT_MAX_ATTACHMENT_BYTES

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            database_url=os.environ.get("IP_DATABASE_URL", DEFAULT_DATABASE_URL),
            attachment_dir=os.environ.get("IP_ATTACHMENT_DIR", DEFAULT_ATTACHMENT_DIR),
            business_tz=os.environ.get("IP_BUSINESS_TZ", DEFAULT_BUSINESS_TZ),
            max_attachment_bytes=int(
                os.environ.get("IP_ATTACHMENT_MAX_BYTES", str(DEFAULT_MAX_ATTACHMENT_BYTES))
            ),
        )

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.business_tz)

    def business_today(self, now: datetime | None = None) -> date:
        """业务「当天」：固定按配置时区取日期，避免服务器时区漂移影响授权有效性。"""
        moment = now if now is not None else datetime.now(tz=self.zone)
        return moment.astimezone(self.zone).date()