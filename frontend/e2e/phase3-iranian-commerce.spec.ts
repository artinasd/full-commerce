import { expect, test } from "@playwright/test";

test.skip(process.env.STORE_PROFILE !== "retail" || process.env.E2E_DEMO !== "1", "Disposable retail shop");

test("Phase 3 mobile OTP login, Persian digits, address book, COD checkout, tracking and templates", async ({
  page,
  browser,
}) => {
  test.setTimeout(120000);
  const api = page.request;
  const loginRes = await api.post("/api/auth/login", {
    data: { email: "operator@example.com", password: process.env.E2E_ADMIN_PASSWORD },
  });
  expect(loginRes.ok()).toBe(true);

  // Enable COD temporarily for this test and restore afterward
  const settingsRes = await api.get("/api/admin/merchant/settings");
  const initialSettings = (await settingsRes.json()).values;
  const enableRes = await api.put("/api/admin/merchant/settings", {
    data: {
      ...initialSettings,
      cod: {
        ...initialSettings.cod,
        enabled: true,
        min_order_irr: 0,
        max_order_irr: 50_000_000,
        fee_irr: 200_000,
        require_verified_phone: true,
        allow_guests: false,
      },
    },
  });
  expect(enableRes.ok(), await enableRes.text()).toBe(true);

  const sku = "p3-" + Date.now();
  const prod = await (await api.post("/api/admin/products", { data: { name: "کتاب فارسی فاز ۳", slug: sku } })).json();
  const plan = await (
    await api.post("/api/admin/plans", {
      data: { product_id: prod.id, name: "چاپی", sku, price_irr: 1_200_000, fulfillment: "physical" },
    })
  ).json();
  await api.post("/api/admin/inventory", { data: { plan_id: plan.id, quantity: 3 } });

  const customer = await browser.newPage({ baseURL: process.env.PLAYWRIGHT_BASE_URL });
  try {
    await customer.setViewportSize({ width: 375, height: 844 });
    // 1. Mobile OTP signup with Persian digits
    await customer.goto("/login");
    await customer.getByRole("button", { name: /شماره موبایل/ }).click();
    const phoneInput = customer.locator('input[type="tel"]');
    await phoneInput.fill("۰۹۱۲۳۴۵۶۷۹۹");
    const otpReqPromise = customer.waitForResponse((r) => r.url().endsWith("/api/auth/mobile/request"));
    await customer.getByRole("button", { name: "ارسال کد تأیید" }).click();
    const otpJson = await (await otpReqPromise).json();
    expect(otpJson.dev_code).toMatch(/^\d{6}$/);
    await customer.locator('input[inputmode="numeric"]').fill(otpJson.dev_code);
    await customer.getByRole("button", { name: "تأیید و ورود" }).click();
    await customer.waitForURL("**/dashboard**", { timeout: 15000 });
    expect(await customer.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);

    // 2. Add to cart and checkout with COD
    await customer.goto("/products/" + sku);
    await customer.getByRole("button", { name: "افزودن به سبد خرید" }).click();
    await customer.getByRole("link", { name: /مشاهده سبد خرید/ }).click();
    await customer.getByLabel("محدوده ارسال").selectOption("IR");
    await customer.locator('input[name="name"]').fill("مشتری موبایلی");
    await customer.locator('input[name="email"]').fill("mobile" + Date.now() + "@example.com");
    await customer.locator('input[name="phone"]').fill("۰۹۱۲۳۴۵۶۷۹۹");
    await customer.locator('input[name="region"]').fill("تهران");
    await customer.locator('input[name="city"]').fill("تهران");
    await customer.locator('input[name="street"]').fill("خیابان ولیعصر کوچه نمونه");
    await customer.locator('input[name="postal"]').fill("۱۴۷۶۶۸۵۴۶۱");
    await customer.locator(".cart-summary select").selectOption("cod");
    await customer.getByRole("button", { name: "ثبت و پرداخت سفارش" }).click();
    await customer.waitForURL("**/orders/**", { timeout: 15000 });
    await expect(customer.getByRole("heading", { name: "در حال آماده‌سازی" })).toBeVisible();
    const orderId = new URL(customer.url()).pathname.split("/").pop()!;

    // 3. Admin books a manual carrier shipment & prints label + collects COD
    const shipRes = await api.post("/api/admin/carriers/shipments", {
      headers: { "Idempotency-Key": "e2e-ship-" + Date.now() },
      data: {
        order_id: orderId,
        carrier_code: "manual",
        direction: "outbound",
        line_ids: (await (await customer.request.get("/api/orders/" + orderId)).json()).lines.map(
          (l: { id: string }) => l.id,
        ),
      },
    });
    expect(shipRes.ok(), await shipRes.text()).toBe(true);
    const shipment = await shipRes.json();
    const labelRes = await api.get(`/api/admin/carriers/shipments/${shipment.id}/label`);
    expect(labelRes.ok()).toBe(true);
    expect(await labelRes.text()).toContain("<svg");

    // 4. Customer tracks parcel publicly on /track
    await customer.goto("/track");
    await customer.getByLabel("کد رهگیری").fill(shipment.tracking_number);
    await customer.getByLabel("شماره موبایل یا کد پستی").fill("۰۹۱۲۳۴۵۶۷۹۹");
    await customer.getByRole("button", { name: "استعلام وضعیت مرسوله" }).click();
    await expect(customer.getByText(shipment.tracking_number)).toBeVisible();

    // 5. Admin views notification templates & live preview
    await page.setViewportSize({ width: 1440, height: 960 });
    await page.goto("/admin?section=notifications");
    await page.getByRole("button", { name: "قالب‌ها و کانال‌ها" }).click();
    await page.getByRole("button", { name: "پیش‌نمایش زنده" }).click();
    await expect(page.getByText("پیش‌نمایش پیامک:")).toBeVisible();
  } finally {
    await customer.close();
    const cur = (await (await api.get("/api/admin/merchant/settings")).json()).values;
    await api.put("/api/admin/merchant/settings", { data: { ...initialSettings, revision: cur.revision } });
  }
});
