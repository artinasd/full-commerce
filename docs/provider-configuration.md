# External Provider Configuration Guide

This project runs cleanly with deterministic mock/fixture adapters in local development, and **fails closed** in production (`ENVIRONMENT=production`). No live monetary transactions, SMS sends, or carrier bookings are executed during automated CI or local tests.

## 1. Zarinpal v4 (Primary Payment Gateway — In Scope)

International payment gateways and foreign fiat settlement (USD/EUR) are outside project scope. Zarinpal v4 is the production payment baseline.

| Env Variable | Required in Prod | Description |
| --- | --- | --- |
| `ZARINPAL_MERCHANT_ID` | Yes (for `"rial"` stores) | Exact 36-character UUID merchant ID from Zarinpal panel |
| `ZARINPAL_SANDBOX` | Yes (`false`) | Startup fails if `true` in production |
| `PAYMENT_CALLBACK_BASE` | Yes (`https://...`) | Public HTTPS base URL matching the store domain |
| `ZARINPAL_MIN_IRR` | Default `1000` | Minimum gateway transaction (whole IRR) |
| `ZARINPAL_MAX_IRR` | Default `1000000000` | Maximum gateway transaction (adjust down if terminal cap is lower) |

**Checklist before going live:**
1. Verify merchant terminal activation and actual per-transaction max IRR limit in Zarinpal.
2. Whitelist your VPS **outbound static IP** in Zarinpal for `reverse.json` (without whitelisting, instant reversals return `-62`).
3. Confirm callback URL `{PAYMENT_CALLBACK_BASE}/api/payments/zarinpal/callback` resolves over HTTPS through Caddy directly to `api:8000`.
4. Test one low-value real payment (with merchant approval), verify `ref_id` in Zarinpal panel, check the order invoice, and confirm reconciliation.
5. Reversals older than 30 minutes return `-61`; handle those via Zarinpal panel / Shaba refund and record via `POST /api/admin/operations/payments/{id}/resolve` (`external_refund`).

## 2. SMTP Email (Account Recovery & Transactional Mail)

| Env Variable | Description |
| --- | --- |
| `SMTP_HOST` / `SMTP_PORT` | Mail server host and port (typically `587` TLS or `465` SSL) |
| `SMTP_USERNAME` / `SMTP_PASSWORD` | SMTP authentication credentials |
| `SMTP_FROM` / `SMTP_FROM_NAME` | Verified sender address and merchant Persian display name |
| `SMTP_USE_TLS` / `SMTP_USE_SSL` | At least one must be `true` in production (certificate validation is enforced) |

Test **both** password-reset and email-verification links end-to-end against a real inbox (check SPF/DKIM/DMARC deliverability).

## 3. Iranian SMS Providers (OTP & Transactional Alerts)

Requires `"sms"` in the profile's `store.json` `features`. `SMS_PROVIDER=mock` is blocked in production.

- **Kavenegar (`SMS_PROVIDER=kavenegar`)**: `SMS_API_KEY`, approved Lookup `SMS_TEMPLATE` (token parameter), `SMS_SENDER` line for transactional texts.
- **Melipayamak (`SMS_PROVIDER=melipayamak`)**: `SMS_API_KEY` (console API key), `SMS_SENDER` line number.
- **SMS.ir v1 (`SMS_PROVIDER=smsir`)**: `SMS_API_KEY` (`x-api-key`), numeric `SMS_TEMPLATE` (`templateId` with `Code` parameter), numeric `SMS_SENDER` (`lineNumber`).

Check provider health and credit balance in `/admin` → notifications health panel.

## 4. Shipping Carriers & Postal Verification

All provider secrets entered in `/admin` are encrypted at rest with AES-256-GCM (`VAULT_KEY`). Changing a provider's `base_url` requires owner (`staff`) permission and enforces HTTPS + SSRF protection.

- **Manual (`manual`)**: Always ready out of the box. Supports printable RTL Persian labels with Code-128 SVG barcodes and public `/track`.
- **Tipax OM v3 (`tipax`)**: Requires an e-Tipax organizational contract, `TIPAX_USERNAME`, `TIPAX_PASSWORD`, `TIPAX_API_KEY`, and `TIPAX_SANDBOX=false` in production (startup fails closed if live Tipax credentials are paired with `TIPAX_SANDBOX=true`). Configure an accurate origin address in `/admin` → settings.
- **Iran Post (`iran_post`)**: Requires a B2B postal contract (`قرارداد سامانه‌های پستی`) or licensed aggregator supplying `IRAN_POST_BASE_URL` (HTTPS), `IRAN_POST_API_KEY` (or username/password), `IRAN_POST_CONTRACT_ID`, and `IRAN_POST_SHOP_ID`. Until supplied, health check reports `contract_required` and refuses fake bookings.
- **GNAF Postal Verification (`gnaf`)**: Requires contractual HTTPS `GNAF_API_URL` and `GNAF_API_KEY`. Structural 10-digit checks (`format_only`) are never promoted to authoritative `verified`.

## 5. Private Object Storage (Iranian S3-Compatible for Digital Goods & Courses)

For large digital files or courses, prefer an Iranian S3-compatible bucket (e.g., ArvanCloud, Liara, or MinIO) instead of local Docker volumes:

| Env Variable | Example |
| --- | --- |
| `DIGITAL_STORAGE_BACKEND` | `s3` (or `local`) |
| `DIGITAL_S3_ENDPOINT` | `https://s3.ir-thr-at1.arvanstorage.ir` (HTTPS required in prod) |
| `DIGITAL_S3_BUCKET` | `merchant-private-files` (private bucket — never public-read!) |
| `DIGITAL_S3_PREFIX` | `private` |
| `DIGITAL_S3_ACCESS_KEY` / `DIGITAL_S3_SECRET_KEY` | Scoped bucket IAM keys |
| `DIGITAL_S3_ADDRESSING_STYLE` | `path` or `virtual` |
| `DIGITAL_S3_SSE` | `AES256` (if supported by provider) |

Confirm uploads, streaming byte-range (`206`) downloads, and refund revocation directly against the target bucket before launch.

## 6. Verification Boundary Reminder

In this workspace, all external providers (Zarinpal v4, Kavenegar/Melipayamak/SMS.ir, Tipax OM v3, Iran Post, GNAF, SMTP, S3) are verified with deterministic mocks/transports. Real credentials and live smoke tests must be executed with explicit client authorization on the target server prior to accepting paying customers.
