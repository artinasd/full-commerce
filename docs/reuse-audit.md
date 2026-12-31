# HooshCard commerce reuse audit

> **Historical baseline.** Checkout fixes, Phase 2 stability work, [Phase 3 store profiles](store-profiles.md), [Phase 4 carts and digital delivery](phase-4.md) and [Phase 5 shipping and returns](phase-5.md) followed this audit. See [the stability report](phase-2.md) and [deployment guide](deployment.md). See [checkout rollout and current behavior](checkout.md). The nine original audit checks now run in the default suite and pass. The findings below describe the pre-fix snapshot.

Reviewed 28 December 2026 • FastAPI, Next.js, Telegram bot, workers, migrations, deployment, tests and operator workflows

**Release decision — hold live checkout.** A seeded purchase works, but the code can deliver released inventory, lose a wallet credit and charge a different amount from the one a customer saw. Fix these before copying the checkout into another shop. Even a shop selling the same kind of subscription needs those fixes.

**Recommended target — one maintained codebase, one deployment and database per merchant.** This assumes the goal is to launch independent shops. Merchant accounts sharing an application and database would be a different project. The current schema, roles, cache keys, jobs and reporting have no merchant boundary.

[Release blockers](#release-blockers) · [Customer and operator defects](#p1--customer-and-operator-defects) · [Deployment](#p1--deployment-data-and-operations) · [Storefront and scale](#storefront-administration-and-scale) · [Reuse gaps](#what-blocks-reuse-across-different-kinds-of-shop) · [Migration plan](#suggested-migration-sequence) · [Checks](#reproduce-the-local-checks)

## What is worth keeping

The public catalog batches inventory counts and ratings. The API has ownership checks, a separate admin dependency, a conditional wallet debit, expiring reservations, migrations, a notification queue and useful service tests. The storefront has reusable form components, RTL support, accessible labels in many places, reviews, editorial pages and admin tools. Preserve those assets. Move account credentials, OTP, warranty, renewal and AI-specific merchandising behind an optional product type.

## Evidence and limits

Checks ran in isolated copies of the supplied working tree on Windows with Python 3.12.2, Node 26.1.0 and npm 11.13.0. The snapshot had no Git metadata. Paths below are relative to the project root. **Reproduced** means a local test, build or browser observation. **Reviewed** means the finding follows from the named code paths. Future capabilities and proposed policies are identified separately.

| Check | Result |
|---|---|
| Backend install, Ruff and standard pytest suite | Passed. 60 tests, three warnings about short demo OTP secrets. Fixtures use in-memory SQLite and create tables from models. |
| Clean SQLite database | All eight Alembic revisions reached head, Alembic check reported no drift, and the CLI seed loaded four products. |
| Frontend | Clean npm install, TypeScript and production build passed. The built standalone web app ran against the seeded API with a manual rate and mock payments. |
| Supplied browser tests | Clean install could not find Playwright. With `@playwright/test@1.66.1` added only in the temporary copy and the installed Chrome channel selected, **one passed and two failed**. Home title was `محصولات`. Login starts on mobile while the test expects email. The multipage status test passed. |
| Additional Chrome checks | Email registration → product → mock rial payment → delivered order passed. Confirmed missing recovery pages, localhost metadata, blocked keyboard movement and duplicate checkout submissions. Checked key public routes at 360 CSS pixels. |
| Bot install and import | Fresh install resolved aiogram 3.34.0 and Pydantic 2.14.4. Importing `app.main` failed inside aiogram with `TypeError: unhashable type: 'FailFast'`. An isolated comparison with aiogram 3.22.0 and Pydantic 2.11.10 imported successfully. Validate a supported combination on the deployment image before locking versions. |
| Additional acceptance checks | **Nine failed as documented below**. They exercise unresolved behavior separately from the standard suite. |

Docker was unavailable. PostgreSQL row locking, Redis coordination, container builds, production proxies, real providers, email/SMS delivery, Telegram, LLM integrations, restore drills and load behavior remain unverified. No live payments, customer data or external messages were used. This is a functional and architecture review, with limited accessibility checks. It does not certify security, accessibility or regulatory compliance.

## Release blockers

P0 means fix before accepting money through the affected path. Disable an optional path until its acceptance checks pass. P1 means address before reusing the shop in production. P2 covers scaling and polish.

### P0.1 — Payment confirmation can deliver an expired or cancelled allocation

**Reproduced.** Expire a reservation, run cleanup, then record a delayed settlement. The order becomes delivered and the inventory row has no owning order. The old order retains its inventory ID. If the item has since gone to another buyer, the service can deliver the same credentials twice. Cancellation and expiry also lack a common lock with settlement.

- Evidence in `backend/app/services/orders.py:159–215,285–355` and `backend/app/services/inventory.py:44–67`.
- Lock payment, order and allocation in a consistent order. Record the financial event separately. Deliver only an allocation still owned by that order, or atomically obtain a new one. Otherwise create a paid exception for staff to resolve or refund.
- Verify late success after cancellation, expiry, reassignment and missing stock. Race cleanup against settlement on PostgreSQL. At most one buyer may receive an item.

### P0.2 — Provider confirmation and retry handling are incomplete

**Reviewed.** The installment verifier accepts a status string when configured and returns success for mock payloads. It never requests provider confirmation. Callback lookups use authority alone. Both failed callback paths can overwrite a paid status. The crypto webhook checks a shared secret, but amount and currency are optional, the handler does not restrict the gateway, and transaction uniqueness relies on scanning previously paid rows. The separate chain verification helpers are unused.

- Evidence in `backend/app/api/payments.py:65–159`, `backend/app/services/payments.py:78–163`, `backend/app/services/crypto_verify.py` and `backend/app/models/models.py:146–163`.
- Disable unfinished methods. Implement each provider's settlement contract, including merchant, gateway, reference, amount and currency. Require authoritative confirmation before financial effects. Store provider event IDs and settlement references with database uniqueness. Keep transient verification failures retryable.
- Verify duplicate, delayed, unsuccessful and out-of-order events. A settled payment stays settled. A replay must never cause another wallet credit, delivery, referral reward or renewal.

### P0.3 — Wallet balance and checkout requests lack exactly-once effects

**Reproduced.** Two sessions read 10,000,000 IRR. Credits of 100 and 200 leave 10,000,200 instead of 10,000,300. Credit uses a stale object value, while debit uses a conditional database update. The ledger lacks a unique posting key. A repeat top-up settlement is especially consequential.

**Reproduced in Chrome.** With the order response held for three seconds, two clicks started two POSTs. The shared button sets `disabled` and then spreads props, so an explicit false overwrites the loading guard. Each order request can reserve another item or debit the wallet again.

- Evidence in `backend/app/services/wallet.py:13–51`, `backend/app/services/orders.py:32–177`, `backend/app/models/models.py:166–176`, `frontend/src/components/ui/Button.tsx:46–55` and `frontend/src/components/products/PlanPicker.tsx:155–194,396`.
- Make credit atomic and enforce one ledger posting per business event. Require a customer-scoped checkout idempotency key and return the original result for a retry of the same request. Fix prop order and block repeated submits across order, top-up and renewal controls.
- Verify simultaneous purchases, stale reads, double-clicks and network retries. Reconcile balances against ledger totals.

### P0.4 — The price shown can differ from the amount requested

**Reproduced.** A 10% promo on the 690,000 IRR / 12.90 USDT fixture records 621,000 IRR but requests the full 12.90 USDT. The UI shows a rate-derived USDT equivalent, while settlement uses the separate plan price. A blank admin USDT field becomes zero. The plan schema also accepts negative prices and nonpositive durations. Wallet checkout skips the debit for a nonpositive total.

- Evidence in `backend/app/services/orders.py:55–135`, `backend/app/schemas/schemas.py:295–304`, `frontend/src/components/admin/ProductsManager.tsx:172–184`, `frontend/src/components/products/PlanPicker.tsx:69–77,373–391` and `frontend/src/lib/format.ts`.
- Return one server quote including currency, unit, discount, expiry and exact payable amount. Validate the selected provider and plan against it. Either apply the discount to crypto or state the exclusion before checkout. Distinguish an intentional free offer from missing pricing. Validate positive duration where applicable.
- Verify displayed total, confirmation, provider request, invoice and reporting for every enabled method. Include rounding, zero, extreme values and a changed price during checkout.

### P0.5 — Production can offer mock or unusable payment paths

**Reproduced.** A crypto wallet top-up creates an IRR payment even with a TRC20 address configured. The gateway falls back to a mock URL. **Reviewed.** The production mock endpoint refuses it. Crypto orders always use USDT despite TON being advertised. Missing rial or installment credentials also produce mock links. The template selects production with sandbox enabled, and the UI hardcodes methods, thresholds and four installments.

- Evidence in `.env.example`, `backend/app/core/config.py:44–62`, `backend/app/api/payments.py:50–58,162–184`, `backend/app/services/payments.py:40–49,101–120,171–204` and `frontend/src/components/products/PlanPicker.tsx:13–22,305–350`.
- Return enabled methods and limits from the backend per quote. Reject unavailable methods before reserving inventory. Separate wallet credit currency from the amount to collect. Reject mock production configuration at startup for enabled services.
- Verify each method independently, including a shop with only one method. A production customer must never receive a mock link.

## P1 — Customer and operator defects

The following are code-review findings unless marked **reproduced**. Each row gives the symptom, implementation evidence and a concrete acceptance target.

| Area | Finding and evidence | Required behavior |
|---|---|---|
| Terms of sale | **Reproduced.** Changing a plan from 30 days to one during checkout gives the buyer one day. Order detail and invoices also read current plan and product names. See `backend/app/services/orders.py:186–209` and `backend/app/api/orders.py:31–58,149–183`. | Freeze the purchased name, SKU, term, quantities, prices, discounts and currency on order lines. Historical receipts must survive catalog edits. |
| Unpublishing | **Reproduced.** An active plan on an inactive parent can start a purchase. The admin screen loads the public catalog so hidden products and inactive plans disappear from the editor. See `frontend/src/app/admin/page.tsx:15`, `backend/app/api/catalog.py:17–39`, `backend/app/services/catalog.py:14–29` and `backend/app/services/orders.py:42`. | Provide an authenticated all-status listing and enforce parent and plan eligibility before reservation. Test disable → refresh → re-enable. Define a separate renewal policy. |
| Discounts | **Reproduced.** Cancelling an unpaid order leaves a one-use code spent. Expiry has the same missing release. Validation and increment are separate. A personal welcome code has no associated buyer. See `backend/app/services/promos.py:23–83` and `backend/app/services/orders.py:90–91,285–333`. | Atomically reserve a use, finalize once on settlement and release on cancellation or timeout. Bind personal offers to their owner. Test two customers contending for the last use. |
| Renewals | **Reproduced.** One renewed allocation can generate two reminders. Both the original and the renewal are delivered orders with the same expiry. Pending renewals are excluded from cleanup. Wallet eligibility uses the original discounted price even though renewal bills the current plan. See `backend/app/services/orders.py:190–200,306–333,359–433` and `frontend/src/components/orders/OrderActions.tsx:90–116`. | Keep one subscription with billing periods and an effective allocation. Give each period one renewal, reminder and expiry. Display the current renewal quote and expire abandoned payment attempts. |
| Buyer notifications | **Reproduced.** Turning on the Telegram live feed queues two feed messages and omits the ordinary buyer receipt. Mobile-only buyers have no email or Telegram destination. One successful channel also marks the whole notification sent. See `backend/app/services/orders.py:217–269` and `backend/app/services/notifications.py:307–363`. | Separate buyer, feed and admin events. Track delivery per destination. Add an inbox or an appropriate opted-in channel for mobile users. Verify retries do not duplicate successful sends. |
| Account recovery | **Reproduced.** Both `/reset-password` and `/verify-email` returned 404. The API composes those links. Login already exposes forgot password. See `backend/app/api/auth.py:306–432`, `frontend/src/components/auth/AuthForm.tsx:86–111` and `frontend/src/lib/api.ts:141–153`. | Implement both pages and test complete, expired and reused links. Surface mail delivery configuration failures to operators. |
| Mobile login | Mobile is selected first. SMS defaults to mock, missing configuration falls through to logging the code and returning success, and production omits the development code. The example environment lacks SMS settings. See `backend/app/services/sms.py:33–74`, `backend/app/api/auth.py:180–213`, `backend/app/core/config.py:38–42` and `AuthForm.tsx:48`. | Offer only configured channels. Refuse unavailable providers without logging codes. Include the provider settings in setup and test delivery failures. |
| Session lifetime | Login, registration and mobile routes store refresh cookies but no browser path uses them to refresh. Telegram stores the access cookie for 30 days despite the default 60-minute access token. See `frontend/src/app/api/auth/`, `frontend/src/lib/auth.ts` and `backend/app/api/auth.py:259–282`. | Centralize session handling, rotate once per expiry, coordinate concurrent requests and restore the original checkout URL. Test after 61 minutes and after logout. |
| Shared rate limits | Next forwards content type and bearer credentials while the backend counts by `request.client.host`. Behind the web proxy unrelated shoppers can share a registration, SMS or recovery budget. See `frontend/src/app/api/[...path]/route.ts:7–23`, `frontend/src/app/api/auth/register/route.ts:10–15` and `backend/app/api/auth.py:134–140,191–198,312–318`. | Establish client identity at the trusted edge and preserve it across the internal hop. Verify with two unrelated clients in the deployed stack. |
| Referral attribution | `backend/app/services/referral.py` creates `/?ref=…`. Home reads only `q`. Only the login page hands `ref` to registration. The copy-link UI therefore sends visitors down a path that loses attribution. | Link directly to registration or preserve attribution through browsing. Verify a referred signup followed by one qualifying purchase gets exactly one reward. Define how free and refunded orders affect qualification. |
| Payment status UI | The crypto screen treats every non-paid state as waiting, continues polling and still shows transfer instructions. The timer assumes 15 minutes instead of reading a server deadline. See `frontend/src/app/pay/crypto/[paymentId]/page.tsx:34–58,80–110` and `frontend/src/components/orders/ReservationTimer.tsx:8–17`. | Expose an authoritative deadline and terminal states. Stop polling and remove payment instructions on expiry or failure. Provide recovery or a new quote. |
| Outage behavior | `frontend/src/lib/api.ts:48–65` maps every upstream error and 2.5-second timeout to null. Wallet shows zero, orders and products show empty lists, details can return 404, and auth can redirect. The rates client alone allows eight seconds per request. | Distinguish unauthenticated, missing, empty, stale and temporarily unavailable. Test each page with a delayed API and a 5xx. Never display a fabricated balance. |
| Moderation and restock | Editing a hidden review resets it to published. Bulk inventory import skips the alert handling present in normal additions. See `backend/app/services/reviews.py:97–120`, `backend/app/api/admin_reviews.py:49–57` and `backend/app/api/admin.py:162–251`. | Preserve moderation until approved. Emit restock events through one inventory service regardless of import path. Validate plan ownership and deduplicate alert subscriptions. |

## P1 — Deployment, data and operations

| Finding | Evidence and action |
|---|---|
| Bot startup and configuration | **Reproduced import failure** as above. Also, `.env.example` supplies `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_INTERNAL_SECRET` and `TELEGRAM_WEBHOOK_SECRET`. `bot/app/config.py:6–20` expects `BOT_TOKEN`, `BOT_INTERNAL_SECRET` and `WEBHOOK_SECRET`. Compose does not map them. `bot/app/main.py:90–91` exits without the token. Map explicitly, lock tested dependencies, and make the bot and its proxy route optional. Give each service only the environment values it uses. |
| Callback routing | `Caddyfile` routes Zarinpal and webhooks to the API while the installment callback goes through the web proxy. `frontend/src/app/api/[...path]/route.ts:21–27` follows upstream redirects and drops the Location header. Route provider callbacks explicitly and verify the browser lands on the correct order status page. |
| Misleading health and worker coordination | **Reproduced** an overall healthy response with mock payments. `backend/app/main.py` always reports payments OK. `backend/app/core/cache.py` silently uses process-local memory after Redis startup failure. The Dockerfile starts two workers. `backend/app/services/worker.py:14–34` uses a 55-second lock with no owner check on release. Slow notification batches can exceed it. Distinguish liveness from readiness, require shared coordination where needed and make jobs idempotent. Verify worker failover and Redis loss. |
| Dangerous setup defaults | `Makefile:27–31` seeds inventory and creates a fixed-password admin against the running Compose app. `backend/app/cli.py:21–37,100–129` can reset an existing admin password and seed sellable demo accounts. `backend/app/core/config.py` has development defaults and lazy vault validation. Separate demo setup, require deliberate production bootstrap, validate placeholders at startup and keep out-of-box production empty. |
| Backup and recovery | `scripts/backup.sh` creates an unencrypted compressed dump before encryption and only removes it on success. Custom DB names depend on the caller's environment. The cron example in `docs/deployment.md` does not supply the required passphrase. Stream the dump into encryption, handle failure cleanup and document secret provisioning, independent key recovery, off-host retention and a tested restore. |
| Privacy and access | `frontend/src/app/privacy/page.tsx:20` describes dashboard-only credential display, but `bot/app/handlers.py:194–221` also sends OTPs and passwords. The optional LLM receives recent support messages in `backend/app/services/support.py:208–233`. Recovery URLs are placed in notification payloads returned by `backend/app/api/admin_ops.py:33–43`. Minimize stored payloads, redact sensitive fields from admin responses and logs, document channels and retention, and give staff scoped permissions beyond the current admin boolean. |
| Release verification | `.github/workflows/ci.yml` skips browser tests, migrations, production DB and cache integration, and image startup. `frontend/package.json` omits the Playwright dependency, `tsconfig.json` excludes its tests and the config assumes a running app. Add a locked runner, browser installation, isolated services, seeded smoke data and explicit checks for both login modes. Use a single migration owner instead of running migrations in the API startup command and `scripts/deploy.sh`. |

## Storefront, administration and scale

| Priority | Observation | Change and verification |
|---|---|---|
| P1 | **Reproduced.** `frontend/src/app/page.tsx` and `frontend/src/app/products/page.tsx` are byte-identical. Both point to the products canonical. Home and Products are separate mobile tabs. The home components are disconnected. | Give each merchant a home layout or intentionally redirect to a catalog and show one navigation entry. Verify the store name, title, canonical and referral path on first load. |
| P1 | **Reproduced.** Canonicals and `robots.txt` point at localhost by default. `frontend/src/lib/seo.ts` needs `NEXT_PUBLIC_SITE_URL`, absent from both environment examples. The Docker builder receives neither this setting nor the public bot username from Compose. Robots is statically generated. | Validate the public origin before building, or serve store metadata dynamically. Test canonical, robots, sitemap, social image, manifest, RSS and bot links against the actual store domain. |
| P1 for larger catalogs | `backend/app/services/compare.py:91–92,236–241` constructs every product pair. Product detail requests all comparisons and the sitemap includes them. At 1,000 products this means **499,500 pairs**. Public product search also ships the full catalog to `CatalogGrid.tsx`. | Make comparisons optional and curated, query a bounded list for the current product, and paginate search and facets server-side. Test 1,000 products and verify response sizes, query count and latency. The pair count is calculated from the code. Latency was not measured. |
| P1 for operators | `backend/app/api/admin.py:319–345,412–430` defaults orders, inventory and users to 100 and has no offset. `frontend/src/components/admin/AdminPanel.tsx:350–395` omits customer and order identifiers from the order list. Customer history is unbounded, and `backend/app/api/orders.py:31–57,185–192` does an extra payment query per order despite select-in loading. | Add stable pagination, server search by order, customer and reference, detail views, sortable dates and exports. Verify a known older order can be found with 501 records. Batch queries and measure before tuning. |
| P1 | The API exposes invoice, guest lookup, auto-renew, restock alerts, promotions administration, inventory import and analytics without matching controls for those endpoints in the web client. Bundles can be created and listed but there is no bundle checkout. See `backend/app/api/{orders,growth,admin}.py` and `frontend/src/lib/api.ts`. | Decide which capabilities each shop enables. Connect each selected journey end to end, including errors and permissions. Treat guest order lookup separately from guest purchasing. |
| P2 | **Reproduced.** On a seeded low-price plan pressing ArrowDown from rial leaves focus on rial. `frontend/src/components/products/PlanPicker.tsx:140–153,305–319` skips disabled wallet but tries to focus disabled installments. The promo input at lines 359–370 relies on a placeholder. | Share one enabled-method predicate between focus, selection and rendering. Test both directions, label inputs persistently, announce recalculated totals and check keyboard-only mobile checkout. |
| P2 | `frontend/src/components/admin/ProductsManager.tsx:113–124` resets plan sort order to zero on edit. The public plan response omits it. The product update endpoint does not handle a conflicting slug as creation does. The sitemap fetches only the first 50 posts. | Round-trip editing fields, return validation errors for invalid or duplicate slugs, and paginate the sitemap. Test a nonzero sort order and a 51st published post. |
| P2 | `backend/app/api/admin.py:254–316` calls delivered orders divided by created orders conversion and sums IRR order values across methods. It does not measure visitor conversion or reconcile settlement. | Label this metric order completion. Track checkout stages independently. Report collected and refunded totals by actual currency, including any stored conversion rate. |

## What blocks reuse across different kinds of shop

The primary constraint is the data model. In `backend/app/models/models.py:68–163`, one order points to one plan and a single inventory item. `backend/app/services/inventory.py:12–19` requires an email and password for each unit. `mark_paid` immediately marks the order delivered. A T-shirt, a download and a subscription need different delivery rules even when they share checkout.

| Capability | Current coverage | Recommended scope |
|---|---|---|
| Store identity and localization | A search for the Persian brand and common Latin variants matched 60 files across frontend, backend and bot code. Language, direction, fonts, icons, email templates, invoices, policy text, support knowledge and comparison profiles are embedded. | One validated store profile for identity, public URL, assets, colors, contact, locale, direction, timezone, currency, features and provider selections. Keep secrets in deployment settings. Supply translation files and store-specific copy. Test RTL and LTR. |
| Catalog | Products have features, an accent color and timed plans. Product images, galleries, categories, variant attributes, SKU management and quantity stock are missing. Blog categories belong to posts. | Introduce product, variant/SKU, media and category concepts. Choose tracked quantities, individually allocated units or unlimited stock per variant. Add adjustments, returns to stock and import validation. |
| Cart and checkout | Authenticated single-plan buy-now only. No basket, quantity editing, multi-line order, guest purchase, address capture, shipping choice or configurable tax calculation. | Keep buy-now as a one-line shortcut. Add a server-validated cart, immutable quote and order lines. Support guest checkout where fulfillment permits. Choose billing, tax and delivery rules per market. |
| Money and after-sales | IRR amounts, toman display and USDT pricing coexist. Several amounts use SQL Integer. Cancellation is limited to pending orders. Replacements cover account swaps. | Store currency with integer minor units and adequate range. Add payment attempts, reconciliation, refunds, partial refunds, reversals, disputes, audit trails and settlement exception handling. |
| Physical goods | No address snapshots, shipping zones, parcel weights, pick/pack, carrier tracking, partial delivery or return workflow. | Add only for stores shipping goods. Begin with flat rates and manual dispatch, inventory movements, tracking and return receipt. Integrate carriers as needed. |
| Digital goods | Credential delivery is implemented. License keys, protected downloads, access grants and revocation are missing. | Use separate fulfillment handlers for account allocation, licenses and files. Record delivery results and behavior after refund. Never require dummy account credentials for other products. |
| Subscriptions | Renewal extends dates on orders and inventory. No independent subscription record or durable billing-period identity. | Move renewal policy, consent, cancellation, retry and access dates to a subscription. Link each charge and delivered entitlement to the appropriate period. |
| Administration | One admin flag, limited order servicing and no merchant settings workflow. | Add scoped staff roles, order timeline, manual resolution, refund controls, store setup, searchable audit history and reporting. Offer marketing, blog, bot, referrals and AI support as optional modules. |

### Suggested migration sequence

1. **Stabilize the existing shop.** Disable unsupported providers. Repair P0 findings, recovery, deployment configuration and the failing browser tests. Introduce a reconciliation view for payments needing attention. Gate releases on PostgreSQL concurrency, webhook retry and rollback tests.
2. **Prove rebranding before rewriting commerce.** Keep HooshCard as one profile. Launch a second fictional store profile with a different locale, logo, domain, catalog and provider set. Remove AI-only routes, claims and structured data when disabled. Require no changes to shared source to switch profiles.
3. **Migrate existing orders without losing history.** Add variants, quotes, order lines, payment attempts, allocations and fulfillment records alongside existing tables. Map each plan to one variant and each historic order to a quantity-one line. Preserve IDs and vault references. Flag unavailable historical facts instead of inventing prices or terms. Reconcile counts, amounts, balances and allocations before changing reads. Keep rollback available.
4. **Complete one additional shop type.** A downloadable product is the smallest test of generalization. Verify a two-line cart, payment retry, independent delivery and partial refund with the subscription module off. If the next merchant ships goods, prioritize addresses, shipping, dispatch and returns in this step.
5. **Make setup repeatable.** Provide a clean example environment, version locks, optional seed data, a store setup checklist, a migration and restore runbook, and CI for both profiles. Require fresh deployment with the bot disabled, no demo listings, no localhost URLs and no original merchant branding.

Defer shared-database multitenancy until there is a specific requirement to host merchants together. If that changes, tenant scoping must cover customer identity, staff roles, every business record, uniqueness constraints, file storage, caches, event handlers, reporting and backups before sharing data infrastructure.

## Reproduce the local checks

Use Python 3.12 in a clean virtual environment in `backend`. Keep the bot in its own environment because both Python projects use the package name `app`. Use a disposable database for migration checks.

```sh
python -m pip install -e ".[dev]"
python -m ruff check app tests
python -m pytest -q
python -m pytest -q tests/reuse_audit.py --tb=short
```

The [original audit checks](../backend/tests/reuse_audit.py) were originally opt-in. They assert the target behaviors for delayed settlement, wallet credits, cancelled promo use, crypto discounts, top-ups, inactive products, buyer receipts, duration snapshots and renewal reminders. The final command originally exited with nine failures. The fixes include these tests in the standard suite. Adjust the tests if the chosen product policy explicitly excludes a payment method or promotion.

From `frontend`, run `npm ci`, `npm run typecheck`, `npm run build` and `npm run test:e2e -- --list` to see the clean-install baseline. After provisioning Playwright, a browser and the seeded servers, use `PLAYWRIGHT_BASE_URL` to target the local web app. Additional manual checks follow.

- Register by email, select a seeded plan and complete the development mock checkout. Confirm the order shows the renewal action and a single allocated item.
- Delay the order response in a local test, click twice during the delay and count order requests. Repeat with a wallet balance and verify only one debit after the fix.
- Visit the referral link from the dashboard, browse a product and register. Confirm attribution survives. Open both emailed recovery routes and verify a valid token can be consumed only once.
- Use a plan below the installment minimum. Arrow through methods, check the selected radio, then change plans while a promo check is pending. The total must describe the final selection.
- Inspect homepage and product canonicals, `robots.txt`, sitemap, email links and social cards on a second profile. Simulate an API outage and verify balances and order history stay distinguishable from genuine zero or empty states.
