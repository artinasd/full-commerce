"""Private download entitlements and legacy asset migration."""

import base64
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

from fastapi import HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import undefer

from app.core.config import get_settings
from app.models.digital import DigitalUpload, DownloadSet, DownloadSetFile, DownloadTicket, StoredFile
from app.models.models import DigitalAsset, OrderLine, Plan, new_id
from app.services import digital_storage, orders, vault

TICKET_MINUTES = 5


def enabled() -> bool:
    return "digital" in get_settings().store.commerce.industries


def require_enabled() -> None:
    if not enabled():
        raise HTTPException(404, "Digital goods module disabled")


def uploads_enabled() -> bool:
    commerce = get_settings().store.commerce
    return bool({"digital", "courses"} & commerce.industries or "download" in commerce.fulfillments)


async def checked_plan(session: AsyncSession, plan_id: str) -> Plan:
    if session.get_bind().dialect.name == "sqlite":
        await session.execute(update(Plan).where(Plan.id == plan_id).values(asset_id=Plan.asset_id))
    plan = await session.get(Plan, plan_id, with_for_update=True, populate_existing=True)
    if not plan or plan.fulfillment != "download" or "download" not in get_settings().store.commerce.fulfillments:
        raise HTTPException(404, "Download variant not found")
    if "courses" in get_settings().store.commerce.industries:
        from app.models.courses import Course

        if await session.scalar(select(Course.id).where(Course.plan_id == plan.id)):
            raise HTTPException(409, "This variant delivers a course")
    return plan


def file_metadata(file: StoredFile) -> dict:
    return {
        "id": file.id, "filename": file.filename, "size_bytes": file.size_bytes,
        "content_type": file.content_type,
    }


async def owned_upload(session: AsyncSession, upload_id: str, actor_id: str, *, lock: bool = False) -> DigitalUpload:
    filters = (DigitalUpload.id == upload_id, DigitalUpload.actor_id == actor_id)
    if lock and session.get_bind().dialect.name == "sqlite":
        await session.execute(update(DigitalUpload).where(*filters).values(offset_bytes=DigitalUpload.offset_bytes))
    stmt = select(DigitalUpload).where(*filters, DigitalUpload.expires_at > datetime.now(UTC))
    if lock:
        stmt = stmt.with_for_update()
    upload = await session.scalar(stmt)
    if not upload:
        raise HTTPException(404, "Upload expired or unavailable")
    if upload.plan_id and "download" not in get_settings().store.commerce.fulfillments:
        raise HTTPException(404, "Download fulfillment disabled")
    if not upload.plan_id and not ({"digital", "courses"} & get_settings().store.commerce.industries):
        raise HTTPException(404, "Private uploads are disabled")
    return upload


async def bundle(session: AsyncSession, asset_id: str) -> tuple[DownloadSet | None, list[StoredFile]]:
    version = await session.get(DownloadSet, asset_id)
    files = list(await session.scalars(
        select(StoredFile).join(DownloadSetFile).where(DownloadSetFile.asset_id == asset_id)
        .order_by(DownloadSetFile.position)
    )) if version else []
    return version, files


async def remaining(session: AsyncSession, version: DownloadSet, line_id: str, file_id: str) -> int | None:
    if version.download_limit is None:
        return None
    used = await session.scalar(
        select(func.count()).select_from(DownloadTicket).where(
            DownloadTicket.line_id == line_id, DownloadTicket.file_id == file_id, DownloadTicket.started_at.is_not(None),
        )
    )
    return max(0, version.download_limit - (used or 0))


async def owned_download(session: AsyncSession, user_id: str, order_id: str, line_id: str) -> OrderLine:
    order = await orders._lock_order(session, order_id)
    if not order or order.user_id != user_id or not order.paid_at or not order.is_cart:
        raise HTTPException(404, "Order not found")
    line = next((line for line in order.lines if line.id == line_id), None)
    if not line or line.fulfillment != "download" or not line.asset_id or line.status != "delivered":
        raise HTTPException(404, "Download unavailable")
    if line.expires_at and orders._as_utc(line.expires_at) <= datetime.now(UTC):
        raise HTTPException(410, "Access expired")
    return line


def new_ticket(line_id: str, file_id: str) -> tuple[DownloadTicket, str]:
    token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    ticket = DownloadTicket(
        digest=ticket_digest(token), line_id=line_id, file_id=file_id,
        expires_at=now + timedelta(minutes=TICKET_MINUTES),
    )
    return ticket, token


def ticket_digest(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


async def stream_file(
    session: AsyncSession, request: Request, version: DownloadSet, file: StoredFile, ticket: DownloadTicket,
):
    if not ticket.started_at and await remaining(session, version, ticket.line_id, ticket.file_id) == 0:
        raise HTTPException(429, "Download limit reached")
    response = await digital_storage.file_response(file, request)
    ticket.started_at = ticket.started_at or datetime.now(UTC)
    session.add(ticket)
    try:
        await session.commit()
    except Exception:
        await response.background()
        raise
    return response


async def legacy_source(session: AsyncSession, asset_id: str) -> tuple[DigitalAsset, bytes]:
    asset = await session.scalar(
        select(DigitalAsset).where(DigitalAsset.id == asset_id).options(undefer(DigitalAsset.encrypted_payload))
    )
    if not asset or not asset.encrypted_payload:
        raise HTTPException(404, "Asset unavailable")
    return asset, base64.b64decode(vault.decrypt_item(asset.encrypted_payload)["data"], validate=True)


def _copy_verified(file: StoredFile, data: bytes) -> None:
    stage = digital_storage.staging_path(file.id).parent
    with NamedTemporaryFile(dir=stage, delete=False) as temporary:
        temporary.write(data)
        source = Path(temporary.name)
    try:
        digital_storage.write_file(file, source)
        with digital_storage._open(file, 0, file.size_bytes - 1, False) as stream:
            digest = hashlib.sha256()
            for block in iter(lambda: stream.read(digital_storage.READ_BYTES), b""):
                digest.update(block)
            if digest.digest() != hashlib.sha256(data).digest():
                raise digital_storage.StorageError("Legacy file verification failed")
    finally:
        source.unlink(missing_ok=True)


async def migrate_asset(session: AsyncSession, asset_id: str) -> bool:
    """Keep the original asset ID and ciphertext. Link only after byte verification."""
    if session.get_bind().dialect.name == "sqlite":
        await session.execute(update(DigitalAsset).where(DigitalAsset.id == asset_id).values(filename=DigitalAsset.filename))
    locked = await session.get(DigitalAsset, asset_id, with_for_update=True)
    if not locked or await session.get(DownloadSet, asset_id):
        return False
    asset, data = await legacy_source(session, asset_id)
    if not data:
        raise digital_storage.StorageError("Legacy file is empty")
    file_id = new_id()
    file = StoredFile(
        id=file_id, filename=asset.filename, content_type="application/octet-stream", size_bytes=len(data),
        backend=get_settings().digital_storage_backend, object_key=asset.id,
    )
    await run_in_threadpool(_copy_verified, file, data)
    plan_id = await session.scalar(select(Plan.id).where(Plan.asset_id == asset_id).order_by(Plan.id).limit(1))
    if not plan_id:
        historical = list(await session.scalars(
            select(OrderLine.plan_id).where(OrderLine.asset_id == asset_id).distinct().limit(2)
        ))
        if len(historical) == 1:
            plan_id = historical[0]
    session.add_all((file, DownloadSet(asset_id=asset_id, plan_id=plan_id, label="Legacy", download_limit=None)))
    await session.flush()
    session.add(DownloadSetFile(asset_id=asset_id, file_id=file_id, position=0))
    await session.commit()
    return True


async def seed_fixture(
    session: AsyncSession, plan: Plan, files: dict[str, bytes], limit: int | None = 3,
) -> None:
    if get_settings().is_production or not enabled() or plan.fulfillment != "download":
        raise ValueError("This fixture requires a disposable digital shop")
    asset = DigitalAsset(id=new_id(), filename=next(iter(files)), encrypted_payload="")
    session.add(asset)
    await session.flush()
    session.add(DownloadSet(asset_id=asset.id, plan_id=plan.id, label="نسخه ۱", download_limit=limit))
    for position, (filename, data) in enumerate(files.items()):
        file_id = new_id()
        file = StoredFile(
            id=file_id, filename=filename, content_type="application/octet-stream", size_bytes=len(data),
            backend=get_settings().digital_storage_backend, object_key=file_id,
        )
        await run_in_threadpool(_copy_verified, file, data)
        session.add(file)
        await session.flush()
        session.add(DownloadSetFile(asset_id=asset.id, file_id=file.id, position=position))
    plan.asset_id = asset.id


async def expire_uploads(session: AsyncSession) -> int:
    if not uploads_enabled():
        return 0
    now = datetime.now(UTC)
    expired = list(await session.scalars(
        select(DigitalUpload).where(DigitalUpload.expires_at <= now).order_by(DigitalUpload.expires_at)
        .limit(25).with_for_update(skip_locked=True)
    ))
    for row in expired:
        if not await session.get(StoredFile, row.id):
            await run_in_threadpool(digital_storage.remove_file, row.backend, row.id)
        stage = await run_in_threadpool(digital_storage.staging_path, row.id)
        await run_in_threadpool(stage.unlink, missing_ok=True)
        await session.delete(row)
    unused = select(DownloadTicket.digest).where(
        DownloadTicket.expires_at <= now, DownloadTicket.started_at.is_(None)
    ).limit(500)
    deleted = await session.execute(delete(DownloadTicket).where(DownloadTicket.digest.in_(unused)))
    await session.commit()
    return len(expired) + max(0, deleted.rowcount or 0)
