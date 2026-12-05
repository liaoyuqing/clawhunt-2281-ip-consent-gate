"""HTTP 层：项目、授权、处理前校验与产物生成。"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.deps import TenantContext, get_session, get_settings, get_tenant
from app.domain import (
    ARTIFACT_REQUIRED_SCOPES,
    ERR_CONSENT_DUPLICATE,
    ERR_CONSENT_GATE_BLOCKED,
    ERR_CONSENT_NOT_FOUND,
    ERR_CONSENT_SCOPE_DENIED,
    ERR_GUEST_NOT_IN_CAST,
    ERR_PROJECT_NOT_FOUND,
    normalize_guest_key,
    normalize_scopes,
)
from app.models import IpArtifact, IpConsent, IpProject
from app.schemas import (
    ArtifactRequest,
    ConsentCreate,
    ConsentListOut,
    ConsentOut,
    ConsentStatusOut,
    ProcessRequest,
    ProjectCreate,
    ProjectOut,
)
from app.services.consent import evaluate_artifact, evaluate_gate, recompute_status
from app.services.storage import AttachmentError, store_attachment

router = APIRouter(prefix="/api/ip", tags=["ip-consent"])


def _now() -> datetime:
    return datetime.now(tz=UTC)


def _project_or_404(session: Session, tenant: TenantContext, project_id: UUID) -> IpProject:
    project = session.get(IpProject, project_id)
    if project is None or project.deleted_at is not None or project.org_id != tenant.org_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": ERR_PROJECT_NOT_FOUND, "message": "项目不存在或不属于当前组织"},
        )
    return project


def _live_consents(session: Session, project_id: UUID) -> list[IpConsent]:
    stmt = (
        select(IpConsent)
        .where(IpConsent.project_id == project_id, IpConsent.deleted_at.is_(None))
        .order_by(IpConsent.created_at.asc(), IpConsent.guest_key.asc())
    )
    return list(session.scalars(stmt))


def _sync_status(session: Session, project: IpProject, settings: Settings) -> None:
    consents = _live_consents(session, project.id)
    recompute_status(project, consents, settings.business_today(), now=_now())
    session.add(project)
    session.flush()


@router.post("/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    tenant: TenantContext = Depends(get_tenant),
) -> IpProject:
    """建项目：现场版必须给出镜嘉宾名单，否则处理前校验无法覆盖到人。"""
    if payload.show_type == "on_site" and not payload.guest_names:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "GUEST_LIST_REQUIRED", "message": "现场版必须填写出镜嘉宾名单 guest_names"},
        )
    project = IpProject(
        org_id=tenant.org_id,
        site_id=tenant.site_id,
        created_by=tenant.actor,
        title=payload.title,
        show_type=payload.show_type,
        guest_names=payload.guest_names,
        consent_status="missing",
    )
    session.add(project)
    session.flush()
    _sync_status(session, project, settings)
    return project


@router.get("/projects/{project_id}", response_model=ProjectOut)
def read_project(
    project_id: UUID,
    session: Session = Depends(get_session),
    tenant: TenantContext = Depends(get_tenant),
) -> IpProject:
    return _project_or_404(session, tenant, project_id)


@router.post(
    "/projects/{project_id}/consents",
    response_model=ConsentOut,
    status_code=status.HTTP_201_CREATED,
)
def create_consent(
    project_id: UUID,
    payload: ConsentCreate,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    tenant: TenantContext = Depends(get_tenant),
) -> IpConsent:
    """登记一位嘉宾的授权；同一项目同一嘉宾只允许一条，重复视为冲突。"""
    project = _project_or_404(session, tenant, project_id)
    if payload.valid_until < payload.valid_from:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "INVALID_VALIDITY_WINDOW", "message": "valid_until 不能早于 valid_from"},
        )
    guest_key = normalize_guest_key(payload.guest_display_name)
    existing = session.scalar(
        select(IpConsent).where(
            IpConsent.project_id == project_id,
            IpConsent.guest_key == guest_key,
            IpConsent.deleted_at.is_(None),
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": ERR_CONSENT_DUPLICATE,
                "message": f"{payload.guest_display_name} 已有授权记录，如需更新请先删除旧记录",
                "consent_id": str(existing.id),
            },
        )
    if project.show_type == "on_site":
        cast_keys = {normalize_guest_key(name) for name in (project.guest_names or [])}
        if guest_key not in cast_keys:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={
                    "code": ERR_GUEST_NOT_IN_CAST,
                    "message": "该嘉宾不在现场版出镜名单 guest_names 中",
                },
            )
    consent = IpConsent(
        project_id=project_id,
        org_id=tenant.org_id,
        site_id=tenant.site_id,
        created_by=tenant.actor,
        guest_display_name=payload.guest_display_name,
        guest_key=guest_key,
        consent_doc_no=payload.consent_doc_no,
        scopes=list(normalize_scopes(payload.scopes)),
        valid_from=payload.valid_from,
        valid_until=payload.valid_until,
        attachment_key=payload.attachment_key,
        recorded_by=payload.recorded_by or tenant.actor,
    )
    session.add(consent)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": ERR_CONSENT_DUPLICATE, "message": "该嘉宾已有授权记录"},
        ) from exc
    _sync_status(session, project, settings)
    return consent


@router.post(
    "/projects/{project_id}/consents/attachment",
    response_model=ConsentOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_consent_with_attachment(
    project_id: UUID,
    guest_display_name: str = Form(...),
    consent_doc_no: str = Form(...),
    scopes: list[str] = Form(...),
    valid_from: str = Form(...),
    valid_until: str = Form(...),
    recorded_by: str = Form(default=""),
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    tenant: TenantContext = Depends(get_tenant),
) -> IpConsent:
    """带扫描件的登记：multipart 表单 + 附件，校验通过后再落库。"""
    from datetime import date as _date

    project = _project_or_404(session, tenant, project_id)
    try:
        payload = ConsentCreate(
            guest_display_name=guest_display_name,
            consent_doc_no=consent_doc_no,
            scopes=list(scopes),
            valid_from=_date.fromisoformat(valid_from),
            valid_until=_date.fromisoformat(valid_until),
            recorded_by=recorded_by,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "INVALID_CONSENT_FORM", "message": str(exc)},
        ) from exc
    data = await file.read()
    try:
        stored = store_attachment(
            settings.attachment_dir,
            project.id,
            file.filename or "",
            file.content_type or "",
            data,
            settings.max_attachment_bytes,
        )
    except AttachmentError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    payload.attachment_key = stored.attachment_key
    consent = create_consent(project_id, payload, session, settings, tenant)
    consent.attachment_filename = stored.filename
    consent.attachment_content_type = stored.content_type
    consent.attachment_size = stored.size
    session.flush()
    return consent


@router.get("/projects/{project_id}/consents", response_model=ConsentListOut)
def list_consents(
    project_id: UUID,
    session: Session = Depends(get_session),
    tenant: TenantContext = Depends(get_tenant),
) -> ConsentListOut:
    project = _project_or_404(session, tenant, project_id)
    items = _live_consents(session, project_id)
    return ConsentListOut(
        items=[ConsentOut.model_validate(item) for item in items],
        total=len(items),
        consent_status=project.consent_status,
    )


@router.delete("/projects/{project_id}/consents/{consent_id}", status_code=status.HTTP_200_OK)
def delete_consent(
    project_id: UUID,
    consent_id: UUID,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    tenant: TenantContext = Depends(get_tenant),
) -> dict:
    """软删除：保留审计痕迹，同时把项目 consent_status 重算回 missing/partial/complete。"""
    project = _project_or_404(session, tenant, project_id)
    consent = session.get(IpConsent, consent_id)
    if (
        consent is None
        or consent.project_id != project_id
        or consent.deleted_at is not None
        or consent.org_id != tenant.org_id
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": ERR_CONSENT_NOT_FOUND, "message": "授权记录不存在"},
        )
    consent.deleted_at = _now()
    consent.updated_at = _now()
    session.add(consent)
    session.flush()
    _sync_status(session, project, settings)
    remaining = len(_live_consents(session, project_id))
    return {
        "deleted": True,
        "consent_id": str(consent_id),
        "remaining": remaining,
        "consent_status": project.consent_status,
    }


@router.get("/projects/{project_id}/consents/status", response_model=ConsentStatusOut)
def consent_status(
    project_id: UUID,
    stages: list[str] = Query(default_factory=list),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    tenant: TenantContext = Depends(get_tenant),
) -> ConsentStatusOut:
    project = _project_or_404(session, tenant, project_id)
    result = evaluate_gate(project, _live_consents(session, project_id), settings.business_today())
    return ConsentStatusOut(
        project_id=project.id,
        consent_status=result.consent_status,
        allowed=result.allowed,
        show_type=result.show_type,
        required_scopes=result.required_scopes,
        checked_on=result.checked_on,
        missing=result.missing,
        violations=result.violations,
        not_in_cast=result.not_in_cast,
    )


@router.post("/projects/{project_id}/process")
def process_project(
    project_id: UUID,
    payload: ProcessRequest,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    tenant: TenantContext = Depends(get_tenant),
):
    """录音进入 AI 处理的唯一入口：授权不满足返回 409 与逐嘉宾缺失清单。"""
    project = _project_or_404(session, tenant, project_id)
    result = evaluate_gate(
        project, _live_consents(session, project_id), settings.business_today(), stages=payload.stages
    )
    project.consent_status = result.consent_status
    project.consent_checked_at = _now()
    session.add(project)
    if not result.allowed:
        body = result.as_dict()
        body["code"] = ERR_CONSENT_GATE_BLOCKED
        body["message"] = "嘉宾授权不足，已拦截本次 AI 处理"
        body["operator"] = payload.operator
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=body)
    return {
        "accepted": True,
        "project_id": str(project.id),
        "consent_status": result.consent_status,
        "checked_on": result.checked_on,
        "required_scopes": result.required_scopes,
        "stages": payload.stages,
        "job": {"state": "queued", "downstream": "mock://ip-processing/queue"},
    }


def _artifact_gate(
    session: Session,
    tenant: TenantContext,
    project_id: UUID,
    settings: Settings,
    kind: str,
) -> tuple[IpProject, dict]:
    """产物生成前单独过授权：切片要 clips，节目介绍要 episode（只卡这一项）。"""
    project = _project_or_404(session, tenant, project_id)
    result = evaluate_artifact(
        project, _live_consents(session, project_id), settings.business_today(), artifact_kind=kind
    )
    if not result.allowed:
        body = result.as_dict()
        body["code"] = ERR_CONSENT_SCOPE_DENIED
        body["message"] = (
            "授权范围不含 clips，禁止生成切片脚本"
            if kind == "clips"
            else "授权范围不含 episode，禁止生成节目介绍"
        )
        body["artifact_kind"] = kind
        body["required_scopes"] = list(ARTIFACT_REQUIRED_SCOPES[kind])
        body["scope_blocked_guests"] = [g["guest_display_name"] for g in result.missing]
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=body)
    snapshot = {
        "consent_status": result.consent_status,
        "checked_on": result.checked_on,
        "artifact_kind": kind,
        "required_scopes": result.required_scopes,
        "consents": [g.as_dict() for g in result.guests],
    }
    return project, snapshot


@router.post("/projects/{project_id}/artifacts/clips")
def generate_clips(
    project_id: UUID,
    payload: ArtifactRequest,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    tenant: TenantContext = Depends(get_tenant),
) -> dict:
    """生成切片脚本：每位需要授权的嘉宾都必须含 clips 范围。"""
    project, snapshot = _artifact_gate(session, tenant, project_id, settings, "clips")
    artifact = IpArtifact(
        project_id=project.id,
        org_id=tenant.org_id,
        site_id=tenant.site_id,
        created_by=tenant.actor,
        kind="clips",
        status="ready",
        payload={
            "topic": payload.topic or project.title,
            "duration_seconds": payload.duration_seconds,
            "segments": [
                {"index": 1, "start": 12, "end": 42, "caption": "开场自我介绍"},
                {"index": 2, "start": 96, "end": 138, "caption": "核心观点"},
            ],
        },
        consent_snapshot=snapshot,
    )
    session.add(artifact)
    session.flush()
    return {
        "artifact_id": str(artifact.id),
        "kind": "clips",
        "status": artifact.status,
        "payload": artifact.payload,
        "consent_snapshot": snapshot,
    }


@router.post("/projects/{project_id}/artifacts/episode")
def generate_episode(
    project_id: UUID,
    payload: ArtifactRequest,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    tenant: TenantContext = Depends(get_tenant),
) -> dict:
    """生成节目介绍：每位需要授权的嘉宾都必须含 episode 范围。"""
    project, snapshot = _artifact_gate(session, tenant, project_id, settings, "episode")
    artifact = IpArtifact(
        project_id=project.id,
        org_id=tenant.org_id,
        site_id=tenant.site_id,
        created_by=tenant.actor,
        kind="episode",
        status="ready",
        payload={
            "title": f"{project.title} · 第 1 期",
            "summary": "本期围绕会员企业的资源对接展开，嘉宾分享了自己的实操经验。",
            "duration_seconds": payload.duration_seconds,
        },
        consent_snapshot=snapshot,
    )
    session.add(artifact)
    session.flush()
    return {
        "artifact_id": str(artifact.id),
        "kind": "episode",
        "status": artifact.status,
        "payload": artifact.payload,
        "consent_snapshot": snapshot,
    }


@router.get("/health", include_in_schema=False)
def health() -> Response:
    return Response(content='{"status":"ok"}', media_type="application/json")