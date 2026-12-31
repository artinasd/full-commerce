"""Private staff and customer operations. Never merge guest and registered identities."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin import PAID_LINES
from app.core.config import get_settings
from app.core.db import get_session
from app.core.deps import PERMISSIONS, ROLES, get_current_user, require_permissions
from app.core.money import report_amount, report_sum
from app.core.security import generate_opaque_token, hash_password, hash_token, verify_password
from app.models import (
    AuditLog,
    AuthToken,
    CustomerNote,
    Order,
    OrderLine,
    Shipment,
    StaffInvitation,
    StaffRole,
    User,
)
from app.services import audit, notifications, postal_verification, referral, shipping, vault
from app.services.preferences import preferences

router = APIRouter(tags=["people"])
Session = Annotated[AsyncSession, Depends(get_session)]
Owner = Annotated[User, Depends(require_permissions("staff"))]
Agent = Annotated[User, Depends(require_permissions("customers"))]
Account = Annotated[User, Depends(get_current_user)]
Page = Annotated[int, Query(ge=1, le=1_000_000)]
Search = Annotated[str, Query(max_length=120)]
SIZE = 20


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RoleInput(Strict):
    id: str | None = Field(default=None, max_length=36)
    name: str = Field(min_length=2, max_length=60)
    permissions: list[str] = Field(min_length=1, max_length=len(PERMISSIONS))


class Invitation(Strict):
    email: EmailStr
    role: str = Field(max_length=36)
    email_delivery: bool = False


class Activate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=32, max_length=128)
    first_name: str = Field(min_length=1, max_length=120, pattern=r"\S")
    password: str = Field(min_length=12, max_length=128)


class AccessChange(Strict):
    action: Literal["suspend", "activate", "revoke", "role"]
    role: str | None = Field(default=None, max_length=36)


async def invalidate(session, users):
    ids = []
    for user in users:
        user.session_version += 1
        ids.append(user.id)
    if ids:
        await session.execute(
            update(AuthToken)
            .where(AuthToken.user_id.in_(ids), AuthToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )


async def commit(session):
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "این نام یا ایمیل قبلاً ثبت شده است") from exc


async def check_role(session, role):
    if not role or role == "owner":
        raise HTTPException(403, "واگذاری مالکیت در پنل ممکن نیست")
    if role not in ROLES and not await session.get(StaffRole, role, with_for_update=True):
        raise HTTPException(422, "نقش پیدا نشد")


@router.get("/admin/staff")
async def directory(actor: Owner, session: Session, page: Page = 1, q: Search = ""):
    roles = [
        dict(id=key, name=name, permissions=sorted(perms | {"dashboard"}), custom=False)
        for key, (name, perms) in ROLES.items()
    ]
    roles += [
        dict(id=r.id, name=r.name, permissions=r.permissions, custom=True)
        for r in await session.scalars(select(StaffRole).order_by(StaffRole.name))
    ]
    staff = select(User).where(User.is_admin).order_by(User.created_at.desc(), User.id)
    invites = select(StaffInvitation).order_by(StaffInvitation.expires_at.desc(), StaffInvitation.id)
    if term := q.strip():
        staff = staff.where(
            or_(*(c.icontains(term, autoescape=True) for c in (User.first_name, User.email, User.id)))
        )
        invites = invites.where(StaffInvitation.email.icontains(term, autoescape=True))
    users = list(await session.scalars(staff.offset((page - 1) * SIZE).limit(SIZE + 1)))
    pending = list(await session.scalars(invites.offset((page - 1) * SIZE).limit(SIZE + 1)))
    return dict(
        actor=actor.id,
        roles=roles,
        permissions=PERMISSIONS,
        can_email=get_settings().email_enabled,
        more=max(len(users), len(pending)) > SIZE,
        users=[
            dict(id=u.id, role=u.staff_role or "owner", name=u.first_name, email=u.email, active=u.is_active)
            for u in users[:SIZE]
        ],
        invitations=[
            dict(id=i.id, role=i.role, email=i.email, expires_at=i.expires_at, emailed=i.emailed)
            for i in pending[:SIZE]
        ],
    )


@router.put("/admin/staff/roles")
async def save_role(payload: RoleInput, actor: Owner, session: Session):
    grants = set(payload.permissions) | {"dashboard"}
    if (
        "staff" in grants
        or not grants <= PERMISSIONS.keys()
        or ("customer_status" in grants and "customers" not in grants)
    ):
        raise HTTPException(422, "ترکیب دسترسی‌ها مجاز نیست")
    if payload.name in {r[0] for r in ROLES.values()}:
        raise HTTPException(409, "نام نقش تکراری است")
    if payload.id:
        role = await session.get(StaffRole, payload.id, with_for_update=True)
        if not role:
            raise HTTPException(404, "نقش سفارشی پیدا نشد")
        if set(role.permissions) != grants:
            users = await session.scalars(
                select(User).where(User.staff_role == role.id).order_by(User.id).with_for_update()
            )
            await invalidate(session, users)
            # Do not silently authorize more access than a pending invitation offered.
            await session.execute(delete(StaffInvitation).where(StaffInvitation.role == role.id))
    else:
        role = StaffRole()
        session.add(role)
    role.name, role.permissions = payload.name, sorted(grants)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "نام نقش تکراری است") from exc
    audit.log(
        session,
        actor.id,
        "role_save",
        entity="role",
        entity_id=role.id,
        meta={"permissions": role.permissions},
    )
    await commit(session)
    return {"id": role.id}


@router.delete("/admin/staff/roles/{key}")
async def remove_role(key: str, actor: Owner, session: Session):
    role = await session.get(StaffRole, key, with_for_update=True)
    if not role:
        raise HTTPException(404, "نقش سفارشی پیدا نشد")
    if await session.scalar(select(User.id).where(User.staff_role == key)) or await session.scalar(
        select(StaffInvitation.id).where(StaffInvitation.role == key)
    ):
        raise HTTPException(409, "ابتدا همکاران و دعوت‌های این نقش را جابه‌جا کنید")
    await session.delete(role)
    audit.log(session, actor.id, "role_delete", entity="role", entity_id=key)
    await commit(session)
    return {"ok": True}


@router.post("/admin/staff/invitations")
async def invite(payload: Invitation, actor: Owner, session: Session):
    await check_role(session, payload.role)
    email = payload.email.lower()
    if await session.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "برای همکار از یک ایمیل کاری جدید استفاده کنید")
    settings = get_settings()
    if payload.email_delivery and not settings.email_enabled:
        raise HTTPException(409, "ارسال ایمیل فعال نیست")
    raw, digest = generate_opaque_token()
    now = datetime.now(UTC)
    await session.execute(
        delete(StaffInvitation).where(StaffInvitation.email == email, StaffInvitation.expires_at <= now)
    )
    invitation = StaffInvitation(
        email=email,
        role=payload.role,
        expires_at=now + timedelta(hours=24),
        digest=digest,
        emailed=payload.email_delivery,
    )
    session.add(invitation)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "دعوت فعال وجود دارد. برای دعوت دوباره، دعوت قبلی را لغو کنید") from exc
    path = "/staff/activate#" + raw
    if payload.email_delivery:
        notifications.enqueue(
            session, "staff_invite", {"url": settings.frontend_url.rstrip("/") + path}, email=email
        )
    audit.log(
        session,
        actor.id,
        "staff_invite",
        entity="invitation",
        entity_id=invitation.id,
        meta={"role": payload.role},
    )
    await commit(session)
    return {"id": invitation.id, "path": None if payload.email_delivery else path}


@router.delete("/admin/staff/invitations/{key}")
async def cancel_invite(key: str, actor: Owner, session: Session):
    removed = await session.scalar(
        delete(StaffInvitation).where(StaffInvitation.id == key).returning(StaffInvitation.id)
    )
    if not removed:
        raise HTTPException(404, "دعوت فعال پیدا نشد")
    audit.log(session, actor.id, "staff_cancel", entity="invitation", entity_id=key)
    await commit(session)
    return {"ok": True}


@router.post("/staff/activate")
async def activate(payload: Activate, session: Session):
    match = StaffInvitation.digest == hash_token(payload.token)
    role = await session.scalar(select(StaffInvitation.role).where(match))
    if role:
        await check_role(session, role)
    invitation = await session.scalar(
        delete(StaffInvitation)
        .where(
            match,
            StaffInvitation.role == role,
            StaffInvitation.expires_at > datetime.now(UTC),
        )
        .returning(StaffInvitation)
    )
    if not invitation:
        raise HTTPException(400, "دعوت معتبر نیست یا زمان آن تمام شده است")
    account = User(
        email=invitation.email,
        is_admin=True,
        staff_role=invitation.role,
        first_name=payload.first_name.strip(),
        email_verified=invitation.emailed,
        email_verified_at=datetime.now(UTC) if invitation.emailed else None,
        password_hash=await run_in_threadpool(hash_password, payload.password),
        referral_code=await referral.unique_referral_code(session),
    )
    session.add(account)
    try:
        await session.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "این ایمیل قبلاً ثبت شده است") from exc
    audit.log(session, account.id, "staff_join", entity="invitation", entity_id=invitation.id)
    await commit(session)
    return {"ok": True}


@router.patch("/admin/staff/{uid}")
async def change_access(uid: str, payload: AccessChange, actor: Owner, session: Session):
    if payload.action == "role":
        await check_role(session, payload.role)
    target = await session.get(User, uid, with_for_update=True)
    if not target or not target.is_admin:
        raise HTTPException(404, "همکار پیدا نشد")
    if payload.action != "revoke" and (uid == actor.id or target.staff_role in {None, "owner"}):
        raise HTTPException(403, "تغییر نقش یا تعلیق مالک مجاز نیست")
    if payload.action == "role":
        target.staff_role = payload.role
    elif payload.action in {"suspend", "activate"}:
        target.is_active = payload.action == "activate"
    await invalidate(session, [target])
    audit.log(
        session,
        actor.id,
        "staff_" + payload.action,
        entity="user",
        entity_id=uid,
        meta={"role": target.staff_role or "owner"},
    )
    await commit(session)
    return {"ok": True}


@router.get("/admin/staff/audit")
async def history(actor: Owner, session: Session, page: Page = 1, q: Search = ""):
    stmt = select(AuditLog, User.email, User.first_name).outerjoin(User, AuditLog.actor_id == User.id)
    if term := q.strip():
        stmt = stmt.where(
            or_(
                *(
                    c.icontains(term, autoescape=True)
                    for c in (
                        User.first_name,
                        User.email,
                        AuditLog.action,
                        AuditLog.entity,
                        AuditLog.actor_id,
                        AuditLog.entity_id,
                    )
                )
            )
        )
    rows = (
        await session.execute(
            stmt.order_by(AuditLog.created_at.desc(), AuditLog.id).offset((page - 1) * SIZE).limit(SIZE + 1)
        )
    ).all()
    return dict(
        more=len(rows) > SIZE,
        items=[
            dict(
                id=row.id,
                actor=name or email or row.actor_id,
                action=row.action,
                entity=row.entity,
                target=row.entity_id,
                created_at=row.created_at,
            )
            for row, email, name in rows[:SIZE]
        ],
    )


Tag = Annotated[str, Field(min_length=1, max_length=36, pattern=r"^[^,،\r\n]+$")]
Segment = Literal["all", "registered", "guest", "inactive", "verified", "new", "repeat", "no_order"]


class CustomerEdit(Strict):
    tags: list[Tag] | None = Field(default=None, max_length=30)
    note: str | None = Field(default=None, min_length=1, max_length=1000)


def guest_users():
    return select(Order.user_id).join(Shipment).where(Shipment.guest_digest.is_not(None))


def customers_only():
    # Environment-granted support users must also be managed outside customer tools.
    support = [s.strip() for s in get_settings().support_staff_ids.split(",") if s.strip()]
    return select(User).where(User.is_admin.is_(False), User.id.not_in(support))


def customer_summary(user, guest):
    return dict(
        id=user.id,
        name=user.first_name,
        email=user.email,
        phone=user.phone,
        tags=user.tags,
        created_at=user.created_at,
        active=user.is_active,
        email_verified=user.email_verified,
        phone_verified=user.phone_verified,
        guest=guest,
        telegram=user.telegram_username,
    )


def verified(user):
    return or_(user.email_verified, user.phone_verified)


def address_book(user):
    if user.encrypted_addresses:
        return vault.decrypt_item(user.encrypted_addresses)["items"]
    return []


def physical():
    if "physical" not in get_settings().store.commerce.fulfillments:
        raise HTTPException(404, "ارسال فیزیکی غیرفعال است")


@router.get("/account/addresses")
async def own_addresses(actor: Account):
    physical()
    return address_book(actor)


async def update_address_book(session, actor, user, address=None, key=None, *, action="add"):
    from app.models.models import new_id

    physical()
    items = address_book(user)
    if action == "default":
        if not any(item["id"] == key for item in items):
            raise HTTPException(404, "نشانی پیدا نشد")
        for item in items:
            item["is_default"] = item["id"] == key
        event = "address_default"
    elif action == "delete" or (key and address is None):
        keep = [item for item in items if item["id"] != key]
        if len(keep) == len(items):
            raise HTTPException(404, "نشانی پیدا نشد")
        if keep and not any(item.get("is_default") for item in keep):
            keep[0]["is_default"] = True
        items = keep
        event = "address_delete"
    else:
        prefs = await preferences(session)
        addr_rules = prefs.address_rules
        raw_phone = (address.phone or "").strip()
        is_foreign_phone = raw_phone.startswith("+") and not raw_phone.startswith("+98")
        if address.country:
            target_zone = address.country.upper()
        elif is_foreign_phone or get_settings().store.english:
            target_zone = "US"
        else:
            target_zone = "IR"
        try:
            normalized = shipping.validate_address_for_zone(
                address,
                target_zone,
                require_postal=addr_rules.require_postal_code,
                allow_po_box=addr_rules.allow_po_box_postal,
                require_building_number=addr_rules.require_building_number,
                require_national_id=addr_rules.require_national_id,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        postal_status = normalized.pop("postal_verification_status", "unverified")
        if (
            normalized.get("country") == "IR"
            and normalized.get("postal")
            and addr_rules.authoritative_postal_check != "off"
        ):
            adapter = await postal_verification.resolve_adapter(session)
            check = await adapter.verify(
                normalized["postal"],
                expected_province=normalized.get("region"),
                expected_city=normalized.get("city"),
            )
            postal_status = check.status
            if addr_rules.authoritative_postal_check == "required" and check.status != "verified":
                raise HTTPException(422, check.message)

        if key:
            target = next((item for item in items if item["id"] == key), None)
            if not target:
                raise HTTPException(404, "نشانی پیدا نشد")
            target["address"] = normalized
            target["postal_verification_status"] = postal_status
            event = "address_update"
        else:
            if len(items) >= 20:
                raise HTTPException(409, "حداکثر ۲۰ نشانی می‌توانید ذخیره کنید")
            items.append(
                {
                    "id": new_id(),
                    "address": normalized,
                    "is_default": len(items) == 0,
                    "postal_verification_status": postal_status,
                }
            )
            event = "address_add"
    user.encrypted_addresses = vault.encrypt_item({"items": items}) if items else None
    audit.log(session, actor.id, event, entity="user", entity_id=user.id)
    await commit(session)
    return items


@router.post("/account/addresses")
async def add_address(address: shipping.Address, session: Session, actor: Account):
    await session.refresh(actor, with_for_update=True)
    return await update_address_book(session, actor, actor, address)


@router.put("/account/addresses/{key}")
async def edit_address(key: str, address: shipping.Address, session: Session, actor: Account):
    await session.refresh(actor, with_for_update=True)
    return await update_address_book(session, actor, actor, address, key=key, action="update")


@router.post("/account/addresses/{key}/default")
async def set_default_address(key: str, session: Session, actor: Account):
    await session.refresh(actor, with_for_update=True)
    return await update_address_book(session, actor, actor, key=key, action="default")


@router.delete("/account/addresses/{key}")
async def forget_address(key: str, session: Session, actor: Account):
    await session.refresh(actor, with_for_update=True)
    return await update_address_book(session, actor, actor, key=key, action="delete")


@router.get("/admin/customers")
async def customers(
    session: Session,
    actor: Agent,
    q: Search = "",
    page: Page = 1,
    segment: Segment = "all",
    tag: str = Query("", max_length=36),
):
    guest = User.id.in_(guest_users())
    paid = (
        select(
            Order.user_id,
            func.count(func.distinct(Order.id)).label("n"),
            report_sum(session, OrderLine.amount_irr).label("total"),
        )
        .join(OrderLine)
        .where(OrderLine.status.in_(PAID_LINES), Order.currency == "IRR")
        .group_by(Order.user_id)
        .subquery()
    )
    stmt = (
        customers_only().add_columns(guest, paid.c.n, paid.c.total).outerjoin(paid, User.id == paid.c.user_id)
    )
    filters = {
        "registered": ~guest,
        "guest": guest,
        "inactive": ~guest & ~User.is_active,
        "verified": verified(User),
        "new": paid.c.n == 1,
        "repeat": paid.c.n > 1,
        "no_order": paid.c.n.is_(None),
    }
    if segment != "all":
        stmt = stmt.where(filters[segment])
    if term := q.strip():
        stmt = stmt.where(
            or_(
                User.id.in_(select(Order.user_id).where(Order.id.startswith(term, autoescape=True))),
                *(
                    c.icontains(term, autoescape=True)
                    for c in (User.id, User.email, User.first_name, User.phone, User.telegram_username)
                ),
            )
        )
    if tag.strip():
        entries = (
            func.json_each(User.tags)
            if session.get_bind().dialect.name == "sqlite"
            else func.json_array_elements_text(User.tags)
        ).table_valued("value")
        stmt = stmt.where(select(entries.c.value).where(entries.c.value == tag.strip()).exists())
    rows = (
        await session.execute(
            stmt.order_by(User.created_at.desc(), User.id).offset((page - 1) * SIZE).limit(SIZE + 1)
        )
    ).all()
    return dict(
        more=len(rows) > SIZE,
        items=[
            {
                **customer_summary(user, is_guest),
                "purchases": count or 0,
                "ltv": report_amount(int(total or 0)),
            }
            for user, is_guest, count, total in rows[:SIZE]
        ],
    )


async def customer(session, uid, lock=False):
    stmt = customers_only().where(User.id == uid)
    user = await session.scalar(stmt.with_for_update() if lock else stmt)
    if not user:
        raise HTTPException(404, "مشتری پیدا نشد")
    return user


@router.get("/admin/customers/{uid}")
async def profile(uid: str, session: Session, actor: Agent, page: Page = 1, notes_page: Page = 1):
    user = await customer(session, uid)
    guest = bool(await session.scalar(guest_users().where(Order.user_id == uid)))
    orders = (
        await session.execute(
            select(
                Order.id,
                Order.created_at,
                Order.product_label,
                Order.status,
                Order.amount_irr,
                Order.currency,
                Order.amount_usdt,
                Shipment,
            )
            .outerjoin(Shipment)
            .where(Order.user_id == uid)
            .order_by(Order.created_at.desc(), Order.id)
            .offset((page - 1) * SIZE)
            .limit(SIZE + 1)
        )
    ).all()
    notes = (
        await session.execute(
            select(CustomerNote, User.first_name)
            .join(User, CustomerNote.actor_id == User.id)
            .where(CustomerNote.customer_id == uid)
            .order_by(CustomerNote.created_at.desc(), CustomerNote.id)
            .offset((notes_page - 1) * SIZE)
            .limit(SIZE + 1)
        )
    ).all()
    physical_enabled = "physical" in get_settings().store.commerce.fulfillments
    return dict(
        **customer_summary(user, guest),
        more=len(orders) > SIZE,
        more_notes=len(notes) > SIZE,
        can_save=physical_enabled and not guest,
        addresses=address_book(user) if physical_enabled else [],
        orders=[
            dict(
                id=oid,
                created_at=created,
                product=label,
                status=status,
                amount=irr if currency == "IRR" else str(usdt),
                currency=currency,
                address=shipping.public_details(shipment)["address"] if shipment else None,
            )
            for oid, created, label, status, irr, currency, usdt, shipment in orders[:SIZE]
        ],
        notes=[
            dict(
                id=n.id, name=name, created_at=n.created_at, body=vault.decrypt_item(n.encrypted_note)["body"]
            )
            for n, name in notes[:SIZE]
        ],
    )


@router.patch("/admin/customers/{uid}")
async def edit_customer(uid: str, payload: CustomerEdit, session: Session, actor: Agent):
    user = await customer(session, uid, lock=True)
    if payload.tags is None and not payload.note:
        raise HTTPException(422, "برچسب یا یادداشت وارد کنید")
    if payload.tags is not None:
        user.tags = list(dict.fromkeys(payload.tags))
        audit.log(session, actor.id, "customer_tags", entity="user", entity_id=uid)
    if payload.note:
        session.add(
            CustomerNote(
                customer_id=uid, actor_id=actor.id, encrypted_note=vault.encrypt_item({"body": payload.note})
            )
        )
        audit.log(session, actor.id, "customer_note", entity="user", entity_id=uid)
    await commit(session)
    return {"ok": True}


async def addressable_customer(session, uid):
    user = await customer(session, uid, lock=True)
    if await session.scalar(guest_users().where(Order.user_id == uid)):
        raise HTTPException(409, "برای مهمان نمی‌توان نشانی ذخیره کرد")
    return user


@router.post("/admin/customers/{uid}/addresses")
async def save_address(uid: str, address: shipping.Address, session: Session, actor: Agent):
    return await update_address_book(session, actor, await addressable_customer(session, uid), address)


@router.put("/admin/customers/{uid}/addresses/{key}")
async def update_customer_address(uid: str, key: str, address: shipping.Address, session: Session, actor: Agent):
    return await update_address_book(
        session, actor, await addressable_customer(session, uid), address, key=key, action="update"
    )


@router.post("/admin/customers/{uid}/addresses/{key}/default")
async def default_customer_address(uid: str, key: str, session: Session, actor: Agent):
    return await update_address_book(
        session, actor, await addressable_customer(session, uid), key=key, action="default"
    )


@router.delete("/admin/customers/{uid}/addresses/{key}")
async def remove_address(uid: str, key: str, session: Session, actor: Agent):
    return await update_address_book(
        session, actor, await addressable_customer(session, uid), key=key, action="delete"
    )


class DeleteAccountIn(Strict):
    confirm_phrase: Literal["DELETE"]
    password: str | None = Field(default=None, max_length=128)


@router.get("/account/export")
async def export_my_data(session: Session, actor: Account):
    """Return a customer-scoped portability export without secrets or internal staff notes."""
    from app.models import Payment, Review

    orders = list(
        await session.scalars(
            select(Order).where(Order.user_id == actor.id).order_by(Order.created_at.desc()).limit(500)
        )
    )
    payments = list(
        await session.scalars(
            select(Payment).where(Payment.user_id == actor.id).order_by(Payment.created_at.desc()).limit(500)
        )
    )
    reviews = list(
        await session.scalars(
            select(Review).where(Review.user_id == actor.id).order_by(Review.created_at.desc()).limit(200)
        )
    )
    return {
        "exported_at": datetime.now(UTC).isoformat(),
        "profile": {
            "id": actor.id,
            "email": actor.email,
            "email_verified": actor.email_verified,
            "phone": actor.phone,
            "phone_verified": actor.phone_verified,
            "first_name": actor.first_name,
            "wallet_balance_irr": actor.wallet_balance,
            "marketing_email_opt_in": actor.marketing_email_opt_in,
            "marketing_sms_opt_in": actor.marketing_sms_opt_in,
            "created_at": actor.created_at.isoformat() if actor.created_at else None,
        },
        "addresses": address_book(actor),
        "orders": [
            {
                "id": o.id,
                "status": o.status,
                "currency": o.currency,
                "amount_irr": o.amount_irr,
                "product_label": o.product_label,
                "plan_label": o.plan_label,
                "created_at": o.created_at.isoformat() if o.created_at else None,
                "paid_at": o.paid_at.isoformat() if o.paid_at else None,
            }
            for o in orders
        ],
        "payments": [
            {
                "id": p.id,
                "order_id": p.order_id,
                "gateway": p.gateway,
                "status": p.status,
                "currency": p.currency,
                "amount": p.amount,
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
            for p in payments
        ],
        "reviews": [
            {
                "id": r.id,
                "product_id": r.product_id,
                "rating": r.rating,
                "title": r.title,
                "body": r.body,
                "status": r.status,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in reviews
        ],
    }


@router.post("/account/delete")
async def delete_my_account(payload: DeleteAccountIn, session: Session, actor: Account):
    """Anonymize a customer account while preserving immutable order, payment, and accounting snapshots."""
    from app.models import StockAlert
    from app.models.baskets import CustomerCart
    from app.models.experience import ExperienceItem

    if actor.is_admin:
        raise HTTPException(409, "حساب مدیران و کارکنان از این مسیر قابل حذف نیست")
    locked = await session.get(User, actor.id, with_for_update=True)
    if not locked or not locked.is_active:
        raise HTTPException(404, "حساب پیدا نشد")
    if locked.password_hash:
        if not payload.password or not await run_in_threadpool(verify_password, payload.password, locked.password_hash):
            raise HTTPException(403, "رمز عبور فعلی صحیح نیست")
    open_orders = await session.scalar(
        select(func.count(Order.id)).where(
            Order.user_id == locked.id,
            Order.status.in_(("pending", "awaiting_payment", "processing", "shipped", "payment_review")),
        )
    )
    if open_orders:
        raise HTTPException(409, "تا پیش از تعیین تکلیف سفارش‌های باز، امکان حذف حساب وجود ندارد")
    # Preserve order/payment/invoice history for tax and accounting compliance while scrubbing personal identifiers.
    now = datetime.now(UTC)
    locked.email = None
    locked.email_verified = False
    locked.email_verified_at = None
    locked.phone = None
    locked.phone_verified = False
    locked.first_name = "کاربر حذف‌شده"
    locked.password_hash = None
    locked.google_sub = None
    locked.telegram_id = None
    locked.telegram_username = None
    locked.encrypted_addresses = None
    locked.tags = []
    locked.marketing_email_opt_in = False
    locked.marketing_sms_opt_in = False
    locked.is_active = False
    locked.session_version += 1
    await session.execute(
        update(AuthToken).where(AuthToken.user_id == locked.id, AuthToken.revoked_at.is_(None)).values(revoked_at=now)
    )
    await session.execute(delete(CustomerCart).where(CustomerCart.user_id == locked.id))
    await session.execute(delete(ExperienceItem).where(ExperienceItem.user_id == locked.id))
    await session.execute(delete(StockAlert).where(StockAlert.user_id == locked.id))
    await session.execute(delete(CustomerNote).where(CustomerNote.customer_id == locked.id))
    audit.log(session, locked.id, "account_deleted", entity="user", entity_id=locked.id)
    await commit(session)
    return {"ok": True, "message": "حساب کاربری شما غیرفعال و اطلاعات شخصی آن حذف شد."}
