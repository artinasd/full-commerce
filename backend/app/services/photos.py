import io
import json
import os
from pathlib import Path

from PIL import Image, ImageOps
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.models import Product, ProductPhoto, new_id

MAX_BYTES = 8 * 1024 * 1024


def optimize(data: bytes) -> tuple[bytes, bytes]:
    if len(data) > MAX_BYTES:
        raise ValueError("Photo exceeds 8 MiB")
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP", "AVIF"]) as source:
            if source.width * source.height > 32_000_000 or getattr(source, "is_animated", False):
                raise ValueError("Unsupported dimensions or animation")
            source.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            image = ImageOps.exif_transpose(source).convert("RGBA")
            image.info.clear()
            full = io.BytesIO()
            image.save(full, "WEBP", quality=85)
            image.thumbnail((480, 480), Image.Resampling.LANCZOS)
            small = io.BytesIO()
            image.save(small, "WEBP", quality=80)
            return full.getvalue(), small.getvalue()
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Invalid photo") from exc


async def import_photos(session: AsyncSession) -> None:
    store = get_settings().store
    mapping = store.directory / "photos.json"
    if store.classic or not mapping.is_file():
        return
    root = Path(os.getenv("STORE_PHOTOS_DIRECTORY") or store.directory.parents[1] / "public" / "stores").resolve()
    entries = json.loads(mapping.read_text(encoding="utf-8"))
    products = await session.scalars(select(Product).where(
        Product.photo_revision == 0, Product.slug.in_(entries.keys())
    ).with_for_update())
    for product in products:
        entries_for_product = entries[product.slug]
        if isinstance(entries_for_product,str):
            entries_for_product = [{"url":entries_for_product}]
        if not 1 <= len(entries_for_product) <= 10:
            raise ValueError("Invalid photo count")
        for position,entry in enumerate(entries_for_product):
            url = entry["url"]
            path = (root / url.removeprefix("/stores/")).resolve()
            if not url.startswith("/stores/") or not path.is_relative_to(root):
                raise ValueError("Invalid store photo path")
            image, thumbnail = optimize(path.read_bytes())
            photo = ProductPhoto(id=new_id(), product_id=product.id, position=position, alt=entry.get("alt",""), image=image, thumbnail=thumbnail)
            session.add(photo)
            for plan in product.plans:
                if plan.sku in entry.get("skus",[]):
                    plan.photo_ids = [*(plan.photo_ids or []),photo.id]
        product.photo_revision = 1
