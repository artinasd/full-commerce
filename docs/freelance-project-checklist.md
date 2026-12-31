# Freelance Ecommerce Project Scoping & Handover Checklist

## 1. Pre-Acceptance Discovery Questions (Ask Before Quoting)

1. **Business Model & Catalog**: Physical, digital downloads, license keys, accounts, grocery (weighted/substitutions), or online courses? Approximate SKU and variant count?
2. **Design Expectation**: Standard theme (`hooshcard`, `mehr`, `clothing`, `gadgets`), brand-tokenized existing theme, or **custom Figma design**?
3. **Fulfillment & Shipping**: Own courier / manual tracking, Tipax e-Tipax contract, Iran Post B2B contract, scheduled Jalali time slots, local pickup, or volumetric/custom freight quotes?
4. **Payment & Operations**: Is Zarinpal terminal already approved (36-char UUID, active bank account, eNamad)? Will they offer Cash on Delivery (COD)? What is their per-transaction IRR ceiling?
5. **Authentication & Notifications**: Email-only, mobile OTP, or combined? Which SMS provider (Kavenegar, Melipayamak, SMS.ir) and approved lookup templates do they already have?
6. **Data Migration**: Existing Excel/CSV/WooCommerce/Instagram catalog? Photos, SKUs, prices (rial vs toman confusion!), stock levels, or historical orders to import?
7. **Storage & Bandwidth**: For digital goods/courses, estimated total GB and concurrent learners (local VPS vs Iranian S3-compatible bucket)?
8. **Legal & Tax**: Terms, privacy policy, return window, eNamad, VAT/tax rules, official invoice header details?
9. **Hosting & Maintenance**: Dedicated VPS vs shared VPS, domain/DNS ownership, backup retention target, and monthly maintenance retainer?

## 2. Included via Configuration vs Separate Custom Quotation

### Reusable via Configuration (Base Package)
- Isolated merchant profile, branding, Persian RTL theme selection (`hooshcard` / `mehr` / `clothing` / `gadgets`)
- All 14 industry starter presets (catalog attributes, variants, templates, shipping rules)
- Shared cart, Zarinpal v4 checkout, optional COD, IRR wallet, coupons/campaigns, loyalty/retention, reviews/Q&A, wishlists, CMS pages & menus, blog, SEO/sitemaps
- Multi-warehouse stock, batch/expiry (cosmetics/grocery), serial/warranty (electronics), made-to-order customization & production queue (handmade/jewelry/furniture)
- Manual carrier workflow with Code-128 labels, Tipax OM v3 adapter, SMS adapters (Kavenegar/Melipayamak/SMS.ir), SMTP TLS, Jalali sales reports & balanced accounting exports
- Scoped staff roles (9 built-in + custom), CSV/XLSX import/export, account export & anonymization, encrypted daily backups

### Requires Separate Quotation (Custom Work)
- Custom Figma UI/UX design implementation & bespoke homepage/header/footer components
- Custom third-party ERP / live accounting API (Sepidar, Holoo, Mahak) sync beyond CSV/XLSX journal exports
- Iran Post contractual B2B API or GNAF integration once merchant supplies official contract/API docs
- Video transcoding / HLS / DRM / CDN integration for high-scale online courses
- Live payment gateways other than Zarinpal (outside core project scope) or BNPL provider adapters
- Multi-vendor marketplace, B2B tiered wholesale contracts, or shared-DB SaaS multi-tenancy
- Large-scale legacy database ETL migrations (>500-row batches / custom WooCommerce scrapers)
- Dedicated performance load-testing on client hardware, custom SLA/24x7 on-call, and external pentesting

## 3. Pre-Launch Acceptance Checklist

- [ ] Merchant `store.json` verified (name, domain, contact, logo, accent, terms, privacy, features, providers)
- [ ] `shipping.json` reviewed by merchant and `"demo": false` set
- [ ] `.env.production` generated with unique `SECRET_KEY`, `JWT_SECRET`, `VAULT_KEY`, `POSTGRES_PASSWORD`, `BACKUP_PASSPHRASE` (backed up off-server!)
- [ ] DNS + Let's Encrypt HTTPS verified; HSTS, CSP, `nosniff`, `X-Frame-Options` headers present
- [ ] Zarinpal live UUID configured, `ZARINPAL_SANDBOX=false`, server IP whitelisted for `reverse.json`, low-value live payment test approved & reconciled
- [ ] SMTP TLS password-reset & verification emails tested in real inbox
- [ ] SMS OTP & transactional template tested (if `"sms"` enabled)
- [ ] Owner account created via `create-admin`; client staff invited with least-privilege roles (no demo seed in production!)
- [ ] Product catalog, variants, stock, photos, SEO metadata, and CMS legal pages reviewed on 375px / 768px / 1440px
- [ ] Full encrypted backup taken, off-host sync configured, cron scheduled, and restore drill verified
- [ ] `scripts/verify-deployment.sh` passed cleanly

## 4. Client Handover Deliverables

- [ ] Persian [merchant-user-guide.md](merchant-user-guide.md)
- [ ] Scoped admin invitations sent (owner password transferred securely; never sent over plain chat)
- [ ] Summary of enabled capabilities, external provider contracts, and renewal dates (domain, VPS, SSL, SMS, S3)
- [ ] Written maintenance & upgrade agreement (response times, backup drill cadence, custom change rates)
