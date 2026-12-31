import { expect, test } from "@playwright/test";

test.skip(process.env.E2E_DEMO !== "1", "Disposable storefront deployments");

const profile = process.env.STORE_PROFILE || "hooshcard";
const managed = ["retail", "mehr"].includes(profile);

test("profile storefront delivers catalog, accessible layout and sitemap", async ({ page }) => {
  const views: { width: number; height: number }[] = [
    { width: 375, height: 812 }, { width: 768, height: 900 }, { width: 1440, height: 950 },
  ];
  for (const viewport of views) {
    await page.setViewportSize(viewport);
    await page.goto("/");
    await expect(page.getByRole("main")).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(viewport.width);
  }
  if (profile === "mehr") {
    const hero = page.getByRole("img", { name: /پیراهن کتان روشن/ });
    await expect(hero).toBeVisible();
    await expect.poll(() => hero.evaluate((element: HTMLImageElement) => element.naturalWidth)).toBeGreaterThan(0);
  }
  if (profile !== "hooshcard") {
    await page.keyboard.press("Tab");
    await expect(page.getByRole("link", { name: profile === "gadgets" ? "Skip to main content" : "رفتن به محتوای اصلی" })).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("main")).toBeFocused();
  }
  await page.goto("/products?sort=price_asc");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.locator("meta[name=robots]")).toHaveAttribute("content", /noindex/);
  await expect(page.locator("link[rel=canonical]")).toHaveAttribute("href", /\/products$/);
  const index = await page.request.get("/sitemap.xml");
  expect(index.ok()).toBeTruthy();
  expect(await index.text()).toContain("/sitemaps/core.xml");
  const core = await page.request.get("/sitemaps/core.xml");
  expect(await core.text()).toContain("<urlset");
  const catalog = await page.request.get("/sitemaps/products-1.xml");
  expect(await catalog.text()).toContain("/products/");
  if (!managed) {
    expect((await page.request.get("/api/storefront/pages")).status()).toBe(404);
  }
});

test("merchant edits, previews, publishes, restores, switches theme and renames a catalog URL", async ({ page, browser }) => {
  test.skip(!managed, "Managed storefront profiles");
  test.setTimeout(120_000);
  const login = await page.request.post("/api/auth/login", {
    data: { email: "operator@example.com", password: process.env.E2E_ADMIN_PASSWORD },
  });
  expect(login.ok(), await login.text()).toBe(true);

  const publicPage = await browser.newPage({ baseURL: process.env.PLAYWRIGHT_BASE_URL });
  try {
    const stamp = Date.now();
    const title = "خانهٔ آزمایشی " + stamp;
    await page.goto("/admin?section=content");
    await page.getByLabel("عنوان صفحه").fill(title);
    await page.getByRole("button", { name: "افزودن بخش" }).click();
    await page.getByText("تنظیمات بخش", { exact: true }).click();
    await page.getByLabel("عنوان بخش").fill("بنر آزمایشی");
    await page.getByLabel("متن بخش").fill("**ارسال سفارش**");
    await page.getByRole("button", { name: "انتخاب تصویر", exact: true }).click();
    const library = page.getByRole("dialog", { name: "کتابخانهٔ تصاویر" });
    await library.getByLabel("تصویر", { exact: true }).setInputFiles("public/stores/mehr-hero.webp");
    await library.getByLabel("متن جایگزین").fill("تصویر بنر " + stamp);
    await library.getByRole("button", { name: "بارگذاری تصویر" }).click();
    await library.getByRole("button", { name: "تصویر بنر " + stamp }).click();
    await page.getByRole("button", { name: "ذخیره و پیش‌نمایش" }).click();
    await expect(page.frameLocator("iframe").getByRole("heading", { name: title })).toBeVisible();
    await page.getByLabel("اندازهٔ پیش‌نمایش").selectOption("375px");
    await expect(page.locator("iframe")).toHaveCSS("width", "375px");
    await publicPage.goto("/");
    await expect(publicPage.getByRole("heading", { name: title })).toHaveCount(0);
    await page.getByRole("button", { name: "انتشار اکنون" }).click();
    await expect(page.getByText(/نسخهٔ منتشرشده/)).toBeVisible();
    await publicPage.reload();
    await expect(publicPage.getByRole("heading", { name: title })).toBeVisible();
    await expect(publicPage.getByRole("heading", { name: "بنر آزمایشی" })).toBeVisible();
    const publishedMedia = publicPage.getByRole("img", { name: "تصویر بنر " + stamp });
    await expect.poll(() => publishedMedia.evaluate((element: HTMLImageElement) => element.naturalWidth)).toBeGreaterThan(0);
    await page.getByLabel("عنوان صفحه").fill("نسخهٔ جدید " + stamp);
    await page.getByRole("button", { name: "ذخیرهٔ پیش‌نویس" }).click();
    await expect(page.getByText("نسخه ذخیره شد.")).toBeVisible();
    await page.getByText("تاریخچهٔ نسخه‌ها").click();
    await page.getByRole("button", { name: "بازگردانی به پیش‌نویس" }).nth(1).click();
    await expect(page.getByLabel("عنوان صفحه")).toHaveValue(title);

    await page.getByLabel("سند فروشگاه").selectOption("appearance");
    if (profile === "retail") await page.getByLabel("پوسته").selectOption("mehr");
    await page.getByLabel("حالت رنگ").selectOption("dark");
    await page.getByLabel("اعلان بالای فروشگاه").fill("اعلان آزمایشی");
    await page.getByRole("button", { name: "انتشار اکنون" }).click();
    await expect(page.getByText("نسخه ذخیره شد.")).toBeVisible();
    await publicPage.reload();
    await expect(publicPage.locator('.merchant[data-store-theme="mehr"][data-color-mode="dark"]')).toBeVisible();
    await expect(publicPage.getByText("اعلان آزمایشی")).toBeVisible();

    const slug = "seo-" + stamp;
    const created = await page.request.post("/api/admin/products", { data: { slug, name: "محصول آزمایشی سئو" } });
    expect(created.ok(), await created.text()).toBe(true);
    const newProduct = await created.json();
    const plan = await page.request.post("/api/admin/plans", { data: {
      product_id: newProduct.id, name: "پایه", sku: slug, price_irr: 200000, fulfillment: "physical",
    } });
    expect(plan.ok(), await plan.text()).toBe(true);
    const renamed = await page.request.put("/api/admin/storefront/urls/products", { data: { current: slug, slug: slug + "-new" } });
    expect(renamed.ok(), await renamed.text()).toBe(true);
    await publicPage.goto("/products/" + slug);
    await expect(publicPage).toHaveURL(new RegExp("/products/" + slug + "-new$"));
    await expect(publicPage.getByRole("heading", { name: "محصول آزمایشی سئو" })).toBeVisible();
  } finally { await publicPage.close(); }
});
