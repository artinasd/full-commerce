"""Compare-and-set cart writes and checkout consumption."""

from datetime import UTC, datetime

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.baskets import CustomerCart
from app.models.models import Plan, Product
from app.services import industry, vault


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan_id: str = Field(min_length=1, max_length=36)
    quantity: int = Field(strict=True, ge=1, le=1000)
    customizations: industry.Selections = Field(default_factory=dict)


class CartWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(strict=True, ge=0)
    items: list[Entry] = Field(max_length=1000)
    saved: list[Entry] = Field(max_length=1000)
    merge_token: str | None = Field(default=None, pattern=r"^[0-9a-f-]{36}$")

    @model_validator(mode="after")
    def check_limits(self):
        maximum = get_settings().store.commerce.max_cart_units
        if sum(item.quantity for item in self.items) > maximum:
            raise ValueError(f"حداکثر تعداد کالا در سبد {maximum} است")
        for rows in (self.items, self.saved):
            if len({item.plan_id for item in rows}) != len(rows):
                raise ValueError("مدل‌های تکراری را ادغام کنید")
        return self


async def _catalog(session: AsyncSession, ids: list[str]) -> dict[str, dict]:
    plans = {}
    # Leave room for server-bounded old SQLite parameter limits.
    for offset in range(0, len(ids), 400):
        rows = await session.execute(select(Plan.id, Plan.name, Plan.fulfillment, Product.slug).join(Product).where(
            Plan.id.in_(ids[offset:offset+400]), Plan.is_active.is_(True), Product.is_active.is_(True),
            Plan.fulfillment.in_(get_settings().store.commerce.fulfillments),
        ))
        plans.update({pk: dict(name=name, slug=slug, single=kind == "download") for pk, name, kind, slug in rows})
    return plans


async def view(session: AsyncSession, user_id: str, cart: CustomerCart | None = None) -> dict:
    if cart is None:
        cart = await session.get(CustomerCart, user_id)
    if cart is None:
        return dict(revision=0, items=[], saved=[])
    plans = await _catalog(session, list({entry["plan_id"] for entry in cart.items + cart.saved}))

    def hydrate(entries):
        return [{**unseal(item), **plans.get(item["plan_id"], dict(name="مدل در دسترس نیست", slug="", single=False))}
                for item in entries]

    return dict(revision=cart.revision, items=hydrate(cart.items), saved=hydrate(cart.saved))


def seal(item: Entry) -> dict:
    data = item.model_dump(exclude={"customizations"})
    if item.customizations:
        data["sealed_customizations"] = vault.encrypt_item(item.customizations)
    return data


def unseal(item: dict) -> dict:
    data = item.copy()
    if token := data.pop("sealed_customizations", None):
        data["customizations"] = vault.decrypt_item(token)
    return data


async def _lock(session: AsyncSession, user_id: str) -> CustomerCart:
    insert = sqlite_insert if session.get_bind().dialect.name == "sqlite" else pg_insert
    await session.execute(insert(CustomerCart).values(user_id=user_id).on_conflict_do_nothing())
    return await session.get(CustomerCart, user_id, with_for_update=True, populate_existing=True)


async def write(session: AsyncSession, user_id: str, payload: CartWrite) -> dict:
    row = await _lock(session, user_id)
    if payload.merge_token and payload.merge_token in row.merged_tokens:
        return await view(session, user_id, row)
    if row.revision != payload.revision:
        raise HTTPException(409, "سبد خرید در دستگاه دیگری تغییر کرده است")
    requested = payload.items + payload.saved
    known = await _catalog(session, list({item.plan_id for item in requested}))
    existing = {item["plan_id"] for item in row.items + row.saved}
    if not payload.merge_token and any(item.plan_id not in known and item.plan_id not in existing for item in requested):
        raise HTTPException(422, "یکی از مدل‌ها در دسترس نیست")
    if any(known.get(item.plan_id, {}).get("single") and item.quantity != 1 for item in requested):
        raise HTTPException(422, "از کالای دانلودی فقط یک نسخه می‌توان خرید")
    row.items = [seal(item) for item in payload.items if item.plan_id in known or item.plan_id in existing]
    row.saved = [seal(item) for item in payload.saved if item.plan_id in known or item.plan_id in existing]
    if payload.merge_token:
        row.merged_tokens = (row.merged_tokens + [payload.merge_token])[-20:]
    row.revision += 1
    row.updated_at = datetime.now(UTC)
    await session.commit()
    return await view(session, user_id, row)


async def consume(session: AsyncSession, user_id: str, revision: int, items: list[dict]) -> None:
    row = await _lock(session, user_id)
    stored = [Entry.model_validate(unseal(item)).model_dump() for item in row.items]
    submitted = [Entry.model_validate(item).model_dump() for item in items]
    if row.revision != revision or stored != submitted:
        raise HTTPException(409, "سبد خرید تغییر کرده است")
    row.items = []
    row.revision += 1
    row.updated_at = datetime.now(UTC)
