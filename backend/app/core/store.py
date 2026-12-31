"""Public deployment profiles. Provider credentials stay in Settings."""

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator

Industry = Literal["digital", "fashion", "cosmetics", "craft", "books", "electronics", "furniture", "grocery", "courses"]


class Commerce(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    categories: bool = True
    brands: bool = True
    collections: bool = True
    attributes: bool = True
    variants: bool = True
    comparison: bool = True
    retention: bool = False
    industries: frozenset[Industry] = Field(default=frozenset(), strict=False)
    max_cart_units: int = Field(default=20, ge=1, le=1000)
    fulfillments: frozenset[Literal["physical", "account", "license", "download"]] = Field(
        default=frozenset({"physical", "account", "license", "download"}), min_length=1, strict=False
    )


class Store(BaseModel):
    commerce: Commerce = Commerce()
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True, str_min_length=1)

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,47}$")
    theme: str = Field(default="hooshcard", pattern=r"^[a-z0-9][a-z0-9-]{0,47}$")
    name: str = Field(max_length=80)
    locale: Literal["fa-IR", "en-US"]
    direction: Literal["ltr", "rtl"]
    timezone: str
    currency: Literal["TOMAN", "IRR", "USDT"]
    url: str = Field(pattern=r"^https://[a-zA-Z0-9.-]+(:[0-9]+)?$")
    logo: str = Field(pattern=r"^/[a-zA-Z0-9_-][a-zA-Z0-9_/-]*\.(svg|png|webp)$")
    accent: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    background: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    contact: str = Field(pattern=r"^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$")
    headline: str
    description: str
    terms: str
    privacy: str
    providers: frozenset[Literal["wallet", "rial", "crypto", "bnpl", "cod"]]
    features: frozenset[Literal[
        "blog", "referrals", "promotions", "renewals", "otp", "reviews", "stockAlerts", "telegram", "sms", "ai",
        "storefront", "customer_experience",
    ]]

    @property
    def directory(self) -> Path:
        return profiles_root() / self.id

    @property
    def classic(self) -> bool:
        return "ai" in self.features

    @property
    def english(self) -> bool:
        return self.locale == "en-US"

    @model_validator(mode="after")
    def check_options(self):
        if self.theme not in theme_ids():
            raise ValueError("Unknown storefront theme")
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Invalid store timezone") from exc
        if self.direction != ("ltr" if self.english else "rtl"):
            raise ValueError("Locale and direction disagree")
        if not self.providers or (self.currency == "USDT" and self.providers != {"crypto"}):
            raise ValueError("USDT stores require crypto-only checkout")
        if self.currency != "USDT" and not self.providers.intersection({"wallet", "rial"}):
            raise ValueError("IRR and toman stores need wallet or rial checkout")
        if "cod" in self.providers and (self.currency == "USDT" or "physical" not in self.commerce.fulfillments):
            raise ValueError("Cash on delivery requires an IRR/toman store with physical fulfillment")
        if "referrals" in self.features and "wallet" not in self.providers:
            raise ValueError("Referral rewards require the IRR wallet")
        industry = self.commerce.industries
        fulfillment = self.commerce.fulfillments
        if industry.intersection({"fashion", "cosmetics", "craft", "books", "electronics", "furniture", "grocery"}) and "physical" not in fulfillment:
            raise ValueError("Physical industry modules require physical fulfillment")
        if "courses" in industry and "download" not in fulfillment:
            raise ValueError("Courses require download fulfillment")
        if "digital" in industry and not fulfillment.intersection({"download", "license", "account"}):
            raise ValueError("Digital goods require digital fulfillment")
        if industry and (self.currency == "USDT" or "rial" not in self.providers):
            raise ValueError("Industry modules require Iranian rial checkout")
        if self.id == "hooshcard":
            # The original theme embeds Persian copy and links to all of its modules.
            if (
                self.theme != "hooshcard" or self.english or self.name != "هوش کارت" or self.currency != "TOMAN"
                or self.providers != {"wallet", "rial", "crypto", "bnpl"}
                or self.features != {
                    "blog", "referrals", "promotions", "renewals", "otp", "reviews",
                    "stockAlerts", "telegram", "sms", "ai",
                }
            ):
                raise ValueError("Use a new store ID for a different theme or module set")
        elif self.features.intersection({"ai", "telegram"}) or "bnpl" in self.providers:
            raise ValueError("AI, Telegram and demo installments require the classic theme")
        return self


def profiles_root() -> Path:
    return Path(os.getenv("STORE_DIRECTORY") or Path(__file__).resolve().parents[3] / "frontend" / "stores")


def theme_ids() -> set[str]:
    registry = profiles_root() / "themes.json"
    if registry.is_file():
        return set(json.loads(registry.read_text(encoding="utf-8")))
    return {"hooshcard", "clothing", "gadgets", "mehr"}


@lru_cache
def load_store(store_id: str) -> Store:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", store_id):
        raise ValueError("Invalid STORE_PROFILE")
    path = profiles_root() / store_id / "store.json"
    if not path.is_file():
        raise ValueError(f"Unknown STORE_PROFILE {store_id}")
    return Store(id=store_id, **json.loads(path.read_text(encoding="utf-8")))
