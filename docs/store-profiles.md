# Phase 3 · Reusing the shop

Select one profile per deployment with `STORE_PROFILE`. Set `theme` in that profile's `store.json` to choose the default layout. A store with storefront authoring can publish a bundled appearance in the merchant panel. Adding a custom design or changing the deployment default requires a matching web build and API and worker restart. See [theme development and handoff](theme-development.md).

| Preview profile | Theme | Example | Preview |
|---|---|---|---|
| [retail](../frontend/stores/retail) | `hooshcard` | Persian retail starter with nested categories, product specifications, color, size, electronics, cosmetics and downloads | [Local setup](ecommerce-architecture.md) |
| [mehr](../frontend/stores/mehr) | `mehr` | Persian editorial store with custom display typography, campaign photography and a mixed physical and digital catalog | [Theme guide](theme-development.md) |
| [ava](../frontend/stores/ava) | `hooshcard` | Persian audio shop using the HooshCard glass header, split hero and interactive product showcase | [Desktop](themes/ava.jpg) · [Mobile](themes/ava-mobile.jpg) |
| [clothing](../frontend/stores/clothing) | `clothing` | Persian clothing collection with portrait photography and size choices | [Desktop](themes/clothing.jpg) · [Mobile](themes/clothing-mobile.jpg) |
| [gadgets](../frontend/stores/gadgets) | `gadgets` | English electronics shop with featured devices, hardware and digital passes | [Desktop](themes/gadgets.jpg) · [Mobile](themes/gadgets-mobile.jpg) |
| [hooshcard](../frontend/stores/hooshcard) | `hooshcard` | Original Persian AI-account site with specialized navigation, support and comparison pages | Original shop |

Start from **retail** for a Persian shop with a structured catalog, **mehr** for a branded editorial starting point or **ava** to reuse the glass design with another brand. The original `hooshcard` profile ID selects the dedicated AI application. The other profiles share retail routes, checkout and admin. Set the locale and direction together and supply matching translations for product names and merchant copy. See the [commerce settings and data model](ecommerce-architecture.md) and [verification record](ecommerce-progress.md).

With dependencies installed, stop any previous dev servers, open PowerShell at the repo root and run one command. Replace `ava` with `retail`, `mehr`, `clothing`, `gadgets` or `hooshcard` to try the other demos.

```powershell
.\scripts\preview.ps1 ava
```

Open [the preview](http://127.0.0.1:3000). Press Ctrl+C before changing profiles. The launcher migrates and seeds a separate `backend/preview-<profile>.db` and uses local demo payments. Use a fresh private browser session when switching stores. The old Fieldnote example has been retired. Its SQLite file stays separate from these previews.

**Keep each merchant’s data separate.** A profile selects branding and behavior. It does not partition or migrate customer data. Use a separate database, Redis instance, domain, secrets, vault key, Compose project and backup destination for every merchant. Never point a different brand at the same database. Keep the existing vault key for an existing shop.

## Try the second shop locally

Use a fresh development checkout with Python 3.12 and Node 24. Keep production credentials and live payment settings out of these shells. From the repository root, start the API in PowerShell.

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -c constraints.txt -e ".[dev]"
$env:ENVIRONMENT = "development"
$env:STORE_PROFILE = "gadgets"
$env:DATABASE_URL = "sqlite+aiosqlite:///./gadgets-demo.db"
$env:API_URL = "http://127.0.0.1:8000"
$env:FRONTEND_URL = "http://127.0.0.1:3000"
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m app.cli seed
.\.venv\Scripts\python.exe -m app.cli create-admin --email operator@example.com
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open a second terminal at the repository root.

```powershell
Set-Location frontend
$env:STORE_PROFILE = "gadgets"
$env:API_INTERNAL_URL = "http://127.0.0.1:8000"
$env:FRONTEND_URL = "http://127.0.0.1:3000"
npm ci
npm run dev
```

Open [the local shop](http://127.0.0.1:3000). Create a buyer account, choose Sound School, select a season pass and check the simulated 24.00 USDT receipt. Sign in as the operator for `/admin`. The mail controls appear when SMTP is configured. To try the original shop, use `hooshcard` in both terminals and a separate empty database before migration and seeding. Use a separate browser profile or clear the demo site’s cookies between shops.

## Create a profile

1. Copy [frontend/stores/ava](../frontend/stores/ava) or another retail profile to `frontend/stores/<id>`. Use 1–48 lowercase letters, digits or hyphens, beginning with a letter or digit. Choose `hooshcard`, `clothing` or `gadgets` as the theme.
2. Edit `store.json`. All fields are public, including via `GET /api/store`. Keep credentials and integration secrets in the environment. Replace the shop name, headline, description, support address, policies and canonical HTTPS origin. Use a real domain in production. Review policy wording for the actual shop.
3. Put a local SVG, PNG or WebP logo in [frontend/public/stores](../frontend/public/stores) and set `logo` to its root-relative URL. Choose a six-digit dark accent and a light background with readable contrast. Use `en-US` with `ltr` or `fa-IR` with `rtl`. Set an IANA time zone.
4. Choose providers, currency and features below. For physical products, configure [shipping.json](phase-5.md) and restart the API and worker. The two example files are disabled in production. Replace or omit `catalog.json`. It only supplies sample products to the development seed command. Seeding skips existing slugs and is disabled in production.
5. Set the same ID for the API process and **before** running the web build. Rebuild the web app and restart the API after changing a profile. The API reads the profiles from the source checkout or `STORE_DIRECTORY` pointing to the parent of the profile directories. Compose mounts the directory read-only at `/stores`. Supply this mount and variable yourself for a standalone API image.
6. In Compose, set `STORE_PROFILE`, `DOMAIN`, `FRONTEND_URL`, `API_URL`, `CORS_ORIGINS` and `PAYMENT_CALLBACK_BASE` in the merchant’s environment. Match the public origin to `store.json`. Compose passes the public domain to the web build. Follow the [deployment and restore guide](deployment.md) for keys, SMTP, migrations, backup and startup. Leave the Telegram profile and credentials off for generic stores.
7. Create the operator with `docker compose exec api python -m app.cli create-admin --email <operator-email>`. In the generic admin, create a hidden product, add a priced plan, load inventory or a private file, then publish. Check the catalog, customer messages, printed invoice and order search before opening sales.

## Product photography

In retail stores, open a product in `/admin`, select **Add photos**, enter descriptions, choose the cover or adjust the order, then **Save photos**. The first photo is the cover. Remove a photo and save to delete it. Refresh the storefront to see changes. Draft previews require admin access. Upload up to 10 still JPEG, PNG, WebP or AVIF photos per product, 32 megapixels and 8 MiB each, in batches of up to 9 MiB. The database backup includes optimized WebP copies up to 1600 px and 480 px. Keep originals separately.

For existing shops, deploy the updated web and API together. Compose migrates and imports existing `photos.json` entries at API startup. For a standalone upgrade run `python -m alembic upgrade head` followed by `python -m app.cli import-photos` from the backend with the correct profile. Set `STORE_PHOTOS_DIRECTORY` to the mounted `frontend/public/stores` directory in standalone containers. Development seeding also imports photos. Import skips previously edited galleries, even empty ones. Legacy files under public remain accessible by their original URLs. Use the editor for private drafts.

Demo photo sources on Unsplash include [0.jpg](https://images.unsplash.com/photo-1546435770-a3e426bf472b), [1.jpg](https://images.unsplash.com/photo-1505740420928-5e560c06d30e), [3.jpg](https://images.unsplash.com/photo-1583394838336-acd977736f90), [4.jpg](https://images.unsplash.com/photo-1606220945770-b5b6c2c55bf1), [5.jpg](https://images.unsplash.com/photo-1545454675-3531b543be5d), [7.jpg](https://images.unsplash.com/photo-1516035069371-29a1b244cc32), [8.jpg](https://images.unsplash.com/photo-1539109136881-3be0616acf4b), [12.jpg](https://images.unsplash.com/photo-1539533018447-63fcce2678e3), [14.jpg](https://images.unsplash.com/photo-1520975954732-35dd22299614), [20.jpg](https://images.unsplash.com/photo-1543087903-1ac2ec7aa8c5), [23.jpg](https://images.unsplash.com/photo-1511379938547-c1f69419868d).

## Supported settings

- `currency` accepts `TOMAN`, `IRR` or `USDT`. Toman is a display conversion of ten rials per toman. The wallet and bank gateway settle in IRR. USDT checkout quotes use hundredths of a token. All plans still require a positive integer IRR base. Set an explicit USDT price to offer crypto. The profile does not perform currency conversion for settlement.
- `providers` is an allowlist. IRR and toman shops need `rial` or `wallet`. Wallet top-ups require the rial gateway. A USDT shop requires exactly `["crypto"]`. Live checkout also needs the configured gateway or verified relay described in [checkout](checkout.md). The demo does not confirm real transfers.
- `features` accepts any subset of `blog`, `reviews`, `stockAlerts`, `promotions`, `referrals`, `renewals` and `otp`. Referrals require the wallet. OTP requires compatible inventory. The generic shop uses email accounts, manual renewal and contact by email. AI-specific pages, Telegram, mobile login and installment demos stay with the original theme.
- All profiles share the [merchant workspace](merchant-administration.md) at `/admin`. The Persian administration shell includes permission-aware catalog, fulfillment, customers, reports, staff and settings. The English profile keeps the English catalog and fulfillment controls. Profile features still determine the available product types and specialized tools.

## Verification and limits

The [CI workflow](../.github/workflows/ci.yml) builds all five profiles against separate disposable service stacks. [Backend tests](../backend/tests/test_store_profiles.py) check invalid settings, provider restrictions, disabled modules, recovery mail and mismatched builds. [Gadgets browser tests](../frontend/e2e/profile.spec.ts) cover the mobile catalog, metadata, signup, simulated purchase, renewal, invoice, recovery and operator publication. Write tests require the isolated demo stack and local mail sink.

[Phase 4](phase-4.md) adds carts, SKU variants, protected downloads, license keys and per-unit refunds. [Phase 5](phase-5.md) adds physical goods, delivery, returns and guest checkout. Additional settlement currencies and shared-database multitenancy require further work. Complete the [staging checks](phase-2.md#staging-checks-before-launch) for the merchant before accepting live orders.
