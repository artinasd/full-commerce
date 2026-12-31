# Merchant administration

[راهنمای فارسی کار با پنل](merchant-quickstart.fa.md)

This guide covers Phase 2 of the reusable commerce framework. Older numbered guides cover the original shop. Use the same profile for the API, worker and Next.js build and isolate every merchant's data and credentials. See [architecture](ecommerce-architecture.md), [profiles](store-profiles.md), [checkout](checkout.md) and [verification](ecommerce-progress.md).

Phase 4 adds the **بازاریابی** panel group where enabled. Follow the [theme and content handoff](theme-development.md#hand-the-storefront-to-its-merchant) for homepage editing, preview, publication, revisions, legal pages, menus and indexing. Use **کمپین‌ها** for automatic rules, coupon codes and campaign reporting. Use **وفاداری** for points, membership, referrals, customer tags, outreach and vouchers. Use **تجربهٔ مشتری** for proposed answers and curated product relationships. Review moderation remains in **دیدگاه‌ها**.

Enabled Phase 5 profiles add specialty catalog and production controls, digital release and download reports, grocery queues and course authoring. The existing catalog, inventory, order and analytics permissions apply. See [industry setup and operations](industry-presets.md) for role-specific handoff and developer presets.

## Opening the shop

1. Rehearse the upgrade below. Bootstrap an owner from the deployed backend with `python -m app.cli create-admin --email operator@example.com` using the correct work address. Protect the owner login. Review existing administrators immediately because they retain owner authority.
2. Sign in at `/login` and open `/admin`. The desktop menu collapses. On a phone, use the menu button. Search with Ctrl+K or the search control. Use the bell to open a live work queue. The account menu controls appearance, sign-out and profile changes. A password change requires the current password and invalidates sessions.
3. In **تنظیمات فروشگاه**, check the trading and legal names, logo, accent, address, tax identifier, public contacts, social links and invoice footer. Review the invoice print preview and the public store. The retail header and contact information use runtime identity. Where storefront authoring is enabled, editors can publish metadata and choose a bundled appearance in **محتوا و ظاهر**. Domain, default theme assets, classic storefront copy and provider credentials come from deployment configuration. The panel reports configuration presence and sandbox mode. It cannot certify a terminal or show its secrets.
4. Choose operational modules and low-stock and delivery alerts. Accounting exports also require reporting. Shipping changes are available only with a configured delivery baseline. Review zones, fees, thresholds and taxes with the merchant before accepting purchases. A changed quote requires buyer review. Configure SMTP and other transport credentials outside the panel. Keep the worker running for notifications, scheduled publication and import expiry.
5. Invite staff using **همکاران و دسترسی**. Verify the recipient before sharing a private activation link. Email delivery can be selected when SMTP is configured. Each invitation is single use, expires after 24 hours and requires an unused work email. Cancel unclaimed invitations before reissuing. A manually delivered invitation leaves email verification outstanding.

### Access model

| Built-in role | Scope in addition to the dashboard |
| --- | --- |
| Owner | All permissions, including roles, invitations, staff access and searchable audit history |
| Manager | All except ownership and staff administration |
| Product manager | Catalog, pricing and related exports |
| Inventory manager | Stock, warehouses and related exports |
| Fulfillment staff | Orders, packing, shipment and return processing |
| Customer support | Customer profiles and support where enabled |
| Marketing manager | Content, moderation and analytics |
| Accountant | Orders, finance, analytics and exports |
| Analyst | Analytics and report exports |

Owners can define custom roles. Use the smallest set of permissions that supports the job. Downloading data requires both its underlying permission and export access. Refunds and reconciliation require order and finance access. Manual orders require orders and customers. Suspending customers requires separate customer-status authority. The dashboard hides restricted information. The API resolves current permissions for each authenticated request. Session revocation also covers refresh tokens. Changes to a custom role invalidate affected users' sessions and pending invitations. Owner assignment, demotion and suspension are excluded from the panel. Keep a documented recovery path with the deployment operator.

Reactivating a suspended customer requires a fresh login. Customer search includes segments and tags. Customer records show contact verification, order history and retained IRR spend. Use private notes for support context. Do not enter credentials or card details in notes. Staff and buyer address books use encrypted storage and support 20 saved addresses where physical delivery is enabled. Saved-address changes leave historical shipments intact. Guests retain their own order identities and private recovery links. An email match does not grant access to another person's order. Handle exported customer files as personal data and restrict local copies.

## Catalog and stock

- In **محصولات**, create the taxonomy, assign attribute templates and reorder sibling categories by dragging or using the ordering controls. Save the order. Create a draft using a lasting slug. Use the formatting controls and preview for safe Markdown text. Add features, search metadata, a gallery and per-variant photographs. Set category values and generate a matrix, then check each SKU, barcode, fulfillment type, price, cost, weight, photos and stock. Price changes apply to the selected variants with a check against the previous values.
- Preview a draft privately. Publish immediately or schedule a draft using browser-local time. The server stores the instant in UTC. Each worker pass takes up to 100 due products with active eligible plans. Inspect overdue drafts for disabled or missing variants and worker failures. Archiving hides a product. Restoring returns it to draft. Duplicating copies supported definitions, variants and photographs with new identities. Supply new SKUs, barcodes, files and stock. Purchased goods retain their original identities.
- In **موجودی و انبار**, select the warehouse, scan or enter a barcode or SKU and choose one or more physical variants. Record receipts with supplier, reference and unit cost in rials. For a count correction, enter the final **available** count excluding reservations. For other adjustments, enter the positive number moved. Supply a reason. Review differences in **مغایرت‌ها**. Refresh and recount if the expected count changes. Correct mistakes with a new movement. The ledger forbids editing and deletion.
- Existing stock starts in `main`. Enable additional warehouses before creating one. Transfers move available units only. Checkout draws from the shared pool by plan. Use the recorded picking location. A store with available, reserved or sold units outside the primary warehouse cannot turn off warehouse mode. The valuation uses receipt cost where recorded and otherwise flags plan-cost estimates and missing costs. A blank threshold inherits the store default.
- Use individual entry for account credentials or license keys. Batch entry supports JSON and CSV and the account line format `email|password|totp_secret|notes`. Batch credential entry accepts valid rows and reports invalid ones. Retry just the invalid rows. The unit list excludes secrets. Keep credentials, issued keys and protected files out of product workbooks. Upload encrypted downloads separately.

## Excel and CSV

Use **ورود و خروج فایل** to get Persian templates, upload a file, map columns and preview. Check the sample, row actions and errors. Correct mapping or upload a corrected file, preview again and confirm. Only the uploader can resume a pending batch from history. A changed record or stale revision requires a fresh preview. Commit repeats validation under lock. A failed workbook does not partially apply its rows. Applied and discarded batches lose their encrypted contents. Pending contents expire after seven days and are purged by the worker. History retains counts and status.

| Files | How rows are matched |
| --- | --- |
| [Products XLSX](samples/products.xlsx) · [CSV](samples/products.csv) | Existing ID, immutable slug or an existing SKU. New products start in draft. |
| [Variants XLSX](samples/variants.xlsx) · [CSV](samples/variants.csv) | Variant ID or SKU. Supply the parent slug for a new variant. Options use a JSON object. |
| [Inventory XLSX](samples/inventory.xlsx) · [CSV](samples/inventory.csv) | Physical SKU, warehouse ID, final available count and reason. |
| [Customers XLSX](samples/customers.xlsx) · [CSV](samples/customers.csv) | Registered customer ID or matching contact. Use one contact for a new customer. Imports cannot replace an existing contact, verify identity, change roles or merge guest orders. |

Try products, then variants, then inventory in a disposable retail store. Use whole rials. Keep phone numbers, SKUs and barcodes as text to preserve leading zeroes. Use a single sheet without macros, formulas or external links, or UTF-8 CSV. Limits per file are 2 MiB, 500 data rows, 32 columns and 12 MiB of expanded workbook data. Downloads use 500-row pages and UTF-8 BOM for CSV. Check row counts and avoid concurrent edits while paging large exports.

## Orders and payments

Search **سفارش‌ها** by order, customer or item details. Use filters to isolate pending orders, shipments, returns and reviewed payments. Open an order to check the timeline, delivery, transaction references and notes. Print the branded invoice or packing slip. Use filtered CSV exports for up to 50,000 lines at once.

- A manual order reserves stock for an active account by email through the normal rial quote and checkout service. The buyer completes payment. A staff order does not authorize or capture funds. Cancel only unpaid, unverified pending orders and record the reason.
- Select processing units to group in a parcel or dispatch selected orders. Record carrier and tracking and confirm delivery. Unselected units remain pending. Review return requests, reply and inspect received goods before choosing whether to restock. Replace a received physical return with a different unit of the same model or an eligible equal-price rial model. HooshCard account replacements use the dedicated workflow.
- For a cart refund, use the original unit's settled amount. A wallet refund credits the original wallet. For external payments first complete and verify the actual refund with the provider. Record its unique reference and reason in the shop. Check remaining access, stock and the buyer's invoice. Direct subscription refunds, disputes, referral reversals and fractional unit refunds still need manual settlement. Revoke externally issued credentials or keys separately.
- Review exceptions against provider records. Store the reconciliation result and evidence. This appends a decision without changing the historical payment, granting goods or transferring money. Keep provider receipts. Investigate mismatches before closing them. See [checkout operations](checkout.md).

## Reading and exporting reports

Choose the inclusive Persian date range in **گزارش‌ها**. API dates and export keys use Gregorian ISO days in the store timezone, up to 366 days. Sales are paid IRR order lines. Pending, review, cancelled and expired orders are excluded. Refunds fall on the refund date, even if the purchase was earlier. Merchandise gross precedes direct discounts. Net subtracts discounts and returned merchandise. Shipping and tax are shown separately, net of reversals. Average order value uses merchandise after discounts at sale, rounded to the nearest rial.

Receipt cost takes precedence over plan cost at allocation. A missing cost leaves aggregate cost and profit unknown. A recorded zero is valid. A refunded unit reverses cost only if restocked. Replacements recognize incremental cost on dispatch. Historical prices are never reconstructed from today's catalog. Category and brand analyses use current classification, choosing the first assigned category in display order to avoid counting the same line twice. Product groups use stable product IDs.

Acquisition counts first paying accounts. A repeat buyer has prior purchases or buys multiple times during the interval. Each guest identity is counted separately. Abandonment measures expired or cancelled unpaid cart orders. Anonymous browsing carts are unavailable. Unit turnover uses net non-download units divided by average available opening and closing stock. Inventory history begins at migration, so avoid earlier turnover comparisons. Low stock is a live snapshot, with up to 100 variants in the report. Settlement rows group verified payments by gateway, purpose and currency. Reconcile them against actual bank payouts independently.

Download the sales workbook or configure unique clearing, sales, discount, returns, freight and tax account codes and export a balanced sales journal in CSV or XLSX. Review the date and account mapping, verify debit and credit totals, and test in a copy of the accounting application. Split exports exceeding 200,000 journal rows into shorter periods. Preserve order and line IDs for reconciliation and avoid importing overlapping periods twice. The adapter interface in [accounting.py](../backend/app/services/accounting.py) renders files. Vendor-specific formats can implement `JournalAdapter` and register in `ADAPTERS` with a matching API and UI option. Direct sync and automatic bank matching are outside this workflow.

## Upgrade and rollback

1. Stop writes and workers. Back up the database, vault key, deployment settings and matching release. Test a restore in isolation. Keep private backups and exports access-controlled.
2. Install the pinned backend dependencies. From `backend`, run `python -m alembic upgrade head` and `python -m alembic check`. Confirm head `phase5_industry`. Allow time for schema locks and indexes. Never seed a live store.
3. Deploy matching backend, worker, web build and any enabled bot. Confirm readiness. Check the owner list, role restrictions, customer access to an old purchase, historical invoice, physical counts, settings, dashboard and worker schedule. Reconcile any payment activity during maintenance before reopening.
4. Downgrade guards protect restricted staff, private records, operational history, publication metadata, merchant settings, `carrier_shipments`, `payment_refunds`, and COD orders. Rehearse downgrades on an unused copy only. For a populated shop restore the matching pre-upgrade backup and release, reconcile subsequent payment, inventory and customer activity and recheck access before taking orders. Never disable ledger protection to force a downgrade.

## Phase 3 Iranian operations

- **Auth, addresses & GNAF**: Under **تنظیمات فروشگاه → احراز هویت و نشانی‌های مشتریان**, configure `combined` / `mobile_only` / `email_only` login (admins retain email login), OTP cooldown/TTL/attempts, mobile-verified guest checkout, building number/national ID/PO-box rules, and GNAF mode (`off`, `advisory`, `required` — requires live GNAF config).
- **Advanced shipping & carriers**: Edit `zones` and collapsible **روش‌های ارسال پیشرفته** (pricing mode, free-over threshold, province/city filters, estimates, COD toggle, active state). Configure `default_carrier`, enabled carriers (`manual`, `tipax`, `iran_post`), sender origin addresses, and write-only encrypted credentials (`PUT /api/admin/carriers/credentials/{provider}` for `tipax`, `iran_post`, `gnaf`, `sms`). Inside **سفارش‌ها → جزئیات و پردازش**, book outbound shipments with **ثبت در حامل و صدور برچسب** and open printable RTL Code-128 SVG labels.
- **COD & payment review**: On COD-eligible stores, configure minimum/maximum order IRR, flat/percentage fees, eligible provinces/cities/methods, guest/verified-phone rules, open-COD cap, and failed-delivery threshold. Use **ثبت وصول و تحویل در محل** (requires finance permission) or **ثبت عدم تحویل** on pending COD orders. For `payment_review` transactions, use the action buttons (`تحویل سفارش`, `شارژ کیف پول`, `ریورس درگاه`, `ثبت استرداد بانکی`). On returned physical lines, choose whether to include or exclude the shipping share when recording a refund.
- **Notifications & templates**: Under **اعلان‌ها → قالب‌ها و کانال‌ها**, edit Persian email/SMS templates with safe `{{variable}}` validation, toggle per-event channels, run live HTML-escaped previews, inspect SMS/SMTP health, and bulk-retry non-auth failed messages. See [Iranian providers](iranian-providers.md) for live provider setup.

