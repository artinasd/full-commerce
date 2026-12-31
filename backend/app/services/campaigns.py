"""Exact cart discounts, ordered stacking and redemption reservations."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.money import MAX_IRR
from app.models.campaigns import PromotionCampaign, PromotionRedemption
from app.models.models import Category, Order, ProductCategory, User
from app.services.normalization import normalize

Identifier = Annotated[str, Field(min_length=1, max_length=36)]
Irr = Annotated[int, Field(strict=True, ge=0, le=MAX_IRR)]
Quantity = Annotated[int, Field(strict=True, ge=1, le=1000)]
Code = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,40}$")]
CampaignKind = Literal["percentage", "fixed", "free_shipping", "buy_x_get_y", "bundle"]
INACTIVE_ORDERS = ("cancelled", "expired")


class Targets(BaseModel):
    model_config = ConfigDict(extra="forbid")

    products: list[Identifier] = Field(default_factory=list, max_length=100)
    categories: list[Identifier] = Field(default_factory=list, max_length=100)
    brands: list[Identifier] = Field(default_factory=list, max_length=100)
    variants: list[Identifier] = Field(default_factory=list, max_length=100)


class BuyGet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    buy_quantity: Quantity
    reward_quantity: Quantity
    reward_variants: list[Identifier] = Field(min_length=1, max_length=100)
    reward_bps: int = Field(default=10_000, strict=True, ge=1, le=10_000)


class Bundle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variants: dict[Identifier, Quantity] = Field(min_length=1, max_length=30)
    price_irr: Irr = Field(gt=0)


class Rules(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: CampaignKind
    value: Irr = 0
    targets: Targets = Field(default_factory=Targets)
    minimum_irr: Irr = 0
    maximum_irr: Irr | None = Field(default=None, gt=0)
    customer_limit: int | None = Field(default=None, strict=True, ge=1, le=100_000)
    global_limit: int | None = Field(default=None, strict=True, ge=1, le=100_000_000)
    first_purchase: bool = False
    segments: list[Annotated[str, Field(min_length=1, max_length=32)]] = Field(default_factory=list, max_length=25)
    stackable: bool = False
    buy_get: BuyGet | None = None
    bundle: Bundle | None = None

    @model_validator(mode="after")
    def check_kind(self):
        if self.kind == "percentage" and not 0 < self.value <= 10_000:
            raise ValueError("درصد تخفیف باید بین ۰٫۰۱ و ۱۰۰ باشد")
        if self.kind == "fixed" and not self.value:
            raise ValueError("مبلغ تخفیف باید بزرگ‌تر از صفر باشد")
        if self.kind not in {"fixed", "percentage"} and self.value:
            raise ValueError("نوع کمپین فیلد مبلغ یا درصد ندارد")
        if (self.kind == "buy_x_get_y") != (self.buy_get is not None):
            raise ValueError("شرایط تعداد خرید و هدیه معتبر نیست")
        if (self.kind == "bundle") != (self.bundle is not None):
            raise ValueError("شرایط بستهٔ کالا معتبر نیست")
        return self


class CampaignInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=120)
    code: Code | None = None
    enabled: bool = False
    priority: int = Field(default=0, strict=True, ge=-10_000, le=10_000)
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None
    rules: Rules

    @model_validator(mode="after")
    def schedule(self):
        if self.ends_at and self.starts_at and self.ends_at <= self.starts_at:
            raise ValueError("پایان کمپین باید پس از شروع باشد")
        return self


def enabled() -> bool:
    store = get_settings().store
    return "promotions" in store.features and store.currency != "USDT"


def _allocate(amount: int, weights: list[int]) -> list[int]:
    """Largest remainder, with earlier positions winning ties."""
    if not amount:
        return [0] * len(weights)
    total_weight = sum(weights)
    parts = [divmod(amount * weight, total_weight) for weight in weights]
    remainder = amount - sum(whole for whole, _ in parts)
    extra = set(sorted(range(len(parts)), key=lambda i: (-parts[i][1], i))[:remainder])
    return [whole + int(i in extra) for i, (whole, _) in enumerate(parts)]


def _percent(amount: int, bps: int) -> int:
    return (amount * bps + 5000) // 10_000


@dataclass
class Unit:
    position: int
    plan_id: str
    product_id: str
    fulfillment: str
    gross: int
    net: int


@dataclass
class Applied:
    campaign: PromotionCampaign
    merchandise: dict[int, int] = field(default_factory=dict)
    freight: dict[int, int] = field(default_factory=dict)
    maximum_freight: int | None = None
    free_shipping: bool = False

    def public(self) -> dict:
        return {
            "id": self.campaign.id,
            "revision": self.campaign.revision,
            "title": self.campaign.title,
            "code": self.campaign.code,
            "merchandise_irr": sum(self.merchandise.values()),
            "freight_irr": sum(self.freight.values()),
        }


@dataclass
class Evaluation:
    units: list[Unit] = field(default_factory=list)
    applied: list[Applied] = field(default_factory=list)
    coupon: Literal["applied", "ineligible"] | None = None


async def usage(session: AsyncSession, ids: list[str], user_id: str | None = None) -> dict[str, tuple[int, int]]:
    red = PromotionRedemption
    rows = await session.execute(
        select(red.campaign_id, func.count(), func.sum(case((Order.user_id == user_id, 1), else_=0)))
        .join(Order, Order.id == red.order_id)
        .where(red.campaign_id.in_(ids), red.released_at.is_(None), Order.status.not_in(INACTIVE_ORDERS))
        .group_by(red.campaign_id)
    )
    return {campaign_id: (total, personal) for campaign_id, total, personal in rows}


async def _categories(session: AsyncSession, products: list[str]) -> dict[str, set[str]]:
    ancestors = dict((await session.execute(select(Category.id, Category.parent_id))).all())
    result: dict[str, set[str]] = defaultdict(set)
    rows = await session.execute(
        select(ProductCategory.product_id, ProductCategory.category_id)
        .where(ProductCategory.product_id.in_(products))
    )
    for product_id, category_id in rows:
        found = result[product_id]
        while category_id and category_id not in found:
            found.add(category_id)
            category_id = ancestors.get(category_id)
    return result


def _eligible(
    units: list[Unit], targets: Targets, brands: dict[str, str | None], categories: dict[str, set[str]],
) -> list[Unit]:
    return [
        unit for unit in units
        if (not targets.products or unit.product_id in targets.products)
        and (not targets.brands or brands[unit.product_id] in targets.brands)
        and (not targets.categories or categories.get(unit.product_id, set()).intersection(targets.categories))
        and (not targets.variants or unit.plan_id in targets.variants)
    ]


def _bundle(units: list[Unit], bundle: Bundle) -> tuple[list[Unit], int]:
    by_variant: dict[str, list[Unit]] = defaultdict(list)
    for unit in units:
        by_variant[unit.plan_id].append(unit)
    sets = min(len(by_variant[key]) // quantity for key, quantity in bundle.variants.items())
    selected = [
        unit for key, quantity in bundle.variants.items() for unit in by_variant[key][:sets * quantity]
    ]
    return sorted(selected, key=lambda unit: unit.position), sum(unit.net for unit in selected) - sets * bundle.price_irr


def _discount(rules: Rules, units: list[Unit], all_units: list[Unit]) -> dict[int, int]:
    total = sum(unit.net for unit in units)
    if rules.kind == "percentage":
        desired = _percent(total, rules.value)
    elif rules.kind == "fixed":
        desired = rules.value
    elif rules.buy_get:
        offer = rules.buy_get
        qualifiers = [unit for unit in units if unit.plan_id not in offer.reward_variants]
        reward_limit = len(qualifiers) // offer.buy_quantity * offer.reward_quantity
        rewards = sorted(
            (unit for unit in all_units if unit.plan_id in offer.reward_variants and unit.net > 0),
            key=lambda unit: (unit.net, unit.position),
        )[:reward_limit]
        desired = _percent(sum(unit.net for unit in rewards), offer.reward_bps)
        # Spread the offer across the units that qualify for it. A partial return
        # refunds only its paid share, so keeping a gift cannot bypass buy X.
        groups = (len(rewards) + offer.reward_quantity - 1) // offer.reward_quantity
        units = sorted(qualifiers[:groups * offer.buy_quantity] + rewards, key=lambda unit: unit.position)
    elif rules.bundle:
        units, desired = _bundle(units, rules.bundle)
    else:
        return {}
    weights = [unit.net for unit in units]
    limit = min(sum(weights), rules.maximum_irr or MAX_IRR)
    amount = max(0, min(limit, desired))
    return {unit.position: amount for unit, amount in zip(units, _allocate(amount, weights), strict=True) if amount}


async def evaluate(
    session: AsyncSession,
    lines: list[dict],
    brands: dict[str, str | None],
    code: str | None,
    *,
    user: User | None,
    lock: bool,
) -> Evaluation:
    if not enabled():
        if code:
            raise HTTPException(404, "کمپین‌های تخفیف فعال نیستند")
        return Evaluation()

    # Checkout acquires these locks after plan locks. Same-buyer campaign
    # attempts and different-buyer uses of a limited campaign serialize.
    if lock and user:
        user = await session.get(User, user.id, with_for_update=True, populate_existing=True)
    now = datetime.now(UTC)
    stmt = select(PromotionCampaign).where(
        PromotionCampaign.enabled.is_(True),
        or_(PromotionCampaign.code.is_(None), PromotionCampaign.code == code),
        or_(PromotionCampaign.starts_at.is_(None), PromotionCampaign.starts_at <= now),
        or_(PromotionCampaign.ends_at.is_(None), PromotionCampaign.ends_at > now),
    ).order_by(PromotionCampaign.id)
    if lock:
        stmt = stmt.with_for_update()
    rows = list(await session.scalars(stmt))
    result = Evaluation(coupon="ineligible" if code else None)
    if not rows:
        return result

    rules_by_id = {row.id: Rules.model_validate(row.rules) for row in rows}
    limited = [key for key, rule in rules_by_id.items() if rule.global_limit or rule.customer_limit]
    use_counts = await usage(session, limited, user.id if user else None) if limited else {}
    categories = await _categories(session, list(brands)) if any(r.targets.categories for r in rules_by_id.values()) else {}
    units = result.units
    for line in lines:
        units.extend(
            Unit(len(units) + 1, line["plan_id"], line["product_id"], line["fulfillment"], line["amount_irr"], line["amount_irr"])
            for _ in range(line["quantity"])
        )
    has_prior_order = bool(user and any(rule.first_purchase for rule in rules_by_id.values()) and await session.scalar(
        select(Order.id).where(Order.user_id == user.id, Order.status.not_in(INACTIVE_ORDERS)).limit(1)
    ))
    segments = {normalize(tag) for tag in (user.tags or [])} if user else set()
    gross = sum(unit.gross for unit in units)
    physical = any(unit.fulfillment == "physical" for unit in units)
    now = datetime.now(UTC)
    commerce = get_settings().store.commerce
    for row in sorted(rows, key=lambda row: (row.code is None, -row.priority, row.id)):
        rules = rules_by_id[row.id]
        if row.ends_at and row.ends_at.replace(tzinfo=UTC) <= now:
            continue
        if (rules.targets.categories and not commerce.categories) or (rules.targets.brands and not commerce.brands):
            continue
        total, personal = use_counts.get(row.id, (0, 0))
        if rules.global_limit is not None and total >= rules.global_limit:
            continue
        if rules.customer_limit is not None and (not user or personal >= rules.customer_limit):
            continue
        if rules.first_purchase and (not user or has_prior_order):
            continue
        if rules.segments and not segments.intersection(normalize(tag) for tag in rules.segments):
            continue
        if gross < rules.minimum_irr or (result.applied and not rules.stackable):
            continue
        chosen = _eligible(units, rules.targets, brands, categories)
        if not chosen or (rules.kind == "free_shipping" and not physical):
            continue
        effect = Applied(row)
        if rules.kind == "free_shipping":
            effect.free_shipping = True
            effect.maximum_freight = rules.maximum_irr
        else:
            effect.merchandise = _discount(rules, chosen, units)
            if not effect.merchandise:
                continue
            for unit in units:
                unit.net -= effect.merchandise.get(unit.position, 0)
        result.applied.append(effect)
        if row.code:
            result.coupon = "applied"
        if not rules.stackable:
            break
    return result


def apply_freight(evaluation: Evaluation, lines: list[dict], delivery: dict, totals: dict) -> None:
    if not delivery.get("irr") or not any(effect.free_shipping for effect in evaluation.applied):
        return
    groups = delivery.get("groups") or {"default": {"fee_irr": delivery["irr"]}}
    positions: dict[str, list[int]] = defaultdict(list)
    offset = 1
    for line in lines:
        if line["fulfillment"] == "physical":
            positions[line["shipment_group"]].extend(range(offset, offset + line["quantity"]))
        offset += line["quantity"]
    for effect in evaluation.applied:
        if not effect.free_shipping:
            continue
        available = delivery["irr"]
        discount = min(available, effect.maximum_freight or available)
        amounts = _allocate(discount, [group["fee_irr"] for group in groups.values()])
        for key, reduction in zip(groups, amounts, strict=True):
            if not reduction:
                continue
            group = groups[key]
            original = group["fee_irr"]
            group["fee_irr"] -= reduction
            group["is_free"] = not group["fee_irr"]
            count = len(positions[key])
            before, before_extra = divmod(original, count)
            after, after_extra = divmod(group["fee_irr"], count)
            for index, position in enumerate(positions[key]):
                share = before - after + int(index < before_extra) - int(index < after_extra)
                if share:
                    effect.freight[position] = share
        delivery["irr"] -= discount
        for method in totals:
            if method != "crypto":
                delivery["fees"][method] -= discount
                totals[method] -= discount


def record(session: AsyncSession, order_id: str, applied: list[Applied]) -> None:
    for effect in applied:
        public = effect.public()
        if not (public["merchandise_irr"] or public["freight_irr"]):
            continue
        session.add(PromotionRedemption(
            campaign_id=effect.campaign.id,
            order_id=order_id,
            title=public["title"],
            code=public["code"],
            merchandise_irr=public["merchandise_irr"],
            freight_irr=public["freight_irr"],
            allocations={
                "merchandise": {str(position): amount for position, amount in effect.merchandise.items()},
                "freight": {str(position): amount for position, amount in effect.freight.items()},
            },
        ))


async def release(session: AsyncSession, order_id: str) -> None:
    await session.execute(update(PromotionRedemption).where(
        PromotionRedemption.order_id == order_id, PromotionRedemption.released_at.is_(None),
    ).values(released_at=datetime.now(UTC)))


async def recover(session: AsyncSession, order: Order) -> None:
    redemptions = list(await session.scalars(select(PromotionRedemption).where(
        PromotionRedemption.order_id == order.id, PromotionRedemption.released_at.is_not(None),
    )))
    if not redemptions:
        return
    ids = [row.campaign_id for row in redemptions]
    campaigns = await session.scalars(select(PromotionCampaign).where(PromotionCampaign.id.in_(ids))
                                      .order_by(PromotionCampaign.id).with_for_update())
    counts = await usage(session, ids, order.user_id)
    for row in campaigns:
        rules = Rules.model_validate(row.rules)
        total, personal = counts.get(row.id, (0, 0))
        if ((rules.global_limit is not None and total >= rules.global_limit)
                or (rules.customer_limit is not None and personal >= rules.customer_limit)):
            raise HTTPException(409, "سهمیهٔ تخفیف این سفارش منقضی شده و در دسترس نیست")
    for row in redemptions:
        row.released_at = None
