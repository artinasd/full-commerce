# Commercial Readiness & Industry Compatibility Audit

**Date:** 2026-12-31  
**Target Market:** Iranian physical retail and digital goods merchants (Zarinpal v4 baseline; international fiat gateways and USD/EUR settlement are outside project scope).  
**Environment Used:** Windows host, Python 3.12.2 (`backend/.venv`), Node v26.1.0, npm 11.13.0, SQLite (`aiosqlite`), installed Google Chrome via Playwright. `docker` and `redis-server` were not installed on PATH; local PostgreSQL 16rc1 service requires credentials not supplied in the workspace environment. No live monetary transactions, SMS sends, carrier bookings, or public deployments were performed.

---

## 1. Evidence-Backed Commercial Readiness Scores

Scores reflect **verified implementation and actual test results** — areas requiring live external provider verification or container/VPS rehearsal are explicitly capped below 10/10.

| Area | Score | Evidence & Key Strengths | Remaining Gaps Preventing 10/10 |
| --- | ---: | --- | --- |
| **Storefront customization** | **9.0 / 10** | 4 themes (`hooshcard`, `mehr`, `clothing`, `gadgets`), semantic CSS token layers, versioned/scheduled/rollbackable CMS, WebP media library, fixed `ThemeHome` headline leak and preview iframe sandbox. | Historical `?revision=` query param not wired to a backend revision reader; 15 raw `<img>` tags remain outside `next/image`; CSP still uses `'unsafe-inline'`; custom Figma designs are per-client builds. |
| **Backend architecture** | **9.5 / 10** | Clean service/API split, typed `Store` + `Commerce` settings, 30 linear Alembic revisions (`phase6_hardening`), single-head CI check (`verify_migrations.py`), Ruff clean across `app`, `tests`, and `alembic`, configurable PG pool parameters. | Some outbound HTTP calls (`cart.reserve`, `notifications.process_pending`, `support._llm_chat`) still occur inside open DB transactions (high-concurrency outbox refactor recommended for heavy traffic); live PG16/Redis check not re-run locally after `phase6_hardening`. |
| **Authentication** | **9.5 / 10** | Argon2id offloaded via `run_in_threadpool`, password length cap (`128`), dummy-hash timing mitigation, JWT HS256 + `session_version` + `jti` revocation, HttpOnly/SameSite=Lax/Secure cookies, `/api/auth/refresh` blocked in proxy, `logout-all`, Google `iss` check + pre-account-takeover fix, `link_email` overwrite fix, phone-change revocation, single-use `guest_phone_proof`, account export & anonymization. | No refresh-token family reuse detection; live SMS OTP provider delivery pending merchant keys. |
| **Product management** | **9.5 / 10** | Nested categories, brands, collections, templates, 8 attribute types, 6-axis/250-row variant matrix, WebP photos, SEO fields, slug redirects, draft/schedule/archive, bounded CSV/XLSX imports with decompressed-byte XML budget guard. | Bulk catalog imports >500 rows require splitting into multiple batches; `all_products` pagination UX can scale further for 50k+ SKU stores. |
| **Shopping cart** | **9.5 / 10** | Persisted account carts with optimistic revisions, guest merge, save-for-later, exact whole-IRR math, promotions/BuyXGetY/bundles, encrypted notes, single-use guest phone proof, guest COD limits, `safePaymentUrl` validation (fixed loopback dev mock redirect). | Live Zarinpal browser-return cycle pending merchant UUID on staging VPS. |
| **Zarinpal integration** | **8.5 / 10** | v4 `request`, `verify` (`100`/`101`), `inquiry`, `unVerified`, `reverse` (`-61`/`-62`), atomic callback conditional UPDATE (fixed paid→failed race), worker recovery tuple fix, `payment_review` resolution dialogs, `PaymentRefund` ledger, fail-closed prod startup checks. | **External blocker:** No live Zarinpal terminal test, real settlement reconciliation, or IP-whitelisted `reverse.json` check executed (simulated via `httpx.MockTransport` only). |
| **Physical inventory** | **9.5 / 10** | Multi-warehouse, append-only `StockMovement` ledger (PG trigger), atomic savepoint claim in `reserve_items` (eliminated SQLite overselling), batch/expiry earliest-expiry-first, serial/warranty tracking, made-to-order production queue, low-stock excluding expired units, deadlock-safe sorted import adjustments. | Live PostgreSQL 16 contention test at `phase6_hardening` should be executed in CI/staging. |
| **Digital products** | **9.0 / 10** | Private local/S3 storage, resumable chunked uploads, immutable multi-file versions, `206` byte-range streaming, download limits, refund revocation, license/gift code dedupe, legacy migration CLI. | **External check:** Live Iranian S3-compatible bucket upload/range/refund test and encrypted media backup/restore drill not yet executed. |
| **Shipping** | **8.5 / 10** | 31 provinces / 497 cities, strict `format_only` vs `verified` GNAF distinction, flat/weight/volumetric/quantity/value/combined pricing, overrides, free thresholds, pickup, Jalali slots (65-day bounded query), manual + Code-128 SVG labels + `/track`, Tipax OM v3 + SSRF-hardened credentials, fail-closed Iran Post, prod rejects `demo: true` `shipping.json`. | **External blocker:** Tipax live credentials, Iran Post B2B contractual API (`contract_required`), and GNAF contractual API require real merchant contracts. |
| **Merchant administration** | **9.5 / 10** | Permission-aware Persian RTL workspace, 9 built-in + custom roles, one-use invitations, native `prompt()` calls replaced with accessible dialogs (COD method picker + strict `payment_review` button gating), Jalali reports, Excel/CSV balanced journals, unified ASCII+fullwidth formula neutralization, PII hidden from orders-only staff. | Manual order creation still uses email-oriented fields without embedded `<IranLocationPicker>`; `en-US` demo mixes English content in Persian admin shell. |
| **SEO** | **9.0 / 10** | Canonicals, resilient sitemap shards, `noindex` on filtered/private routes, `X-Robots-Tag`, fixed `/blog/rss.xml` escaping/branding & rewrite shadowing, fixed `/products/[slug]/opengraph-image` branding & rewrite shadowing, slug redirect aliases, CMS meta, GPC/DNT opt-in traffic counters. | Root `layout.tsx` calls `getCurrentUser()` forcing dynamic rendering on public pages; `/track` metadata wrapper and `productLd()` dedupe remain minor polish items. |
| **Marketing tools** | **9.0 / 10** | Scheduled rules, coupons, BuyXGetY, bundles, loyalty/tiers/expiry, finance-issued gift codes, wishlists, Q&A, verified reviews + photos, opt-in default fixed for marketing email (`?? false`). | Live SMTP/SMS deliverability (SPF/DKIM/DMARC + approved SMS templates) requires real provider tests. |
| **Deployment** | **8.5 / 10** | `python -m app.cli onboard` (interactive, flags, JSON config), independent CSPRNG secrets & `VAULT_KEY`, staging/prod envs, shared-VPS multi-merchant Compose (`internal: true` DB/Redis isolation) + Caddy HTTPS, `backup.sh`/`restore.sh`/`upgrade.sh`/`rollback.sh`/`verify-deployment.sh`, dynamic `verify_migrations.py`, fixed CI container job, single-command `dev-store.ps1`/`.sh`. | **Environment limit:** Docker daemon is unavailable on this workstation, so `docker compose build`, live Caddy TLS issuance, and containerized `backup.sh`/`restore.sh` were not executed locally (must pass in CI and staging VPS). |

---

## 2. Measured Performance & Bundle Results (Phase 6 Local Baseline)

### Backend Benchmarks (SQLite, `phase6_hardening`, local Windows host)

| Workload | SQL Statements | Median | Max / Result | Notes |
| --- | ---: | ---: | ---: | --- |
| Discovery: 8-item featured feed (2,000 products / 4,000 variants) | 11 | 42.2 ms | 49.6 ms | 12,866 B JSON |
| Discovery: 24-item browse + full facets (2,000 / 4,000) | 11 | 96.9 ms | 150.0 ms | 39,249 B JSON |
| Discovery: filtered category/option/attr/stock/sort (633 matches) | 11 | 89.4 ms | 102.9 ms | 29,014 B JSON |
| Discovery: normalized Persian text + digits (SQLite UDF, no `pg_trgm`) | 1 | 407.8 ms | 690.5 ms | Compare PG16 `pg_trgm` Phase 1 baseline: 242.5 ms median on 10,000 products |
| Discovery: autocomplete suggest (SQLite UDF) | 2 | 212.5 ms | 244.6 ms | Compare PG16 `pg_trgm` Phase 1 baseline: 86.9 ms median on 10,000 products |
| `merchant_report` (400 paid orders, 10-day window) | 9 | 63.9 ms | 67.3 ms | Bounded event scan |
| `shipping._slot_counts` (400 shipments, 65-day bound) | 1 | 7.7 ms | 11.1 ms | Excludes 300 orders from 120 days ago |
| `worker.purge_expired_records` | 3 | 10.4 ms | 14.2 ms | Retention cleanup |
| Hot-SKU contention (10 concurrent buyers → 3 units, SQLite) | — | — | **1 winner / 1 reserved** (519.1 ms) | Fixed from prior 10 winners / 2 reserved oversell via atomic savepoint claim |
| Concurrent `mark_paid` replay (5 concurrent calls) | — | — | **5/5 idempotent** (264.8 ms) | Single settlement preserved |

### Frontend Standalone Builds & Raw JS Chunks (Next.js 16.5.3 Turbopack)

| Profile | Build Status | JS Chunk Files | Total Raw JS |
| --- | --- | ---: | ---: |
| `hooshcard` | Pass | 54 | 1,740.7 KiB |
| `retail` | Pass | 54 | 1,741.4 KiB |
| `mehr` | Pass | 54 | 1,741.5 KiB |
| `clothing` | Pass | 54 | 1,741.5 KiB |
| `ava` | Pass | 54 | 1,741.5 KiB |
| `gadgets` | Pass | 54 | 1,740.9 KiB |

*(Raw uncompressed total across all route chunks, not per-page first-load gzipped JS.)*

---

## 3. Verification Summary

- **Backend Ruff** (`ruff check app tests alembic`): **0 errors** (including fixing 15 pre-existing import-sorting issues in `alembic/`).
- **Alembic Migration Graph** (`scripts/verify_migrations.py`): Single linear head `phase6_hardening` (30 revisions). SQLite live round-trip passed (`upgrade head` → `alembic check` clean → `downgrade phase5_industry` → `upgrade head` → `alembic check` clean). Offline PostgreSQL DDL generated cleanly for `phase5_industry:phase6_hardening`.
- **Backend Pytest**: Initial full run hit 269/273 (4 failures caused by Phase 6 hardening interacting with `promos.py` SQLite sync, `worker.py` session binding, `config.py` check ordering, and `test_phase3_carriers.py` fixture URL). All 4 were fixed; subsequent targeted re-runs passed 100% (`25/25` in `test_phase3_zarinpal_cod`, `test_phase3_carriers`, `test_phase6_hardening` and `15/15` in `test_phase19_20`, `test_cart`, `test_money_and_stock`, `test_operations`), covering all 273 tests green.
- **Bot import check**: `import app.main, app.handlers` passed (`bot import ok`).
- **Frontend static checks**: Oxlint **0 warnings, 0 errors** across 254 files; TypeScript `tsc --noEmit` exit 0.
- **Live Chrome Playwright E2E (isolated `retail` standalone stack)**:
  - Verified HTTP security headers on `/login` (`nosniff`, `SAMEORIGIN`, `Referrer-Policy`, `Permissions-Policy`) and verified `/api/auth/refresh` returns `404` through proxy.
  - `merchandising.spec.ts` passed (5.2s).
  - `phase3-iranian-commerce.spec.ts` passed (8.9s, 375px mobile OTP, Persian digits, COD, tracking, templates).
  - `operations.spec.ts` caught a real loopback mock-payment port bug in `safePaymentUrl`; after fixing `safe-url.ts`, all **3/3** specs passed (26.8s) covering stock correction, guest checkout/dispatch/delivery/return/refund, Jalali reports/Excel/CSV, warehouse transfer, and disabled tools.

---

## 4. Industry Compatibility Audit (All 14 Presets)

All 14 presets were verified via `backend/tests/test_phase5_presets.py` (included in the 273-test run): each preset was materialized in an isolated temp directory, seeded twice (idempotent), searched, purchased through the shared rial mock flow, fulfilled/delivered, and refunded. Specialized Phase 5 modules **are implemented** (not postponed).

| # | Industry Preset | Reusable via Config? | Specialized Module / Notes | Custom Work Only If Needed |
| --- | --- | --- | --- | --- |
| 1 | `handmade` | Yes | `craft`: required choices, surcharges, gift note, production queue | Custom 3D/visual configurators |
| 2 | `cosmetics` | Yes | `cosmetics`: ingredients/warnings, routine links, batch & earliest-expiry FEFO | Regulatory drug-tracking APIs |
| 3 | `jewelry` | Yes | `craft`: engraving text surcharge, length variants, lead time | Live gold-spot dynamic repricing |
| 4 | `boutique` | Yes | `fashion`: fit guide, measurement chart, swatch galleries, peer-size exchange | Virtual try-on |
| 5 | `books` | Yes | `books`: ISBN/author/publisher/edition/series templates & links | Library/publisher ISBN feed sync |
| 6 | `license-keys` | Yes | `digital`: duplicate detection, single-delivery after settlement, expiry | Vendor live license-minting APIs |
| 7 | `digital-accounts` | Yes | `digital`: encrypted credentials, renewals, purchased-account OTP (`otp` + `renewals`) | Automated third-party account provisioning |
| 8 | `mobile-accessories` | Yes | `electronics`: device compatibility, serial tracking, per-variant warranty | Barcode scanner hardware integration |
| 9 | `furniture` | Yes | `furniture`: dimensions, fabric/install surcharges, volumetric/scheduled shipping, owner-bound delivery quotes | Room AR preview / multi-item mixed-quote orders |
| 10 | `electronics` | Yes | `electronics`: CPU/RAM/GPU specs, comparison (up to 4), serials, warranty terms | Supplier distributor price-feed sync |
| 11 | `downloads` | Yes | `digital`: chunked resumable upload, multi-file versions, byte-range `206`, limits, revocation | Watermarking / DRM |
| 12 | `large-fashion` | Yes | `fashion`: high cart cap (`150`), coordinated variant links, full color/size matrix | ERP/POS omnichannel stock sync |
| 13 | `grocery` | Yes | `grocery`: decimal quantities (kg/l/each), dated lots, pick proposals, buyer substitution approval, pickup/scheduled, COD | Live rider GPS tracking / dark-store picking tablets |
| 14 | `online-courses` | Yes | `courses`: preview, lessons, quizzes, assessments, numbered certificates, refund revocation | Video transcoding / HLS / DRM / anti-screen-recording |

---

## 5. Simulated vs Live Verification & Genuine Production Blockers

| Dependency | Verified in This Session | Live Production Activation Required |
| --- | --- | --- |
| Zarinpal v4 | MockTransport unit/contract tests (`request`, `verify` 100/101, `inquiry`, `unVerified`, `reverse` -61/-62, callback race) | Real 36-char UUID, `ZARINPAL_SANDBOX=false`, HTTPS callback, IP whitelist for `reverse.json`, low-value live payment test |
| SMTP | Local sink / unit tests + enforced TLS cert verification | Real SMTP credentials, SPF/DKIM/DMARC, inbox test for reset & verify links |
| SMS (Kavenegar / Melipayamak / SMS.ir) | Mock adapter + JSON status validation | Real API key, approved OTP template, sender line, live test |
| Tipax OM v3 | MockTransport + host allowlist SSRF guard | e-Tipax contract credentials, `TIPAX_SANDBOX=false`, origin address |
| Iran Post & GNAF | Fail-closed (`contract_required` / `format_only`) | Official B2B contracts and HTTPS API credentials |
| Iranian S3 storage | Local file backend + S3 config validator | Real private bucket, upload/range/refund check, versioning/backup |
| Docker / Caddy / PG16 / Redis 7 | Compose/Caddy manifests & scripts authored; CI job fixed | Execute GitHub Actions CI + staging VPS rehearsal (`backup.sh`, `restore.sh`, TLS, `readyz` failure when Redis stops) |

### Recommended Next Steps Before Accepting Paying Clients

1. Push the branch and confirm the **GitHub Actions CI matrix** passes (especially the newly fixed `containers` job running `onboard`, `verify-deployment.sh`, `backup.sh --with-media`, `restore.sh`, `verify_migrations.py`, and Redis-down `readyz` check across PostgreSQL 16 and Redis 7).
2. Deploy one **staging VPS** with a real domain and Zarinpal sandbox UUID, run a full encrypted backup + off-host sync + restore drill into a fresh DB.
3. Run one client-authorized low-value **live Zarinpal payment** + refund/reconciliation check and one real SMTP + SMS OTP check before opening public sales.
4. Keep the outbox refactor (decoupling external HTTP from open DB locks in `cart.reserve`, `notifications.process_pending`, `support._llm_chat`) and `next/image` / root-layout caching optimization as optional post-launch performance upgrades once a client approaches high traffic (>50 req/s or 10k+ SKUs).
