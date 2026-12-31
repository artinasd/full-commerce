from __future__ import annotations

import hmac
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import get_current_user, load_permissions
from app.core.jalali import to_latin_digits
from app.core.security import (
    create_access_token,
    decode_access_token,
    generate_opaque_token,
    hash_password,
    hash_token,
    verify_dummy_password,
    verify_google_id_token,
    verify_password,
    verify_telegram_init_data,
    verify_telegram_login,
)
from app.models import AuthToken, Notification, User
from app.schemas.schemas import (
    ForgotPasswordIn,
    GoogleAuthIn,
    LinkTelegramIn,
    LoginIn,
    LogoutIn,
    MobileOtpRequestIn,
    MobileOtpRequestOut,
    MobileOtpVerifyIn,
    RefreshIn,
    RegisterIn,
    ResetPasswordIn,
    TelegramBotAuthIn,
    TelegramLoginIn,
    TelegramMiniAppIn,
    TokenOut,
    UserOut,
    VerifyEmailIn,
)
from app.services import audit, notifications, promos, referral, sms
from app.services.preferences import preferences

router = APIRouter(prefix="/auth", tags=["auth"])
_optional_bearer = HTTPBearer(auto_error=False)


class MigrateMobileIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    phone: str = Field(min_length=10, max_length=24)
    code: str = Field(min_length=4, max_length=10)


class LinkPhoneRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    phone: str = Field(min_length=10, max_length=24)


class LinkPhoneVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    phone: str = Field(min_length=10, max_length=24)
    code: str = Field(min_length=4, max_length=10)


class LinkEmailIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class MobileRecoverIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    phone: str = Field(min_length=10, max_length=24)
    code: str = Field(min_length=4, max_length=10)
    new_password: str = Field(min_length=8, max_length=128)


class NotificationPrefsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    marketing_email_opt_in: bool | None = None
    marketing_sms_opt_in: bool | None = None


@router.get("/methods")
async def methods(session: AsyncSession = Depends(get_session)) -> dict:
    settings = get_settings()
    prefs = await preferences(session)
    login_mode = prefs.auth.login_mode
    mobile_allowed = settings.sms_enabled and login_mode != "email_only"
    email_allowed = login_mode != "mobile_only" or not settings.sms_enabled
    return {
        "mobile": mobile_allowed,
        "email": email_allowed,
        "login_mode": login_mode,
        "recovery": settings.email_enabled,
        "recovery_sms": settings.sms_enabled,
        "resend_cooldown_seconds": prefs.auth.otp_resend_cooldown_seconds,
        "otp_ttl_seconds": prefs.auth.otp_ttl_seconds,
        "mobile_guest_checkout": prefs.auth.mobile_guest_checkout and settings.sms_enabled,
    }


async def _consume(session: AsyncSession, token: str, kind: str) -> User | None:
    # Serialize claims for the same account before rotating or revoking sibling links.
    match = (AuthToken.token_hash == hash_token(token), AuthToken.kind == kind)
    owner = select(AuthToken.user_id).where(*match).scalar_subquery()
    user = await session.scalar(select(User).where(User.id == owner).with_for_update())
    if not user:
        return None
    now = datetime.now(UTC)
    claimed = await session.scalar(
        update(AuthToken)
        .where(
            *match, AuthToken.user_id == user.id, AuthToken.revoked_at.is_(None),
            AuthToken.used_at.is_(None), AuthToken.expires_at > now,
        )
        .values(used_at=now)
        .returning(AuthToken.id)
        .execution_options(synchronize_session=False)
    )
    return user if claimed else None


async def _issue_refresh_token(session: AsyncSession, user_id: str) -> str:
    settings = get_settings()
    raw, token_hash = generate_opaque_token()
    session.add(
        AuthToken(
            user_id=user_id,
            kind="refresh",
            token_hash=token_hash,
            expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_ttl_days),
        )
    )
    return raw


async def _revoke_user_sessions_and_resets(session: AsyncSession, user_id: str) -> None:
    await session.execute(
        update(AuthToken)
        .where(
            AuthToken.user_id == user_id,
            AuthToken.kind.in_(["refresh", "reset_password"]),
            AuthToken.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(UTC))
    )


async def _token_response(
    session: AsyncSession,
    user: User,
    *,
    welcome_promo_code: str | None = None,
) -> TokenOut:
    if user.is_admin:
        # A concurrent suspension or logout must also invalidate the token
        # about to be issued. Session rotation already locks the same row.
        version = user.session_version
        await session.flush()
        await session.refresh(user, with_for_update=True)
        if not user.is_active or user.session_version != version:
            raise HTTPException(401, "لطفاً دوباره وارد شوید")
    await load_permissions(session, user)
    refresh_token = await _issue_refresh_token(session, user.id)
    await session.commit()
    return TokenOut(
        access_token=create_access_token(user.id, is_admin=user.is_admin, session_version=user.session_version),
        expires_in=get_settings().access_token_ttl_minutes * 60,
        refresh_expires_in=get_settings().refresh_token_ttl_days * 86400,
        refresh_token=refresh_token,
        user=UserOut.model_validate(user),
        welcome_promo_code=welcome_promo_code,
    )


async def _get_or_create_telegram_user(
    session: AsyncSession,
    *,
    telegram_id: int,
    username: str | None,
    first_name: str | None,
    referral_code: str | None = None,
) -> User:
    user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
    if user is not None:
        if username and user.telegram_username != username:
            user.telegram_username = username
        if first_name and not user.first_name:
            user.first_name = first_name
        await session.commit()
        return user
    user = User(
        telegram_id=telegram_id,
        telegram_username=username,
        first_name=first_name,
        referral_code=await referral.unique_referral_code(session),
    )
    session.add(user)
    await session.flush()
    await referral.apply_referral_code(session, user, referral_code)
    await session.commit()
    return user


@router.post("/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> TokenOut:
    client_ip = request.client.host if request.client else "unknown"
    attempts = await cache.incr(f"auth:register:{client_ip}", ttl=60)
    if attempts > 10:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="تعداد درخواست‌های ثبت‌نام زیاد است؛ کمی صبر کنید",
        )
    settings = get_settings()
    prefs = await preferences(session)
    if prefs.auth.login_mode == "mobile_only" and settings.sms_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="ثبت‌نام در این فروشگاه با شماره موبایل انجام می‌شود",
        )
    email = payload.email.lower().strip()
    existing = await session.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="این ایمیل قبلاً ثبت شده است")
    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        first_name=payload.first_name,
        referral_code=await referral.unique_referral_code(session),
    )
    session.add(user)
    await session.flush()
    await referral.apply_referral_code(session, user, payload.referral_code)
    welcome_code = await promos.issue_welcome_promo(session, user)
    if user.email:
        notifications.enqueue(
            session,
            "welcome_registered",
            {"customer_name": user.first_name or "مشتری گرامی"},
            user_id=user.id,
            email=user.email,
            dedupe_key=f"welcome:{user.id}",
        )
    return await _token_response(session, user, welcome_promo_code=welcome_code)


@router.post("/login", response_model=TokenOut)
async def login(
    payload: LoginIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> TokenOut:
    client_ip = request.client.host if request.client else "unknown"
    email = payload.email.lower().strip()
    attempts = await cache.incr(f"auth:login:{client_ip}:{email}", ttl=60)
    ip_attempts = await cache.incr(f"auth:login_ip:{client_ip}", ttl=60)
    acct_attempts = await cache.incr(f"auth:login_acct:{email}", ttl=60)
    if attempts > 10 or ip_attempts > 40 or acct_attempts > 25:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="تعداد تلاش‌های ورود زیاد است؛ یک دقیقه صبر کنید",
        )
    user = await session.scalar(select(User).where(User.email == email))
    if user is None or not user.password_hash:
        await run_in_threadpool(verify_dummy_password, payload.password)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="ایمیل یا رمز عبور اشتباه است")
    ok = await run_in_threadpool(verify_password, payload.password, user.password_hash)
    if not ok:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="ایمیل یا رمز عبور اشتباه است")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="حساب کاربری شما مسدود شده است")
    prefs = await preferences(session)
    # Admins can ALWAYS log in with email+password to prevent staff lockout.
    if (
        not user.is_admin
        and prefs.auth.login_mode == "mobile_only"
        and get_settings().sms_enabled
        and not user.phone_verified
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="لطفاً شماره موبایل خود را تأیید و به حساب متصل کنید",
            headers={"X-Auth-Action": "migration_required"},
        )
    return await _token_response(session, user)


async def _issue_mobile_otp(
    phone_raw: str,
    purpose: str,
    client_ip: str,
    session: AsyncSession,
    *,
    require_login_mode: bool = True,
) -> MobileOtpRequestOut:
    settings = get_settings()
    if not settings.sms_enabled:
        raise HTTPException(status_code=503, detail="ورود پیامکی فعال نیست")
    prefs = await preferences(session)
    if require_login_mode and purpose == "login" and prefs.auth.login_mode == "email_only":
        raise HTTPException(status_code=403, detail="ورود با شماره موبایل در این فروشگاه غیرفعال است")
    if purpose == "guest_verify" and not prefs.auth.mobile_guest_checkout:
        raise HTTPException(status_code=403, detail="تأیید شماره موبایل برای خرید مهمان غیرفعال است")
    try:
        phone = sms.normalize_iran_phone(phone_raw)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None

    if await cache.get(f"mobile_otp_lock:{phone}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="ارسال کد برای این شماره موقتاً محدود شده است؛ چند دقیقه بعد تلاش کنید",
        )
    cooldown_key = f"mobile_otp_cd:{purpose}:{phone}"
    if await cache.get(cooldown_key):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"لطفاً پیش از ارسال مجدد کد، {prefs.auth.otp_resend_cooldown_seconds} ثانیه صبر کنید",
        )
    ip_hits = await cache.incr(f"auth:mobile_req_ip:{client_ip}", ttl=600)
    phone_hits = await cache.incr(f"auth:mobile_req:{phone}", ttl=600)
    if ip_hits > 15 or phone_hits > 5:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="تعداد درخواست‌های کد تایید زیاد است؛ چند دقیقه صبر کنید",
        )

    code = f"{secrets.randbelow(900000) + 100000}"
    otp_key = f"mobile_otp:{purpose}:{phone}"
    ttl = prefs.auth.otp_ttl_seconds
    await cache.set(otp_key, hash_token(f"{purpose}:{phone}:{code}"), ttl=ttl)
    await cache.set(cooldown_key, "1", ttl=prefs.auth.otp_resend_cooldown_seconds)
    await cache.delete(f"mobile_otp_tries:{purpose}:{phone}")
    sent = await sms.send_otp_sms(phone, code)
    if not sent:
        await cache.compare_delete(otp_key, hash_token(f"{purpose}:{phone}:{code}"))
        await cache.delete(cooldown_key)
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="ارسال پیامک با خطا مواجه شد")

    dev_code = code if (not settings.is_production and settings.sms_provider.lower() == "mock") else None
    return MobileOtpRequestOut(
        ok=True,
        phone=phone,
        ttl_seconds=ttl,
        cooldown_seconds=prefs.auth.otp_resend_cooldown_seconds,
        dev_code=dev_code,
    )


async def _consume_mobile_otp(phone_raw: str, code_raw: str, purpose: str, session: AsyncSession) -> str:
    if not get_settings().sms_enabled:
        raise HTTPException(status_code=503, detail="ورود پیامکی فعال نیست")
    try:
        phone = sms.normalize_iran_phone(phone_raw)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from None

    prefs = await preferences(session)
    tries_key = f"mobile_otp_tries:{purpose}:{phone}"
    tries = await cache.incr(tries_key, ttl=600)
    if tries > prefs.auth.otp_max_attempts:
        await cache.delete(f"mobile_otp:{purpose}:{phone}")
        await cache.set(f"mobile_otp_lock:{phone}", "1", ttl=300)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="تعداد تلاش‌های اشتباه زیاد است؛ کد جدید درخواست دهید",
        )

    code = to_latin_digits(code_raw or "").strip()
    otp_key = f"mobile_otp:{purpose}:{phone}"
    if not await cache.compare_delete(otp_key, hash_token(f"{purpose}:{phone}:{code}")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="کد تایید نامعتبر یا منقضی شده است")

    await cache.delete(tries_key)
    # Clear resend cooldown on successful verify so a fresh post-logout sign-in works immediately.
    await cache.delete(f"mobile_otp_cd:{purpose}:{phone}")
    return phone


@router.post("/mobile/request", response_model=MobileOtpRequestOut)
async def request_mobile_otp(
    payload: MobileOtpRequestIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> MobileOtpRequestOut:
    client_ip = request.client.host if request.client else "unknown"
    return await _issue_mobile_otp(payload.phone, payload.purpose, client_ip, session)


@router.post("/mobile/verify", response_model=TokenOut)
async def verify_mobile_otp(
    payload: MobileOtpVerifyIn,
    session: AsyncSession = Depends(get_session),
) -> TokenOut:
    phone = await _consume_mobile_otp(payload.phone, payload.code, "login", session)

    user = await session.scalar(select(User).where(User.phone == phone))
    if user is not None:
        if not user.is_active:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="حساب کاربری شما مسدود شده است")
        user.phone_verified = True
        return await _token_response(session, user)

    user = User(
        phone=phone,
        phone_verified=True,
        first_name=payload.first_name.strip() if payload.first_name else None,
        referral_code=await referral.unique_referral_code(session),
    )
    session.add(user)
    await session.flush()
    await referral.apply_referral_code(session, user, payload.referral_code)
    welcome_code = await promos.issue_welcome_promo(session, user)
    notifications.enqueue(
        session,
        "welcome_registered",
        {"customer_name": user.first_name or "مشتری گرامی"},
        user_id=user.id,
        phone=phone,
        dedupe_key=f"welcome:{user.id}",
    )
    return await _token_response(session, user, welcome_promo_code=welcome_code)


@router.post("/migrate-mobile", response_model=TokenOut)
async def migrate_mobile(
    payload: MigrateMobileIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> TokenOut:
    """Link a verified Iranian mobile number to an existing email/password account."""
    if not get_settings().sms_enabled:
        raise HTTPException(status_code=503, detail="ورود پیامکی فعال نیست")
    client_ip = request.client.host if request.client else "unknown"
    email = payload.email.lower().strip()
    if (
        await cache.incr(f"auth:migrate:{client_ip}:{email}", ttl=300) > 10
        or await cache.incr(f"auth:migrate_ip:{client_ip}", ttl=300) > 30
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="تعداد تلاش‌ها زیاد است؛ چند دقیقه صبر کنید",
        )
    user = await session.scalar(select(User).where(User.email == email))
    if user is None or not user.password_hash:
        await run_in_threadpool(verify_dummy_password, payload.password)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="ایمیل یا رمز عبور اشتباه است")
    if not await run_in_threadpool(verify_password, payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="ایمیل یا رمز عبور اشتباه است")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="حساب کاربری شما مسدود شده است")
    phone = await _consume_mobile_otp(payload.phone, payload.code, "link", session)
    taken = await session.scalar(select(User).where(User.phone == phone, User.id != user.id))
    if taken is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="این شماره موبایل قبلاً به حساب دیگری متصل است")
    user.phone = phone
    user.phone_verified = True
    audit.log(session, user.id, "account_migrate_mobile", entity="user", entity_id=user.id)
    return await _token_response(session, user)


@router.post("/account/phone/request", response_model=MobileOtpRequestOut)
async def request_link_phone(
    payload: LinkPhoneRequestIn,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> MobileOtpRequestOut:
    client_ip = request.client.host if request.client else "unknown"
    return await _issue_mobile_otp(payload.phone, "link", client_ip, session, require_login_mode=False)


@router.post("/account/phone/verify", response_model=UserOut)
async def verify_link_phone(
    payload: LinkPhoneVerifyIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserOut:
    phone = await _consume_mobile_otp(payload.phone, payload.code, "link", session)
    taken = await session.scalar(select(User).where(User.phone == phone, User.id != user.id))
    if taken is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="این شماره موبایل قبلاً ثبت شده است")
    replacing_verified = bool(user.phone_verified and user.phone and user.phone != phone)
    user.phone = phone
    user.phone_verified = True
    if replacing_verified:
        user.session_version += 1
        await _revoke_user_sessions_and_resets(session, user.id)
    audit.log(session, user.id, "phone_linked", entity="user", entity_id=user.id)
    await session.commit()
    return UserOut.model_validate(user)


@router.post("/account/email", response_model=UserOut)
async def link_email(
    payload: LinkEmailIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserOut:
    email = payload.email.lower().strip()
    taken = await session.scalar(select(User).where(User.email == email, User.id != user.id))
    if taken is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="این ایمیل قبلاً ثبت شده است")
    if user.email or user.password_hash:
        raise HTTPException(status_code=409, detail="برای این حساب قبلاً ایمیل یا رمز عبور ثبت شده است")
    user.email = email
    user.password_hash = await run_in_threadpool(hash_password, payload.password)
    user.email_verified = False
    settings = get_settings()
    if settings.email_enabled:
        raw, token_hash = generate_opaque_token()
        session.add(
            AuthToken(
                user_id=user.id,
                kind="verify_email",
                token_hash=token_hash,
                expires_at=datetime.now(UTC) + timedelta(hours=settings.email_verify_ttl_hours),
            )
        )
        verify_url = f"{settings.frontend_url.rstrip('/')}/verify-email?token={raw}"
        notifications.enqueue(
            session,
            "email_verify",
            {"verify_url": verify_url, "ttl_hours": settings.email_verify_ttl_hours},
            user_id=user.id,
            email=user.email,
        )
    audit.log(session, user.id, "email_linked", entity="user", entity_id=user.id)
    await session.commit()
    return UserOut.model_validate(user)


@router.post("/mobile/recover")
async def mobile_recover_password(
    payload: MobileRecoverIn,
    session: AsyncSession = Depends(get_session),
) -> dict:
    phone = await _consume_mobile_otp(payload.phone, payload.code, "recover", session)
    user = await session.scalar(
        select(User).where(User.phone == phone, User.phone_verified.is_(True), User.is_active.is_(True))
    )
    if user is None:
        raise HTTPException(status_code=404, detail="حساب تأییدشده‌ای با این شماره موبایل پیدا نشد")
    user.password_hash = await run_in_threadpool(hash_password, payload.new_password)
    user.session_version += 1
    await _revoke_user_sessions_and_resets(session, user.id)
    audit.log(session, user.id, "mobile_password_reset", entity="user", entity_id=user.id)
    await session.commit()
    return {"ok": True, "message": "رمز عبور با موفقیت تغییر کرد."}


@router.get("/preferences")
async def get_notification_preferences(user: User = Depends(get_current_user)) -> dict:
    return {
        "marketing_email_opt_in": user.marketing_email_opt_in,
        "marketing_sms_opt_in": user.marketing_sms_opt_in,
    }


@router.patch("/preferences")
async def update_notification_preferences(
    payload: NotificationPrefsIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    if payload.marketing_email_opt_in is not None:
        user.marketing_email_opt_in = payload.marketing_email_opt_in
    if payload.marketing_sms_opt_in is not None:
        user.marketing_sms_opt_in = payload.marketing_sms_opt_in
    audit.log(session, user.id, "notification_prefs_updated", entity="user", entity_id=user.id)
    await session.commit()
    return {
        "marketing_email_opt_in": user.marketing_email_opt_in,
        "marketing_sms_opt_in": user.marketing_sms_opt_in,
    }


@router.post("/refresh", response_model=TokenOut)
async def refresh_token(
    payload: RefreshIn,
    session: AsyncSession = Depends(get_session),
) -> TokenOut:
    user = await _consume(session, payload.refresh_token, "refresh")
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="توکن بازیابی نامعتبر یا منقضی است")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="حساب کاربری غیرفعال است")
    return await _token_response(session, user)


@router.post("/logout")
async def logout(
    payload: LogoutIn | None = None,
    credentials: HTTPAuthorizationCredentials | None = Depends(_optional_bearer),
    session: AsyncSession = Depends(get_session),
) -> dict:
    if credentials is not None:
        decoded = decode_access_token(credentials.credentials)
        if decoded and decoded.get("jti"):
            ttl = max(60, int(decoded.get("exp", 0) - datetime.now(UTC).timestamp()))
            await cache.set(f"jwt:revoked:{decoded['jti']}", "1", ttl=ttl)
    if payload and payload.refresh_token:
        token_hash = hash_token(payload.refresh_token)
        record = await session.scalar(
            select(AuthToken).where(AuthToken.token_hash == token_hash, AuthToken.kind == "refresh")
        )
        if record is not None and record.revoked_at is None:
            record.revoked_at = datetime.now(UTC)
            await session.commit()
    return {"ok": True}


@router.post("/logout-all")
async def logout_all(
    user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials | None = Depends(_optional_bearer),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Revoke every active session and refresh token for the signed-in user."""
    user.session_version += 1
    await _revoke_user_sessions_and_resets(session, user.id)
    if credentials is not None:
        decoded = decode_access_token(credentials.credentials)
        if decoded and decoded.get("jti"):
            ttl = max(60, int(decoded.get("exp", 0) - datetime.now(UTC).timestamp()))
            await cache.set(f"jwt:revoked:{decoded['jti']}", "1", ttl=ttl)
    audit.log(session, user.id, "logout_all", entity="user", entity_id=user.id)
    await session.commit()
    return {"ok": True}


@router.post("/forgot-password")
async def forgot_password(
    payload: ForgotPasswordIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    client_ip = request.client.host if request.client else "unknown"
    if get_settings().is_production and not get_settings().email_enabled:
        raise HTTPException(status_code=503, detail="ارسال ایمیل فعال نیست")
    attempts = await cache.incr(f"auth:forgot:{client_ip}", ttl=300)
    if attempts > 5:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="تعداد درخواست‌ها زیاد است؛ چند دقیقه بعد تلاش کنید",
        )
    email = payload.email.lower().strip()
    user = await session.scalar(select(User).where(User.email == email))
    if user is not None and user.is_active:
        settings = get_settings()
        raw, token_hash = generate_opaque_token()
        session.add(
            AuthToken(
                user_id=user.id,
                kind="reset_password",
                token_hash=token_hash,
                expires_at=datetime.now(UTC) + timedelta(minutes=settings.password_reset_ttl_minutes),
            )
        )
        reset_url = f"{settings.frontend_url.rstrip('/')}/reset-password?token={raw}"
        notifications.enqueue(
            session,
            "password_reset",
            {"reset_url": reset_url, "ttl_minutes": settings.password_reset_ttl_minutes},
            user_id=user.id,
            email=user.email,
        )
        await session.commit()
    return {"ok": True, "message": "اگر این ایمیل در سیستم ثبت شده باشد، لینک بازیابی ارسال خواهد شد."}


@router.post("/reset-password")
async def reset_password(
    payload: ResetPasswordIn,
    session: AsyncSession = Depends(get_session),
) -> dict:
    user = await _consume(session, payload.token, "reset_password")
    if user is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="لینک بازیابی نامعتبر یا منقضی شده است")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="کاربر معتبر نیست")
    user.password_hash = await run_in_threadpool(hash_password, payload.new_password)
    user.session_version += 1
    await _revoke_user_sessions_and_resets(session, user.id)
    await session.commit()
    return {"ok": True, "message": "رمز عبور با موفقیت تغییر کرد."}


@router.post("/send-verification")
async def send_verification(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    if get_settings().is_production and not get_settings().email_enabled:
        raise HTTPException(status_code=503, detail="ارسال ایمیل فعال نیست")
    if not user.email:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="ایمیلی برای این حساب ثبت نشده است")
    if user.email_verified:
        return {"ok": True, "already_verified": True}
    attempts = await cache.incr(f"auth:verify-send:{user.id}", ttl=300)
    if attempts > 3:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="تعداد درخواست‌های ارسال ایمیل زیاد است؛ کمی صبر کنید",
        )
    settings = get_settings()
    raw, token_hash = generate_opaque_token()
    session.add(
        AuthToken(
            user_id=user.id,
            kind="verify_email",
            token_hash=token_hash,
            expires_at=datetime.now(UTC) + timedelta(hours=settings.email_verify_ttl_hours),
        )
    )
    verify_url = f"{settings.frontend_url.rstrip('/')}/verify-email?token={raw}"
    notifications.enqueue(
        session,
        "email_verify",
        {"verify_url": verify_url, "ttl_hours": settings.email_verify_ttl_hours},
        user_id=user.id,
        email=user.email,
    )
    await session.commit()
    return {"ok": True}


@router.post("/verify-email")
async def verify_email(
    payload: VerifyEmailIn,
    session: AsyncSession = Depends(get_session),
) -> dict:
    user = await _consume(session, payload.token, "verify_email")
    if user is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="لینک تأیید نامعتبر یا منقضی شده است")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="حساب کاربری غیرفعال است")
    user.email_verified = True
    user.email_verified_at = datetime.now(UTC)
    await session.commit()
    return {"ok": True}


@router.post("/google", response_model=TokenOut)
async def google_login(
    payload: GoogleAuthIn,
    session: AsyncSession = Depends(get_session),
) -> TokenOut:
    settings = get_settings()
    if not settings.google_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ورود با گوگل در حال حاضر فعال نیست",
        )
    info = await verify_google_id_token(payload.id_token, settings.google_client_id)
    if info is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="توکن گوگل معتبر نیست")
    user = await session.scalar(select(User).where(User.google_sub == info["sub"]))
    if user is None:
        user = await session.scalar(select(User).where(User.email == info["email"]))
    if user is not None:
        if not user.is_active:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="حساب کاربری شما مسدود شده است")
        if not user.google_sub:
            user.google_sub = info["sub"]
        if not user.email_verified:
            # Prevent pre-account takeover by an attacker who registered an unverified password account.
            user.password_hash = None
            user.session_version += 1
            await _revoke_user_sessions_and_resets(session, user.id)
            user.email_verified = True
            user.email_verified_at = datetime.now(UTC)
        if not user.first_name and info.get("name"):
            user.first_name = info["name"]
        return await _token_response(session, user)

    user = User(
        email=info["email"],
        google_sub=info["sub"],
        first_name=info.get("name"),
        email_verified=True,
        email_verified_at=datetime.now(UTC),
        referral_code=await referral.unique_referral_code(session),
    )
    session.add(user)
    await session.flush()
    await referral.apply_referral_code(session, user, payload.referral_code)
    welcome_code = await promos.issue_welcome_promo(session, user)
    return await _token_response(session, user, welcome_promo_code=welcome_code)


@router.post("/telegram", response_model=TokenOut)
async def telegram_login(payload: TelegramLoginIn, session: AsyncSession = Depends(get_session)) -> TokenOut:
    settings = get_settings()
    data = payload.model_dump(exclude={"referral_code"}, exclude_none=True)
    if not verify_telegram_login(data, settings.telegram_bot_token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="اطلاعات ورود تلگرام معتبر نیست")
    user = await _get_or_create_telegram_user(
        session,
        telegram_id=payload.id,
        username=payload.username,
        first_name=payload.first_name,
        referral_code=payload.referral_code,
    )
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="حساب کاربری شما مسدود شده است")
    return await _token_response(session, user)


@router.post("/telegram-miniapp", response_model=TokenOut)
async def telegram_miniapp(payload: TelegramMiniAppIn, session: AsyncSession = Depends(get_session)) -> TokenOut:
    settings = get_settings()
    verified = verify_telegram_init_data(payload.init_data, settings.telegram_bot_token)
    if verified is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="اطلاعات مینی‌اپ معتبر نیست")
    tg_user = verified["user"]
    user = await _get_or_create_telegram_user(
        session,
        telegram_id=int(tg_user["id"]),
        username=tg_user.get("username"),
        first_name=tg_user.get("first_name"),
        referral_code=payload.referral_code,
    )
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="حساب کاربری شما مسدود شده است")
    return await _token_response(session, user)


@router.post("/telegram-bot", response_model=TokenOut)
async def telegram_bot_auth(
    payload: TelegramBotAuthIn,
    x_bot_secret: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
) -> TokenOut:
    settings = get_settings()
    if (
        not settings.telegram_bot_internal_secret
        or not x_bot_secret
        or not hmac.compare_digest(x_bot_secret, settings.telegram_bot_internal_secret)
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="کلید داخلی ربات نامعتبر است")
    user = await _get_or_create_telegram_user(
        session,
        telegram_id=payload.telegram_id,
        username=payload.username,
        first_name=payload.first_name,
        referral_code=payload.referral_code,
    )
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="حساب کاربری شما مسدود شده است")
    return await _token_response(session, user)


@router.get("/inbox")
async def inbox(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[dict]:
    items = await session.scalars(
        select(Notification)
        .where(Notification.user_id == user.id, Notification.kind.in_(notifications.INBOX_KINDS))
        .order_by(Notification.created_at.desc()).limit(20)
    )
    return [
        {"id": item.id, "text": notifications.render_text(item.kind, item.payload), "created_at": item.created_at}
        for item in items
    ]


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(get_current_user)) -> UserOut:
    result = UserOut.model_validate(user)
    result.is_support = "support" in result.permissions
    return result


@router.post("/link-telegram", response_model=UserOut)
async def link_telegram(
    payload: LinkTelegramIn,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserOut:
    settings = get_settings()
    data = payload.model_dump(exclude_none=True)
    if not verify_telegram_login(data, settings.telegram_bot_token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="اطلاعات ورود تلگرام معتبر نیست")
    taken = await session.scalar(select(User).where(User.telegram_id == payload.id, User.id != user.id))
    if taken is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="این حساب تلگرام به کاربر دیگری متصل است")
    user.telegram_id = payload.id
    user.telegram_username = payload.username
    if payload.first_name and not user.first_name:
        user.first_name = payload.first_name
    await session.commit()
    return UserOut.model_validate(user)


@router.delete("/unlink-telegram", response_model=UserOut)
async def unlink_telegram(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UserOut:
    if not user.email and not user.google_sub and not (user.phone and user.phone_verified):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="برای قطع اتصال تلگرام، ابتدا ایمیل، موبایل تأییدشده یا حساب گوگل را ثبت کنید",
        )
    user.telegram_id = None
    user.telegram_username = None
    await session.commit()
    return UserOut.model_validate(user)
