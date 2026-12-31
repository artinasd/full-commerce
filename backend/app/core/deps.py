from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.config import get_settings
from app.core.db import get_session
from app.core.security import decode_access_token
from app.models import StaffRole, User

bearer = HTTPBearer(auto_error=False)

# Only the owner can delegate access, read the audit trail or change roles.
PERMISSIONS = {
    "dashboard": "پیشخوان",
    "catalog": "کالا و قیمت",
    "inventory": "انبار",
    "orders": "سفارش و ارسال",
    "customers": "پرونده مشتریان",
    "customer_status": "تعلیق و بازیابی مشتری",
    "finance": "تراکنش و بازپرداخت",
    "analytics": "گزارش فروش",
    "settings": "تنظیمات و اعلان‌ها",
    "staff": "همکاران و رویدادها",
    "exports": "دریافت خروجی",
    "marketing": "بازاریابی و محتوا",
    "support": "پشتیبانی",
}
ROLES = {
    "owner": ("مالک", set(PERMISSIONS)),
    "manager": ("مدیر فروشگاه", set(PERMISSIONS) - {"staff"}),
    "product_manager": ("مدیر کالا", {"catalog", "exports"}),
    "inventory_manager": ("مدیر انبار", {"inventory", "exports"}),
    "fulfillment": ("مسئول ارسال", {"orders"}),
    "support": ("پشتیبان مشتری", {"support", "customers"}),
    "marketing": ("مدیر بازاریابی", {"marketing", "analytics"}),
    "accountant": ("حسابدار", {"finance", "analytics", "exports", "orders"}),
    "analyst": ("تحلیلگر", {"analytics", "exports"}),
}


def permissions_for(user: User) -> set[str]:
    if not user.is_active:
        return set()
    if not user.is_admin:
        return {"support"} if get_settings().is_support_staff(user.id) else set()
    role = user.staff_role or "owner"
    if role in ROLES:
        return {"dashboard", *ROLES[role][1]}
    return (set(getattr(user, "_custom_permissions", [])) & PERMISSIONS.keys()) - {"staff"}


async def load_permissions(session: AsyncSession, user: User) -> User:
    if user.is_admin and user.staff_role and user.staff_role not in ROLES:
        role = await session.get(StaffRole, user.staff_role)
        user._custom_permissions = ["dashboard", *role.permissions] if role else []
    user.permissions = sorted(permissions_for(user))
    return user


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: AsyncSession = Depends(get_session),
) -> User:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="احراز هویت لازم است")
    payload = decode_access_token(credentials.credentials)
    if not payload or not payload.get("sub"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="توکن نامعتبر است")
    jti = payload.get("jti")
    if jti and await cache.get(f"jwt:revoked:{jti}"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="نشست شما منقضی شده است")
    user = await session.get(User, payload["sub"])
    if user is None or user.session_version != payload.get("sv", 0):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="کاربر پیدا نشد")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="حساب کاربری شما مسدود شده است")
    return await load_permissions(session, user)


async def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: AsyncSession = Depends(get_session),
) -> User | None:
    if credentials is None:
        return None
    payload = decode_access_token(credentials.credentials)
    if not payload or not payload.get("sub"):
        return None
    jti = payload.get("jti")
    if jti and await cache.get(f"jwt:revoked:{jti}"):
        return None
    user = await session.get(User, payload["sub"])
    if user is None or not user.is_active or user.session_version != payload.get("sv", 0):
        return None
    return await load_permissions(session, user)


async def require_support(user: User = Depends(get_current_user)) -> User:
    if "support" not in permissions_for(user):
        raise HTTPException(status_code=403, detail="دسترسی پشتیبانی لازم است")
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if "staff" not in permissions_for(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="دسترسی ادمین لازم است")
    return user


def require_permissions(*required: str):
    if not required or not set(required) <= PERMISSIONS.keys():
        raise ValueError(f"Unknown access policy: {required}")

    async def check(user: User = Depends(get_current_user)) -> User:
        if not user.is_admin or not set(required) <= permissions_for(user):
            raise HTTPException(403, "برای این کار دسترسی کافی ندارید")
        return user

    return check
