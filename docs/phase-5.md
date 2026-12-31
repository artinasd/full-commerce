# Phase 5 · Physical goods and guest checkout

Stores can sell physical variants alongside the [digital products from Phase 4](phase-4.md). A single cart uses one destination, one currency and one payment. Each physical unit has its own stock allocation, tracking number, return decision and refund record.

See [merchant administration](merchant-administration.md) for warehouse transfers, parcel grouping, exchanges, operational permissions and invoice branding.

## Try a shipment

1. Start the [Gadgets demo](store-profiles.md#try-the-second-shop-locally) with a disposable database, local SMTP sink and worker. If upgrading a demo, run `python -m alembic upgrade head` and `python -m app.cli seed` with that profile selected.
2. Open **Arc Wireless** and add the Graphite edition. Choose California. One sample headset costs 10.00 USDT, with 5.00 shipping and 0.80 tax for a total of 15.80 USDT. These figures are fictional.
3. Enter synthetic delivery details and use **Check out as guest**. The private order page and the email link both show the order. The demo uses simulated payments. No parcel leaves the shop.
4. Sign in as an administrator in another browser. Search orders by order number. Open **Delivery**, enter the carrier and tracking number, then mark the unit shipped. Confirm delivery only after receiving confirmation.
5. On the buyer's order page, enter a reason and request a return. In admin, approve with return instructions or decline with a reason. After inspecting the returned unit, confirm receipt and optionally return it to stock. Record the refund separately.

## Configure a new shop

Place `shipping.json` beside `store.json` in the selected store directory. Start with [Gadgets](../frontend/stores/gadgets/shipping.json) for regional rates or [HooshCard](../frontend/stores/hooshcard/shipping.json) for a countrywide rate. Restart the API and worker after edits. A missing file disables physical checkout. Invalid files fail startup. All demo files have `demo` set to true, which hides physical variants and disables physical checkout in production. Existing orders keep their saved terms.

| Setting | Meaning |
|---|---|
| `demo` | Keep true for test rates. After replacing the rates and reviewing the merchant's policies, use false for live sales. |
| `guest` | Enable guest checkout for physical-only baskets with an external payment method. Wallet payments, mixed baskets and digital purchases require sign-in. |
| `return_days` | Whole days from each unit's confirmed delivery, from 0 to 365. Zero disables self-service return requests. |
| `zones` | One to 500 destinations. Each has a unique uppercase country or country-region ID, such as `IR` or `US-CA`, and a customer-facing `label`. Countrywide and regional rules for the same country cannot overlap. |
| `irr`, `usdt_cents` | One flat fee per order in whole rials and hundredths of a USDT respectively. Provide both. The shop also tracks an IRR reporting total on USDT orders. |
| `tax_bps` | Additional percentage on the physical price of each unit. 100 basis points means 1%. The server rounds each unit half up to the payment currency's smallest supported unit. Shipping and digital lines are excluded. |

Add a physical variant in the product editor, assign a SKU and price, then add a quantity of stock. Omit duration for physical goods and permanent licenses. The compatibility field saves zero for new timeless plans and the order line has no access term. Each unit reserves separately. A failed or expired unpaid order follows the [cart reservation rules](phase-4.md). Payment releases digital items immediately and moves physical items into preparation. Repricing, changing the destination or changing the policy requires a fresh quote.

An authenticated operator can send `{"plan_id":"…","quantity":1200}` to `POST /api/admin/inventory` for physical units. Alternatively supply `items` for existing clients and individually keyed stock. Each request accepts at most 50,000 units, written in batches of 500 in one transaction. Reconcile the stock count before retrying an interrupted submission. The CSV and JSON importer keeps its row-level errors for invalid digital items.

The invoice and order page show the shipping fee and tax. Each physical unit carries its tax and an equal share of shipping. The first units absorb any leftover minor units. A refund covers the full recorded amount of that unit, including its share of tax and shipping. An unshipped refund releases stock. Once shipped, the merchant must record delivery, approve the return and acknowledge receipt before issuing a refund. Keep damaged items out of stock. Wallet refunds credit the buyer automatically. **For external payments, refund at the provider first**, then record the confirmed reference once per unit. The app does not send money to the provider.

## Access and operations

- The order saves an encrypted address snapshot. Keep the vault key with the database backup. Only authorized order readers and shop administrators can see delivery details. The guest email is never used to sign into or attach a registered account.
- The storefront uses HttpOnly cookies for guest access. An emailed link carries a bearer secret in the URL fragment. Opening the link exchanges it for order-specific cookies and clears the fragment. Treat the full link as private. Avoid recording it in analytics or support logs. Access lasts 180 days from purchase, extended as needed through 30 days after the saved return window ends. A new browser needs the email link.
- Clients talking directly to the API should send a fresh random 32-byte secret encoded as 64 lowercase hex characters in `X-Guest-Token` with `POST /api/cart/guest`. Reuse the same secret and `Idempotency-Key` for retries of that checkout only. Send the secret on order, invoice, payment, cancellation, retry and return requests. Never put it in a query string.
- The merchant handles carrier selection, tracking updates, delivery confirmation, inspection and external refunds. The selected delivery area determines the tax rate. The app has no carrier or postal verification service, automatic tax determination, shipping labels or automated return postage. Check the merchant's markets, tax treatment, refund rules, address handling and delivery promises before enabling sales.

## Upgrade and verification

Back up PostgreSQL and the vault key. Run `python -m alembic upgrade head` and `python -m alembic check` from the backend using the target profile. Revision `b8c9d0e1f2a3` adds shipments and zero-default charges to existing lines. Deploy the API, worker and rebuilt frontend together. Before physical data exists, `python -m alembic downgrade a7b8c9d0e1f2` restores the Phase 4 schema. The downgrade refuses to discard physical variants or shipment records.

Run `python -m pytest -q` in the backend. The [shipping tests](../backend/tests/test_shipping.py) cover access, pricing, mixed carts, idempotency, return deadlines and refunds. The [browser suite](../frontend/e2e/shipping.spec.ts) uses the isolated [CI stack](../.github/workflows/ci.yml) with synthetic addresses, local mail and simulated payments. Complete the [staging checks](phase-2.md#staging-checks-before-launch) with real merchant settings before launch.
