"""Fingerprint licensed inventory without exposing codes in a searchable column."""

import hmac

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.digital import LicenseFingerprint
from app.models.models import InventoryItem, Plan
from app.services.vault import decrypt_item

INDEXED = "legacy-index-v1"


class DuplicateLicenseError(ValueError):
    pass


def digest(key: str) -> str:
    secret = hmac.digest(get_settings().vault_key_bytes, b"license-inventory-fingerprint-v1", "sha256")
    return hmac.digest(secret, key.encode("utf-8"), "sha256").hex()


async def lock_for_import(session: AsyncSession, plan_id: str) -> None:
    if session.get_bind().dialect.name == "sqlite":
        await session.execute(update(Plan).where(Plan.id == plan_id).values(asset_id=Plan.asset_id))
    await session.get(Plan, plan_id, with_for_update=True, populate_existing=True)


async def index_legacy(session: AsyncSession, plan_id: str) -> None:
    if await session.get(LicenseFingerprint, (plan_id, INDEXED)):
        return
    cursor = ""
    while True:
        rows = (await session.execute(
            select(InventoryItem.id, InventoryItem.encrypted_payload)
            .where(InventoryItem.plan_id == plan_id, InventoryItem.id > cursor)
            .order_by(InventoryItem.id).limit(500)
        )).all()
        if not rows:
            break
        fingerprints = set()
        for row in rows:
            key = decrypt_item(row.encrypted_payload).get("license_key")
            if isinstance(key, str) and key.strip():
                fingerprints.add(digest(key.strip()))
        await _insert_missing(session, plan_id, fingerprints, reject_duplicate=False)
        cursor = rows[-1].id
    session.add(LicenseFingerprint(plan_id=plan_id, digest=INDEXED))


async def _insert_missing(
    session: AsyncSession, plan_id: str, fingerprints: set[str], *, reject_duplicate: bool,
) -> None:
    if not fingerprints:
        return
    existing = set(await session.scalars(
        select(LicenseFingerprint.digest).where(
            LicenseFingerprint.plan_id == plan_id, LicenseFingerprint.digest.in_(fingerprints),
        )
    ))
    if existing and reject_duplicate:
        raise DuplicateLicenseError("An imported code already exists for this variant")
    values = [{"plan_id": plan_id, "digest": value} for value in fingerprints - existing]
    if values:
        await session.execute(insert(LicenseFingerprint), values)


async def record_batch(session: AsyncSession, plan_id: str, fingerprints: list[str]) -> None:
    unique = set(fingerprints)
    if len(unique) != len(fingerprints):
        raise DuplicateLicenseError("The upload repeats a code")
    await _insert_missing(session, plan_id, unique, reject_duplicate=True)
