import { expect, test } from "@playwright/test";

test.skip(process.env.STORE_PROFILE !== "retail" || process.env.E2E_DEMO !== "1", "Disposable retail shop");

test("merchant enables points and a buyer sees the real credit after Zarinpal demo checkout", async ({ page, browser }) => {
  test.setTimeout(75_000);
  const login = await page.request.post("/api/auth/login", {
    data: { email: "operator@example.com", password: process.env.E2E_ADMIN_PASSWORD },
  });
  expect(login.ok(), await login.text()).toBe(true);
  const original = await (await page.request.get("/api/admin/retention")).json();
  const customer = await browser.newPage({ baseURL: process.env.PLAYWRIGHT_BASE_URL, viewport: { width: 375, height: 844 } });
  try {
    await page.goto("/admin?section=retention");
    await page.getByLabel("فعال‌کردن پاداش خرید").check();
    await page.getByLabel("مبلغ پایه برای کسب امتیاز (ریال)").fill("100000");
    await page.getByLabel("امتیاز به‌ازای مبلغ پایه").fill("2");
    await page.getByRole("button", { name: "ذخیره تنظیمات" }).click();
    await expect(page.getByText("تنظیمات باشگاه مشتریان ذخیره شد.")).toBeVisible();

    const slug = "phase-four-rewards-" + Date.now();
    const create = async (path: string, data: object) => {
      const response = await page.request.post(`/api/admin/${path}`, { data });
      expect(response.ok(), await response.text()).toBe(true);
      return response.json();
    };
    const product = await create("products", { name: "دفتر باشگاه مشتریان", slug });
    const plan = await create("plans", { product_id: product.id, name: "سبز", sku: slug, price_irr: 530_000, fulfillment: "physical" });
    await create("inventory", { plan_id: plan.id, items: [{}, {}] });
    const email = `${slug}@example.com`;
    const signup = await customer.request.post("/api/auth/register", {
      data: { email, password: "DisposableRetailLoyalty123!", first_name: "خریدار نمونه" },
    });
    expect(signup.ok(), await signup.text()).toBe(true);
    await customer.goto("/dashboard/rewards");
    await expect(customer.getByRole("heading", { name: "باشگاه مشتریان" })).toBeVisible();
    await expect(customer.getByText("هنوز تراکنشی ثبت نشده است.")).toBeVisible();

    await customer.goto(`/products/${slug}`);
    await customer.getByRole("button", { name: "افزودن به سبد خرید" }).click();
    await customer.getByRole("link", { name: /مشاهده سبد خرید/ }).click();
    await customer.getByLabel("محدوده ارسال").selectOption("IR");
    for (const [field, value] of Object.entries({ name: "خریدار نمونه", email, phone: "09120000000",
      street: "خیابان نمونه", region: "تهران", city: "تهران", postal: "1476685461" })) {
      await customer.locator(`input[name="${field}"]`).fill(value);
    }
    await customer.locator(".cart-summary select").selectOption("rial");
    await customer.getByRole("button", { name: "ثبت و پرداخت سفارش" }).click();
    await expect(customer.getByRole("heading", { name: "در حال آماده‌سازی" })).toBeVisible({ timeout: 15_000 });
    await customer.goto("/dashboard/rewards");
    await expect(customer.getByText("۱۰ امتیاز قابل استفاده")).toBeVisible();
    await expect(customer.getByText("امتیاز خرید", { exact: true })).toBeVisible();
    expect(await customer.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
    await customer.setViewportSize({ width: 768, height: 960 });
    expect(await customer.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768);
  } finally {
    await customer.close();
    const current = await (await page.request.get("/api/admin/retention")).json();
    if (original.revision !== current.revision) {
      const reset = await page.request.put("/api/admin/retention", { data: { revision: current.revision, settings: original.settings } });
      expect(reset.ok(), await reset.text()).toBe(true);
    }
  }
});
