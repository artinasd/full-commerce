# Grocery and local delivery

Enable `grocery` in the store's `commerce.industries` and keep `physical` in `commerce.fulfillments`. Use a Persian rial or toman profile and a Zarinpal terminal. An eligible COD policy can also be activated through the existing merchant settings.

## Set up the catalog and inventory

1. Create a physical variant in the shared catalog. Set the variant price per kilogram, litre or item. A variant with available or reserved ordinary inventory must clear those allocations before it can move to grocery quantities.
2. Open **مدیریت خواربار** in the merchant workspace and enter the variant ID. Set its unit, quantity increment, minimum and maximum. Kilograms and litres can use up to three decimal places. Individual items use whole numbers. Buyers request multiples of the increment. An actual weight or volume can use more precision within the minimum and maximum.
3. Enter each received lot with its merchant label, quantity and optional expiry date. Dates use the YYYY-MM-DD format and are interpreted in the store's time zone. Expiry is the first day the lot cannot be used. Quarantine any lot that should stop selling before its expiry. Grocery lots are tracked separately from ordinary unit inventory. Catalog availability counts how many minimum-size portions remain across eligible lots.
4. Configure `shipping.json` or the approved merchant shipping override. Define scheduled delivery and pickup methods, with service areas by province, city, zone or postal prefix. Set a minimum merchandise amount per method. For scheduled delivery, set weekly closed days, lead hours, horizon, slot capacity, surcharges and an optional `same_day_cutoff_hour` in the store's local time. Reuse the stock-aware cart and the existing method and address validation.

Catalog permission controls unit settings. Inventory permission controls lot receipt and quarantine. Order permission controls picking, packing and shipping. Finance permission remains necessary to record COD collection or refunds.

## Prepare and deliver an order

1. A signed-in buyer opens a grocery variant and requests quantities. They can allow the merchant to propose substitutes. The request shows estimated merchandise prices and starts with a 24-hour preparation window.
2. In the merchant pick queue, enter the measured quantity for every requested line. Use a replacement variant only when the buyer allowed it and the same selling unit applies. Saving the proposal holds the quantities from the earliest-expiring eligible lots first. The buyer then has two hours to approve the actual quantities, replacements and merchandise amounts.
3. The buyer opens the same checkout used by the rest of the storefront. They select a scheduled slot or pickup and review the exact final total including any shipping and tax. Checkout validates the selected area against the actual delivery address, checks lot expiry against the delivery date and enforces the current slot capacity. PostgreSQL serializes reservations for a selected slot.
4. Zarinpal receives the confirmed whole-rial amount. An eligible COD order freezes the same final total before delivery. No estimate opens a payment attempt and no difference is collected without the buyer confirming a final checkout amount. The buyer's ordinary saved basket remains available for regular purchases.
5. The merchant marks the verified or eligible COD order packed, assigns the courier or pickup location and enters a tracking reference. The shared order page shows shipment status and tracking. For prepaid orders, record delivery in the grocery queue. For COD, record collection and delivery through the standard order finance action.

The application stores quantities as integer thousandths of the selling unit. Each picked line rounds its unit price times its exact quantity half up to whole rials. Shared shipping, taxes, promotions and gateway limit checks apply to the resulting final amount. One picked quantity is one line for shipment and refund. For grocery refunds issued after verified payment, the existing payment ledger records the refunded amount. Grocery lots do not return automatically to saleable inventory after a paid refund or a failed delivery following packing.

## Exceptions and deployment

- Expired or cancelled pick requests release held quantities. An expired or cancelled unpaid order releases its stock if packing has not begun. Quarantined or expired stock stays unavailable even if a hold is released.
- A proposal cannot be edited after buyer approval. Cancel and create a fresh request when a new price, replacement or quantity needs approval. A shipping date must fall before all corresponding lot expiry dates.
- If a provider verifies payment after the grocery reservation expired or a lot is quarantined, use standard payment review with verified refund evidence. The review queue cannot allocate unrelated regular units to these orders.
- Grocery purchases require an account and use their own checkout request. Combining them with other merchandise, authorizing a provisional amount, unattended substitutions, provider-side adjustments and automated routing are outside this workflow.
- This module uses the shared shipment events and merchant-operated courier assignment. Courier GPS and external delivery marketplaces are outside the integration. For grocery items sold by volume or count, configure the packaging weight on the variant or use a flat delivery fee.
- Existing stock and order history stay in the shared database. Back up the database, vault key and deployment configuration before upgrading. The grocery migration refuses to downgrade once variants or requests exist. When disabling the module, stop new setup and purchases, reconcile open pick requests and existing shipments, and preserve the matching database.
- Use only disposable data for the grocery starter. Confirm the merchant's cold-chain controls, local delivery process, slot policy, pickup location, tax and refund policies, and production Zarinpal settings before opening checkout.

## Reproduce the workflow

Run `python -m pytest -q tests/test_phase5_grocery.py tests/test_phase3_locations_shipping.py` from `backend`. The grocery cases use disposable inventory and simulated Zarinpal settlement. They cover exact amount and idempotent checkout, a confirmed refund, lot allocation and quarantine, approval and expiry, delivery slots and dispatch, disabled-module behavior, and COD packing and settlement.

For the desktop merchant and mobile buyer browser scenario, use a disposable grocery preset with an administrator. Set `E2E_DEMO=1`, `E2E_GROCERY=1`, `E2E_ADMIN_PASSWORD`, and the local `PLAYWRIGHT_BASE_URL`. Set `E2E_GROCERY_ADMIN_EMAIL` if the administrator uses a different address from `operator@example.com`. From `frontend`, run `npm run test:e2e -- phase5-grocery.spec.ts --workers=1`.
