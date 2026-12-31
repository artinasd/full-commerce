# New Client Onboarding Guide

This guide covers taking a new Iranian merchant from initial scoping to a verified, isolated staging and production store using the single maintained codebase.

## 1. Prerequisites

- Linux VPS (production/staging) with Docker Engine, Docker Compose plugin, Bash, GnuPG (`gpg`), `python3`, and ports `80` and `443` open.
- Merchant domain pointing to the VPS IP (A/AAAA DNS records).
- Client-approved branding assets (logo SVG/PNG/WebP, accent hex color, legal terms, privacy policy, contact email, Persian store name, headline, description).
- Local workspace with Python 3.12 (`backend/.venv`) and Node 24 (`frontend/node_modules`).

## 2. Choose an Industry Preset

List available presets from `backend/`:

```powershell
.\.venv\Scripts\python.exe -m app.cli preset
```

Available presets: `retail` (general multi-category), `handmade`, `cosmetics`, `jewelry`, `boutique`, `books`, `license-keys`, `digital-accounts`, `mobile-accessories`, `furniture`, `electronics`, `downloads`, `large-fashion`, `grocery`, `online-courses`.

## 3. Scaffold the Merchant Store and Isolated Deployment Config

### Option A — Interactive Onboarding

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.cli onboard --interactive
```

### Option B — Flag-based Onboarding

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.cli onboard `
  --profile rose-beauty `
  --preset cosmetics `
  --name "رویش بیوتی" `
  --domain rosebeauty.ir `
  --contact support@rosebeauty.ir `
  --theme mehr `
  --accent "#7a3b4e" `
  --cod `
  --storage s3
```

### Option C — Config-file Onboarding

Create `client.json`:

```json
{
  "profile": "rose-beauty",
  "preset": "cosmetics",
  "name": "رویش بیوتی",
  "domain": "rosebeauty.ir",
  "staging_domain": "staging.rosebeauty.ir",
  "contact": "support@rosebeauty.ir",
  "theme": "mehr",
  "accent": "#7a3b4e",
  "cod": true,
  "production_shipping": false,
  "storage_backend": "local",
  "sms_provider": "kavenegar"
}
```

Then run:

```bash
python -m app.cli onboard --config client.json
```

### What `onboard` Generates

1. Public profile manifest under `frontend/stores/<profile>/`:
   - `store.json` (identity, locale, theme, providers, features, typed `commerce` flags)
   - `shipping.json` (for physical stores; marked `"demo": true` until `--production-shipping` or manual merchant review)
   - `merchandising.json` (categories, attributes, brand starter)
   - `catalog.json` (development preview seed only — never seed production!)
2. Private isolated deployment directory under `deployments/<profile>/` (gitignored, POSIX mode `0600`):
   - `.env.staging` (fresh random secrets, `ZARINPAL_SANDBOX=true`, isolated DB/user)
   - `.env.production` (fresh independent secrets, `VAULT_KEY`, `BACKUP_PASSPHRASE`, `ZARINPAL_SANDBOX=false`, isolated DB/user)
   - `caddy-shared.conf` (reverse proxy block for shared multi-merchant VPS Caddy)
   - `onboarding.summary.json` (non-secret checklist summary)

> **Important:** Back up `deployments/<profile>/.env.production` (especially `VAULT_KEY` and `BACKUP_PASSPHRASE`) in a password manager immediately. Losing `VAULT_KEY` makes encrypted inventory, customer notes, addresses, and provider secrets permanently unreadable.

## 4. Customize Branding and Legal Copy

1. Place the client logo under `frontend/public/stores/<profile>.svg` (or `.webp`/`.png`) and update `logo` in `frontend/stores/<profile>/store.json`.
2. Review and replace `terms`, `privacy`, `headline`, and `description` with client-approved Persian copy.
3. For custom Figma visuals, follow [custom-theme-development.md](custom-theme-development.md).
4. Review and customize `frontend/stores/<profile>/shipping.json` with real Iranian provinces, cities, weights, free-shipping thresholds, pickup locations, and scheduled slots. Set `"demo": false` **only** after the merchant signs off on real rates.

## 5. Single-Command Local Development Preview

Windows (PowerShell):

```powershell
.\scripts\dev-store.ps1 cosmetics rose-beauty
```

Linux/macOS (Bash):

```bash
bash scripts/dev-store.sh cosmetics rose-beauty 3000 8000
```

This creates the profile (if missing), migrates an isolated SQLite preview DB (`backend/preview-rose-beauty.db`), seeds sample products, starts FastAPI and Next.js on localhost, and uses safe local mock payments/SMS.

## 6. Migrate Client Products

1. Never run `app.cli seed` on production.
2. Create the merchant owner securely inside the deployed API container:
   ```bash
   docker compose -p shop-rose-beauty-production -f deploy/vps/docker-compose.merchant.yml \
     --env-file deployments/rose-beauty/.env.production \
     exec api python -m app.cli create-admin --email owner@rosebeauty.ir
   ```
3. Use `/admin` → **ورود و خروج اطلاعات** (Import/Export) with the provided Persian CSV/XLSX templates (`docs/samples/`):
   - Import categories/brands/attributes first (or via `/admin` Catalog editor).
   - Import products (max 500 rows / 32 columns per batch; formulas blocked).
   - Import variants and initial stock counts (duplicate SKUs/barcodes/serials rejected automatically).
   - Upload product photos (auto-re-encoded to WebP) and verify private downloads if digital goods are enabled.

## 7. Staging Verification & Handover

1. Fill in Zarinpal sandbox/live Merchant ID, SMTP TLS credentials, SMS API key/template, and carrier credentials per [provider-configuration.md](provider-configuration.md).
2. Deploy staging using [deployment-production.md](deployment-production.md).
3. Run a full end-to-end acceptance test (signup, browse, cart, coupon, shipping fee, Zarinpal sandbox verify, order receipt, admin dispatch/tracking, return/refund, backup + restore drill).
4. Invite the merchant's team via `/admin` → **کارکنان** using scoped roles (never share the owner password).
5. Deliver the Persian [merchant-user-guide.md](merchant-user-guide.md) and complete [freelance-project-checklist.md](freelance-project-checklist.md).
