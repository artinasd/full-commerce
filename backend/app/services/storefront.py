"""Validated merchant-authored storefront documents."""

import re
from datetime import UTC, datetime
from typing import Annotated, Literal
from urllib.parse import unquote

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.storefront import StorefrontDocument, StorefrontRevision

DocumentKey = Literal["home", "about", "contact", "terms", "privacy", "shipping", "returns", "appearance"]
SectionKind = Literal[
    "hero", "promotion", "slider", "categories", "featured", "collection", "new", "best_sellers",
    "discounted", "brands", "rich_text", "image_text", "services", "testimonials", "faq", "blog",
]
Title = Annotated[str, StringConstraints(max_length=150)]
Copy = Annotated[str, StringConstraints(max_length=8000)]
MediaId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9-]{32,36}$")]
Slug = Annotated[str, StringConstraints(min_length=1, max_length=80, pattern=r"^[\p{L}\p{N}]+(?:[-_][\p{L}\p{N}]+)*$")]


class StrictContent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def local_link(value: str) -> str:
    if not value:
        return value
    decoded = unquote(value)
    if (not decoded.startswith("/") or decoded.startswith("//") or "\\" in decoded
            or any(ord(char) <= 32 or ord(char) == 127 for char in decoded)
            or re.match(r"^/(api|admin|shop)([/#?]|$)", decoded)):
        raise ValueError("پیوند باید یک مسیر عمومی در همین فروشگاه باشد")
    return value


class MenuLink(StrictContent):
    label: Annotated[str, StringConstraints(min_length=1, max_length=80)]
    href: Annotated[str, StringConstraints(min_length=1, max_length=300)]

    validate_href = field_validator("href")(local_link)


class ContentItem(StrictContent):
    title: Title = ""
    text: Copy = ""
    media: MediaId | None = None
    link: MenuLink | None = None


class ContentSection(ContentItem):
    id: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,60}$")]
    kind: SectionKind
    visible: bool = True
    items: list[ContentItem] = Field(default_factory=list, max_length=12)
    slugs: list[Slug] = Field(default_factory=list, max_length=12)
    limit: int = Field(default=4, ge=1, le=12)

    @model_validator(mode="after")
    def check_options(self):
        if len(set(self.slugs)) != len(self.slugs):
            raise ValueError("شناسه‌های انتخاب‌شده باید یکتا باشند")
        if self.kind == "collection" and len(self.slugs) != 1:
            raise ValueError("برای این بخش یک شناسهٔ مجموعه وارد کنید")
        if self.kind in {"slider", "faq", "testimonials"} and not self.items:
            raise ValueError("دست‌کم یک مورد اضافه کنید")
        return self


class PageSeo(StrictContent):
    title: Title = ""
    description: Annotated[str, StringConstraints(max_length=320)] = ""
    image: MediaId | None = None
    index: bool = True


class Appearance(StrictContent):
    theme: str | None = Field(default=None, pattern=r"^[a-z0-9-]{1,48}$")
    color_mode: Literal["light", "system", "dark"] = "light"
    header: list[MenuLink] = Field(default_factory=list, max_length=12)
    footer: list[MenuLink] = Field(default_factory=list, max_length=16)
    announcement: Title = ""
    footer_text: Annotated[str, StringConstraints(max_length=500)] = ""
    analytics: bool = False


class Content(StrictContent):
    title: Title = ""
    body: Copy = ""
    sections: list[ContentSection] = Field(default_factory=list, max_length=24)
    seo: PageSeo = Field(default_factory=PageSeo)
    appearance: Appearance = Field(default_factory=Appearance)

    @model_validator(mode="after")
    def unique_sections(self):
        if len({section.id for section in self.sections}) != len(self.sections):
            raise ValueError("شناسهٔ بخش باید یکتا باشد")
        return self


def storefront_enabled() -> bool:
    return "storefront" in get_settings().store.features


def aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def active_version(document: StorefrontDocument, clock: datetime | None = None) -> int | None:
    now = clock or datetime.now(UTC)
    if document.scheduled and document.publish_at and aware(document.publish_at) <= now:
        return document.scheduled
    return document.published


async def public_document(session: AsyncSession, key: DocumentKey) -> dict | None:
    document = await session.get(StorefrontDocument, key)
    if not document or not (version := active_version(document)):
        return None
    revision = await session.get(StorefrontRevision, (key, version))
    return revision.content if revision else None


async def public_documents(session: AsyncSession) -> list[tuple[str, dict]]:
    documents = (await session.scalars(select(StorefrontDocument))).all()
    versions = {document.key: active_version(document) for document in documents}
    pairs = [(key, version) for key, version in versions.items() if version]
    if not pairs:
        return []
    from sqlalchemy import tuple_

    rows = await session.scalars(select(StorefrontRevision).where(
        tuple_(StorefrontRevision.key, StorefrontRevision.version).in_(pairs)
    ))
    return [(row.key, row.content) for row in rows]
