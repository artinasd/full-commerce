"""Staff upload and version controls, customer library, and private delivery."""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin import _notify_restock
from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import get_current_user, require_permissions
from app.models.digital import DigitalUpload, DownloadSet, DownloadSetFile, DownloadTicket, StoredFile
from app.models.models import DigitalAsset, Order, OrderLine, Plan, User
from app.services import audit, digital, digital_storage, orders
from app.services.preferences import enabled_module

router = APIRouter(tags=["private digital goods"])


async def private(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"


class UploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=128)
    content_type: str = Field(default="application/octet-stream", pattern=digital_storage.SAFE_CONTENT_TYPE)
    size_bytes: int = Field(strict=True, gt=0)
    plan_id: str | None = Field(default=None, max_length=36)

    _safe_filename = field_validator("filename")(digital_storage.filename)


def _upload_summary(row: DigitalUpload) -> dict:
    return {
        "id": row.id, "offset_bytes": row.offset_bytes, "size_bytes": row.size_bytes,
        "chunk_bytes": digital_storage.CHUNK_BYTES, "expires_at": orders._as_utc(row.expires_at),
    }


@router.post("/admin/digital/uploads", status_code=201, dependencies=[Depends(private)])
async def create_upload(
    payload: UploadRequest, admin: User = Depends(require_permissions("catalog")),
    session: AsyncSession = Depends(get_session),
):
    settings = get_settings()
    if payload.plan_id:
        await digital.checked_plan(session, payload.plan_id)
    elif not {"digital", "courses"} & settings.store.commerce.industries:
        raise HTTPException(404, "Private uploads are disabled")
    if payload.size_bytes > settings.digital_max_file_bytes:
        raise HTTPException(413, "File exceeds deployment size limit")
    now = datetime.now(UTC)
    open_uploads = await session.scalar(
        select(func.count()).select_from(DigitalUpload)
        .where(
            DigitalUpload.actor_id == admin.id, DigitalUpload.expires_at > now,
            ~select(StoredFile.id).where(StoredFile.id == DigitalUpload.id).exists(),
        )
    )
    if open_uploads >= 20:
        raise HTTPException(429, "Too many unfinished uploads")
    upload = DigitalUpload(
        **payload.model_dump(), expires_at=now + timedelta(hours=settings.digital_upload_hours),
        backend=settings.digital_storage_backend, actor_id=admin.id,
    )
    session.add(upload)
    await session.commit()
    return _upload_summary(upload)


@router.get("/admin/digital/uploads/{upload_id}", dependencies=[Depends(private)])
async def upload_status(
    upload_id: str, admin: User = Depends(require_permissions("catalog")), session: AsyncSession = Depends(get_session),
):
    return _upload_summary(await digital.owned_upload(session, upload_id, admin.id))


@router.patch("/admin/digital/uploads/{upload_id}", dependencies=[Depends(private)])
async def upload_chunk(
    upload_id: str, request: Request, offset: int = Query(ge=0), admin: User = Depends(require_permissions("catalog")),
    session: AsyncSession = Depends(get_session),
):
    if request.headers.get("content-type") != "application/octet-stream":
        raise HTTPException(415, "Use application/octet-stream")
    if not digital.uploads_enabled():
        raise HTTPException(404, "Private uploads are disabled")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > digital_storage.CHUNK_BYTES:
            raise HTTPException(413, "Chunk exceeds maximum size")
        data.extend(chunk)
    if not data:
        raise HTTPException(422, "Chunk is empty")
    row = await digital.owned_upload(session, upload_id, admin.id, lock=True)
    if offset != row.offset_bytes or offset + len(data) > row.size_bytes:
        raise HTTPException(409, "Chunk offset or length changed. Reload the upload status.")
    try:
        await run_in_threadpool(digital_storage.append_chunk, row.id, offset, data)
    except (OSError, digital_storage.StorageError) as exc:
        raise HTTPException(503, "Staging unavailable") from exc
    row.offset_bytes += len(data)
    await session.commit()
    return _upload_summary(row)


@router.post("/admin/digital/uploads/{upload_id}/finish", dependencies=[Depends(private)])
async def finish_upload(
    upload_id: str, admin: User = Depends(require_permissions("catalog")),
    session: AsyncSession = Depends(get_session),
):
    row = await digital.owned_upload(session, upload_id, admin.id, lock=True)
    if file := await session.get(StoredFile, row.id):
        return digital.file_metadata(file)
    if row.offset_bytes != row.size_bytes:
        raise HTTPException(409, "Upload is incomplete")
    file = StoredFile(
        id=row.id, object_key=row.id, filename=row.filename, size_bytes=row.size_bytes,
        content_type=row.content_type, backend=row.backend,
    )
    try:
        source = await run_in_threadpool(digital_storage.staging_path, row.id)
        await run_in_threadpool(digital_storage.write_file, file, source)
    except (OSError, digital_storage.StorageError) as exc:
        raise HTTPException(503, "Private storage unavailable. Retry finishing the upload.") from exc
    session.add(file)
    audit.log(session, admin.id, "digital_upload_finished", entity="stored_file", entity_id=file.id)
    await session.commit()
    try:
        await run_in_threadpool(source.unlink, missing_ok=True)
    except OSError:
        # The cleanup job can retry a blocked removal. The private object is already durable.
        pass
    return digital.file_metadata(file)


@router.delete("/admin/digital/uploads/{upload_id}", dependencies=[Depends(private)])
async def discard_upload(
    upload_id: str, admin: User = Depends(require_permissions("catalog")),
    session: AsyncSession = Depends(get_session),
):
    row = await digital.owned_upload(session, upload_id, admin.id, lock=True)
    if await session.get(StoredFile, row.id):
        raise HTTPException(409, "Finished files cannot be discarded")
    row.expires_at = datetime.now(UTC)
    await session.commit()
    return {"ok": True}


@router.get("/admin/digital/files", dependencies=[Depends(private)])
async def list_files(
    query: str = Query(default="", max_length=128), page: int = Query(default=1, ge=1, le=10_000),
    _: User = Depends(require_permissions("catalog")), session: AsyncSession = Depends(get_session),
):
    if not {"digital", "courses"} & get_settings().store.commerce.industries:
        raise HTTPException(404, "Private uploads are disabled")
    stmt = select(StoredFile)
    if query.strip():
        stmt = stmt.where(StoredFile.filename.icontains(query.strip(), autoescape=True))
    rows = list(await session.scalars(
        stmt.order_by(StoredFile.created_at.desc(), StoredFile.id).limit(25).offset((page - 1) * 24)
    ))
    return {"items": [digital.file_metadata(row) for row in rows[:24]], "more": len(rows) > 24}


class VersionWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    label: str = Field(min_length=1, max_length=80)
    file_ids: list[str] = Field(min_length=1, max_length=50)
    download_limit: int | None = Field(default=None, strict=True, ge=1, le=10_000)


@router.get("/admin/digital/plans/{plan_id}/versions", dependencies=[Depends(private)])
async def list_versions(
    plan_id: str, page: int = Query(default=1, ge=1, le=10000), _: User = Depends(require_permissions("catalog")),
    session: AsyncSession = Depends(get_session),
):
    digital.require_enabled()
    plan = await session.get(Plan, plan_id)
    if not plan or plan.fulfillment != "download" or "download" not in get_settings().store.commerce.fulfillments:
        raise HTTPException(404, "Download variant not found")
    versions = list(await session.scalars(
        select(DownloadSet).where(DownloadSet.plan_id == plan.id)
        .order_by(DownloadSet.created_at.desc(), DownloadSet.asset_id).limit(21).offset((page - 1) * 20)
    ))
    files_by_version = {}
    if versions:
        for asset_id, file in (await session.execute(
            select(DownloadSetFile.asset_id, StoredFile).join(StoredFile)
            .where(DownloadSetFile.asset_id.in_([version.asset_id for version in versions]))
            .order_by(DownloadSetFile.position)
        )).all():
            files_by_version.setdefault(asset_id, []).append(digital.file_metadata(file))
    return {
        "current": plan.asset_id, "more": len(versions) > 20,
        "versions": [
            {"id": version.asset_id, "label": version.label, "created_at": orders._as_utc(version.created_at),
             "limit": version.download_limit, "files": files_by_version.get(version.asset_id, [])}
            for version in versions[:20]
        ],
    }


@router.post("/admin/digital/plans/{plan_id}/versions", status_code=201, dependencies=[Depends(private)])
async def publish_version(
    plan_id: str, payload: VersionWrite, admin: User = Depends(require_permissions("catalog")),
    session: AsyncSession = Depends(get_session),
):
    if len(set(payload.file_ids)) != len(payload.file_ids) or any(len(file_id) != 36 for file_id in payload.file_ids):
        raise HTTPException(422, "Supply distinct file IDs")
    plan = await digital.checked_plan(session, plan_id)
    if not digital.enabled() and (len(payload.file_ids) != 1 or payload.download_limit is not None):
        raise HTTPException(404, "Digital goods module disabled")
    query = select(StoredFile).where(StoredFile.id.in_(payload.file_ids))
    if not digital.enabled():
        query = query.join(DigitalUpload, DigitalUpload.id == StoredFile.id).where(DigitalUpload.plan_id == plan.id)
    files = {file.id: file for file in await session.scalars(query)}
    if set(files) != set(payload.file_ids):
        raise HTTPException(422, "A file has not finished uploading")
    asset = DigitalAsset(filename=files[payload.file_ids[0]].filename, encrypted_payload="")
    session.add(asset)
    await session.flush()
    session.add(DownloadSet(
        asset_id=asset.id, plan_id=plan.id, label=payload.label, download_limit=payload.download_limit,
    ))
    await session.flush()
    session.add_all(
        DownloadSetFile(asset_id=asset.id, file_id=file_id, position=position)
        for position, file_id in enumerate(payload.file_ids)
    )
    was_unavailable = not plan.asset_id
    plan.asset_id = asset.id
    await _notify_restock(session, plan, int(was_unavailable))
    audit.log(session, admin.id, "download_version_published", entity="plan", entity_id=plan.id,
              meta={"version_id": asset.id, "files": len(files)})
    await session.commit()
    return {"id": asset.id}


@router.post("/admin/digital/plans/{plan_id}/versions/{version_id}/activate", dependencies=[Depends(private)])
async def activate_version(
    plan_id: str, version_id: str, admin: User = Depends(require_permissions("catalog")),
    session: AsyncSession = Depends(get_session),
):
    digital.require_enabled()
    plan = await digital.checked_plan(session, plan_id)
    version = await session.get(DownloadSet, version_id)
    if not version or version.plan_id != plan.id:
        raise HTTPException(404, "Version unavailable")
    was_unavailable = not plan.asset_id
    plan.asset_id = version.asset_id
    await _notify_restock(session, plan, int(was_unavailable))
    audit.log(session, admin.id, "download_version_activated", entity="plan", entity_id=plan.id,
              meta={"version_id": version.asset_id})
    await session.commit()
    return {"id": version.asset_id}


class LicensePolicyWrite(BaseModel):
    access_days: int | None = Field(default=None, strict=True, ge=1, le=36_500)


@router.get("/admin/digital/plans/{plan_id}/license-policy", dependencies=[Depends(private)])
@router.put("/admin/digital/plans/{plan_id}/license-policy", dependencies=[Depends(private)])
async def license_policy(
    plan_id: str, request: Request, payload: LicensePolicyWrite | None = None,
    admin: User = Depends(require_permissions("catalog")), session: AsyncSession = Depends(get_session),
):
    digital.require_enabled()
    plan = await session.get(Plan, plan_id, with_for_update=request.method == "PUT")
    if not plan or plan.fulfillment != "license" or "license" not in get_settings().store.commerce.fulfillments:
        raise HTTPException(404, "License variant not found")
    if request.method == "PUT":
        if payload is None:
            raise HTTPException(422, "Access policy is required")
        plan.digital_access_days = payload.access_days
        audit.log(session, admin.id, "license_policy_changed", entity="plan", entity_id=plan.id,
                  meta={"access_days": payload.access_days})
        await session.commit()
    return {"access_days": plan.digital_access_days}


@router.get("/account/digital/library", dependencies=[Depends(private)])
async def library(
    page: int = Query(default=1, ge=1, le=10_000),
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
):
    digital.require_enabled()
    rows = list(await session.scalars(
        select(OrderLine).join(Order).where(
            Order.user_id == user.id, Order.paid_at.is_not(None), Order.is_cart.is_(True),
            OrderLine.status.in_(("delivered", "refunded")),
            ((OrderLine.fulfillment == "download") & OrderLine.asset_id.is_not(None))
            | (OrderLine.fulfillment == "license"),
        ).order_by(Order.paid_at.desc(), OrderLine.id).limit(25).offset((page - 1) * 24)
    ))
    return {
        "items": [
            {"line_id": row.id, "order_id": row.order_id, "fulfillment": row.fulfillment,
             "product": row.product_name, "variant": row.plan_name, "status": row.status,
             "expires_at": orders._as_utc(row.expires_at)}
            for row in rows[:24]
        ],
        "more": len(rows) > 24,
    }


@router.get("/orders/{order_id}/lines/{line_id}/downloads", dependencies=[Depends(private)])
async def line_downloads(
    order_id: str, line_id: str, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
):
    line = await digital.owned_download(session, user.id, order_id, line_id)
    version, files = await digital.bundle(session, line.asset_id)
    if not version:
        legacy = await session.get(DigitalAsset, line.asset_id)
        return {"version": None, "files": [{"id": None, "filename": legacy.filename}] if legacy else []}
    return {
        "version": version.label,
        "files": [
            {**digital.file_metadata(file), "remaining": await digital.remaining(session, version, line.id, file.id)}
            for file in files
        ],
    }


@router.post("/orders/{order_id}/lines/{line_id}/downloads/{file_id}/ticket", dependencies=[Depends(private)])
async def issue_ticket(
    order_id: str, line_id: str, file_id: str, user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    line = await digital.owned_download(session, user.id, order_id, line_id)
    version = await session.get(DownloadSet, line.asset_id)
    entry = await session.get(DownloadSetFile, (line.asset_id, file_id))
    if not version or not entry:
        raise HTTPException(404, "File unavailable")
    if await digital.remaining(session, version, line.id, file_id) == 0:
        raise HTTPException(429, "Download limit reached")
    outstanding = await session.scalar(
        select(func.count()).select_from(DownloadTicket).where(
            DownloadTicket.line_id == line.id, DownloadTicket.expires_at > datetime.now(UTC),
            DownloadTicket.started_at.is_(None),
        )
    )
    if outstanding >= 50:
        raise HTTPException(429, "Too many outstanding download links")
    ticket, token = digital.new_ticket(line.id, file_id)
    if line.expires_at:
        ticket.expires_at = min(ticket.expires_at, orders._as_utc(line.expires_at))
    session.add(ticket)
    await session.commit()
    return {"url": f"/api/account/digital/download?ticket={token}", "expires_at": orders._as_utc(ticket.expires_at)}


@router.get("/account/digital/download")
async def redeem_ticket(
    request: Request, ticket: str = Query(pattern=r"^[a-zA-Z0-9_-]{43}$"),
    user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
):
    digest = digital.ticket_digest(ticket)
    match = (await session.execute(
        select(DownloadTicket.line_id, OrderLine.order_id).join(OrderLine)
        .where(DownloadTicket.digest == digest, DownloadTicket.expires_at > datetime.now(UTC))
    )).one_or_none()
    if not match:
        raise HTTPException(404, "Download link expired or unavailable")
    line = await digital.owned_download(session, user.id, match.order_id, match.line_id)
    row = await session.get(DownloadTicket, digest, with_for_update=True, populate_existing=True)
    if not row or orders._as_utc(row.expires_at) <= datetime.now(UTC):
        raise HTTPException(404, "Download link expired or unavailable")
    version = await session.get(DownloadSet, line.asset_id)
    entry = await session.get(DownloadSetFile, (line.asset_id, row.file_id))
    file = await session.get(StoredFile, row.file_id)
    if not version or not entry or not file:
        raise HTTPException(404, "File unavailable")
    return await digital.stream_file(session, request, version, file, row)


@router.get("/admin/digital/report", dependencies=[Depends(private), Depends(enabled_module("analytics"))])
async def report(
    start: date, end: date, _: User = Depends(require_permissions("analytics")),
    session: AsyncSession = Depends(get_session),
):
    digital.require_enabled()
    if end < start or (end - start).days > 365 or end == date.max:
        raise HTTPException(422, "Choose a range of up to 366 days")
    zone = ZoneInfo(get_settings().store.timezone)
    begin = datetime.combine(start, time.min, tzinfo=zone).astimezone(UTC)
    until = datetime.combine(end + timedelta(days=1), time.min, tzinfo=zone).astimezone(UTC)
    metrics = func.count(DownloadTicket.digest)
    rows = (await session.execute(
        select(StoredFile.id, StoredFile.filename, metrics.label("starts")).join(DownloadTicket)
        .where(DownloadTicket.started_at >= begin, DownloadTicket.started_at < until)
        .group_by(StoredFile.id, StoredFile.filename).order_by(metrics.desc(), StoredFile.id).limit(101)
    )).all()
    return {
        "items": [{"id": row.id, "filename": row.filename, "starts": row.starts} for row in rows[:100]],
        "truncated": len(rows) > 100,
    }
