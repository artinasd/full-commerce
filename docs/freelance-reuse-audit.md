# Freelance store reuse audit

> **Historical baseline before the commerce engine upgrade.** The catalog, selector, price, quantity and admin limitations below describe the earlier build. Use [the current architecture](ecommerce-architecture.md), [verification and limits](ecommerce-progress.md) and [checkout rules](checkout.md) for new estimates.

## What to bid on

Use this as a shared codebase for independently deployed, single-merchant Iranian shops. Start with a new profile copied from [Ava](../frontend/stores/ava/store.json) or [Clothing](../frontend/stores/clothing/store.json). Sell the workflows you can demonstrate with the client's products. Keep the original HooshCard ID for the specialized account store.

| Brief | Recommendation | What changes the quote |
|---|---|---|
| Boutique selling scarves, accessories, crafts or packaged goods | Good fit | Simple SKU choices, flat shipping by zone, manual dispatch and email-based guest access work today. |
| Clothing with sizes and colors | Good with a sample product | A variant can be named “Black / M” with its own price and stock. Independent selectors, color-specific galleries, size charts and filters require development. |
| Pre-issued license keys, vouchers or small private files | Good fit within limits | Customers sign in. The merchant supplies the keys. Automatic key generation, issuer revocation, streaming and large downloads are separate projects. |
| Physical product plus downloadable instructions | Good with sign-in | A mixed cart delivers digital lines on payment and moves physical lines to processing. Guest checkout is physical only. |
| Electronics catalog or established retailer migrating an existing store | Discovery first | Test the largest basket, a real import, category structure, search speed, redirects, warranty workflow and stock synchronization. |
| Wholesale, grocery by weight, multi-warehouse inventory, marketplace or course platform | Major custom scope | Quantity rules, units, price tiers, inventory locations, seller payouts or learning progress change the data model and workflows. |

## Where reuse pays off

| Area | Already available | Work to quote separately |
|---|---|---|
| Brand and layout | Three theme choices, Persian RTL, logo, accent, background, headline, contact and policy text. A profile change requires a web rebuild and coordinated API restart. | Bespoke layouts, editable homepage sections, banners, campaign pages and a merchant theme editor. [Profile settings](store-profiles.md) and [build rules](../frontend/next.config.ts) |
| Catalog | Product photos, descriptions, SKU variants, prices, per-unit inventory, search, price sorting, availability filter and optional reviews and stock alerts. | Product category tree, structured attributes, faceted search, catalog pagination and bulk product import. The [API](../backend/app/api/catalog.py) returns the full active catalog and the [browser](../frontend/src/components/store/Collection.tsx) filters it. Benchmark actual client data before promising scale. |
| Operator tools | Create and publish products, edit variants, manage photos, add inventory, search orders, issue HTML invoices, enter tracking and process returns. | The [retail admin](../frontend/src/components/store/StoreForms.tsx) lacks an existing-product text editor, routine stock decreases, a bulk catalog editor and review moderation. Some operations have [admin APIs](../backend/app/api/admin.py). The CSV/JSON inventory importer takes accounts or keys for one variant. Production seeding is disabled. |
| Customer access | Email login and recovery, account history, physical guest checkout, emailed order access. | SMS login is restricted to the classic profile in [both profile validation and routing](../backend/app/core/store.py). The retail OTP feature is for delivered accounts. Phone-only checkout and SMS order messages require work. Shipping requires a contact email. |
| Cart and payments | Server quotes, reservation expiry, duplicate-request protection, Zarinpal request and verification, optional wallet, per-unit order records. | Cart coupons, automatic bank refunds, cash on delivery, split payments and automated reconciliation. Promo codes apply to direct account checkout. The cart lives in browser storage. [Cart implementation](../backend/app/services/cart.py) and [checkout operations](checkout.md) |
| Shipping and returns | One destination, flat zone fee, physical item tax percentage, return window, manual tracking and per-unit decisions. | Carrier quotes, shipment labels, tracking sync, address validation, weight or value rules, free-shipping thresholds, automated exchanges and partial monetary refunds within one unit. [Shipping rules](phase-5.md) |
| Digital delivery | Protected versioned files, account credentials and license keys. | Larger assets need storage and access changes. Validate and deduplicate incoming keys. Refunding portal access cannot invalidate a copied key at the issuer. [Delivery rules](phase-4.md) and [inventory handling](../backend/app/services/inventory.py) |

## Limits worth checking during the sales call

- **20 units per cart**, across all SKUs. The [cart total](../backend/app/services/cart.py) including freight and tax cannot exceed **2,147,483,647 IRR** (about **214.7 million toman**). Two items priced at 110 million toman each exceed the limit. Raising it requires reviewing database integer columns, validators, reporting, wallet and checkout together.
- **2 MiB per protected download**, one copy of each download variant per cart, with time-limited access. [Upload validation](../backend/app/api/cart.py) also restricts filenames to a Latin-letter or digit start and a limited ASCII character set. Ask for the largest real file.
- **One inventory record per physical unit** and one order line per purchased unit. This supports individual returns. A business selling thousands of interchangeable units needs a realistic test of operator effort and database performance.
- **One deployment per merchant.** A profile does not partition data. Keep databases, Redis, domains, secrets, vault keys and backups separate. Budget hosting, updates, restore tests and support per client. Keep shared fixes in one codebase and isolate client-specific changes in profiles or theme components.

## Before accepting live orders

1. Configure the merchant's domain, catalog and public copy. Verify a real product, price, stock count, photos, email, invoice and mobile layout. The [demo shipping rules](../frontend/stores/clothing/shipping.json) disable physical products in production. Replace the sample rates and policies before setting `demo` to false.
2. Set the merchant ID, disable sandbox for live payments and configure the public HTTPS callback. Consider `["rial"]` for stores requiring only Zarinpal. A profile that also allows wallet can start without the merchant ID and offer only wallet. Check an actual cart quote for `rial` and inspect the [deep health check](../backend/app/main.py). Readiness alone checks the database and cache.
3. With the merchant's approval, verify a small purchase on the deployed domain. Match the displayed toman amount to the charged rials and saved reference. Test cancellation, duplicate callbacks, expired reservations, missing browser returns and a refund. Assign someone to reconcile missing confirmations and `payment_review`. For Zarinpal refunds, return funds externally and record a unique confirmed reference per refunded unit in the shop.
4. Run PostgreSQL and Redis contention checks, confirm email delivery, and restore an encrypted backup into an isolated environment with the correct vault key. The [CI restore assertion](../.github/workflows/ci.yml#L144) expects `b8c9d0e1f2a3` while the [photo migration](../backend/alembic/versions/c9d0e1f2a3b4_photos.py) advances the database to `c9d0e1f2a3b4`. Compare the restored revision with the backed-up database revision. This discrepancy alone says nothing about archive integrity.
5. Have the operator independently add a product, correct a mistake, fulfill a multi-item order, find a guest order by ID and record a return. Include any missing daily operations in the quote before handoff.

## Evidence from this audit

- All 120 backend tests passed with SQLite. Ruff and the frontend TypeScript check passed. A fresh SQLite database migrated through the photo revision, passed Alembic's schema check and loaded the clothing demo.
- An isolated production build of the clothing storefront passed. The [mobile browser test](../frontend/e2e/themes.spec.ts) in Chrome verified Persian RTL layout, search, size choice, cart and guest checkout with simulated payment.
- A separate offline API check ran the Zarinpal request and verification code with simulated HTTP replies. Two coats plus shipping totaled 69,400,000 IRR. A negative callback left payment pending. Two success callbacks resulted in one verification and a two-unit order in processing.
- The default clothing shipping configuration returned no active production rules. Without a merchant ID, its production quote offered only the wallet. These are configuration checks, not a live payment test.
- Live Zarinpal, real email delivery, PostgreSQL and Redis under load, the container restore workflow and the merchant's actual catalog remain unverified. No application behavior was changed.

## Questions to use before a fixed-price bid

1. Can you send five representative products, including your most complicated variant, a stock spreadsheet and the largest file you sell?
2. How many SKUs do you have, what is the biggest expected basket by quantity and value, and where is stock maintained?
3. Do customers need mobile OTP, checkout without email, coupon codes or an existing customer account migration?
4. How do you calculate shipping, issue tracking codes, handle exchanges and approve refunds?
5. Which tasks must your staff complete without developer help? Which reports, roles, invoice fields and integrations are essential?
6. Who provides the domain, merchant account, photos, product copy and email service? Who will operate backups, updates and customer support after launch?

### Example proposal scope

> I will adapt a Persian mobile storefront to your branding, configure the agreed catalog and SKU options, connect your Zarinpal account, and set up flat shipping rates by destination. Your staff will be able to publish products, add stock, enter tracking numbers and manage returns. We will verify a complete purchase and return together before handoff. The quote will specify the product count, data entry, revisions, training and post-launch support. SMS login, automated carrier services, accounting sync and custom discount rules are separate options.
