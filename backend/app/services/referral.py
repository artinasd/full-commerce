from __future__ import annotations

import secrets

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.money import report_amount, report_sum
from app.models import Order, ReferralReward, User
from app.services import wallet

_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_referral_code() -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(8))


async def unique_referral_code(session: AsyncSession) -> str:
    for _ in range(10):
        code = generate_referral_code()
        exists = await session.scalar(select(func.count()).select_from(User).where(User.referral_code == code))
        if not exists:
            return code
    raise RuntimeError("Could not generate a unique referral code")


async def apply_referral_code(session: AsyncSession, user: User, code: str | None) -> None:
    if "referrals" not in get_settings().store.features or not code or user.referred_by_id:
        return
    referrer = await session.scalar(select(User).where(User.referral_code == code.strip().upper()))
    if referrer is None or referrer.id == user.id:
        return
    # Reject mutual/transitive referral cycles.
    cursor = referrer.referred_by_id
    seen = {user.id, referrer.id}
    while cursor and len(seen) < 20:
        if cursor in seen:
            return
        seen.add(cursor)
        cursor = await session.scalar(select(User.referred_by_id).where(User.id == cursor))
    user.referred_by_id = referrer.id


async def reward_referrer(session: AsyncSession, order: Order) -> ReferralReward | None:
    """Credit the referrer once, on the referred user's first paid order."""
    settings = get_settings()
    if "referrals" not in settings.store.features or settings.referral_reward_irr <= 0 or order.amount_irr <= 0:
        return None
    user = await session.get(User, order.user_id)
    if user is None or not user.referred_by_id:
        return None
    # Serialize first-purchase rewards for different orders by the same buyer.
    await session.scalar(select(User.id).where(User.id == user.id).with_for_update())
    paid_before = await session.scalar(
        select(func.count())
        .select_from(Order)
        .where(Order.user_id == user.id, Order.paid_at.is_not(None), Order.status != "payment_review", Order.id != order.id)
    )
    if paid_before:
        return None
    existing = await session.scalar(select(ReferralReward).where(ReferralReward.order_id == order.id))
    if existing:
        return None
    referrer = await session.get(User, user.referred_by_id)
    if referrer is None:
        return None
    reward = ReferralReward(
        referrer_id=referrer.id,
        referred_user_id=user.id,
        order_id=order.id,
        amount_irr=settings.referral_reward_irr,
        status="credited",
    )
    session.add(reward)
    try:
        await wallet.credit(
            session,
            referrer,
            settings.referral_reward_irr,
            kind="referral",
            reference=order.id,
            description="پاداش معرفی دوست",
        )
    except wallet.BalanceLimit:
        reward.status = "pending"
    return reward


async def referral_summary(session: AsyncSession, user: User) -> dict:
    settings = get_settings()
    invited = await session.scalar(select(func.count()).select_from(User).where(User.referred_by_id == user.id))
    total = await session.scalar(
        select(report_sum(session, ReferralReward.amount_irr)).where(
            ReferralReward.referrer_id == user.id, ReferralReward.status == "credited"
        )
    )
    rewards = (
        await session.execute(
            select(ReferralReward).where(ReferralReward.referrer_id == user.id).order_by(ReferralReward.created_at.desc()).limit(20)
        )
    ).scalars().all()
    return {
        "code": user.referral_code,
        "link": f"{settings.frontend_url.rstrip('/')}/login?mode=register&ref={user.referral_code}",
        "invited_count": int(invited or 0),
        "total_reward_irr": report_amount(int(total)),
        "rewards": [
            {
                "id": r.id,
                "amount_irr": r.amount_irr,
                "status": r.status,
                "created_at": r.created_at.isoformat(),
            }
            for r in rewards
        ],
    }
