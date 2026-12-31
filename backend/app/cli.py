from __future__ import annotations

import argparse
import asyncio
import base64
import json
import sys
from getpass import getpass

from pydantic import EmailStr, TypeAdapter
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import Base, get_engine, get_session_factory
from app.core.security import hash_password
from app.models import DigitalAsset, IndustryProduct, Plan, Product, User, VariantOption
from app.models.digital import DownloadSet
from app.models.models import new_id
from app.seed_blog import seed_blog
from app.seed_catalog import enrich_product, prepare_catalog
from app.services import digital, inventory, merchandising, referral, vault
from app.services.photos import import_photos


async def migrate_photos() -> None:
    async with get_session_factory()() as session:
        await import_photos(session)
        await session.commit()


async def migrate_digital_assets(asset_id: str | None, limit: int) -> None:
    settings = get_settings()
    settings.validate_digital_storage()
    async with get_session_factory()() as session:
        query = select(DigitalAsset.id).outerjoin(DownloadSet).where(DownloadSet.asset_id.is_(None))
        if asset_id:
            query = query.where(DigitalAsset.id == asset_id)
        ids = list(await session.scalars(query.order_by(DigitalAsset.id).limit(limit)))
        migrated = 0
        failures = []
        for key in ids:
            try:
                migrated += int(await digital.migrate_asset(session, key))
            except Exception:
                await session.rollback()
                failures.append(key)
        print(f"Migrated {migrated} legacy digital asset(s).")
        if failures:
            raise SystemExit("Failed to migrate asset IDs: " + ", ".join(failures))


async def _ensure_tables() -> None:
    async with get_engine().begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def create_admin(email: str, password: str) -> None:
    email = str(TypeAdapter(EmailStr).validate_python(email))
    if not 12 <= len(password) <= 128:
        raise SystemExit("Admin password must contain 12 to 128 characters")
    if not get_settings().is_production:
        await _ensure_tables()
    async with get_session_factory()() as session:
        user = await session.scalar(select(User).where(User.email == email.lower()))
        if user is None:
            user = User(
                email=email.lower(),
                password_hash=hash_password(password),
                first_name="Admin",
                referral_code=await referral.unique_referral_code(session),
                is_admin=True,
            )
            session.add(user)
        else:
            raise SystemExit("Account already exists. No privileges or passwords changed.")
        await session.commit()
        print(f"Admin ready: {user.email} ({user.id})")


async def seed() -> None:
    from app.services import courses, digital, grocery, industry
    from app.services.storefront_urls import alias_target, namespace_lock

    if get_settings().is_production:
        raise SystemExit("Demo seeding is disabled in production")
    await _ensure_tables()
    async with get_session_factory()() as session:
        created = 0
        store = get_settings().store
        catalog = store.directory / "catalog.json"
        await namespace_lock(session)
        setup = await prepare_catalog(session,store)
        pending_industry = []
        for source in json.loads(catalog.read_text(encoding="utf-8")) if catalog.is_file() else []:
            item = source.copy()
            existing = await session.scalar(select(Product).where(Product.slug == item["slug"]))
            if existing or await alias_target(session, "products", item["slug"]):
                continue
            plans = item.pop("plans")
            details = item.pop("industry_details", None)
            course = item.pop("course", None)
            extras = {key:item.pop(key,None) for key in ("categories","specs","featured")}
            product = Product(**item)
            await enrich_product(session,product,setup,extras)
            session.add(product)
            await session.flush()
            if details:
                pending_industry.append((product, details))
            for index, plan_data in enumerate(plans):
                if plan_data.get("fulfillment","account") not in store.commerce.fulfillments:
                    continue
                stock = plan_data.pop("stock",12)
                demo_text = plan_data.pop("demo_text", "Sample download")
                digital_files = plan_data.pop("digital_files", None)
                gift_code = plan_data.pop("gift_code", False)
                groceries = plan_data.pop("grocery", None)
                tracked = plan_data.pop("tracked_stock", None)
                variant_id = new_id()
                plan_data.setdefault("sku", variant_id)
                plan = Plan(id=variant_id, product_id=product.id, sort_order=index, **plan_data)
                session.add(plan)
                await session.flush()
                session.add_all(VariantOption(plan_id=plan.id,axis=k,value=v) for k,v in (plan.options or {}).items())
                if plan.fulfillment == "physical":
                    if groceries and industry.enabled("grocery"):
                        await grocery.seed_fixture(session, plan, groceries)
                    else:
                        await seed_physical_stock(session, plan, stock, tracked)
                    continue
                if plan.fulfillment == "download":
                    if course and industry.enabled("courses"):
                        continue
                    if digital_files and industry.enabled("digital"):
                        await digital.seed_fixture(session, plan, {name: content.encode() for name, content in digital_files.items()})
                        continue
                    asset = DigitalAsset(
                        id=new_id(), filename="sample.txt",
                        encrypted_payload=vault.encrypt_item({"data": base64.b64encode(demo_text.encode()).decode()}),
                    )
                    session.add(asset)
                    plan.asset_id = asset.id
                    continue
                if plan.fulfillment == "license":
                    field = "gift_code" if gift_code and industry.enabled("digital") else "license_key"
                    await inventory.add_items(session, plan.id, [
                        {field: f"DEMO-{plan.sku}-{n}"} for n in range(1, 4)
                    ])
                    continue
                demo_items = [
                    {
                        "email": f"demo-{item['slug']}-{index + 1}-{n}@{store.id}.demo",
                        "password": f"DemoPass!{n}{index}",
                        "totp_secret": "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
                        "notes": "Demo access" if store.english else "اکانت نمایشی برای تست",
                    }
                    for n in range(1, 4)
                ]
                await inventory.add_items(session, plan.id, demo_items)
            if course and industry.enabled("courses"):
                await courses.seed_fixture(session, product, course)
            created += 1
        plans_by_sku = dict((await session.execute(select(Plan.sku, Plan.id).where(Plan.sku.is_not(None)))).all()) if pending_industry else {}
        for product, details in pending_industry:
            if not industry.enabled(details["industry"]):
                continue
            details["warranty"] = {plans_by_sku[sku]: value for sku, value in details.get("warranty", {}).items()}
            for link in details.get("relationships", []):
                link["plan_id"] = plans_by_sku[link.pop("sku")] if link.get("sku") else None
                link["target_plan_id"] = plans_by_sku[link.pop("target_sku")]
            data = industry.ProductDetails.model_validate(details)
            await industry.validate_links(session, product.id, data)
            session.add(IndustryProduct(product_id=product.id, industry=data.industry, settings=data.model_dump(mode="json")))
        await session.commit()
        await import_photos(session)
        posts = await seed_blog(session) if store.classic else 0
        await session.commit()
        await merchandising.invalidate()
        print(f"Seed complete: {created} product(s) created, {posts} blog post(s) created")


async def seed_physical_stock(session, plan, stock, tracked):
    from datetime import timedelta

    from app.services.industry import enabled, today

    if tracked and tracked.get("batch") and enabled("cosmetics"):
        await inventory.add_items(session, plan.id, ({} for _ in range(stock)), batch_code=tracked["batch"],
                                  expires_on=today() + timedelta(days=tracked["shelf_life_days"]))
    elif tracked and tracked.get("serial_prefix") and enabled("electronics"):
        await inventory.add_items(session, plan.id,
                                  ({"serial_number": f"{tracked['serial_prefix']}-{i + 1}"} for i in range(stock)),
                                  track_serials=True)
    else:
        await inventory.add_items(session, plan.id, ({} for _ in range(stock)))


def main() -> None:
    parser = argparse.ArgumentParser(prog="hoshcard")
    sub = parser.add_subparsers(dest="command", required=True)
    admin = sub.add_parser("create-admin")
    admin.add_argument("--email", required=True)
    sub.add_parser("seed")
    sub.add_parser("import-photos")
    preset = sub.add_parser("preset")
    preset.add_argument("name", nargs="?")
    preset.add_argument("--profile")
    onboard = sub.add_parser("onboard", help="Scaffold a new isolated merchant store and deployment config")
    onboard.add_argument("--config", help="Path to JSON onboarding config file")
    onboard.add_argument("--interactive", action="store_true", help="Prompt interactively for store settings")
    onboard.add_argument("--profile", help="New store profile ID")
    onboard.add_argument("--preset", default="retail", help="Industry preset key or 'retail'")
    onboard.add_argument("--name", help="Merchant public display name")
    onboard.add_argument("--domain", help="Production HTTPS domain (without protocol)")
    onboard.add_argument("--contact", help="Public support email")
    onboard.add_argument("--theme", default=None, help="Theme ID from stores/themes.json")
    onboard.add_argument("--accent", default=None, help="Hex accent color (#RRGGBB)")
    onboard.add_argument("--cod", action="store_true", help="Enable cash on delivery for physical goods")
    onboard.add_argument("--production-shipping", action="store_true", help="Mark shipping.json demo=false")
    onboard.add_argument("--storage", choices=("local", "s3"), default="local")
    onboard.add_argument("--no-deploy", action="store_true", help="Only create frontend/stores/<profile>")
    onboard.add_argument("--no-sample-catalog", action="store_true", help="Omit demo catalog.json")
    digital_assets = sub.add_parser("migrate-digital-assets")
    digital_assets.add_argument("--asset-id", default=None)
    digital_assets.add_argument("--limit", type=int, default=25, choices=range(1, 1001), metavar="1..1000")
    args = parser.parse_args()
    if args.command == "create-admin":
        password = getpass("Admin password: ")
        if password != getpass("Confirm password: "):
            raise SystemExit("Passwords do not match")
        asyncio.run(create_admin(args.email, password))
    elif args.command == "seed":
        asyncio.run(seed())
    elif args.command == "import-photos":
        asyncio.run(migrate_photos())
    elif args.command == "preset":
        from app.industry_presets import materialize, presets

        if not args.name:
            print("\n".join(presets()))
        elif not args.profile:
            parser.error("--profile is required when creating a starter")
        else:
            try:
                print(materialize(args.name, args.profile))
            except (ValueError, FileExistsError) as exc:
                parser.error(str(exc))
    elif args.command == "onboard":
        from pathlib import Path

        from app.onboarding import OnboardingConfig, interactive_config, scaffold_store

        try:
            if args.config:
                cfg = OnboardingConfig.model_validate_json(Path(args.config).read_text(encoding="utf-8"))
            elif args.interactive:
                cfg = interactive_config()
            else:
                if not all([args.profile, args.name, args.domain, args.contact]):
                    parser.error("--profile, --name, --domain and --contact are required (or use --config / --interactive)")
                cfg = OnboardingConfig(
                    profile=args.profile,
                    preset=args.preset,
                    name=args.name,
                    domain=args.domain,
                    contact=args.contact,
                    theme=args.theme,
                    accent=args.accent,
                    cod=args.cod,
                    production_shipping=args.production_shipping,
                    storage_backend=args.storage,
                    include_sample_catalog=not args.no_sample_catalog,
                )
            print(json.dumps(scaffold_store(cfg, write_deploy=not args.no_deploy), ensure_ascii=False, indent=2))
        except Exception as exc:
            parser.error(str(exc))
    elif args.command == "migrate-digital-assets":
        asyncio.run(migrate_digital_assets(args.asset_id, args.limit))


if __name__ == "__main__":
    sys.exit(main())
