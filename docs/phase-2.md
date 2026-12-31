# Phase 2 · Production stability

**Release status** — Ready for staging with synthetic data. Live payment and messaging acceptance still need the shop’s deployment and provider accounts. This phase keeps the existing single-shop digital subscription model.

## What changed

- Browser sessions use HttpOnly access and refresh cookies with API lifetimes. One web process shares overlapping refresh requests. The database atomically consumes each token. Password recovery revokes access tokens, remaining reset links and refresh tokens. Verification requires a deliberate click.
- The production API checks credentials, HTTPS origins, SMTP, shared Redis, PostgreSQL and configured gateways at startup. SMS login is hidden when unavailable. The default login form uses email. Development-only codes stay out of server logs.
- The home page shows real inventory and has its own canonical URL. Referral links open registration, and the web app remembers a validly formatted invitation code for seven days while browsing. Account pages show recent notifications, invoices, renewal controls and paginated order history. An API outage no longer becomes a zero balance or an empty catalog.
- A separate admin catalog includes unpublished products and disabled plans. Admins can restore them, edit sort order, search orders and customers, page through inventory, and import CSV or JSON. Purchase labels and the term survive catalog edits. Older orders use the labels available at migration. Editing a moderated review keeps its moderation status.
- Stock alerts validate the plan and deduplicate pending subscriptions. Both inventory entry paths notify waiting buyers for active items. Successful notification channels are recorded across ordinary retries. Authentication email payloads are encrypted in production and cleared at terminal delivery. Staff cannot read recovery links through notification endpoints. The optional support role grants access to tickets only.
- Compose isolates configuration by service and starts without Telegram by default. The API entrypoint owns migrations. The readiness check depends on the database and shared cache. Workers renew an owner-specific lease. Demo seeding is blocked in production, and admin bootstrap prompts for a password and refuses existing accounts.

## Evidence from local verification

| Check | Result |
| --- | --- |
| Backend | Ruff passed. 88 tests passed, including expired and reused links, moderation, hidden plans, partial delivery, a 501-order history and bounded comparisons over 1,000 synthetic items. |
| Database | PostgreSQL upgraded to `f6a7b8c9d0e1`. Alembic reported no drift. Four competing refresh requests returned one success and three rejections. |
| Storefront | TypeScript and the production build passed. Seven Playwright tests passed with Chrome, real local PostgreSQL, a loopback SMTP sink, simulated SMS and mock payment. The refresh test removes the access cookie to simulate expiry. |
| Recovery drill | PostgreSQL custom archive streamed through GnuPG and restored to a new database. Schema and record counts matched. All 21 restored demo inventory records decrypted. A failed dump left no partial archive. A local command adapter ran the database tools in place of Docker Compose. |
| Operations | Both Python environments passed dependency checks. Bot imports passed. Shared lease takeover, owner checks and counters passed against a Redis simulation with Lua. YAML and shell syntax were checked locally. |

## Staging checks before launch

1. Follow [deployment and restore](deployment.md) and [checkout migration](checkout.md). Keep the original vault key. Run the new CI workflow to verify real Redis, Linux images, Caddy configuration and container startup. Validate the public HTTPS origin, callback URLs and IP forwarding with independent clients. No live deployment was performed during this work.
2. Confirm delivery to a real mailbox, test SMS and the bot if enabled, and reconcile a controlled payment for each enabled gateway. Verify notifications after a worker restart. Delivery remains subject to provider behavior if a worker fails between external delivery and database commit.
3. Configure and monitor independent off-host backups. Review the store’s retention policy, historical authentication notifications and staff access before migration. New authentication mail protection does not rewrite archived backups.
4. Use one web process for the documented deployment. Coordinate browser refreshes across instances before adding web replicas. Comparison responses are bounded, but public catalog filtering still downloads the full catalog. Load-test larger datasets before scaling.

## Repeating the checks

Use Python 3.12 and Node 24. Install backend development dependencies with `pip install -c constraints.txt -e ".[dev]"` in `backend`. Run `python -m ruff check app tests` and `python -m pytest -q`. In `frontend` run `npm ci`, `npm run typecheck` and `npm run build`. The [CI workflow](../.github/workflows/ci.yml) contains the complete isolated browser harness, service checks and restore drill. The browser write tests require `E2E_DEMO=1`, a fresh seeded development database, the local mail sink and a disposable admin. Never point them at real customer data.

See [Phase 3](store-profiles.md) for merchant branding, languages and feature selection. See [Phase 4](phase-4.md) for multi-item checkout and digital delivery. See [Phase 5](phase-5.md) for shipping and returns. Bundle fulfillment remains separate work.
