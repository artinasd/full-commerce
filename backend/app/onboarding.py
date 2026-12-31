"""Automated merchant store onboarding, profile scaffolding, and isolated deployment generator."""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.store import Store, profiles_root, theme_ids
from app.industry_presets import SOURCE, presets
from app.services.shipping import Rules

PROFILE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
DOMAIN_RE = re.compile(r"^(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}$")
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class OnboardingConfig(BaseModel):
    """Schema for config-file-based and interactive merchant onboarding."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    profile: str
    preset: str = "retail"
    name: str = Field(min_length=1, max_length=80)
    domain: str
    staging_domain: str | None = None
    contact: str
    theme: str | None = None
    headline: str | None = None
    description: str | None = None
    accent: str | None = None
    background: str | None = None
    logo: str | None = None
    terms: str | None = None
    privacy: str | None = None
    features: list[str] | None = None
    providers: list[str] | None = None
    fulfillments: list[str] | None = None
    max_cart_units: int | None = Field(default=None, ge=1, le=1000)
    retention: bool | None = None
    cod: bool = False
    production_shipping: bool = False
    storage_backend: str = Field(default="local", pattern=r"^(local|s3)$")
    s3_endpoint: str = ""
    s3_bucket: str = ""
    s3_prefix: str = "private"
    s3_region: str = "us-east-1"
    sms_provider: str = Field(default="disabled", pattern=r"^(disabled|kavenegar|melipayamak|smsir)$")
    include_sample_catalog: bool = True

    @field_validator("profile")
    @classmethod
    def check_profile(cls, v: str) -> str:
        if not PROFILE_RE.fullmatch(v) or v == "hooshcard":
            raise ValueError("Invalid profile ID (use lowercase letters, digits, hyphens; do not overwrite hooshcard)")
        return v

    @field_validator("domain")
    @classmethod
    def check_domain(cls, v: str) -> str:
        cleaned = v.removeprefix("https://").removeprefix("http://").rstrip("/")
        if not DOMAIN_RE.fullmatch(cleaned):
            raise ValueError("Invalid domain (example: shop.merchant.ir)")
        return cleaned.lower()

    @field_validator("staging_domain")
    @classmethod
    def check_staging_domain(cls, v: str | None) -> str | None:
        if not v:
            return None
        cleaned = v.removeprefix("https://").removeprefix("http://").rstrip("/")
        if not DOMAIN_RE.fullmatch(cleaned):
            raise ValueError("Invalid staging_domain")
        return cleaned.lower()

    @field_validator("accent", "background")
    @classmethod
    def check_color(cls, v: str | None) -> str | None:
        if v is not None and not HEX_RE.fullmatch(v):
            raise ValueError("Colors must be #RRGGBB hex codes")
        return v


def _db_slug(profile: str) -> str:
    return "shop_" + re.sub(r"[^a-z0-9]+", "_", profile)[:40].strip("_")


def _generate_secrets() -> dict[str, str]:
    return {
        "SECRET_KEY": secrets.token_urlsafe(48),
        "JWT_SECRET": secrets.token_urlsafe(48),
        "VAULT_KEY": base64.b64encode(os.urandom(32)).decode("ascii"),
        "POSTGRES_PASSWORD": secrets.token_urlsafe(32),
        "BACKUP_PASSPHRASE": secrets.token_urlsafe(48),
    }


def _write_private(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _build_store_files(cfg: OnboardingConfig) -> tuple[Store, dict[str, Any]]:
    available_presets = presets()
    available_themes = theme_ids()

    base_retail = json.loads((SOURCE / "retail" / "store.json").read_text(encoding="utf-8"))
    is_retail_base = cfg.preset == "retail"
    if not is_retail_base and cfg.preset not in available_presets:
        raise ValueError(f"Unknown preset '{cfg.preset}'. Choose 'retail' or one of: {', '.join(sorted(available_presets))}")

    preset = None if is_retail_base else available_presets[cfg.preset]
    chosen_theme = cfg.theme or (preset.get("theme", "mehr") if preset else base_retail.get("theme", "hooshcard"))
    if chosen_theme not in available_themes:
        raise ValueError(f"Unknown theme '{chosen_theme}'. Available: {', '.join(sorted(available_themes))}")

    if preset:
        fulfillments = cfg.fulfillments or preset["fulfillments"]
        industries = preset["industries"]
        default_features = preset.get("features", ["reviews", "stockAlerts", "storefront", "customer_experience"])
        default_providers = ["rial", *(["cod"] if (cfg.cod or preset.get("cod")) and "physical" in fulfillments else [])]
        default_cart = cfg.max_cart_units or preset.get("max_cart_units", 50)
        default_retention = cfg.retention if cfg.retention is not None else False
        headline = cfg.headline or preset["headline"]
        description = cfg.description or preset["description"]
        accent = cfg.accent or preset.get("accent", base_retail["accent"])
        background = cfg.background or base_retail["background"]
    else:
        fulfillments = cfg.fulfillments or base_retail["commerce"]["fulfillments"]
        industries = []
        default_features = base_retail["features"]
        default_providers = ["rial", *(["cod"] if cfg.cod and "physical" in fulfillments else [])]
        default_cart = cfg.max_cart_units or base_retail["commerce"]["max_cart_units"]
        default_retention = cfg.retention if cfg.retention is not None else base_retail["commerce"].get("retention", True)
        headline = cfg.headline or base_retail["headline"]
        description = cfg.description or base_retail["description"]
        accent = cfg.accent or base_retail["accent"]
        background = cfg.background or base_retail["background"]

    providers = cfg.providers or default_providers
    features = cfg.features or default_features
    logo = cfg.logo or base_retail["logo"]
    if not logo.startswith("/"):
        raise ValueError("logo must be a root-relative path under frontend/public (e.g. /stores/retail.svg)")

    manifest = {
        "theme": chosen_theme,
        "name": cfg.name,
        "locale": "fa-IR",
        "direction": "rtl",
        "timezone": "Asia/Tehran",
        "currency": "TOMAN",
        "url": f"https://{cfg.domain}",
        "logo": logo,
        "accent": accent,
        "background": background,
        "contact": cfg.contact,
        "headline": headline,
        "description": description,
        "terms": cfg.terms or base_retail["terms"],
        "privacy": cfg.privacy or base_retail["privacy"],
        "providers": providers,
        "features": features,
        "commerce": {
            "categories": True,
            "brands": True,
            "collections": True,
            "attributes": True,
            "variants": "physical" in fulfillments if preset is None else preset.get("variants", "physical" in fulfillments),
            "comparison": "physical" in fulfillments if preset is None else preset.get("comparison", "physical" in fulfillments),
            "retention": default_retention,
            "max_cart_units": default_cart,
            "fulfillments": fulfillments,
            "industries": industries,
        },
    }
    validated = Store(id=cfg.profile, **manifest)

    files: dict[str, Any] = {"store.json": manifest}
    if preset:
        category, label = preset["category"]
        attributes = [[*d[:5], category, d[5]] for d in preset.get("attributes", [])]
        if cfg.include_sample_catalog:
            catalog = []
            for data in preset["catalog"]:
                product = {
                    "brand": cfg.name,
                    "features": [],
                    "accent": accent,
                    "categories": [category],
                    "featured": True,
                    **data,
                }
                product["plans"] = [
                    {
                        "fulfillment": fulfillments[0],
                        "duration_days": 0 if fulfillments[0] in {"physical", "license"} else 365,
                        "sku": f"{product['slug'].upper()}-{index}",
                        **variant,
                    }
                    for index, variant in enumerate(product["plans"], 1)
                ]
                catalog.append(product)
            files["catalog.json"] = catalog
        files["merchandising.json"] = {
            "brands": {cfg.name: cfg.profile},
            "categories": [[category, label, None], *preset.get("subcategories", [])],
            "attributes": attributes,
            "featured_label": preset.get("collection", "پیشنهاد فروشگاه"),
        }
        if preset.get("photos"):
            files["photos.json"] = preset["photos"]
    elif cfg.include_sample_catalog:
        for extra in ("catalog.json", "merchandising.json", "photos.json"):
            src = SOURCE / "retail" / extra
            if src.is_file():
                files[extra] = json.loads(src.read_text(encoding="utf-8"))

    if "physical" in fulfillments:
        policy = json.loads((SOURCE / "retail" / "shipping.json").read_text(encoding="utf-8"))
        policy["demo"] = not cfg.production_shipping
        if preset and "grocery" in industries:
            policy["guest"] = False
            policy["methods"] = [m for m in policy["methods"] if m["kind"] in {"pickup", "scheduled"}]
            for m in policy["methods"]:
                m["min_order_irr"] = 500_000
            if policy["methods"]:
                policy["methods"][0]["schedule"]["same_day_cutoff_hour"] = 14
        if preset and "furniture" in industries:
            policy["methods"] = [
                {
                    "id": "bulky",
                    "name": "تحویل حجمی",
                    "kind": "standard",
                    "pricing_mode": "volumetric",
                    "base_irr": 2_500_000,
                    "per_weight_step_irr": 80_000,
                    "included_weight_g": 5000,
                    "weight_step_g": 1000,
                    "estimate_min_days": 2,
                    "estimate_max_days": 7,
                    "cod_allowed": False,
                },
                *[m for m in policy["methods"] if m["kind"] in {"scheduled", "pickup"}],
            ]
            for m in policy["methods"]:
                if m["kind"] == "scheduled":
                    m["schedule"]["horizon_days"] = 28
        Rules.model_validate(policy)
        files["shipping.json"] = policy

    return validated, files


def _render_env(
    cfg: OnboardingConfig,
    *,
    env_mode: str,
    domain: str,
    db_name: str,
    db_user: str,
    sec: dict[str, str],
) -> str:
    is_prod = env_mode == "production"
    lines = [
        f"# Generated for merchant '{cfg.profile}' ({env_mode}). Keep SECRET — never commit.",
        f"COMPOSE_PROJECT_NAME=shop-{cfg.profile}-{env_mode}",
        f"STORE_PROFILE={cfg.profile}",
        f"ENVIRONMENT={'production' if is_prod else 'development'}",
        f"DOMAIN={domain}",
        f"FRONTEND_URL=https://{domain}",
        f"API_URL=https://{domain}",
        f"CORS_ORIGINS=https://{domain}",
        f"PAYMENT_CALLBACK_BASE=https://{domain}",
        "",
        "# Independent cryptographic secrets (keep VAULT_KEY unchanged across upgrades!)",
        f"SECRET_KEY={sec['SECRET_KEY']}",
        f"JWT_SECRET={sec['JWT_SECRET']}",
        f"VAULT_KEY={sec['VAULT_KEY']}",
        f"BACKUP_PASSPHRASE={sec['BACKUP_PASSPHRASE']}",
        "",
        "# Isolated PostgreSQL database",
        f"POSTGRES_DB={db_name}",
        f"POSTGRES_USER={db_user}",
        f"POSTGRES_PASSWORD={sec['POSTGRES_PASSWORD']}",
        "",
        "# Iranian payment gateway (Zarinpal v4)",
        "ZARINPAL_MERCHANT_ID=" + ("" if is_prod else ""),
        f"ZARINPAL_SANDBOX={'false' if is_prod else 'true'}",
        "ZARINPAL_MIN_IRR=1000",
        "ZARINPAL_MAX_IRR=1000000000",
        "",
        "# Email / SMTP",
        "SMTP_HOST=",
        "SMTP_PORT=587",
        "SMTP_USERNAME=",
        "SMTP_PASSWORD=",
        f"SMTP_FROM={cfg.contact}",
        f"SMTP_FROM_NAME={cfg.name}",
        "SMTP_USE_TLS=true",
        "SMTP_USE_SSL=false",
        "",
        "# SMS provider (kavenegar | melipayamak | smsir | disabled)",
        f"SMS_PROVIDER={cfg.sms_provider if is_prod else 'disabled'}",
        "SMS_API_KEY=",
        "SMS_SENDER=",
        "SMS_TEMPLATE=",
        "",
        "# Private digital storage & course media",
        f"DIGITAL_STORAGE_BACKEND={cfg.storage_backend}",
        "DIGITAL_MAX_FILE_BYTES=2147483648",
        "DIGITAL_UPLOAD_HOURS=24",
        f"DIGITAL_S3_ENDPOINT={cfg.s3_endpoint}",
        f"DIGITAL_S3_BUCKET={cfg.s3_bucket}",
        f"DIGITAL_S3_PREFIX={cfg.s3_prefix}",
        f"DIGITAL_S3_REGION={cfg.s3_region}",
        "DIGITAL_S3_ACCESS_KEY=",
        "DIGITAL_S3_SECRET_KEY=",
        "DIGITAL_S3_SSE=",
        "",
        "# Operational tuning",
        "RATE_SOURCE=manual",
        "FORWARDED_ALLOW_IPS=172.16.0.0/12,127.0.0.1",
        "WORKER_INTERVAL_SECONDS=30",
        "DB_POOL_SIZE=10",
        "DB_MAX_OVERFLOW=20",
        "COMPOSE_PROFILES=",
        "",
    ]
    return "\n".join(lines)


def _render_caddy_snippet(cfg: OnboardingConfig, domain: str, project_name: str) -> str:
    return (
        f"# Add to deploy/vps/Caddyfile.shared (or mount as merchant Caddyfile for {cfg.profile})\n"
        f"{domain} {{\n"
        "\tencode zstd gzip\n\n"
        "\t@callbacks path /api/payments/zarinpal/callback\n"
        "\thandle @callbacks {\n"
        f"\t\treverse_proxy {project_name}-api:8000 {{\n"
        "\t\t\theader_up X-Real-IP {remote_host}\n"
        "\t\t}\n"
        "\t}\n\n"
        "\thandle {\n"
        f"\t\treverse_proxy {project_name}-web:3000 {{\n"
        "\t\t\theader_up X-Real-IP {remote_host}\n"
        "\t\t}\n"
        "\t}\n\n"
        "\theader {\n"
        "\t\tX-Content-Type-Options nosniff\n"
        "\t\tX-Frame-Options SAMEORIGIN\n"
        "\t\tReferrer-Policy no-referrer\n"
        '\t\tStrict-Transport-Security "max-age=31536000; includeSubDomains"\n'
        '\t\tPermissions-Policy "camera=(), microphone=(), geolocation=()"\n'
        "\t\tContent-Security-Policy \"default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; font-src 'self' data:; "
        "connect-src 'self' https:; object-src 'none'; base-uri 'self'; "
        "form-action 'self' https://*.zarinpal.com; frame-ancestors 'self';\"\n"
        "\t\t-Server\n"
        "\t}\n"
        "}\n"
    )


def scaffold_store(
    cfg: OnboardingConfig,
    *,
    deploy_root: Path | None = None,
    write_deploy: bool = True,
) -> dict[str, str]:
    """Create validated store profile files and isolated staging/production deployment configs."""
    validated, files = _build_store_files(cfg)
    profile_dir = profiles_root() / cfg.profile
    profile_dir.mkdir(exist_ok=False)
    for filename, data in files.items():
        (profile_dir / filename).write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    result = {"profile": validated.id, "profile_dir": str(profile_dir)}
    if not write_deploy:
        return result

    repo_root = Path(__file__).resolve().parents[2]
    target_dir = (deploy_root or (repo_root / "deployments")) / cfg.profile
    target_dir.mkdir(parents=True, exist_ok=True)
    db_base = _db_slug(cfg.profile)
    staging_domain = cfg.staging_domain or f"staging.{cfg.domain}"

    prod_secrets = _generate_secrets()
    staging_secrets = _generate_secrets()
    _write_private(
        target_dir / ".env.production",
        _render_env(
            cfg,
            env_mode="production",
            domain=cfg.domain,
            db_name=f"{db_base}_prod",
            db_user=f"{db_base}_prod",
            sec=prod_secrets,
        ),
    )
    _write_private(
        target_dir / ".env.staging",
        _render_env(
            cfg,
            env_mode="staging",
            domain=staging_domain,
            db_name=f"{db_base}_stg",
            db_user=f"{db_base}_stg",
            sec=staging_secrets,
        ),
    )
    (target_dir / "caddy-shared.conf").write_text(
        _render_caddy_snippet(cfg, cfg.domain, f"shop-{cfg.profile}-production"), encoding="utf-8"
    )
    (target_dir / "onboarding.summary.json").write_text(
        json.dumps(
            {
                "profile": cfg.profile,
                "preset": cfg.preset,
                "theme": validated.theme,
                "domain": cfg.domain,
                "staging_domain": staging_domain,
                "providers": sorted(validated.providers),
                "features": sorted(validated.features),
                "fulfillments": sorted(validated.commerce.fulfillments),
                "industries": sorted(validated.commerce.industries),
                "storage_backend": cfg.storage_backend,
                "production_shipping_ready": cfg.production_shipping,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    result["deploy_dir"] = str(target_dir)
    return result


def interactive_config() -> OnboardingConfig:
    """Collect onboarding configuration interactively from stdin."""
    available = sorted(presets().keys())
    themes = sorted(theme_ids())
    print("Available presets: retail, " + ", ".join(available))
    preset = (input("Industry preset [retail]: ").strip() or "retail")
    profile = input("Store profile ID (lowercase, e.g. rose-beauty): ").strip()
    name = input("Merchant display name (Persian or English): ").strip()
    domain = input("Production domain (e.g. rosebeauty.ir): ").strip()
    contact = input("Support email (e.g. support@rosebeauty.ir): ").strip()
    print("Available themes: " + ", ".join(themes))
    theme = input("Theme [preset default]: ").strip() or None
    accent = input("Accent hex color [#175745 or press Enter for default]: ").strip() or None
    cod = input("Enable Cash on Delivery (COD)? [y/N]: ").strip().lower() in {"y", "yes"}
    storage = (input("Digital storage backend (local/s3) [local]: ").strip() or "local")
    return OnboardingConfig(
        profile=profile,
        preset=preset,
        name=name,
        domain=domain,
        contact=contact,
        theme=theme,
        accent=accent,
        cod=cod,
        storage_backend=storage,
    )
