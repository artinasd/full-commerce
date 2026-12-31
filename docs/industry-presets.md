# Industry presets

Each preset creates a Persian RTL starter for an isolated merchant. It uses the shared catalog, variant IDs, permissions, theme, cart, order history and rial checkout. The manifest supplies demo products, attribute templates and initial shipping rules. The same deployment can enable several compatible modules through `commerce.industries`.

## Set up a starter

1. From `backend`, run `python -m app.cli preset` to list the available keys. Run `python -m app.cli preset boutique --profile my-boutique` to generate a starter under `frontend/stores/my-boutique`. The command reserves a new profile directory and refuses to overwrite an existing profile.
2. Set `STORE_PROFILE=my-boutique` for the API, worker and Next.js build. Keep each merchant's PostgreSQL database, Redis, vault key, domain, credentials and private storage isolated. From `backend`, use `python -m alembic upgrade head` followed by `python -m alembic check`.
3. Use a disposable database for `python -m app.cli seed` or `scripts/preview.ps1 my-boutique`. Seed adds demo records and skips previously created products. Never seed the merchant's production database. Use the existing owner bootstrap and role controls. [Merchant administration](merchant-administration.md)
4. Review the generated name, logo, domain, contact, legal pages, theme, photos, demo shipping rules, price limits and stock. Replace sample product copy and configure the merchant's Zarinpal terminal. Activate COD only where the merchant can collect and reconcile it. [Checkout](checkout.md)

| Preset key | Starter and workflows |
| --- | --- |
| `handmade` | Ceramic mug with minimum production lead time, required glaze, option prices and a gift note. Use the craft template, material and measurement attributes, and the production queue. |
| `cosmetics` | Moisturizer and cleanser with ingredients, usage, warnings, skin type and concern filters, routine links, batch and shelf-life records. |
| `jewelry` | Silver necklaces by chain length with material, weight, text engraving and a paid engraving option. |
| `boutique` | Linen shirts with a measurement chart, fit notes, linked color galleries, size and color availability and peer-size exchange through returns. |
| `books` | A book series and a notebook, with author, publisher, ISBN, translator, edition, publication date, language, page count and format. The stationery category has its own attribute requirements. |
| `license-keys` | Sample license keys and gift codes with independent access terms. Inventory imports detect duplicates and delivery requires settled payment. |
| `digital-accounts` | Sample accounts on two terms with legacy credential, renewal and purchased-account OTP delivery. |
| `mobile-accessories` | Charger and cable with connector, power, device compatibility, serial tracking and warranty. |
| `furniture` | An upholstered bench with dimension variants, fabric and installation pricing, made-to-order production, volumetric and scheduled delivery, and merchant quotations. |
| `electronics` | Two desktops with CPU, RAM, storage and graphics specifications, comparison, warranty variants and serial inventory. |
| `downloads` | A two-file planning pack and a legacy encrypted sample for migration rehearsal. |
| `large-fashion` | A seasonal collection with size and color matrix and a variant-specific pants pairing. Uses a larger configurable cart limit. |
| `grocery` | Weight, volume and individual units with live lots, incremental ordering, local pickup and scheduled delivery. The buyer confirms the picked basket before paying. |
| `online-courses` | A photography course with sample chapters, free preview, lessons, assessment and certification. Upload private media for video and resource lessons. |

## Configure and operate

- **Fashion**. Use **محصولات** for variants, color swatches, per-variant galleries and collections. In **امکانات تخصصی**, map the size and color axes and add measurements and fit guidance. A related variant links directly to the target SKU. Exchange a received return through the existing equal-price rial exchange. Size changes that alter price use return, refund and a new order. [Merchant order operations](merchant-administration.md#orders-and-payments)
- **Beauty and electronics inventory**. Record a batch with ISO expiry or one serial per stock unit in **امکانات تخصصی**. The store timezone controls the last sellable date. Sale allocation uses earliest expiry first. An expired available unit stays visible in staff records for disposal. Existing units may lack a batch or serial. Review those units before switching to traceable stock. Warranty in the receipt uses the purchased variant's terms and the recorded delivery date.
- **Books, accessories and electronics discovery**. Start from category attribute templates and configure which fields are searchable, filterable and comparable. Use variant options for differences that affect SKU, stock or price. Use public comparison for up to four products. Store curated device, accessory or series relationships by target variant.
- **Custom orders**. Use **امکانات تخصصی** to set bounded text or choice fields with required flags, instructions and integer-rial surcharges. The checkout verifies the selection and snapshots it with prices. A cart supports one configuration per variant. To replace it, remove that variant and add it again. A made-to-order variant's inventory represents production capacity. Staff move queued units through production and readiness before shipping. The existing private order note is separate from product customizations.
- **Furniture delivery**. Use the shared shipping rule editor for zone, minimums, weight, dimensions and scheduled cutoff and capacity rules. Installation is a priced product option. An optional quote-required product sends the buyer to **استعلام‌های ارسال**. Order staff set a method, freight in rials and validity. The buyer confirms the final shared cart amount. The quote is limited to one variant and quantity. It locks the buyer and delivery location and is bound to the resulting order. After cancellation the buyer can request another quote. Add optional product choices to the normal saved cart before opening the quoted checkout.
- **Professional digital goods**. Configure the private local or S3-compatible backend and staging volume, then upload and publish files to a download variant. Use the customer's dashboard for access and the merchant report for download starts. Run legacy migration with the existing vault key, and retain the original database and files until restore is proven. [Digital operations](digital-goods.md)
- **Grocery**. Configure unit, bounds, increment and dated lots per variant. Staff confirm picked quantities and permitted substitutions. The buyer reviews the final items and amount before the existing Zarinpal or eligible COD workflow. Existing shipping rules establish area, slot, capacity, cutoff and minimum. [Grocery operations](grocery.md)
- **Courses**. Link a published course to a product's download variants, manage instructor details and lessons, and authorize private media. Enrollment follows verified payment. Refunds invalidate access derived from that purchase. Review hosting and content protection limitations before promising a video service level. [Course operations](courses.md)

## Activation and compatibility

Profile changes require matching API and frontend builds. Existing profiles omit `commerce.industries` and load with the original optional tools hidden. Preserve module configuration and storage for customers with protected purchases. Disabling courses or professional downloads removes authoring and sales surfaces. Existing entitlement routes apply ownership, time limits and refund checks. Complete open production and grocery work before removing the corresponding merchant tools.

Custom templates and stock do not require a separate application. They use the deployment's existing IDs and checkout. Individual policy reviews are still needed for supplier warranty terms, refunds, product warnings, delivery areas, staff permissions and storage credentials. Demo providers and fixture data are local simulations. [Verification record](ecommerce-progress.md#phase-5-implementation)

## Reproduce the checks

Run `python -m pytest -q tests/test_phase5_presets.py` from `backend` for all fourteen disposable setup and checkout cases. The specialist tests cover the storage, grocery and course lifecycle. For Chrome, run the matching Playwright spec from `frontend` against a running disposable preview, with `E2E_DEMO=1`, `PLAYWRIGHT_BASE_URL`, `PLAYWRIGHT_CHANNEL=chrome` and the test admin credentials. Furniture uses `E2E_INDUSTRY=furniture`, grocery uses `E2E_GROCERY=1` and digital uses `E2E_DIGITAL=1`. The course spec detects the enabled profile.
