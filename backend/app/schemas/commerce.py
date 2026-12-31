"""Validated retail administration inputs. Money uses whole rials."""

import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.money import MAX_IRR
from app.schemas.schemas import PlanIn
from app.services.normalization import normalize

Slug = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,79}$")]
Label = Annotated[str, Field(min_length=1, max_length=80)]
Axis = Annotated[str, Field(min_length=1, max_length=60, pattern=r"^[^:]+$")]
PositiveSize = Annotated[int, Field(gt=0, le=1_000_000_000, strict=True)]
Rials = Annotated[int, Field(ge=0, le=MAX_IRR, strict=True)]
Color = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
Media = Annotated[
    str,
    Field(
        max_length=512,
        pattern=r"^(?:|/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)*\.(?:png|svg|jpe?g|avif|webp)|/api/photos/[a-zA-Z0-9-]+|https://[^\s]+)$",
    ),
]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Entry(Input):
    id: str | None = None
    slug: Slug
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=8000)
    image: Media = ""
    icon: Media = ""
    seo_title: str = Field(default="", max_length=160)
    seo_description: str = Field(default="", max_length=320)
    is_active: bool = True
    sort_order: int = Field(default=0, ge=-1000000, le=1000000)


class CategoryIn(Entry):
    parent_id: str | None = None
    template: dict[str, bool] | None = Field(default=None, max_length=100)


class BrandIn(Entry):
    name: str = Field(min_length=1, max_length=60)


class Rules(Input):
    category: Slug | None = None
    brand: Slug | None = None
    min_price: Rials | None = None
    max_price: Rials | None = None
    available: Literal[True] | None = None
    discount: Literal[True] | None = None

    @model_validator(mode="after")
    def limits(self):
        if self.max_price is not None and (self.min_price or 0) > self.max_price:
            raise ValueError("Invalid collection price range")
        return self


class CollectionIn(Entry):
    rules: Rules = Rules()


class AttributeIn(Input):
    id: str | None = None
    name: str = Field(min_length=1, max_length=100)
    slug: Slug
    kind: Literal["text", "number", "boolean", "select", "multi", "color", "measurement", "date"]
    group: str = Field(default="", max_length=80)
    unit: str = Field(default="", max_length=32)
    sort_order: int = Field(default=0, ge=-1000000, le=1000000)
    choices: list[Label] = Field(default_factory=list, max_length=200)
    filterable: bool = True
    comparable: bool = True
    searchable: bool = True

    @model_validator(mode="after")
    def options(self):
        if self.kind in ("select", "multi") and (
            not self.choices or len(self.choices) != len(set(self.choices))
        ):
            raise ValueError("Supply unique choices")
        if self.kind == "measurement" and not self.unit:
            raise ValueError("Measurements require a unit")
        return self


class Assignment(Input):
    category_ids: set[str] | None = Field(default=None, max_length=100)
    collection_ids: set[str] | None = Field(default=None, max_length=100)
    brand_id: str | None = None
    specifications: dict[str, list[Annotated[str, Field(min_length=1, max_length=240)]]] | None = Field(
        default=None, max_length=100
    )


def canonical_value(attr, value: str) -> str:
    if attr.kind in ("select", "multi") and value not in attr.choices:
        raise ValueError("Unknown choice")
    if attr.kind in ("number", "measurement"):
        value = normalize(value).replace("٫", ".")
        if not re.fullmatch(r"-?\d{1,32}(?:\.\d{1,12})?", value):
            raise ValueError("Invalid decimal")
        value = format(Decimal(value), "f")
        if "." in value:
            value = value.rstrip("0").rstrip(".")
        return "0" if Decimal(value) == 0 else value
    if attr.kind == "date":
        return date.fromisoformat(value).isoformat()
    if attr.kind == "boolean" and value not in {"true", "false"}:
        raise ValueError("Invalid boolean")
    if attr.kind == "color":
        if not re.fullmatch(r"#[a-fA-F0-9]{6}", value):
            raise ValueError("Invalid color")
        return value.lower()
    return value


class Variant(PlanIn):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str | None = None
    name: str = Field(min_length=1, max_length=120)
    sort_order: int = Field(default=0, ge=-1000000, le=1000000)
    barcode: str | None = Field(default=None, min_length=1, max_length=80)
    cost_irr: Rials | None = None
    weight_g: PositiveSize | None = None
    dimensions_mm: list[PositiveSize] = Field(default_factory=list, max_length=3)
    options: dict[Axis, Label] = Field(default_factory=dict, max_length=6)
    swatches: dict[Axis, Color] = Field(default_factory=dict, max_length=6)
    photo_ids: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def validate_options(self):
        if len(self.dimensions_mm) not in (0, 3) or self.swatches.keys() - self.options.keys():
            raise ValueError("Check dimensions and swatch axes")
        if len(set(self.photo_ids)) != len(self.photo_ids):
            raise ValueError("Duplicate photo")
        return self


class BulkVariants(Input):
    rows: list[Variant] = Field(min_length=1, max_length=250)
