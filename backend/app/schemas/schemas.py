from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.core.money import MAX_IRR, MAX_USDT_CENTS, ZARINPAL_CEILING
from app.core.url_safety import validate_safe_media_url


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ── Auth ──────────────────────────────────────────────────────────────
class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    first_name: str | None = Field(default=None, max_length=120)
    referral_code: str | None = Field(default=None, max_length=16)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class TelegramLoginIn(BaseModel):
    id: int
    first_name: str | None = None
    last_name: str | None = None
    username: str | None = None
    photo_url: str | None = None
    auth_date: int
    hash: str
    referral_code: str | None = None


class TelegramMiniAppIn(BaseModel):
    init_data: str
    referral_code: str | None = None


class TelegramBotAuthIn(BaseModel):
    telegram_id: int
    username: str | None = None
    first_name: str | None = None
    referral_code: str | None = None


class LinkTelegramIn(BaseModel):
    id: int
    first_name: str | None = None
    username: str | None = None
    auth_date: int
    hash: str


class RefreshIn(BaseModel):
    refresh_token: str


class LogoutIn(BaseModel):
    refresh_token: str | None = None


class ForgotPasswordIn(BaseModel):
    email: EmailStr


class ResetPasswordIn(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=128)


class VerifyEmailIn(BaseModel):
    token: str


class GoogleAuthIn(BaseModel):
    id_token: str
    referral_code: str | None = Field(default=None, max_length=16)


class UserStatusIn(BaseModel):
    is_active: bool


class UserOut(ORMModel):
    id: str
    email: str | None
    phone: str | None = None
    telegram_id: int | None
    telegram_username: str | None
    first_name: str | None
    wallet_balance: int
    referral_code: str
    is_admin: bool
    permissions: list[str] = Field(default_factory=list)
    is_support: bool = False
    is_active: bool = True
    email_verified: bool = False
    phone_verified: bool = False
    marketing_email_opt_in: bool = True
    marketing_sms_opt_in: bool = False
    failed_cod_count: int = 0
    created_at: datetime
    orders_count: int = 0
    total_spent_irr: int | str = 0


class TokenOut(BaseModel):
    expires_in: int
    refresh_expires_in: int
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"
    user: UserOut
    welcome_promo_code: str | None = None


class MobileOtpRequestIn(BaseModel):
    phone: str = Field(min_length=10, max_length=24)
    purpose: Literal["login", "recover", "link", "guest_verify"] = "login"


class MobileOtpRequestOut(BaseModel):
    ok: bool = True
    phone: str
    ttl_seconds: int
    cooldown_seconds: int = 60
    dev_code: str | None = None


class MobileOtpVerifyIn(BaseModel):
    phone: str = Field(min_length=10, max_length=24)
    code: str = Field(min_length=4, max_length=10)
    first_name: str | None = Field(default=None, max_length=120)
    referral_code: str | None = Field(default=None, max_length=16)


# ── Catalog ───────────────────────────────────────────────────────────
class CheckoutQuote(BaseModel):
    # All amounts are in the method's smallest supported unit (IRR or 0.01 USDT).
    amounts: dict[str, int]
    duration_days: int
    installments: int


Fulfillment = Literal["account", "license", "download", "physical"]


class PlanOut(ORMModel):
    options: dict[str, str] = {}
    swatches: dict[str, str] = {}
    photo_ids: list[str] = []
    barcode: str | None = None
    weight_g: int | None = None
    dimensions_mm: list[int] = []
    sku: str | None = None
    fulfillment: Fulfillment = "account"
    grocery: bool = False
    unlimited: bool = False
    course_id: str | None = None
    sort_order: int = 0
    quote: CheckoutQuote | None = None
    id: str
    name: str
    duration_days: int
    price_irr: int
    price_usdt: Decimal
    compare_at_price_irr: int | None
    is_active: bool
    stock: int = 0


class PhotoOut(ORMModel):
    id: str
    alt: str


class ProductOut(ORMModel):
    seo_title: str = ""
    seo_description: str = ""
    archived: bool = False
    publish_at: datetime | None = None
    category_ids: list[str] = []
    brand_id: str | None = None
    specifications: list[dict] = []
    photo_revision: int = 0
    photos: list[PhotoOut] = Field(default_factory=list)
    id: str
    slug: str
    name: str
    brand: str
    tagline: str
    description: str
    features: list[str]
    accent: str
    sort_order: int
    is_active: bool
    plans: list[PlanOut] = []
    stock: int = 0
    min_price_irr: int = 0
    rating_average: float = 0
    rating_count: int = 0


# ── Orders ────────────────────────────────────────────────────────────
PaymentMethod = Literal["rial", "crypto", "wallet", "bnpl"]


class CheckoutIn(BaseModel):
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=128)


class PurchaseIn(CheckoutIn):
    expected_amount: int | None = Field(default=None, gt=0, le=MAX_IRR, strict=True)
    expected_duration_days: int | None = Field(default=None, gt=0)


class OrderCreateIn(PurchaseIn):
    plan_id: str
    payment_method: PaymentMethod = "rial"
    renewal_of_order_id: str | None = None
    promo_code: str | None = Field(default=None, max_length=40)


class PaymentOut(ORMModel):
    payment_deadline: datetime | None = None
    id: str
    order_id: str | None = None
    gateway: str
    kind: str
    amount: int
    currency: str
    status: str
    payment_url: str | None
    payload: dict[str, Any] = {}
    created_at: datetime


class OrderLineOut(ORMModel):
    course_id: str | None = None
    replacement: dict[str, str] | None = None
    id: str
    plan_id: str
    sku: str | None
    barcode: str | None
    options: dict[str, str] | None
    product_name: str | None
    plan_name: str | None
    duration_days: int | None
    currency: str
    amount: int
    fulfillment: Fulfillment
    status: str
    delivered_at: datetime | None
    expires_at: datetime | None
    refunded_at: datetime | None
    tax: int
    freight: int
    shipment_group: str = "default"
    cod_fee: int = 0
    refunded_amount: int = 0
    campaign_discount_irr: int = 0
    carrier: str | None
    tracking: str | None
    shipped_at: datetime | None
    return_reason: str | None
    return_reply: str | None
    returned_at: datetime | None
    restocked: bool


class ShipmentOut(BaseModel):
    address: dict[str, str]
    guest: bool
    zone: str
    tax_bps: int
    return_days: int
    shipping_method_id: str | None = None
    shipping_method_name: str | None = None
    shipping_snapshot: dict[str, Any] | None = None
    postal_verification_status: str = "unverified"
    cod_fee_irr: int = 0


class OrderOut(ORMModel):
    shipment: ShipmentOut | None = None
    is_cart: bool = False
    lines: list[OrderLineOut] = []
    payment_deadline: datetime | None = None
    renewal_quote: CheckoutQuote | None = None
    id: str
    status: str
    payment_method: str
    currency: str
    amount_irr: int
    amount_usdt: Decimal
    discount_irr: int = 0
    promo_code: str | None = None
    auto_renew: bool = False
    customer_note: str | None = None
    plan_id: str
    created_at: datetime
    paid_at: datetime | None
    delivered_at: datetime | None
    expires_at: datetime | None
    renewal_of_order_id: str | None
    product_name: str = ""
    product_slug: str = ""
    plan_name: str = ""
    duration_days: int = 0
    payments: list[PaymentOut] = []


class OrderCreatedOut(BaseModel):
    order: OrderOut
    payment: PaymentOut | None = None


class CredentialsOut(BaseModel):
    email: str
    password: str
    notes: str | None = None
    warranty_until: datetime | None = None


class OtpOut(BaseModel):
    code: str
    source: Literal["totp", "email"]
    seconds_remaining: int
    expires_at: datetime | None = None


# ── Wallet / Referral ─────────────────────────────────────────────────
class WalletTransactionOut(ORMModel):
    id: str
    amount: int
    kind: str
    reference: str | None
    description: str
    created_at: datetime


class WalletOut(BaseModel):
    balance: int
    transactions: list[WalletTransactionOut]


class TopupIn(CheckoutIn):
    amount_irr: int = Field(ge=10_000, le=ZARINPAL_CEILING, strict=True)
    gateway: Literal["rial", "crypto"] = "rial"


class ReferralOut(BaseModel):
    code: str
    link: str
    invited_count: int
    total_reward_irr: int | str
    rewards: list[dict[str, Any]]


# ── Support ───────────────────────────────────────────────────────────
class SupportChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    ticket_id: str | None = None


class SupportChatOut(BaseModel):
    ticket_id: str
    reply: str
    tool_calls: list[str] = []


class SupportMessageOut(ORMModel):
    id: str
    role: str
    content: str
    created_at: datetime


class SupportTicketOut(ORMModel):
    id: str
    subject: str
    status: str
    created_at: datetime
    updated_at: datetime


# ── Admin ─────────────────────────────────────────────────────────────
class ProductIn(BaseModel):
    seo_title: str = Field(default="", max_length=160)
    seo_description: str = Field(default="", max_length=320)
    slug: str = Field(min_length=2, max_length=80, pattern=r"^[\w-]+$")
    name: str = Field(min_length=1,max_length=120)
    brand: str = Field(default="",max_length=60)
    tagline: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=20000)
    features: list[str] = Field(default_factory=list, max_length=50)
    accent: str = Field(default="#7DD3FC", max_length=16)
    sort_order: int = Field(default=0,ge=-2147483648,le=2147483647)
    is_active: bool = True


class PlanIn(BaseModel):
    sku: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9._-]{1,80}$")
    fulfillment: Fulfillment = "account"
    product_id: str
    name: str = Field(min_length=1,max_length=120)
    duration_days: int | None = Field(ge=0, le=36500, default=30)
    price_irr: int = Field(gt=0, le=MAX_IRR, strict=True)
    price_usdt: Decimal = Field(ge=0, le=Decimal(MAX_USDT_CENTS) / 100, decimal_places=2, default=Decimal("0"))
    compare_at_price_irr: int | None = Field(default=None, ge=0, le=MAX_IRR, strict=True)
    is_active: bool = True
    sort_order: int = 0


    @model_validator(mode="after")
    def validate_duration(self):
        if self.fulfillment in {"physical", "license"}:
            self.duration_days = 0
        elif not self.duration_days:
            raise ValueError("Account and download variants require a positive access term")
        return self


class InventoryBulkIn(BaseModel):
    plan_id: str
    items: list[dict[str, Any]] | None = Field(default=None, min_length=1, max_length=50_000)
    quantity: int | None = Field(default=None, strict=True, ge=1, le=50_000)

    @model_validator(mode="after")
    def require_one_source(self):
        if (self.items is None) == (self.quantity is None):
            raise ValueError("Provide either inventory rows or a physical stock quantity")
        return self


class InventoryItemOut(ORMModel):
    id: str
    plan_id: str
    status: str
    reserved_until: datetime | None
    order_id: str | None
    warranty_until: datetime | None
    created_at: datetime
    sold_at: datetime | None


class AdminStatsOut(BaseModel):
    revenue_irr: int | str
    revenue_today_irr: int | str
    orders_total: int
    orders_today: int
    orders_paid: int
    users_total: int
    stock_available: int
    pending_replacements: int
    revenue_by_day: list[dict[str, Any]]


class ReplacementOut(ORMModel):
    id: str
    order_id: str
    user_id: str
    reason: str
    status: str
    created_at: datetime
    resolved_at: datetime | None


# ── Blog ──────────────────────────────────────────────────────────────
class PostCategoryOut(ORMModel):
    id: str
    slug: str
    name: str
    description: str = ""
    post_count: int = 0


class PostOut(ORMModel):
    id: str
    slug: str
    title: str
    excerpt: str
    cover_url: str | None = None
    tags: list[str] = []
    author_name: str
    status: str
    published_at: datetime | None = None
    reading_minutes: int
    views: int
    seo_title: str | None = None
    seo_description: str | None = None
    category: PostCategoryOut | None = None


class PostDetailOut(PostOut):
    content_md: str


class PostListOut(BaseModel):
    items: list[PostOut]
    total: int


class PostIn(BaseModel):
    slug: str | None = None
    title: str = Field(min_length=3, max_length=220)
    excerpt: str = Field(default="", max_length=400)
    content_md: str = Field(default="", max_length=100000)
    cover_url: str | None = Field(default=None, max_length=500)
    category_id: str | None = None
    tags: list[str] = Field(default_factory=list, max_length=30)
    author_name: str = Field(default="تیم تحریریه", max_length=120)
    status: Literal["draft", "published"] = "draft"
    published_at: datetime | None = None
    seo_title: str | None = Field(default=None, max_length=160)
    seo_description: str | None = Field(default=None, max_length=320)

    @field_validator("cover_url")
    @classmethod
    def check_cover_url(cls, value: str | None) -> str | None:
        return validate_safe_media_url(value)


class CategoryIn(BaseModel):
    slug: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=2, max_length=120)
    description: str = ""
    sort_order: int = 0


# ── Compare & SEO landing ─────────────────────────────────────────────
class ProductBriefOut(BaseModel):
    slug: str
    name: str
    brand: str
    accent: str
    min_price_irr: int
    stock: int


class CompareSummaryOut(BaseModel):
    slug: str
    title: str
    description: str
    a: ProductBriefOut
    b: ProductBriefOut


class CompareRowOut(BaseModel):
    label: str
    a: str
    b: str


class FaqOut(BaseModel):
    question: str
    answer: str


class CompareDetailOut(BaseModel):
    slug: str
    title: str
    description: str
    a: ProductOut
    b: ProductOut
    rows: list[CompareRowOut]
    verdict: str
    faqs: list[FaqOut]


class LandingOut(BaseModel):
    product: ProductOut
    faqs: list[FaqOut]
    comparisons: list[CompareSummaryOut]
    posts: list[PostOut]


# ── Reviews ───────────────────────────────────────────────────────────
class ReviewIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    title: str = Field(default="", max_length=120)
    body: str = Field(default="", max_length=2000)


class ReviewOut(BaseModel):
    id: str
    product_id: str
    product_name: str = ""
    product_slug: str = ""
    user_name: str
    rating: int
    title: str
    body: str
    is_verified: bool
    status: str
    created_at: datetime
    photo_ids: list[str] = Field(default_factory=list)
    merchant_response: str | None = None
    merchant_responded_at: datetime | None = None


class ReviewSummaryOut(BaseModel):
    average: float = 0
    count: int = 0
    distribution: dict[str, int] = {}


class ProductReviewsOut(BaseModel):
    summary: ReviewSummaryOut
    items: list[ReviewOut]
    can_review: bool = False
    my_review: ReviewOut | None = None


# ── Exchange rate ─────────────────────────────────────────────────────
class RateOut(BaseModel):
    usd_toman: int
    source: str
    updated_at: datetime
    stale: bool = False


# ── Admin panel extras ────────────────────────────────────────────────
class AdminTicketOut(BaseModel):
    id: str
    subject: str
    status: str
    user_id: str
    user_email: str | None = None
    user_name: str | None = None
    message_count: int = 0
    last_message: str = ""
    created_at: datetime
    updated_at: datetime


class AdminTicketDetailOut(BaseModel):
    ticket: AdminTicketOut
    messages: list[SupportMessageOut]


class TicketReplyIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class NotificationOut(ORMModel):
    id: str
    kind: str
    status: str
    user_id: str | None = None
    telegram_id: int | None = None
    email: str | None = None
    payload: dict = {}
    created_at: datetime
    sent_at: datetime | None = None


class AuditLogOut(ORMModel):
    id: str
    actor_id: str | None = None
    action: str
    entity: str = ""
    entity_id: str | None = None
    meta: dict = {}
    created_at: datetime


class RateStatusOut(BaseModel):
    usd_toman: int
    source: str
    stale: bool = False
    updated_at: datetime


class AdminCountsOut(BaseModel):
    products: int = 0
    plans: int = 0
    posts: int = 0
    reviews: int = 0
    users: int = 0
    orders: int = 0
    open_tickets: int = 0


class AdminStatusOut(BaseModel):
    environment: str
    email_enabled: bool
    telegram_enabled: bool
    mock_payments: bool
    rate: RateStatusOut
    counts: AdminCountsOut
