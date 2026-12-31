# Ecommerce framework progress

This record tracks the six phases for independent Iranian retail and digital goods deployments. See [commerce architecture](ecommerce-architecture.md) for the module boundaries, API contracts and upgrade sequence. The older phase guides and reuse audits describe the project before this roadmap.

## Roadmap

| Phase | Status | Scope |
| --- | --- | --- |
| 1. Commerce engine | Implemented and locally verified | Merchant settings, money and stock, catalog management, variants, discovery, comparison, storefront integration, compatibility and benchmarks |
| 2. Merchant administration | Implemented and locally verified | Shared Persian workspace, permissions, import and export, warehouse and order operations, customer management, reporting and merchant preferences |
| 3. Iranian ecommerce infrastructure | Implemented and locally verified | Mobile OTP auth, Iranian locations and postal checks, advanced shipping engine, carrier adapters and labels, Zarinpal v4 recovery and review resolution, COD, notification templates and Persian localization |
| 4. Marketing and storefront | Implemented and locally verified | Storefront authoring, campaign and retention tools, customer experience, persisted carts, SEO and privacy-controlled traffic |
| 5. Specialized industry extensions | Implemented and locally verified | Opt-in physical, digital, grocery and course workflows with fourteen isolated starter presets |
| 6. Production readiness | Planned | Deployment rehearsals, capacity planning, recovery, security review, monitoring, accessibility and merchant acceptance |

## Phase 5 implementation

- **Professional digital goods**. Private local and S3-compatible storage, resumable chunk uploads with progress, immutable multi-file versions, streaming and ranges, expiring owned links, download limits and reports. The legacy encrypted file can be copied and verified independently of the schema migration. License and gift code batches detect duplicates and preserve per-order access terms. Existing account and purchased-account OTP delivery stay on their original contracts. [File operations and migration](digital-goods.md)
- **Physical industry tools**. Shared catalog templates power the book, stationery, beauty and electronics filters. Fashion adds measurement, fit and size availability, selected variant photos and variant relationships. Cosmetics track batch and expiry. Electronics track serial and per-variant warranty terms. Craft, jewelry and furniture use priced custom fields and encrypted order snapshots. Made-to-order production gates dispatch. Furniture can require an owner-bound merchant freight offer in the existing checkout. [Presets and workflow handoff](industry-presets.md)
- **Grocery**. Exact thousandth-unit quantities, pick proposals, optional buyer-approved substitutions, dated lots, earliest-expiry allocation and shared pickup or scheduled delivery. The approved picked quantities enter the existing cart for final amount confirmation. Only the resulting order can enter Zarinpal or eligible COD. Packing, courier assignment and tracking share the order state. [Grocery workflow](grocery.md)
- **Courses**. Versioned purchase terms attach to shared download products. Settled, owned, non-refunded lines establish access. The classroom offers previews, video and text, resources, progress, quizzes, assessments and numbered certificates. Catalog staff manage lessons, instructors, questions and reviews. [Course instructions and hosting boundaries](courses.md)

### Phase 5 verification

| Check | Evidence |
| --- | --- |
| Backend and static checks | All 261 pytest cases passed in 212.18 seconds. Ruff passed for the application, tests and new revisions. Oxlint and TypeScript passed. |
| Migrations | SQLite and PostgreSQL 16rc1 each passed upgrade to `phase5_industry`, metadata comparison, downgrade to `phase4_storefront`, re-upgrade and clean metadata comparison. A populated disposable furniture database rejected downgrade before dropping tables. |
| Starter matrix | Each of the fourteen presets was materialized in a separate test directory, seeded twice, searched, purchased through the shared rial mock payment flow and refunded. Covered tracked stock, product snapshots, a furniture quote, exact grocery amounts, course enrollment, protected files and account OTP. |
| Production builds | Next.js 16.5.3 built the HooshCard baseline, the furniture preset, and a combined grocery, digital and course profile. The furniture share image returned PNG successfully using the logo fallback when Persian font shaping was unsupported. |
| Digital transfer | A disposable Next.js proxy accepted a 5,500,000-byte upload, returned the correct bytes on streaming download and a `206` range request, reported a download start, and rejected the old URL after refund. |
| Browser | Chrome passed four scenarios. Furniture covered installation and freight approval through purchase, production, dispatch, delivery, return and refund. Courses covered publishing, preview, purchase, classroom progress, certification and refund revocation. Digital goods covered resuming an interrupted 6 MiB upload, publishing, exact downloaded bytes and ranges, reporting and refund revocation. Grocery covered buyer approval of the picked quantity, scheduled checkout, packing, courier assignment and tracking. The scenarios used mobile buyer and desktop merchant layouts. |

The provider checks use isolated demos and transport mocks. Live Zarinpal settlement and refunds, an Iranian S3-compatible merchant bucket, deployment backup of media, and load and recovery rehearsals remain part of production acceptance. Phase 6 should measure throughput and capacity with merchant data shapes, rehearse recovery, and review accessibility and security on the production-equivalent stack.

## Phase 4 implementation

- **Storefront and CMS**. Added a reusable RTL shop shell, semantic and component design tokens, optimized local Persian font subsets, and an editorial Persian **Mehr** theme. The merchant workspace edits homepage sections, navigation, appearance, public information pages and metadata. It supports authorized responsive previews, optimistic revisions, scheduling, re-publishing a historical draft and a reusable WebP library. [Custom design and merchant handoff](theme-development.md)
- **Promotions and checkout**. Cart campaigns include coupons, schedules, automatic rules, product, category, brand and variant eligibility, minimums and caps, buyer and global limits, first-purchase offers, free shipping, Buy X Get Y, fixed-price bundles, customer tags and stack ordering. The server persists discounts by order line and shipping allocation and reports paid campaigns and refunded discounts. Account carts use optimistic revisions, guest merging, save for later and cross-device reads. Variant changes, encrypted notes and coupon feedback are in the checkout. The shared Zarinpal, wallet, COD, digital delivery and tracking contracts remain the settlement baseline.
- **Retention and customer experience**. Optional retention settings govern accrual, tiers, expiry, referral awards, finance-issued gift codes, wallet redemption, recovery and re-engagement. Reward events and consent are recorded. The experience module adds guest and customer wishlists, controlled local viewing history, product relationships, inventory-aware recommendations, moderated questions, verified purchase reviews and review photos. Recommendation feeds use catalog and settled order data. Existing cart, tracking, review, comparison and account access remain available where enabled.
- **Discovery and SEO**. Public pages use canonical URLs, language-aware metadata, sharing images, breadcrumbs and product markup. Sitemap shards enumerate public catalog and blog content. Filtered catalog views request no indexing. Catalog slugs can be renamed while reserving prior routes against their original IDs. Anonymous first-party traffic counters are opt-in and honor browser privacy signals.

### Phase 4 verification

| Check | Result |
| --- | --- |
| Backend | Ruff passed. All 236 pytest cases passed in 206.6 seconds. The storefront tests also passed when rerun after capability validation tightened. |
| Migrations | Disposable SQLite and PostgreSQL 16rc1 passed upgrade to `phase4_storefront`, metadata comparison, downgrade to `g1a2b3c4d5e6`, and upgrade and comparison again. |
| Concurrency | The disposable retail API returned one winning session rotation and one payment across concurrent replays. Cancelling the order released the reserved units. |
| Build and browser | Oxlint and TypeScript passed. Next.js 16.5.3 standalone production builds and Chrome browser checks passed for HooshCard, Gadgets, Clothing, Ava, Retail and Mehr. Fifteen applicable browser cases passed across these profiles, with a coupon-test rerun after correcting its assertion. |
| Merchant and buyer flows | Retail and Mehr exercised draft preview, publishing, rollback, theme choice and URL redirection. Mehr also exercised image upload and public delivery. Retail exercised real coupon rule application and discount reporting, guest-to-account cart merge, cross-device save for later, Zarinpal demo payment, loyalty after payment, wishlists, Q&A and the existing COD flow. |
| Layout and accessibility | Chrome exercised 375, 768 and 1440 px widths and the storefront skip link. Axe reported zero violations across eight follow-up scans of the Mehr homepage, catalog and product detail in published light and dark modes. Those scans used a disposable development deployment. |
| Performance | A local standalone Mehr smoke measured 0–0.001 CLS across four views. Largest contentful paint measured 3.22 s on the first cold mobile homepage and 0.60–0.84 s on the subsequent unthrottled desktop, tablet and mobile views. These are local samples with no field INP or mobile-network assessment. |

Guest checkout follows the existing physical shipment policy. Digital and mixed orders use registered accounts. Loyalty point redemption and voucher claims require the IRR wallet provider. The local demos simulate settlement and notifications with disposable data. Live Zarinpal settlement, message delivery and carrier operations are production acceptance checks. See the [API and migration contracts](ecommerce-architecture.md#marketing-and-storefront-phase-4).

## Phase 3 delivered

See [Iranian providers](iranian-providers.md) for external activation requirements, [checkout](checkout.md) for Zarinpal v4 and COD settlement rules, [merchant administration](merchant-administration.md) for new panel controls and [architecture](ecommerce-architecture.md#iranian-ecommerce-infrastructure-phase-3) for module and API contracts.

- **Iranian mobile auth and account linking**: Mobile OTP login/signup across reusable stores (`sms` feature lifted out of `hooshcard`-only restriction while preserving `ai`, `telegram`, and `bnpl` exclusivity), Iranian mobile normalization (`09\d{9}`) with Persian and Latin digit input, merchant-configurable `combined` / `mobile_only` / `email_only` login modes (staff/admins keep email login), existing email-to-mobile migration (`/api/auth/migrate-mobile`), verified phone linking and password recovery, optional verified-mobile guest checkout without mandatory email (`guest_phone_proof`), server-side resend cooldowns, TTL and attempt lockouts, and strict separation from digital account OTP (`services/otp.py`).
- **Locations, addresses and postal validation**: Offline dataset of all 31 Iranian provinces (`IR-00`..`IR-30`) and 497 cities (`knowledge/iran_locations.json`), searchable dependent RTL `<IranLocationPicker>`, address book edit/default controls, building number/unit/delivery instructions, Iran Post 10-digit structural validation (`format_only`), and optional GNAF authoritative verification adapter (`verified`) strictly separated from format checks.
- **Advanced shipping engine**: Backward-compatible `zones` plus `methods` supporting flat, weight, volumetric, quantity, order-value and combined pricing; province/city/postal-prefix overrides; free-shipping thresholds; product and category subtree restrictions; local pickup; Jalali scheduled delivery time slots with capacity; multi-group `shipping_snapshot`; and proportional `cod_fee` allocation. Editable in **تنظیمات فروشگاه → روش‌های ارسال پیشرفته**.
- **Carriers, labels and tracking**: Reusable `CarrierAdapter` interface with a full manual workflow, Tipax OM v3 (`omapi.tipax.ir` / `omtestapi.tipax.ir`) and fail-closed contractual Iran Post (`contract_required` until HTTPS B2B credentials are supplied). Includes origin addresses, write-only AES-256-GCM encrypted credentials (`PUT /api/admin/carriers/credentials/{provider}`), idempotent shipment booking in **سفارش‌ها**, printable RTL Code-128 SVG Persian labels, background tracking sync with backoff, reconciliation, and rate-limited PII-redacted `/track` lookup.
- **Production-grade Zarinpal v4 and COD**: Hardened startup checks requiring a valid 36-char UUID `ZARINPAL_MERCHANT_ID`, `ZARINPAL_SANDBOX=false` and HTTPS `PAYMENT_CALLBACK_BASE` for every production profile with `"rial" in store.providers`. Audited v4 endpoints (`request`, `verify` `100`/`101`, HTTP 400 rejection vs 503 transient failure, `inquiry`, `unVerified`, `reverse` `-61`/`-62`), on-demand `/api/payments/{id}/check`, worker recovery (`recover_interrupted_zarinpal`), late-payment `?review=1` redirect, actionable `payment_review` resolution (`fulfill`, `credit_wallet`, `reverse_gateway`, `external_refund`), and `PaymentRefund` partial-refund ledger with optional `refund_shipping`. Added optional COD (`"cod"` provider) strictly blocked on digital/mixed orders, with fee splitting, finance-gated collection, failed-delivery restock/blocking, unshipped cancellation and balanced journal postings.
- **Notification automation and localization**: Rewrote `services/sms.py` (Kavenegar, Melipayamak, SMS.ir v1, Mock without logging OTPs) and `services/notifications.py` with 15 Persian event templates, safe `{{variable}}` whitelists, HTML escaping, DB overrides, live preview, `dedupe_key`, per-channel `_delivered` retry tracking, marketing opt-out, SMS stock alerts (`StockAlert.phone`), provider health check and bulk retry for non-auth failures. Audited Persian RTL UIs, Jalali calendar dates in `Asia/Tehran`, Persian digits, Toman display / exact IRR settlement, Iranian address formatting and Persian Jalali invoices.

### Phase 3 verification

All write checks used isolated disposable data, deterministic provider fixtures (`httpx.MockTransport`, `MockSmsAdapter`, `FixturePostalAdapter`), local SMTP sink and installed Chrome via Playwright. No live monetary transactions, SMS messages, or carrier bookings were executed.

| Check | Evidence |
| --- | --- |
| Backend | Ruff (`ruff check app tests`) passed with 0 errors. **215 pytest cases passed** (0 failed, 106.79s), covering all original Phase 1–2 regressions plus 5 Phase 3 suites (`test_phase3_mobile_auth.py`, `test_phase3_locations_shipping.py`, `test_phase3_carriers.py`, `test_phase3_zarinpal_cod.py`, `test_phase3_notifications_localization.py`), including SMS stock alerts, return-shipment `cancelled_at`, `cart.reserve` quote digest parity and COD unit-price lines. |
| Migrations | Disposable SQLite live round-trip passed: `upgrade head` (`g1a2b3c4d5e6`) → `alembic check` (`No new upgrade operations detected.`) → `downgrade f4a5b6c7d8e9` → `upgrade head` → `alembic check` (`No new upgrade operations detected.`). Offline PostgreSQL DDL generation (`alembic upgrade f4a5b6c7d8e9:g1a2b3c4d5e6 --sql`) succeeded (138 lines). Live local PostgreSQL 16 verification was not run because host `postgresql-x64-16rc1` requires a password not supplied in the workspace environment. |
| Frontend static | Oxlint (`npm run lint`) passed with **0 warnings and 0 errors** across 193 files. TypeScript (`npx tsc --noEmit`) passed with exit 0. |
| Production builds | Standalone Next.js 16.5.3 (Turbopack) production builds passed for all five profiles: `hooshcard`, `gadgets`, `clothing`, `ava` and `retail`. |
| Concurrency | Isolated disposable `retail` API passed `backend/tests/service_checks.py` (`One winner for concurrent session rotation`, `Concurrent carts created one payment and released all reserved units`). |
| Retail browser E2E | Isolated disposable `retail` standalone stack passed 5/5 applicable Playwright specs (2 non-retail specs in `shipping.spec.ts` skipped) in 42.7s: `merchandising.spec.ts`, all 3 specs in `operations.spec.ts` (including refund with single checkbox + shipping-scope selector, Jalali reports, Excel/CSV exports, settings and warehouses), and `phase3-iranian-commerce.spec.ts` (375px mobile OTP signup with Persian digits, COD checkout, manual carrier shipment & Code-128 SVG label, public `/track`, and notification templates live preview). |

### Simulated vs live provider boundaries and next phase

- **Simulated locally**: Zarinpal v4 (`request`, `verify`, `inquiry`, `unVerified`, `reverse`), Kavenegar / Melipayamak / SMS.ir v1, Tipax OM v3, Iran Post contractual API, and GNAF postal verification were exercised exclusively with deterministic `httpx.MockTransport` / fixture adapters.
- **External activation required before live production**: Real `ZARINPAL_MERCHANT_ID` (with HTTPS callback base and server IP whitelisted for `reverse.json`), live SMS provider API key/sender/approved OTP template, e-Tipax organizational credentials, Iran Post B2B contractual API credentials (until supplied, `iran_post` remains `contract_required` and merchants use `manual`), and GNAF HTTPS credentials. See [iranian-providers.md](iranian-providers.md).
- **Phase 3 limits**: Live PostgreSQL 16 execution of `g1a2b3c4d5e6` and multi-worker Redis lease checks should run in CI or staging with database/Redis credentials configured. International fiat payment gateways and USD/EUR settlement remain outside project scope.
- **Next phase (Phase 4)**: Storefront authoring, campaign merchandising, content workflows, conversion measurement and SEO expansion.

## Phase 2 delivered

The [Persian quick start](merchant-quickstart.fa.md) walks merchants through a working day. The [merchant operations guide](merchant-administration.md) explains daily workflows, role scopes, [sample files](samples), reporting definitions and rollback. See the [architecture](ecommerce-architecture.md#merchant-operations) for service and API boundaries.

- A common permission-aware `/admin` serves classic and generic stores. It includes a collapsible RTL menu, breadcrumbs, search, alerts linked to operational queues, account and theme controls, responsive management tables, forms and confirmation dialogs. Classic support, replacement, moderation, mail and blog tools retain their profile checks.
- Catalog work extends the Phase 1 definitions, template forms, variants and photographs. Added draft lifecycle, scheduled publication, duplication, archive and restore, safe Markdown editing, preview, SEO, sibling reordering and conflict-checked bulk pricing. CSV and XLSX operations support products, variants, customer records and inventory counts with Persian templates, mapping, row errors, encrypted recovery, history and revalidation under lock.
- Inventory records now include warehouses, purchase and supplier details, per-variant thresholds, valuation, discrepancies and an append-only movement ledger. Reservations and encrypted digital allocations retain their original identities. Order work includes search, timelines, staff notes, buyer-payable manual rial orders, parcel grouping, partial and bulk dispatch, packing slips, branded invoices, cancellation, returns, exchanges, transaction review, reconciliation evidence and CSV export.
- Customer profiles include verified-contact indicators, segments, tags, encrypted notes and addresses, purchase history, guest separation, retained IRR spend and suspension with fresh login on recovery. Added nine built-in staff roles, custom roles, one-use invitations, revocation and searchable audit events. Owners retain control of delegation.
- Merchant settings cover runtime identity and branding, invoice information, selected modules, operational alerts, account codes, shipping overrides and provider configuration status. Sales analytics include a Jalali date picker, charts, grouped revenue, costs, refunds, customer and inventory measures, settlement breakdown, Excel workbook and balanced CSV or XLSX accounting files.

### Phase 2 verification

All write checks used isolated local data, simulated checkout, local SMTP and Chromium through installed Chrome. Profile-specific tests skip other profiles. The 29 passing browser cases below count each applicable profile run once.

| Check | Evidence |
| --- | --- |
| Backend | Ruff passed. 170 pytest cases passed, including authorization on legacy routes, role/session invalidation, encrypted customer data, batch validation and recovery, publication, receipts, stale counts, manual orders, exchange, refunds, shipping changes and journal arithmetic. |
| Migrations | PostgreSQL and SQLite migrated to `f4a5b6c7d8e9` with clean metadata checks. A separate empty PostgreSQL database upgraded to head, downgraded to `e2f3a4b5c6d7`, upgraded again and passed `alembic check`. The PostgreSQL append-only trigger rejected a direct movement update. Populated rollback requires a restore rehearsal. |
| Concurrency | PostgreSQL service checks produced one successful session rotation. Four checkout submissions with two intents resulted in one payment, one idempotent replay and two conflicts. Cancellation released all reserved units. |
| Frontend | Added `npm run lint` with Oxlint and CI enforcement. TypeScript and standalone production builds passed for all five profiles. Checked the [mobile dashboard](merchant-preview/dashboard375.png), [tablet catalog](merchant-preview/catalog768.png) and [desktop dashboard](merchant-preview/dashboard1440.png) at 375, 768 and 1440 CSS pixels respectively. All eight CSV and XLSX samples parsed successfully. |
| Retail | 11 browser workflows passed, covering public catalog and checkout, category and matrix creation, a draft with a photograph, resumed XLSX, inventory correction, fulfillment, return, restocking, refund, reports, settings, restricted staff, customer management, warehouse receipts, transfers and disabled tools. |
| HooshCard | 10 browser workflows passed, including legacy checkout, rotation, referrals, renewal, OTP, email recovery, invoice, product visibility, physical guest delivery and individual account inventory without exposing secrets in the unit list. |
| Gadgets | 6 browser workflows passed, including disabled routes, independent identity, account and license access, private download, photo upload, publication, guest recovery, dispatch and refund. |
| Clothing and Ava | One mobile browser workflow passed per profile, covering brand identity, discovery, variant choice and guest checkout. A separate Chromium print check generated an Ava invoice (38,842 bytes) and packing slip (39,611 bytes) with Persian headings and no prices on the packing slip. |
| Financial cross-check | Independent PostgreSQL totals for three simulated retail purchases matched the report. Merchandise gross was 13,680,000 IRR, refunds 530,000, net 13,150,000 and net freight 600,000. Net collected was 13,750,000 IRR. Both journal columns totaled 16,010,000 IRR over 11 entries. Incomplete costs produced unknown profit. Separate automated cases cover zero cost, write-offs and historical price changes. |

### Boundaries and next phase

- The panel controls operational modules, while theme builds, commerce capabilities and credentials remain deployment settings. The workspace targets Persian merchants. The English demo retains its English catalog and fulfillment forms within the Persian shell.
- Reporting uses store-local event dates and current brand and first assigned category. Cost and turnover coverage begin with the new records. Abandoned carts cover cancelled or expired checkout attempts. Guest profiles remain separate. File adapters cover a sales journal, with no live accounting-system or bank connection.
- Provider refunds and payment exceptions require independent verification. Direct subscription refunds and referral reversals remain manual. No live Zarinpal terminal, external email, Telegram, shared Redis, deployment or restore was tested in this phase.
- Phase 3 should rehearse merchant-specific Iranian delivery, invoice and domestic payment operations, including the terminal's Zarinpal amount limits and settlement reconciliation, against production-equivalent infrastructure.

## Phase 1 delivered

- The original FastAPI and SQLAlchemy application owns commerce logic. Typed profile settings separate business capabilities from presentation and credentials. Existing profiles remain available. The [retail starter](../frontend/stores/retail) demonstrates a Persian RTL store with a rial-only provider, physical goods and downloads.
- Prices, discounts, settlements, wallet entries, order lines, shipping, taxes, refunds and report totals use exact integer arithmetic with independent transport and payment constraints. Cart quantity is configurable. Inventory inserts use bounded chunks. Physical products and licenses do not require subscription terms.
- Catalog definitions, nested navigation, multiple categories, brands, collections, attribute templates and typed product values are editable in the admin. Staff can generate and edit variant combinations, stock, price, compare-at, cost, barcode, dimensions, swatches and galleries. Existing plan IDs and historical order details are retained.
- Public landing pages, breadcrumbs, responsive filters, autocomplete, URL state, specification tables, comparison, availability-aware selection, cart, receipts and invoices use the same product and variant identities. Discovery runs in SQL with batched page hydration and live counts.
- Added Alembic revisions, PostgreSQL indexes, optional trigram search, versioned navigation caching, request correlation and isolated worker transactions. Bot browsing, storefront feeds, sitemap enumeration and admin catalog reads use bounded queries.
- Demo merchandise includes linen and cotton clothing, independent color and size combinations with stock differences, tablet storage and warranty options with RAM specifications, a skin serum with typed properties and a private purchase guide. Existing profiles cover accounts and licenses. Sample apparel photography is illustrative. Products without dedicated photos use the store artwork.

## Phase 1 verification record

Verification used disposable local databases, synthetic buyers, a local SMTP test sink and simulated payment responses. No customer data or live payment credentials were used.

| Check | Result |
| --- | --- |
| Backend | Python 3.12, Ruff checks passed and 153 pytest cases passed. Coverage includes legacy upgrade and downgrade, authorization, disabled modules, required templates, category cycles and reassignment, combination integrity, search and facets, high-value carts, report overflow, refunds, worker isolation, provider payloads and idempotent confirmation. |
| Migrations | PostgreSQL 16rc1 and SQLite upgraded to `e2f3a4b5c6d7` with clean `alembic check`. A second SQLite retail seed created zero new products. |
| Historical data | A PostgreSQL fixture at the previous photos revision retained its URL, brand, plan ID, line label, SKU, order, payment and wallet balance. A rollback-only update stored 30,000,000,005 IRR in both price and balance. SQLite tests also exercise migration from the pre-cart revision. |
| Concurrency | All five profiles passed PostgreSQL session rotation, simultaneous cart attempts, one-payment replay and unit release after cancellation. Retail also passed Redis 7.0.15 lease takeover, stale-owner rejection, renewal and shared counters. |
| Frontend | Type checking and Next.js 16.5.3 production builds passed. Chrome via Playwright ran each applicable profile workflow on a standalone build. The CI matrix includes all five profiles. |
| Bot | HooshCard imports and keyboard construction passed. The separate Telegram bot remains restricted to its original profile. |

| Profile | Passing browser cases | Workflows exercised |
| --- | ---: | --- |
| HooshCard | 9 | Existing storefront, comparison, OTP, session rotation, account checkout, multi-unit cart, recovery, invoice, guest shipping and admin visibility |
| Gadgets | 6 | Identity, authentication, renewal, operator publishing, digital licenses, protected downloads, refund, guest shipment and returns |
| Clothing | 1 | Persian mobile browsing, size selection and guest checkout |
| Ava | 1 | Persian mobile showcase, search and guest checkout |
| Retail | 5 | Nested navigation, brand, comparison, normalized search, filters, variant deep link and gallery, physical invoice, private download and admin matrix creation |

The 22 passing cases count only workflows applicable to each profile. The retail tests check layout widths of 375, 768, 1024 and 1440 pixels. An early admin test found a stale selection after saving a category. Refresh and editor state now update together. The test checks the selection after save and persisted combinations after reload.

## Synthetic catalog performance

Run `python -m tests.benchmark_discovery --count 10000 --repeats 10` in `backend` with the default profile and an empty disposable development PostgreSQL database whose name ends in `_bench`. Migrate first. The harness creates 10,000 products, 20,000 physical variants and stock units, 40 brands, 21 categories, 10,000 attribute values and 20,000 indexed options. It analyzes the tables, discards one warmup per query, measures serial service calls including JSON serialization and rolls back. The measured Windows host ran PostgreSQL 16rc1 with pg_trgm. HTTP, network latency to a remote database and browser rendering are outside these times.

| Request | Matches | SQL statements | Median ms | Max ms |
| --- | ---: | ---: | ---: | ---: |
| 8-item featured feed without facets | 10,000 | 10 | 55.8 | 73.3 |
| First 24 products with all facets | 10,000 | 10 | 241.2 | 277.0 |
| Category, size, material, stock, price and sort | 3,300 | 10 | 218.9 | 259.9 |
| Normalized Persian text and digits | 1 | 10 | 242.5 | 260.1 |
| Title suggestion | 1 | 1 | 86.9 | 91.2 |

The table shows the final run. An earlier run under concurrent workstation load measured a full-facet median of 562.9 ms and a maximum of 748.1 ms. Use a dedicated test host for capacity estimates. A separate PostgreSQL typo check matched `notebok` to `Notebook`. SQLite and PostgreSQL without the extension retain normalized substring search. The benchmark is a local baseline on a shared workstation. It does not measure concurrent throughput or guarantee merchant latency.

## Reproduction and limits

- From `backend`, run `python -m ruff check app tests` and `python -m pytest -q`. Use a separate development database for migrations, seed and `python -m tests.service_checks`. The latter performs writes and needs a running disposable API with `E2E_DEMO=1`.
- From `frontend`, set the matching `STORE_PROFILE`, run `npm run lint`, `npm run typecheck` and `npm run build`. Follow the [CI workflow](../.github/workflows/ci.yml) for the isolated admin, mail sink, Redis, standalone server and `npm run test:e2e -- --workers=1`. Set `PLAYWRIGHT_CHANNEL=chrome` for an installed Chrome. Never run these write tests against a customer deployment.
- Facets count all products satisfying the current filters. Broad searches still aggregate across many variants. High-cardinality filterable fields increase response size. Keep unique serial numbers out of facets. Full product details load that product's variants. Matrix writes are bounded to 250 rows. Older unpaged list APIs remain for existing clients. The original guided finder uses up to 60 featured products.
- Navigation is cached briefly, with explicit invalidation. Live stock and checkout are rechecked on the server. Separate deployments need separate Redis and databases. The daily sales report retains the original UTC day boundary and groups a week of sales and counts in two queries. A direct PostgreSQL check matched two paid retail orders totaling 13,750,000 IRR against the daily and overall figures.
- The demo delivery zone and legal copy need merchant review. Physical production sales require reviewed shipping rules. Weight and dimensions are stored for later shipping integrations. Automated external refunds, additional gateways and foreign fiat settlement are outside this phase.
- No live Zarinpal terminal, external email delivery, Telegram webhook, container build or encrypted backup restore was exercised locally. Rehearse the [deployment](deployment.md) and [staging checks](phase-2.md) with the merchant's production-equivalent infrastructure before enabling real payments. Use the merchant's actual Zarinpal constraints and reconcile verified payments independently of browser redirects.

Update this record after each development phase or material change. Record what was exercised, which profile and database were used, measurements and unresolved limitations.
