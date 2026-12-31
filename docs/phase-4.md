# Phase 4 · Carts and digital delivery

For current merchant controls, permission requirements and IRR reports, see [merchant administration](merchant-administration.md).

One checkout can now contain multiple product variants and quantities. A cart has one buyer, one settlement currency, one reservation deadline and one payment at a time. Each unit has a separate line ID, fulfillment record and refund state. The original account checkout remains available for promotions and renewals.

## Try it locally

1. Follow the [Gadgets quickstart](store-profiles.md#try-the-second-shop-locally) with a disposable development database. If you already have the previous demo, run `python -m alembic upgrade head` and `python -m app.cli seed` with that database and profile selected. Seeding skips existing product slugs.
2. Open **Mix Kit**. Add Recording checklist and Studio app separately. The cart should show two editions for 5.50 USDT. Sign in and place one simulated order.
3. Download `sample.txt`, reveal the demo license and open the invoice. The sample key does not activate a real external service. Adding a Sound School pass to a cart buys fixed-term access. For renewable accounts use the direct purchase button instead.
4. Sign in as an operator in a separate browser. Find the order by its ID in the admin order search. Expand the delivery list. In the demo, enter a unique synthetic reference and reason for a refund on one item and confirm. Reload the buyer's order. That line should be unavailable, the other should still open, and the invoice should show the refund.

## Catalog and inventory

A plan is a purchasable variant. Existing plan IDs, public URLs and bot callbacks remain valid. Give each new variant a unique SKU or allow the API to assign one. The fulfillment type is fixed at creation. Use a new variant when changing what a customer receives. Editing prices, names or uploaded files affects future quotes. Historical lines retain their purchased terms.

| Fulfillment | Supply in admin | Customer access |
|---|---|---|
| `account` | Add one encrypted email and password per unit. Supply OTP fields when supported. | The order exposes the buyer's credentials and, when enabled, an OTP. Cart access ends after the variant duration. |
| `license` | Supply one `license_key` per unit. Use distinct real keys. | The buyer can reveal the key until the line is refunded. A key has no local expiration. |
| `download` | Upload a file of up to 2 MiB. Use a filename starting with a Latin letter or digit and containing letters, digits, spaces, periods, underscores or hyphens. | A buyer can download the purchased version during the variant duration. One copy per variant per cart. A published asset can serve multiple orders. |

Store private files through the authenticated admin upload. Files are encrypted with the inventory vault key in the database. Back up the database and keep its corresponding vault key separately. Previously uploaded versions are retained. The public demo catalog may include `demo_text` for sample files. Keep real files and credentials out of the profile directory.

## Checkout contract

- The web cart stores variant IDs, labels and quantities in browser storage under the store ID. It survives sign-in and reloads on that browser. It has no cross-device synchronization. A buyer must sign in to submit. Direct purchase and cart purchase are separate actions.
- Send `POST /api/cart/quote` with `{"items":[{"plan_id":"…","quantity":2}]}`. Combine duplicate variants. The profile's `commerce.max_cart_units` limits the sum of all quantities to 1–1,000 units, default 20. Quoting does not reserve stock. The response includes a quote ID, unit prices and totals for the payment methods all lines share. IRR amounts are whole rials. USDT amounts are hundredths of a token. See the [current transfer limits](checkout.md#phase-1-monetary-boundaries-and-snapshots).
- Send the same items, `quote_id`, `payment_method` and `expected_amount` to `POST /api/cart/checkout` with an `Idempotency-Key` of 8–128 characters. Reuse it for network retries of the same request. The server checks availability, current offers and aggregate limits before reserving every unit in one transaction. A 409 requires a fresh review. Carts use rial, wallet or crypto according to the profile. Promo codes and installments remain specific to direct checkout.
- Resume an issued link from the order. Only an initialization that failed before issuing payment instructions can be retried through `POST /api/orders/{order_id}/retry` with a new idempotency key. Up to five attempts share the original deadline. Never start another payment for a reported debit. Follow [settlement review](checkout.md#operations) for ambiguous or late payments.
- Cancellation and expiry release reservations still owned by that order. Verified payment with missing or reassigned stock goes to `payment_review`. An unfulfillable wallet debit rolls back. The buyer's line access endpoint checks ownership, fulfillment state and expiry on every request.
- Read `order.lines` for cart data. The parent plan ID and labels support older clients and identify the first variant and total unit count. A cart has one line per unit, including repeated variants. The bot links to the web for digital variants and cart deliveries.

## Refunds and reporting

An administrator can refund a delivered cart unit once. For a quantity of two, refunding one line retains access to the other. The refund is the full unit price. A wallet refund credits the original buyer exactly once. **For an external gateway, first complete and verify the refund with the provider.** Recording its unique reference in the shop does not transfer money. Retain the provider receipt and audit record.

Use `POST /api/admin/orders/{order_id}/lines/{line_id}/refund` with a reason and the external `reference` when applicable. Repeating the same reference on the same line is safe. Refunded units lose portal access and exposed stock stays disabled. Already downloaded files cannot be recalled. Revoke issued keys or account access at the issuer separately. Direct subscription orders, referral reward reversals, disputes and partial monetary amounts within one unit still require manual handling.

The analytics API returns `settlement_minor_units` by currency with gross delivered sales, refunds and net totals. Historical IRR-based reports continue using the recorded rial base. They are not a cash reconciliation across currencies.

## Upgrade and rollback

1. Take a verified [backup](deployment.md), pause writes and stop old workers. Test the upgrade against a restored copy. Do not mix the previous writer with the new schema.
2. Run `python -m alembic upgrade head` and `python -m alembic check` from the backend. Revision `a7b8c9d0e1f2` assigns previous plan IDs as SKUs, preserves existing order and payment IDs, and maps each historical order to one account line. Missing historical labels, duration or SKU remain null in line snapshots. Use the existing payment rows for the attempt history.
3. Compare order and payment counts, buyer balances, allocated inventory IDs and currency totals against the backup. Investigate any missing terms before relying on them for support. The following query should return no rows.

```sql
SELECT o.id
FROM orders o LEFT JOIN order_lines l ON o.id = l.order_id
GROUP BY o.id, o.amount_irr, o.currency, o.amount_usdt
HAVING COUNT(l.id) = 0 OR SUM(l.amount_irr) <> o.amount_irr
   OR SUM(l.amount) <> CASE WHEN o.currency = 'USDT'
                            THEN ROUND(o.amount_usdt * 100) ELSE o.amount_irr END;
```

4. Rebuild the web app, deploy the API and worker together, then test checkout, cancellation, delivery and recovery before reopening sales. Before adopting new commerce data, `python -m alembic downgrade f6a7b8c9d0e1` returns to the previous schema. The migration refuses to discard carts, digital assets or custom variants. After new sales, preserve and reconcile all new transactions before any restore. Never overwrite current customer records with an old backup.

## Verification

Run the backend tests and the [multi-profile CI workflow](../.github/workflows/ci.yml). The isolated PostgreSQL service checks race two checkout intents for the last three units, replay each key and confirm release after cancellation. Browser tests cover the original purchase flows and cart delivery. Staging still requires live provider acceptance, real mail, containers and the backup/restore drill. [Phase 5](phase-5.md) adds physical shipping, destination taxes, returns and guest checkout. Stores still use separate databases.
