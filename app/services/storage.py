"""授权书扫描件落盘：类型/大小/魔数三道校验，只存键与元数据，不存原件内容。"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.domain import (
    ERR_ATTACHMENT_SIGNATURE,
    ERR_ATTACHMENT_TOO_LARGE,
    ERR_UNSUPPORTED_ATTACHMENT_TYPE,
)

ALLOWED_EXTENSIONS: dict[str, str] = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".png": "image/png"}
ALLOWED_MIME: dict[str, str] = {
    "application/pdf": "pdf",
    "image/jpeg": "jpg",
    "image/png": "png",
}

ATTACHMENT_KEY_PATTERN = re.compile(r"^consents/[0-9a-f-]{36}/(pdf|jpg|png)/[0-9a-f]{32}\.(pdf|jpg|png)$")


class AttachmentError(ValueError):
    """附件不合规：带上机器可读 code 与 HTTP 状态，供接口层直接映射。"""

    def __init__(self, code: str, message: str, status_code: int) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class StoredAttachment:
    """落盘结果：attachment_key 进库，其余字段做展示与审计。"""

    attachment_key: str
    filename: str
    content_type: str
    size: int


def detect_signature(head: bytes) -> str | None:
    """按文件头识别真实类型，扩展名与 MIME 只作辅助。"""
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    return None


def _safe_suffix(filename: str, content_type: str) -> str:
    suffix = Path(filename or "").suffix.lower()
    if suffix in ALLOWED_EXTENSIONS:
        return suffix
    mime = (content_type or "").split(";")[0].strip().lower()
    if mime in ALLOWED_MIME:
        return "." + ALLOWED_MIME[mime]
    raise AttachmentError(
        ERR_UNSUPPORTED_ATTACHMENT_TYPE,
        "授权书扫描件仅支持 PDF / JPG / PNG",
        415,
    )


def store_attachment(
    root: str | Path,
    project_id: uuid.UUID,
    filename: str,
    content_type: str,
    data: bytes,
    max_bytes: int,
) -> StoredAttachment:
    """校验并写入附件目录，返回可入库的存储键。"""
    size = len(data)
    if size == 0:
        raise AttachmentError(ERR_UNSUPPORTED_ATTACHMENT_TYPE, "授权书扫描件为空", 415)
    if size > max_bytes:
        raise AttachmentError(
            ERR_ATTACHMENT_TOO_LARGE,
            f"授权书扫描件不得超过 {max_bytes // (1024 * 1024)}MB",
            413,
        )
    suffix = _safe_suffix(filename, content_type)
    actual = detect_signature(data[:8])
    if actual is None or ("." + actual) != suffix:
        raise AttachmentError(
            ERR_ATTACHMENT_SIGNATURE,
            "文件头与扩展名不一致，或不是有效的 PDF / JPG / PNG",
            415,
        )
    digest = hashlib.sha256(data).hexdigest()
    key = f"consents/{project_id}/{actual}/{digest[:32]}{suffix}"
    target = Path(root) / key
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_bytes(data)
    return StoredAttachment(
        attachment_key=key,
        filename=Path(filename or "").name or f"consent{suffix}",
        content_type=ALLOWED_EXTENSIONS[suffix],
        size=size,
    )