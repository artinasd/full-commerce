from datetime import UTC, datetime, timedelta
from hashlib import sha256

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.money import MAX_IRR, report_amount, report_sum
from app.models import Order, User
from app.models.retention import (
    RetentionAccount,
    RetentionAward,
    RetentionEntry,
    RetentionSettings,
    RetentionVoucher,
)
from app.services import wallet

MAX_AWARD = 1_000_000_000


class RetentionError(ValueError):
    pass


class Validated(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)


class Tier(Validated):
    label: str = Field(min_length=1, max_length=50)
    minimum_irr: int = Field(gt=0, le=MAX_IRR)
    multiplier_bps: int = Field(default=10_000, ge=10_000, le=50_000)


class Rules(Validated):
    points_enabled: bool = False
    spend_step_irr: int = Field(default=100_000, ge=1_000, le=MAX_IRR)
    points_per_step: int = Field(default=1, ge=1, le=1_000)
    expiry_days: int = Field(default=365, ge=1, le=1_825)
    credit_irr_per_point: int = Field(default=0, ge=0, le=MAX_IRR)
    gift_vouchers: bool = False
    referral_points: int = Field(default=0, ge=0, le=100_000)
    tiers: list[Tier] = Field(default_factory=list, max_length=10)
    recovery_hours: int = Field(default=0, ge=0, le=168)
    reengagement_days: int = Field(default=0, ge=0, le=365)
    reengagement_tag: str = Field(default="", max_length=60)

    @model_validator(mode="after")
    def valid_tiers(self):
        thresholds = [tier.minimum_irr for tier in self.tiers]
        if thresholds != sorted(set(thresholds)) or len({tier.label for tier in self.tiers}) != len(thresholds):
            raise ValueError("آستانه‌های سطح عضویت باید یکتا و به ترتیب صعودی باشند")
        most = max((tier.multiplier_bps for tier in self.tiers), default=10_000)
        if self.credit_irr_per_point * self.points_per_step * most >= self.spend_step_irr * 10_000:
            raise ValueError("ارزش امتیاز حاصل از خرید باید کمتر از مبلغ آن خرید باشد")
        return self


def enabled() -> bool:
    store = get_settings().store
    return store.commerce.retention and store.currency != "USDT"


def wallet_enabled() -> bool:
    return "wallet" in get_settings().store.providers


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


async def settings(session: AsyncSession, *, lock: bool = False) -> tuple[int, Rules]:
    row = await session.get(RetentionSettings, get_settings().store.id, with_for_update=lock, populate_existing=lock)
    return (row.revision, Rules.model_validate(row.settings)) if row else (0, Rules())


def insert_for(session: AsyncSession):
    return sqlite_insert if session.get_bind().dialect.name == "sqlite" else pg_insert


async def account_for_update(session: AsyncSession, user_id: str) -> RetentionAccount:
    # Account rows serialize earn, reverse, expire and spend without locking unrelated wallets.
    insert = insert_for(session)
    await session.execute(insert(RetentionAccount).values(user_id=user_id).on_conflict_do_nothing())
    return await session.get(RetentionAccount, user_id, with_for_update=True, populate_existing=True)


async def would_create_referral_cycle(session: AsyncSession, buyer_id: str, referrer_id: str) -> bool:
    chain = select(RetentionAccount.referrer_id).where(
        RetentionAccount.user_id == referrer_id, RetentionAccount.referrer_id.is_not(None),
    ).cte(recursive=True)
    chain = chain.union(select(RetentionAccount.referrer_id).join(chain, RetentionAccount.user_id == chain.c.referrer_id)
                        .where(RetentionAccount.referrer_id.is_not(None)))
    return bool(await session.scalar(select(chain.c.referrer_id).where(chain.c.referrer_id == buyer_id)))


def add_entry(session: AsyncSession, user_id: str, kind: str, reference: str, points: int, amount_irr: int = 0):
    session.add(RetentionEntry(
        user_id=user_id, kind=kind, reference=reference, points=points, amount_irr=amount_irr,
    ))


async def qualifying_spend(session: AsyncSession, user_id: str) -> int:
    return int(await session.scalar(select(report_sum(session, RetentionAward.retained_irr)).where(
        RetentionAward.user_id == user_id, RetentionAward.kind == "purchase",
    )))


def current_tier(rules: Rules, spend: int) -> Tier | None:
    return next((tier for tier in reversed(rules.tiers) if spend >= tier.minimum_irr), None)


def merchandise(order: Order) -> int:
    if not order.is_cart:
        return 0 if order.status == "refunded" else order.amount_irr
    return sum(
        max(0, line.amount - (line.freight or 0) - (line.tax or 0) - (line.cod_fee or 0))
        for line in order.lines if line.refunded_at is None
    )


def earned_points(retained: int, numerator: int, step: int) -> int:
    return min(MAX_AWARD, retained * numerator // (step * 10_000))


def record_award(
    session: AsyncSession, account: RetentionAccount, order: Order, kind: str,
    *, retained: int, points: int, step: int, numerator: int, expires_at: datetime,
):
    debt_paid = min(account.debt, points)
    account.debt -= debt_paid
    session.add(RetentionAward(
        user_id=account.user_id, order_id=order.id, kind=kind, retained_irr=retained, points=points,
        remaining=points - debt_paid, spend_step_irr=step, earn_numerator=numerator, expires_at=expires_at,
    ))
    if points:
        add_entry(session, account.user_id, kind, order.id, points)


async def on_order_settled(session: AsyncSession, order: Order, now: datetime) -> None:
    if not enabled() or order.currency != "IRR":
        return
    _, rules = await settings(session)
    if not (rules.points_enabled or rules.tiers or rules.referral_points):
        return
    buyer = await session.get(User, order.user_id)
    retained = merchandise(order)
    if not buyer or not buyer.is_active or buyer.is_admin or retained <= 0:
        return
    account = await account_for_update(session, buyer.id)
    if await session.scalar(select(RetentionAward.id).where(RetentionAward.order_id == order.id)):
        return
    tier = current_tier(rules, await qualifying_spend(session, buyer.id))
    multiplier = tier.multiplier_bps if tier else 10_000
    numerator = rules.points_per_step * multiplier if rules.points_enabled else 0
    expires = now + timedelta(days=rules.expiry_days)
    record_award(
        session, account, order, "purchase", retained=retained, step=rules.spend_step_irr,
        numerator=numerator, points=earned_points(retained, numerator, rules.spend_step_irr), expires_at=expires,
    )
    if not account.referrer_id or not rules.referral_points:
        return
    prior = await session.scalar(select(Order.id).where(
        Order.user_id == buyer.id, Order.id != order.id, Order.paid_at.is_not(None), Order.status != "payment_review",
    ).limit(1))
    if prior:
        return
    referrer = await session.get(User, account.referrer_id)
    if referrer and referrer.is_active and not referrer.is_admin:
        inviter = await account_for_update(session, referrer.id)
        record_award(
            session, inviter, order, "referral", retained=retained, step=1, numerator=0,
            points=rules.referral_points, expires_at=expires,
        )


def expire_award(session: AsyncSession, award: RetentionAward) -> None:
    if award.remaining:
        add_entry(session, award.user_id, "expired", award.id, -award.remaining)
        award.expired += award.remaining
        award.remaining = 0


async def on_order_refunded(session: AsyncSession, order: Order, reference: str, now: datetime) -> None:
    if order.currency != "IRR":
        return
    # Preserve outstanding historical settlements even after disabling new rewards.
    basis = merchandise(order)
    awards = (await session.scalars(select(RetentionAward).where(RetentionAward.order_id == order.id)
                                    .order_by(RetentionAward.kind))).all()
    for award in awards:
        account = await account_for_update(session, award.user_id)
        await session.refresh(award)
        award.retained_irr = min(award.retained_irr, basis)
        retained = award.retained_irr
        desired = (award.points if retained else 0) if award.kind == "referral" else earned_points(
            retained, award.earn_numerator, award.spend_step_irr,
        )
        inverse = award.points - desired - award.reversed
        if inverse <= 0:
            continue
        if utc(award.expires_at) <= now:
            expire_award(session, award)
        unspent = min(award.remaining, inverse)
        was_expired = min(award.expired, inverse - unspent)
        award.remaining -= unspent
        award.expired -= was_expired
        award.reversed += inverse
        account.debt += inverse - unspent - was_expired
        add_entry(session, award.user_id, "reversed", reference, -(inverse - was_expired))


async def available_awards(session: AsyncSession, user_id: str, now: datetime) -> list[RetentionAward]:
    return list(await session.scalars(select(RetentionAward).where(
        RetentionAward.user_id == user_id, RetentionAward.remaining > 0, RetentionAward.expires_at > now,
    ).order_by(RetentionAward.expires_at, RetentionAward.id)))


async def redeem_points(session: AsyncSession, user: User, points: int, key: str, now: datetime) -> None:
    # Wallet is locked before the account, matching settlement and refund paths.
    user = await session.get(User, user.id, with_for_update=True, populate_existing=True)
    account = await account_for_update(session, user.id)
    existing = await session.scalar(select(RetentionEntry).where(
        RetentionEntry.user_id == user.id, RetentionEntry.kind == "redeemed", RetentionEntry.reference == key,
    ))
    if existing:
        if existing.points != -points:
            raise RetentionError("درخواست قبلی با تعداد امتیاز دیگری ثبت شده است")
        return
    _, rules = await settings(session)
    if not wallet_enabled() or not rules.credit_irr_per_point:
        raise RetentionError("تبدیل امتیاز به اعتبار فعال نیست")
    awards = await available_awards(session, user.id, now)
    if points > max(0, sum(award.remaining for award in awards) - account.debt):
        raise RetentionError("امتیاز قابل استفاده کافی نیست")
    amount = points * rules.credit_irr_per_point
    if amount > MAX_IRR:
        raise RetentionError("مبلغ از سقف اعتبار کیف پول بیشتر است")
    try:
        await wallet.credit(session, user, amount, kind="loyalty_credit", reference=key, description="تبدیل امتیاز")
    except wallet.BalanceLimit as exc:
        raise RetentionError("مبلغ از سقف اعتبار کیف پول بیشتر است") from exc
    pending = points
    for award in awards:
        used = min(award.remaining, pending)
        award.remaining -= used
        pending -= used
        if not pending:
            break
    add_entry(session, user.id, "redeemed", key, -points, amount)


def voucher_digest(code: str) -> str:
    return sha256(code.encode("ascii")).hexdigest()


async def claim_voucher(session: AsyncSession, user: User, code: str, now: datetime) -> None:
    user = await session.get(User, user.id, with_for_update=True, populate_existing=True)
    voucher = await session.scalar(select(RetentionVoucher).where(
        RetentionVoucher.digest == voucher_digest(code), RetentionVoucher.recipient_id == user.id,
    ).with_for_update())
    if not voucher:
        raise RetentionError("بن هدیه معتبر نیست")
    if voucher.claimed_at:
        return
    if voucher.revoked_at or utc(voucher.expires_at) <= now:
        raise RetentionError("بن هدیه معتبر نیست")
    try:
        await wallet.credit(session, user, voucher.amount_irr, kind="gift_voucher", reference=voucher.id,
                            description=voucher.label)
    except wallet.BalanceLimit as exc:
        raise RetentionError("مبلغ از سقف اعتبار کیف پول بیشتر است") from exc
    voucher.claimed_at = now
    add_entry(session, user.id, "gift_voucher", voucher.id, 0, voucher.amount_irr)


async def summary(session: AsyncSession, user: User) -> dict:
    now = datetime.now(UTC)
    _, rules = await settings(session)
    account = await session.get(RetentionAccount, user.id)
    awards = await available_awards(session, user.id, now)
    spend = await qualifying_spend(session, user.id)
    tier = current_tier(rules, spend)
    next_tier = next((item for item in rules.tiers if spend < item.minimum_irr), None)
    entries = (await session.scalars(select(RetentionEntry).where(RetentionEntry.user_id == user.id)
                                    .order_by(RetentionEntry.created_at.desc(), RetentionEntry.id).limit(50))).all()
    referral_count = None
    if rules.referral_points:
        referral_count = await session.scalar(select(func.count()).select_from(RetentionAccount).where(
            RetentionAccount.referrer_id == user.id,
        ))
    return {
        "available_points": report_amount(max(0, sum(item.remaining for item in awards) - (account.debt if account else 0))),
        "debt_points": report_amount(account.debt if account else 0), "points_enabled": rules.points_enabled,
        "next_expiry": utc(awards[0].expires_at) if awards else None, "qualifying_spend_irr": report_amount(spend),
        "tier": tier, "next_tier": next_tier, "credit_irr_per_point": rules.credit_irr_per_point if wallet_enabled() else 0,
        "gift_vouchers": rules.gift_vouchers and wallet_enabled(), "referral_code": user.referral_code if rules.referral_points else None,
        "referral_count": referral_count, "referral_joined": bool(account and account.referrer_id),
        "marketing_email": bool(account and account.email_consent and user.marketing_email_opt_in),
        "marketing_sms": bool(account and account.sms_consent and user.marketing_sms_opt_in),
        "sms_available": "sms" in get_settings().store.features,
        "email_verified": user.email_verified, "phone_verified": user.phone_verified,
        "entries": [{"id": row.id, "kind": row.kind, "points": row.points, "amount_irr": row.amount_irr,
                     "created_at": utc(row.created_at)} for row in entries],
    }
