from __future__ import annotations

import base64
import hashlib
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.money import MAX_IRR, ZARINPAL_CEILING, ZARINPAL_FLOOR
from app.core.store import Store, load_store


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    store_profile: str = "hooshcard"
    environment: str = "development"
    frontend_url: str = "http://localhost:3000"
    api_url: str = "http://localhost:8000"
    cors_origins: str = "http://localhost:3000"

    secret_key: str = "dev-secret-key-change-me"
    jwt_secret: str = "dev-jwt-secret-change-me-before-deploy"
    jwt_ttl_days: int = 30
    access_token_ttl_minutes: int = 60
    refresh_token_ttl_days: int = 30
    password_reset_ttl_minutes: int = 30
    email_verify_ttl_hours: int = 24
    google_client_id: str = ""
    support_staff_ids: str = ""

    vault_key: str = ""

    digital_storage_backend: Literal["local", "s3"] = "local"
    digital_local_root: str = "./private-digital/files"
    digital_stage_root: str = "./private-digital/staging"
    digital_max_file_bytes: int = Field(default=2 * 1024**3, ge=1, le=50 * 1024**3)
    digital_upload_hours: int = Field(default=24, ge=1, le=168)
    digital_s3_endpoint: str = ""
    digital_s3_bucket: str = ""
    digital_s3_prefix: str = "private"
    digital_s3_region: str = "us-east-1"
    digital_s3_addressing_style: Literal["path", "virtual"] = "path"
    digital_s3_access_key: str = ""
    digital_s3_secret_key: str = ""
    digital_s3_sse: Literal["", "AES256"] = ""

    database_url: str = "sqlite+aiosqlite:///./hoshcard.db"
    db_pool_size: int = Field(default=10, ge=1, le=100)
    db_max_overflow: int = Field(default=20, ge=0, le=200)
    db_pool_recycle: int = Field(default=1800, ge=60, le=86400)
    db_pool_timeout: int = Field(default=30, ge=5, le=120)
    db_command_timeout: int = Field(default=30, ge=5, le=300)
    redis_url: str = ""

    telegram_bot_token: str = ""
    telegram_bot_username: str = ""
    telegram_webhook_secret: str = ""
    telegram_admin_chat_id: str = ""
    telegram_bot_internal_secret: str = ""
    telegram_live_feed_chat_id: str = ""

    sms_provider: str = "mock"
    sms_api_key: str = ""
    sms_sender: str = ""
    sms_template: str = ""
    mobile_otp_ttl_seconds: int = 180

    gnaf_api_url: str = ""
    gnaf_api_key: str = ""
    tipax_base_url: str = ""
    tipax_username: str = ""
    tipax_password: str = ""
    tipax_api_key: str = ""
    tipax_sandbox: bool = True
    iran_post_base_url: str = ""
    iran_post_api_key: str = ""
    iran_post_username: str = ""
    iran_post_password: str = ""
    iran_post_contract_id: str = ""
    iran_post_shop_id: str = ""

    zarinpal_merchant_id: str = ""
    zarinpal_sandbox: bool = True
    zarinpal_min_irr: int = Field(default=ZARINPAL_FLOOR, ge=ZARINPAL_FLOOR)
    zarinpal_max_irr: int = Field(default=ZARINPAL_CEILING, le=ZARINPAL_CEILING)
    payment_callback_base: str = "http://localhost:8000"

    bnpl_enabled: bool = True
    bnpl_provider: str = "digipay"
    bnpl_api_key: str = ""
    bnpl_min_irr: int = 10000000
    bnpl_installments: int = 4

    welcome_promo_enabled: bool = True
    welcome_promo_percent: int = 10
    welcome_promo_days: int = 7

    crypto_ton_wallet: str = ""
    crypto_usdt_trc20_address: str = ""
    crypto_webhook_secret: str = ""
    crypto_verified_relay_enabled: bool = False
    trongrid_api_key: str = ""
    toncenter_api_key: str = ""

    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"

    reservation_ttl_seconds: int = 900
    warranty_days_default: int = 30
    referral_reward_irr: int = Field(default=50000, ge=0, le=MAX_IRR)
    renewal_reminder_days: int = 3
    otp_email_enabled: bool = False
    enable_embedded_worker: bool = True
    worker_interval_seconds: int = 30

    usd_toman_rate: int = 95000
    rate_source: str = "auto"
    rate_api_url: str = ""
    rate_cache_ttl_seconds: int = 1200

    auth_token_retention_days: int = Field(default=30, ge=1, le=3650)
    notification_retention_days: int = Field(default=90, ge=7, le=3650)
    checkout_request_retention_days: int = Field(default=90, ge=7, le=3650)

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_from_name: str = "هوش کارت"
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False

    @model_validator(mode="after")
    def validate_rial_limits(self):
        if self.zarinpal_min_irr > self.zarinpal_max_irr:
            raise ValueError("ZARINPAL_MIN_IRR must not exceed ZARINPAL_MAX_IRR")
        return self

    @property
    def store(self) -> Store:
        return load_store(self.store_profile)

    def is_support_staff(self, user_id: str) -> bool:
        return bool(user_id) and user_id in {value.strip() for value in self.support_staff_ids.split(",")}

    def validate_startup(self) -> None:
        self.validate_digital_storage()
        from app.services.shipping import load_rules

        store = self.store
        shipping_rules = load_rules(store.directory / "shipping.json", self.is_production)
        if self.environment.lower() not in {"test", "development", "dev", "local", "prod", "production"}:
            raise RuntimeError("Unknown ENVIRONMENT")
        if not self.is_production:
            return
        if not store.classic and self.frontend_url.rstrip("/") != store.url:
            raise RuntimeError("FRONTEND_URL must match the store profile")
        if not store.classic and self.telegram_bot_token:
            raise RuntimeError("Telegram is disabled for this profile")
        if (self.tipax_api_key or self.tipax_username) and self.tipax_sandbox:
            raise RuntimeError("TIPAX_SANDBOX must be false when live Tipax credentials are configured in production")
        if self.llm_api_key and not self.llm_base_url.startswith("https://"):
            raise RuntimeError("LLM_BASE_URL must use HTTPS in production")
        if "rial" in store.providers:
            merchant_id = self.zarinpal_merchant_id.strip()
            if not merchant_id:
                raise RuntimeError("Production stores with rial checkout require ZARINPAL_MERCHANT_ID")
            if not re.fullmatch(
                r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
                merchant_id,
            ):
                raise RuntimeError("ZARINPAL_MERCHANT_ID must be a valid 36-character UUID")
            if self.zarinpal_sandbox or not self.payment_callback_base.startswith("https://"):
                raise RuntimeError("Live Zarinpal requires HTTPS callbacks and sandbox disabled")
        if store.currency == "USDT" and not self.crypto_verified_relay_enabled:
            raise RuntimeError("USDT checkout requires a verified relay")
        for name in ("secret_key", "jwt_secret"):
            value = getattr(self, name).strip()
            if len(value) < 32 or "change-me" in value.lower() or len(set(value)) < 8:
                raise RuntimeError(f"Set a strong independent {name.upper()}")
        if self.secret_key == self.jwt_secret:
            raise RuntimeError("JWT_SECRET must be independent of SECRET_KEY")
        if len(set(self.vault_key_bytes)) < 8:
            raise RuntimeError("Generate a random VAULT_KEY")
        if not self.async_database_url.startswith("postgresql+asyncpg://") or "change-me" in self.database_url:
            raise RuntimeError("Production requires PostgreSQL and a configured database password")
        if not self.redis_url.startswith(("redis://", "rediss://")):
            raise RuntimeError("Production requires shared Redis")
        if any(not url.startswith("https://") for url in [self.frontend_url, self.api_url, *self.cors_origin_list]):
            raise RuntimeError("Public URLs and CORS origins must use HTTPS")
        if not self.email_enabled and not self.sms_enabled:
            raise RuntimeError("Set SMTP_HOST/SMTP_FROM or live SMS provider for account recovery")
        if self.email_enabled and not (self.smtp_use_tls or self.smtp_use_ssl):
            raise RuntimeError("SMTP requires TLS or SSL in production")
        if self.sms_provider.lower().strip() == "mock" and "sms" in store.features:
            raise RuntimeError("Mock SMS provider is not allowed in production")
        if self.sms_provider.lower().strip() not in {"disabled", "", "mock"} and not self.sms_enabled:
            raise RuntimeError("Check SMS_PROVIDER and SMS_API_KEY")
        if self.zarinpal_merchant_id and (self.zarinpal_sandbox or not self.payment_callback_base.startswith("https://")):
            raise RuntimeError("Live Zarinpal requires HTTPS callbacks and sandbox disabled")
        if "physical" in store.commerce.fulfillments and shipping_rules is None:
            raise RuntimeError("Production stores with physical fulfillment require non-demo shipping.json rules")
        if self.crypto_verified_relay_enabled and (
            not self.crypto_usdt_trc20_address.strip() or len(self.crypto_webhook_secret.strip()) < 32
            or self.crypto_webhook_secret.startswith("change-me")
        ):
            raise RuntimeError("Check verified relay configuration")
        if self.telegram_admin_chat_id and not self.telegram_admin_chat_id.lstrip("-").isdigit():
            raise RuntimeError("TELEGRAM_ADMIN_CHAT_ID must be numeric")
        if self.telegram_bot_token and (
            len(self.telegram_bot_internal_secret) < 32 or "change-me" in self.telegram_bot_internal_secret
        ):
            raise RuntimeError("Set TELEGRAM_BOT_INTERNAL_SECRET")
        if min(self.access_token_ttl_minutes, self.refresh_token_ttl_days, self.reservation_ttl_seconds,
               self.password_reset_ttl_minutes, self.email_verify_ttl_hours, self.mobile_otp_ttl_seconds) <= 0:
            raise RuntimeError("TTLs must be positive")

    @property
    def async_database_url(self) -> str:
        url = self.database_url
        if url.startswith("postgres://"):
            return "postgresql+asyncpg://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return "postgresql+asyncpg://" + url[len("postgresql://") :]
        return url

    def validate_digital_storage(self) -> None:
        if Path(self.digital_local_root).resolve() == Path(self.digital_stage_root).resolve():
            raise RuntimeError("Private files and staging require separate directories")
        if self.digital_storage_backend != "s3" and not self.digital_s3_bucket:
            return
        endpoint = urlsplit(self.digital_s3_endpoint)
        if (
            not endpoint.hostname or endpoint.scheme not in {"https", "http"}
            or (self.is_production and endpoint.scheme != "https")
            or endpoint.username is not None or endpoint.password is not None or endpoint.query or endpoint.fragment
            or not self.digital_s3_bucket or not self.digital_s3_access_key or not self.digital_s3_secret_key
            or not re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", self.digital_s3_prefix)
        ):
            raise RuntimeError("Private S3 requires an explicit endpoint, bucket, prefix and credentials")

    @property
    def is_production(self) -> bool:
        return self.environment.lower() in {"production", "prod"}

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def vault_key_bytes(self) -> bytes:
        if self.vault_key:
            try:
                raw = base64.b64decode(self.vault_key, validate=True)
            except Exception as exc:
                raise RuntimeError("VAULT_KEY must be valid base64 encoding exactly 32 bytes") from exc
            if len(raw) != 32:
                raise RuntimeError("VAULT_KEY must decode to exactly 32 bytes (base64)")
            return raw
        if self.is_production:
            raise RuntimeError("VAULT_KEY is required in production")
        return hashlib.sha256(self.secret_key.encode()).digest()

    @property
    def sms_enabled(self) -> bool:
        if "sms" not in self.store.features:
            return False
        provider = self.sms_provider.strip().lower()
        if provider == "mock":
            return not self.is_production
        return bool(self.sms_api_key.strip() and provider in {"melipayamak", "kavenegar", "smsir", "sms.ir"})

    @property
    def email_enabled(self) -> bool:
        return bool(self.smtp_host and self.smtp_from)

    @property
    def mock_payments(self) -> bool:
        return not self.zarinpal_merchant_id and not self.crypto_ton_wallet and not self.crypto_usdt_trc20_address


@lru_cache
def get_settings() -> Settings:
    return Settings()
