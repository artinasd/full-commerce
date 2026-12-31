# Commerce architecture

Read this guide together with [progress and verification](ecommerce-progress.md), [store profiles](store-profiles.md), [checkout](checkout.md), [Iranian providers](iranian-providers.md), [delivery](phase-4.md) and [shipping](phase-5.md). The numbered legacy guides describe the original project's implementation history. The six-phase reuse roadmap starts with this commerce engine.

## Deployment and configuration

Each merchant uses the same source and a separate Next.js build, FastAPI service, job worker, database, Redis instance, domain, credentials, vault key and backups. Set the same `STORE_PROFILE` at web build time and API and worker startup. Keep a merchant's vault key across upgrades. There is no tenant selector or database sharing. Rebuild and restart after changing public profile settings.

For a new Persian store, copy [retail](../frontend/stores/retail) under a new ID. Replace branding, contact, public URL, legal copy, logo and demo shipping rules. Keep reviewed product data in PostgreSQL. The sample catalog is for development. For a local preview with dependencies installed, run `.\scripts\preview.ps1 retail` at the repository root. Try the shirts in the clothing category, the tablet, serum and downloadable guide. To test permissions, run `python -m app.cli create-admin --email operator@example.com` from `backend` using the same profile and disposable database as the preview.

| Concern | Configuration |
| --- | --- |
| Identity | Public name, locale, direction, time zone, currency display, URL, contact, terms and privacy in `store.json` |
| Design | Profile theme, logo, accent and background. Stores with authoring can publish a bundled appearance, color mode and navigation. The original AI experience is selected by its feature set. |
| Business modules | `features` gates existing features. The typed `commerce` object controls catalog behavior, allowed fulfillment and cart size. |
| Integrations | Public `providers` allowlist, deployment-only credentials in settings, per-store `shipping.json`. Use the rial provider and Zarinpal for Iranian production checkout. |

The backend validates the profile in `app/core/store.py`. Next validates and embeds only public data in `next.config.ts`. Preserve the existing HooshCard ID, integrations and AI routes. Use a new ID for a different business. The retail starter uses Persian RTL, toman display, whole-rial prices, only the rial provider, guest physical checkout and a cart limit of 80.

```json
{
  "commerce": {
    "categories": true,
    "brands": true,
    "collections": true,
    "attributes": true,
    "variants": true,
    "comparison": true,
    "max_cart_units": 80,
    "fulfillments": ["physical", "license", "download"]
  }
}
```

Omitted catalog switches default to true. The default total cart quantity is 20, configurable from 1 to 1,000. The default fulfillment set also includes `account`. A deployment must allow at least one fulfillment. Physical sales need shipping rules. Account OTP and renewal jobs need account fulfillment and the relevant feature. Disabling structured variants removes axes, option filters and the matrix editor. Legacy flat plans remain valid purchase identities. Disabling new sales must preserve paid receipts, acquired entitlements, payment reconciliation and reservation expiry. Hiding a category hides its subtree from navigation and filtering. To withdraw a product from all sale surfaces, unpublish the product or its plans.

## Data model and administration

`app/api/merchandising.py` applies staff authorization and records administrative writes. `app/services/merchandising.py` handles validation and atomic changes. `app/services/catalog.py` assembles public products in batches. The shared `/admin` route uses these tools for both the classic shop and the retail profiles. Search products by name, slug or SKU, then select a product. The staff product list uses 20 records per page.

1. In the catalog editor, create brands and attribute definitions. Give each a stable URL slug. Set the Persian label, group, order, unit and search, filter and comparison flags. Text, decimal, boolean, single choice, multiple choice, color, measurement and ISO date values are supported. Measurements require a unit.
2. Create categories in parent-first order. Set images, icons, descriptions, SEO, visibility, position and templates. Required fields apply to products directly assigned to the category. Multiple assignments combine their requirements. A template cannot suddenly invalidate existing products. Product categories have separate tables and routes from blog categories.
3. Create collections. Empty rules select manual membership. Rule collections evaluate category descendants, brand, IRR range, stock and discount constraints together on live data. Unassign manual members before switching to rules.
4. Save the product's brand, categories, manual membership and typed specifications. To remove an occupied category choose a replacement outside its subtree. The server locks the hierarchy, checks templates and rule dependencies, deduplicates memberships and moves children in the transaction. Reassign a brand or remove attribute references before deletion. Stores with storefront authoring can change public taxonomy slugs through the audited redirect-history operation. Attribute keys remain stable.
5. Upload product photos. Enter comma-separated values for each axis in the combination generator. Preview, adjust SKU, barcode, swatches, prices, cost, dimensions, weight and ordered gallery, then save. At most six axes and 250 rows are accepted per batch. Only photos from this product are valid. Duplicate combinations, duplicate SKU or barcode and fulfillment changes fail the batch. Use a fresh batch for more rows. Add stock per SKU or publish the protected file for a download. Publish after reviewing the storefront.

`Plan.id` remains the variant ID used by inventory, orders, links and digital access. The database enforces unique SKU and optional barcode. Legacy rows without SKU use their ID as display fallback. The matrix writes both a JSON option map and indexed option rows. Cost is staff-only. Stock uses unit records or a published download. Weight is in grams and dimensions in millimetres. Shipping still uses the configured zone fee. The detail selector updates price, eligibility, stock, swatch, gallery and `?plan=<id>`. Sold-out choices can still be viewed for restock alerts.

| API under `/api` | Purpose |
| --- | --- |
| `GET /catalog/navigation` | Visible categories, brands, collections and attributes |
| `GET /catalog/search`, `/catalog/suggest`, `/catalog/slugs`, `/catalog/plans/{id}` | Bounded discovery, autocomplete, sitemap pages and single-plan lookup |
| `GET /admin/catalog` | Staff definitions, including hidden records, rules and templates |
| `PUT /admin/catalog/{section}` | Create or update categories, brands, attributes or collections. Include the ID for edits. |
| `DELETE /admin/catalog/{section}/{id}?reassign={id}` | Checked deletion with optional category replacement |
| `GET` and `PUT /admin/catalog/products/{id}` | Private metadata lookup and product assignments |
| `PUT /admin/catalog/products/{id}/variants` | Atomic creation or update of the supplied rows |

## Discovery

The public grid and landing pages use SQL pagination. The response includes `items`, `total`, `page`, `page_size`, `facets` and `total_stock`. Pages start at 1 with 24 items by default, maximum 60. Pass `facets=false` for feeds that need neither facets nor stock totals. The legacy product lists retain the original response for clients without pagination. New consumers should use the bounded endpoints.

For example, `/api/catalog/search?category=clothing&option=رنگ:آبی&available=true&sort=price_asc&page=1` returns the first matching page. Repeat `attr=slug:value` or `option=axis:value` for alternatives within a key. Different keys must all match. Option, price, discount and stock predicates must hold on the same variant. Counts describe distinct products under all current predicates. A product in multiple children counts once at their parent. A published download counts as one available offer. Prices use IRR for Iranian shops. The existing token demo uses cents for discovery and retains its separate pricing path. Sort by relevance, ascending or descending price, popularity, rating when reviews are enabled, date or stock.

Search accepts up to 120 characters and 12 words. It normalizes Persian and Arabic characters, digits and marks. PostgreSQL uses functional trigram indexes when available. With no matches, alphabetic terms of at least four characters can use word similarity. SQLite registers a normalization function and uses substring matching. Autocomplete returns up to eight products. Full filters live in the URL. The storefront exposes `/categories/[slug]`, `/brands/[slug]`, `/collections/[slug]` and `/compare-products?item=slug&item=slug` for up to four items. Existing product, purchase and editorial comparison URLs remain available.

## Settlement and operations

All rial arithmetic stays integral. PostgreSQL money fields use BIGINT. A single JSON amount is capped at 9,007,199,254,740,991 IRR to preserve JavaScript integer precision. Aggregate totals beyond the safe range travel as decimal strings. Display toman with the final rial digit preserved. See [provider constraints and test procedure](checkout.md). Final transfer eligibility depends on the merchant terminal, shipping, taxes and the gateway limit. Never split an oversized payment automatically.

The server checks the cart total quantity, current product and fulfillment permissions, availability, address, quote digest and payable amount at reservation. Retry the same intent with the same idempotency key. A conflict requires a new quote and buyer review. The stock endpoint accepts up to 50,000 units per request subject to transport limits. Both that endpoint and CSV or JSON imports insert in chunks of 500. Checkout reserves units together per plan. Each purchased unit retains labels, SKU, barcode, chosen options, price, allocated charges and applicable access duration. Old lines lacking option snapshots remain readable. Physical and license products need no subscription term.

Only public navigation metadata is cached by profile and switches. A post-commit version change invalidates the 120-second cache. Cache failure falls back to querying the database for navigation. A failed invalidation can leave navigation stale until expiry. Production still requires Redis for authentication, counters and worker leases. Stock, quotes, private orders and access payloads stay outside this cache. Requests carry `X-Request-ID` and log the route template, method, status and elapsed time. Worker tasks run in separate sessions under a renewable ownership lock. A failed job is reported after other jobs have run.

## Merchant operations

See [merchant administration](merchant-administration.md) for role scopes, template files, daily procedures, accounting definitions and rollout checks. The permission boundary is FastAPI. The Next.js server component at `src/app/admin/page.tsx` selects sections from session permissions, deployment features and enabled merchant modules. The storefront routing layer leaves this route and staff activation available across profiles. Components share the RTL shell, alerts, dialogs, tables and paging. The original catalog and order query links still work. Classic support, replacement, moderation and editorial controls remain available where enabled.

All paths below are relative to `/api`. Never cache authenticated HTML, order details, imports or exports in a shared cache.

| Contract | Responsibility |
| --- | --- |
| `/admin/merchant`, `/search`, `/account`, `/settings` under that namespace | Authorized queues and discovery, self service and optimistic settings writes. `MerchantConfig` is per deployed profile. A revision mismatch returns 409. `/store/identity` exposes an explicit public projection. |
| `/admin/staff`, `/staff/activate`, `/admin/customers`, `/account/addresses` | `core/deps.py` combines fixed and custom roles. `api/people.py` manages invitation digests, session invalidation, private notes, saved addresses and searchable audit events. Legacy administrators without a role are owners. Customer operations exclude staff. |
| `/admin/catalog` and `/admin/products` | Stable IDs, draft, publish, schedule, archive, restore, duplication and batch prices. Draft visibility continues through `Product.is_active`. Legacy account pages may be restored ahead of their variants. Disabled variants stay unavailable to buyers. The worker runs `services/publication.py` for due publications and encrypted import expiry. |
| `/admin/imports/{kind}` | Templates, bounded file parsing, actor-owned batch history, column mapping, preview and transactional commit or discard. Exports apply both domain and export permissions. Stock rows use the same adjustment service as manual counts. |
| `/admin/operations` | Availability and movement ledger, warehouses, adjustments, order filters, dispatch, exchanges, staff notes, manual checkout, transaction review and filtered order CSV. Existing line endpoints handle return transitions and refunds. |
| `/admin/merchant/report`, `report.xlsx`, `journal` | Store-local IRR event processing, dimension groups, settlement groups, sales workbook and balanced journals. The file adapter registry is in `services/accounting.py`. Analytics, accounting and export permissions are checked separately. |

Stock records retain allocation IDs. Every physical addition uses bounded inserts. Plan and unit locks serialize counts and exclude reservations from transfers. Inventory lifecycle changes record movements in the same transaction. Database triggers prevent rewriting the ledger. Opening and closing counts are derived from availability deltas, excluding internal transfers. History begins at upgrade. The plan cost and receipt cost fallback are resolved at order allocation. Old unknown costs stay null. Monetary reports group by payment and refund event time, never by the latest price. Journal exports cover sales, discounts, returns, freight and tax. Exchange costs affect profit separately from receipts.

Runtime switches govern file operations, reporting, accounting and multiple warehouses. Store features, allowed providers, fulfillment types, route sets and external credentials remain deployment-controlled. Merchant shipping overrides require a valid profile baseline and are included when checking the buyer's quote. Keep the same vault key for credentials, customer records and pending imports. Never use a profile switch to repurpose a populated database.

## Iranian ecommerce infrastructure (Phase 3)

See [Iranian providers](iranian-providers.md) for live activation requirements and [checkout](checkout.md) for Zarinpal v4 and COD settlement rules. Profile validation in `app/core/store.py` and `frontend/next.config.ts` supports `"cod"` inside `providers` (restricted to non-USDT stores with `"physical"` fulfillment) and permits `"sms"` inside `features` for reusable profiles such as `retail` alongside `hooshcard` (keeping `"ai"`, `"telegram"`, and `"bnpl"` exclusive to `hooshcard`).

| Domain | Modules & contracts under `/api` |
| --- | --- |
| Iranian mobile auth & account linking | `/auth/methods`, `/auth/mobile/request`, `/auth/mobile/verify`, `/auth/migrate-mobile`, `/auth/mobile/recover`, `/account/phone/request`, `/account/phone/verify`, `/account/email`, `/account/preferences`, `/cart/guest/otp/verify`. Normalizes Iranian mobiles (`09\d{9}`) across Persian/Latin digits, enforces server-side resend cooldowns, OTP expiry, attempt lockouts, and configurable `combined` / `mobile_only` / `email_only` modes (staff/admins keep email sign-in). Strictly separate from digital purchased-account OTP (`services/otp.py`). |
| Locations, addresses & postal check | `knowledge/iran_locations.json` (31 provinces `IR-00`..`IR-30`, 497 validated cities), `services/locations.py`, `services/postal_verification.py`, `/locations/iran`, `/locations/iran/provinces`, `/locations/iran/search`, `/locations/postal/verify`, `PUT /account/addresses/{key}`, `POST /account/addresses/{key}/default`. Format checks (`format_only`) are strictly distinct from authoritative GNAF verification (`verified`). |
| Advanced shipping engine | `services/shipping.py` supports backward-compatible `zones` plus `methods`: flat, weight, volumetric, quantity, order-value, and combined pricing; province/city/postal-prefix overrides; free-shipping thresholds; product/category subtree filters; local pickup; Jalali scheduled time slots with capacity; multi-group `shipping_snapshot`; and proportional `cod_fee` allocation. |
| Carriers & tracking | `services/carriers/{base,manual,tipax,iran_post,service,barcode_svg}.py` and `api/carriers.py`. Adds `/admin/carriers/status`, write-only AES-256-GCM `/admin/carriers/credentials/{provider}`, `/admin/carriers/quote`, idempotent `/admin/carriers/shipments`, `/status`, `/cancel`, `/reconcile`, printable RTL Code-128 SVG labels (`/admin/carriers/shipments/{id}/label`), `/orders/{id}/tracking`, and rate-limited PII-redacted `/shipments/track`. `iran_post` fails closed (`contract_required`) without contracted HTTPS credentials. |
| Zarinpal v4 & COD | `services/payments.py` audits v4 endpoints (`request`, `verify` `100`/`101`, HTTP 400 rejection vs 503 transient errors, `inquiry`, `unVerified`, `reverse` `-61`/`-62`). Production startup blocks any `"rial"` store missing a valid 36-char UUID `ZARINPAL_MERCHANT_ID`, `ZARINPAL_SANDBOX=false`, or HTTPS `PAYMENT_CALLBACK_BASE`. Adds `/payments/{id}/check`, worker recovery (`recover_interrupted_zarinpal`), `POST /admin/operations/payments/{id}/resolve` (`fulfill`, `credit_wallet`, `reverse_gateway`, `external_refund`), `PaymentRefund` ledger (`refund_shipping`), and `POST /admin/operations/cod/{id}`. |
| Notification automation | `services/sms.py` (Kavenegar, Melipayamak, SMS.ir v1, Mock without logging OTPs) and `services/notifications.py` (15 Persian event templates with safe `{{variable}}` whitelists, HTML escaping, DB overrides, `dedupe_key`, per-channel `_delivered` retries, marketing opt-out, and SMS stock alerts via `StockAlert.phone`). Admin endpoints under `/admin/notifications/templates`, `/preview`, `/health`, and `/retry-failed`. |

## Marketing and storefront (Phase 4)

Use the [theme and handoff guide](theme-development.md) for client implementations. The `retail` and `mehr` examples enable storefront authoring, campaign management and customer experience. `commerce.retention` opts a deployment into the retention module. The merchant must enable individual reward and outreach policies at runtime. Wallet credit and vouchers also require the wallet provider. HooshCard keeps its classic storefront and legacy routes. Existing optional modules keep their own gates.

| Domain | Contracts and behavior |
| --- | --- |
| Authoring | `/api/admin/storefront/pages/{key}` requires marketing access and an expected version. A write appends a validated revision. The public `/api/storefront/pages/{key}` serves the effective revision, switching at the scheduled UTC instant. A later draft does not disturb an existing schedule. Restore copies a historical revision into a new draft. The authenticated preview uses the same server renderer and requests no analytics. |
| Theme and media | `StoreFrame` reads identity and published appearance separately. CSS semantic and component variables and a typed home composition preserve the shared catalog and order interfaces. The CMS uses explicit section types and Markdown. Its media library validates, decodes and re-encodes photos as WebP and retains media referenced by revisions. Storefront media URLs are public assets. |
| Promotions | `/api/admin/promotions` manages scheduled rules, coupon codes, targeting, stacking and reports. The quote and reservation services recalculate exact whole-rial discounts and reject changed intents. An eligible category can match a descendant. Buy X Get Y rewards eligible quantities already in the cart. Bundle components use existing variants. The reservation and per-line allocation snapshots drive tax, payments and refunds. Releasing a reservation restores its usage capacity. Prior discounts and discounts refunded with a line stay distinguishable in reporting. |
| Cart | `/api/account/cart` persists per-buyer active and saved lines with optimistic revisions. Guest storage is browser-local. The login merge is bounded and replay-safe. Saved rows never enter a quote. Checkout consumes only the matching cart revision in the order transaction. Existing shipping, stock, Zarinpal verification, wallet and COD rules still apply. Customer notes are encrypted and omitted from public records. |
| Retention | `/api/admin/retention` and `/api/account/retention` expose settings, entitlements and transaction history. Paid eligible merchandise accrues points after promotion allocations. Refunds adjust retained value and prior awards. The worker handles expiry and queues recovery and re-engagement for opted-in registered buyers, rechecking eligibility at send time. Finance-issued gift codes are customer-bound, expire and can be claimed once. Where enabled, point and gift redemption credit the existing IRR wallet. |
| Customer experience | `/wishlist`, `/dashboard/experience` and product detail use opt-in wishlists, device-local viewing history, moderated Q&A, real category or merchant relationships, and thresholded settled co-purchase data. Product reviews can require verified purchases, support moderated photos and surface rating distributions and responses. Restock alerts remain separately configurable. |
| Search and privacy | `/sitemap.xml` indexes bounded product and article shards. Filter and sort URLs request no indexing. Clean paginated lists have their own canonical URLs. Products expose offers and published ratings where present. Catalog URL renames reserve old slugs against stable IDs and update dependent collection rules in the same transaction. The CMS supplies page metadata and social images. Optional first-party traffic counters store a day, area and count, respect the visitor's preference, and bypass collection for GPC and DNT. |

## Specialized industries (Phase 5)

`commerce.industries` is a typed deployment allowlist. It defaults to empty. New profiles use the existing merchant settings, physical and digital fulfillment types, roles, IRR ledger and settlement. [Preset configuration and operating limits](industry-presets.md)

| Domain | Contracts and behavior |
| --- | --- |
| Physical extensions | `/api/industry/products/{id}` serves validated product detail. `/api/admin/industry/products/{id}` requires catalog access. Records use stable shared product and variant identities. Category templates power discovery and comparison. Stock receipts under `/api/admin/industry/stock` require inventory permission. Batch dating and serial uniqueness apply to physical stock. |
| Pricing and production | Cart items accept typed customization selections. The engine prices them in whole rials alongside base merchandise, campaign allocations, freight and tax. Checkout requests store a fingerprint and the paid line stores an encrypted receipt snapshot. `/api/admin/industry/production` advances made-to-order units before dispatch. Warranty and traceability records remain accessible through the owner order contract. |
| Furniture quotations | `/api/account/industry/delivery-quotes` and `/api/admin/industry/delivery-quotes` bind a time-limited, merchant-priced freight offer to the buyer, location, variant and quantity. The regular cart validates authorization, applies the allowed shipping rule and exposes the final payable amount. Successful reservation binds the quote to its order in the same transaction. |
| Digital goods | `/api/admin/digital` handles staged chunk uploads, immutable stored versions and access policies. Paid order lines retain their asset ID. The private library issues expiring file tickets and the streaming endpoint checks ownership, refund state, expiry and limits. [Storage and legacy migration](digital-goods.md) |
| Grocery | `/api/account/grocery` and `/api/admin/grocery` implement measured variants, lots, pick proposals, approvals and local fulfillment. Checkout accepts an approved, buyer-owned request, prices its exact agreed amounts and consumes the reservation with the shared order. [Quantity and payment rules](grocery.md) |
| Courses | `/api/courses`, `/api/account/courses` and `/api/admin/courses` attach published courses to shared download products. Reserved lines snapshot the course and access duration. Verified paid non-refunded lines establish student access. [Curriculum, protected media and limitations](courses.md) |

## Upgrade procedure

Back up the database, vault key and deployment configuration, and test restore in isolation. Rehearse on a copy with historical orders. Schedule time for PostgreSQL column rewrites and index creation. From `backend`, run `python -m alembic upgrade head` followed by `python -m alembic check`. The chain after photos is `d0e1f2a3b4c5` for money and snapshots, `e1f2a3b4c5d6` for catalog tables, brand backfill and plan fields, then `e2f3a4b5c6d7` for inventory and optional search indexes. If extension creation is restricted, ask the database operator to install pg_trgm before migrating for accelerated search.

Phase 2 continues from `e2f3a4b5c6d7` through `f1a2b3c4d5e6` for staff and customers, `f2a3b4c5d6e7` for warehouses, order costs and operational records, `f3a4b5c6d7e8` for publication and import batches and `f4a5b6c7d8e9` for merchant configuration and report indexes. Phase 3 adds `g1a2b3c4d5e6`, introducing `carrier_shipments`, `provider_credentials`, `payment_refunds`, and `notification_templates` plus nullable/defaulted columns on `users` (`marketing_email_opt_in`, `marketing_sms_opt_in`, `failed_cod_count`), `shipments` (`shipping_method_id`, `shipping_method_name`, `shipping_snapshot`, `postal_verification_status`, `cod_fee_irr`), `order_lines` (`shipment_group`, `cod_fee`, `refunded_amount`), `stock_alerts` (`phone`), and `notifications` (`phone`, `dedupe_key`). Existing units default to the primary warehouse. The migration does not infer past costs, alter settled amounts or replace identifiers. Downgrade checks protect populated records (`carrier_shipments`, `payment_refunds`, COD orders) and restricted identities.

Phase 4 continues through `phase4_promotions`, `phase4_retention`, `phase4_experience` and `phase4_storefront`. The promotion migration adds money allocations, cart state and order note storage. The next migrations add reward ledgers, customer interaction records and versioned storefront data. Rehearse the full chain on an isolated database with historical orders. A populated Phase 4 downgrade requires restoring the matching pre-upgrade backup. Before rollback, record published content changes, active promotions, new settlements and reward activity so the merchant can reconcile them.

Phase 5 continues through `phase5_digital`, `phase5_grocery`, `phase5_courses` and `phase5_industry`. Back up private storage with the database and vault key. Stage the migration, validate old asset and order IDs, and check historic receipts before accepting sales. The schema migration does not rewrite encrypted digital content. Run the separate legacy conversion on a backed-up deployment and audit the result. Downgrade guards protect populated Phase 5 data. Restore a matching pre-upgrade database and object snapshot for populated rollback, then reconcile subsequent purchases and refunds. [Digital conversion procedure](digital-goods.md)

Deploy matching API, worker, bot where enabled, and web build. Verify readiness, a historical invoice, product links and checkout. Do not seed a live database. Downgrades can discard catalog data and are guarded against populated metadata, snapshots and out-of-range values. Prefer restoring the matching pre-upgrade backup and application release if rollback is necessary. Reconcile any payments received after that backup before reopening.
