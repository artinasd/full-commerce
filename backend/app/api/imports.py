"""Private, permission-checked merchant spreadsheet workflows."""

from datetime import UTC, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer
from starlette.datastructures import UploadFile

from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import permissions_for, require_permissions
from app.models import ImportBatch, User
from app.models.models import utcnow
from app.services import audit, imports, merchandising, spreadsheets, vault
from app.services.preferences import enabled_module

router = APIRouter(
    prefix="/admin/imports", tags=["imports"], dependencies=[Depends(enabled_module("imports"))]
)
DB = Annotated[AsyncSession, Depends(get_session)]
Staff = Annotated[User, Depends(require_permissions("dashboard"))]
Kind = Literal["products", "variants", "customers", "inventory"]
Extension = Literal["csv", "xlsx"]


def authorize(staff, kind, export=False):
    permissions = permissions_for(staff)
    required = "catalog" if kind in {"products", "variants"} else kind
    if required not in permissions or (export and "exports" not in permissions):
        raise HTTPException(403, "دسترسی کافی ندارید.")
    caps = get_settings().store.commerce
    if (kind == "variants" and not caps.variants) or (
        kind == "inventory" and "physical" not in caps.fulfillments
    ):
        raise HTTPException(404, "این بخش فعال نیست.")


def summary(batch):
    return {
        key: getattr(batch, key) if key!="created_at" else batch.created_at.replace(tzinfo=UTC)
        for key in ("id", "kind", "total", "errors", "status", "revision", "created_at")
    }


def detail(batch, data):
    results = [
        {k: v for k, v in row.items() if k in {"row", "action", "label", "error"}}
        for row in data.get("results", [])
    ]
    return {
        **summary(batch),
        "headers": data["headers"],
        "fields": imports.columns(batch.kind),
        "mapping": data["mapping"],
        "sample": data["rows"][:5],
        "results": results,
    }


@router.get("/{kind}/template")
async def template(kind: Kind, staff: Staff, format: Extension = "xlsx"):
    authorize(staff, kind)
    return await run_in_threadpool(
        spreadsheets.download,
        kind + "-example",
        imports.columns(kind).values(),
        imports.cells(kind, [imports.SAMPLES[kind]]),
        format,
    )


@router.get("/{kind}/export")
async def export(
    kind: Kind, db: DB, staff: Staff, format: Extension = "xlsx", page: int = Query(1, ge=1, le=100000)
):
    authorize(staff, kind, True)
    rows = await imports.export_rows(db, kind, page)
    if not rows:
        raise HTTPException(404, "این صفحه داده‌ای ندارد.")
    response = await run_in_threadpool(
        spreadsheets.download, f"{kind}-{page}", imports.columns(kind).values(), rows, format
    )
    audit.log(db, staff.id, "export_" + kind, meta={"page": page, "count": len(rows), "format": format})
    await db.commit()
    return response


@router.get("/{kind}/history")
async def history(kind: Kind, db: DB, staff: Staff, page: int = Query(1, ge=1, le=100000)):
    authorize(staff, kind)
    batches = await db.scalars(
        select(ImportBatch).options(defer(ImportBatch.payload))
        .where(ImportBatch.kind == kind, ImportBatch.actor_id == staff.id)
        .order_by(ImportBatch.created_at.desc(), ImportBatch.id)
        .offset(10 * (page - 1))
        .limit(11)
    )
    return [summary(batch) for batch in batches]


@router.post("/{kind}/upload")
async def upload(kind: Kind, request: Request, db: DB, staff: Staff):
    authorize(staff, kind)
    limit=spreadsheets.MAX_BYTES+65536
    length=request.headers.get("content-length","")
    if not length.isdecimal() or len(length)>10 or int(length)>limit:
        raise HTTPException(413,"حجم درخواست مجاز نیست.")
    async with request.form(max_files=1, max_fields=0) as form:
        file = form.get("file")
        if not isinstance(file, UploadFile) or not file.filename:
            raise HTTPException(422, "فایل را انتخاب کنید.")
        if not file.size or file.size > spreadsheets.MAX_BYTES:
            raise HTTPException(413, "حجم فایل باید از صفر تا ۲ مگابایت باشد.")
        data = await run_in_threadpool(
            spreadsheets.parse, await file.read(), file.filename.rsplit(".", 1)[-1].lower()
        )
    data["mapping"] = {
        field: col
        for field, label in imports.columns(kind).items()
        for col in data["headers"]
        if col in (field, label)
    }
    batch = ImportBatch(
        kind=kind,
        actor_id=staff.id,
        total=len(data["rows"]),
        status="uploaded",
        payload=vault.encrypt_item(data),
    )
    db.add(batch)
    await db.flush()
    audit.log(
        db,
        staff.id,
        "import_upload",
        entity="import",
        entity_id=batch.id,
        meta={"kind": kind, "rows": batch.total},
    )
    await db.commit()
    return detail(batch, data)


async def load(db, staff, kind, uid, revision=None):
    authorize(staff, kind)
    conditions = [ImportBatch.id == uid, ImportBatch.actor_id == staff.id, ImportBatch.kind == kind]
    if revision is not None:
        # Claim before the first savepoint, including on SQLite.
        result = await db.execute(
            update(ImportBatch)
            .where(*conditions, ImportBatch.revision == revision)
            .values(revision=ImportBatch.revision + 1)
        )
        if result.rowcount != 1:
            raise HTTPException(409, "نسخه تغییر کرده است. سوابق را تازه کنید.")
    batch = await db.scalar(select(ImportBatch).where(*conditions))
    if not batch or not batch.payload or batch.created_at.replace(tzinfo=UTC) < utcnow() - timedelta(days=7):
        raise HTTPException(404, "پیش‌نویس در دسترس نیست.")
    return batch, vault.decrypt_item(batch.payload)


@router.get("/{kind}/batch/{uid}")
async def resume(kind: Kind, uid: str, db: DB, staff: Staff):
    return detail(*await load(db, staff, kind, uid))


class Revision(BaseModel):
    revision: int = Field(ge=1, le=2_000_000_000)


class Preview(Revision):
    mapping: dict[str, str] = Field(min_length=1, max_length=spreadsheets.MAX_COLUMNS)


def validate_mapping(kind, data, mapping):
    if (
        mapping.keys() - imports.columns(kind).keys()
        or set(mapping.values()) - set(data["headers"])
        or len(set(mapping.values())) != len(mapping)
    ):
        raise HTTPException(422, "ستون‌های همسان یا ناشناخته را اصلاح کنید.")


@router.post("/{kind}/batch/{uid}/preview")
async def preview(kind: Kind, uid: str, payload: Preview, db: DB, staff: Staff):
    batch, data = await load(db, staff, kind, uid, payload.revision)
    validate_mapping(kind, data, payload.mapping)
    data["mapping"] = payload.mapping
    data["results"] = await imports.process(db, kind, data, staff.id)
    batch.errors = sum("error" in row for row in data["results"])
    batch.status = "invalid" if batch.errors else "ready"
    batch.payload = vault.encrypt_item(data)
    await db.commit()
    return detail(batch, data)


@router.post("/{kind}/batch/{uid}/{action}")
async def finalize(
    kind: Kind, uid: str, action: Literal["commit", "discard"], payload: Revision, db: DB, staff: Staff
):
    batch, data = await load(db, staff, kind, uid, payload.revision)
    if action == "commit":
        if batch.status != "ready" or batch.errors:
            raise HTTPException(409, "ابتدا همه خطاها را برطرف و پیش‌نمایش را تأیید کنید.")
        validate_mapping(kind, data, data["mapping"])
        await imports.process(db, kind, data, staff.id, commit=True)
    batch.status = "completed" if action == "commit" else "discarded"
    batch.payload = None
    audit.log(
        db,
        staff.id,
        "import_" + action,
        entity="import",
        entity_id=uid,
        meta={"kind": kind, "rows": batch.total},
    )
    await db.commit()
    if action == "commit" and kind == "products":
        await merchandising.invalidate()
    return summary(batch)
