import { expect, test } from "@playwright/test";

test.skip(process.env.STORE_PROFILE !== "retail" || process.env.E2E_DEMO !== "1", "Disposable retail shop");
const visible = expect.configure({ timeout: 20_000 });

test("Guest wishlist, cross-device account wishlist, history controls and product questions", async ({ page, browser }) => {
  test.setTimeout(120_000);
  const slug = "linen-shirt";
  const product = "پیراهن کتان";
  const wishlist = page.getByRole("region", { name: "علاقه‌مندی‌ها" });
  const recent = page.getByRole("region", { name: "محصولات اخیراً دیده‌شده" });
  const email = "experience-" + Date.now() + "@example.com";
  const password = "experience-demo-123";
  await page.setViewportSize({ width: 375, height: 844 });
  await page.goto("/products/" + slug);
  const save = page.getByRole("button", { name: "افزودن به علاقه‌مندی‌ها" });
  await save.focus();
  await save.press("Enter");
  await expect(page.getByRole("button", { name: "ذخیره‌شده در علاقه‌مندی‌ها" })).toHaveAttribute("aria-pressed", "true");
  await page.goto("/wishlist");
  await visible(wishlist.getByRole("link", { name: new RegExp(product) })).toBeVisible();
  await visible(recent.getByRole("link", { name: new RegExp(product) })).toBeVisible();
  await page.getByRole("button", { name: "پاک کردن تاریخچه" }).click();
  await page.getByRole("button", { name: "توقف ثبت تاریخچه" }).click();
  await page.goto("/products/" + slug);
  await page.goto("/wishlist");
  await expect(recent.getByText("محصول قابل نمایشی در این فهرست نیست.")).toBeVisible();

  const signup = await page.request.post("/api/auth/register", {
    data: { email, password, first_name: "کاربر آزمایشی" },
  });
  expect(signup.ok(), await signup.text()).toBe(true);
  await page.goto("/dashboard/experience");
  await page.getByRole("button", { name: "انتقال علاقه‌مندی‌های این دستگاه به حساب" }).click();
  await visible(wishlist.getByRole("link", { name: new RegExp(product) })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await page.setViewportSize({ width: 768, height: 1024 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(768);

  const other = await browser.newPage({ baseURL: process.env.PLAYWRIGHT_BASE_URL });
  try {
    await other.setViewportSize({ width: 1440, height: 900 });
    const login = await other.request.post("/api/auth/login", { data: { email, password } });
    expect(login.ok(), await login.text()).toBe(true);
    await other.goto("/wishlist");
    await expect(other.getByRole("region", { name: "علاقه‌مندی‌ها" }).getByRole("link", { name: new RegExp(product) })).toBeVisible();
    expect(await other.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1440);
    await other.getByRole("button", { name: "حذف " + product }).click();
    await expect(other.getByRole("region", { name: "علاقه‌مندی‌ها" })
      .getByText("محصول قابل نمایشی در این فهرست نیست.")).toBeVisible();
  } finally { await other.close(); }

  await page.goto("/products/" + slug);
  await expect(save).toHaveAttribute("aria-pressed", "false");
  await expect(page.getByText("ثبت نظر برای خریداران تأییدشده امکان‌پذیر است.")).toBeVisible();
  await page.getByLabel("پرسش شما درباره این محصول").fill("آیا پارچه پس از شست‌وشو تغییر اندازه می‌دهد؟");
  await page.getByRole("button", { name: "ثبت پرسش" }).click();
  await expect(page.getByRole("status").filter({ hasText: "پرسش شما ثبت شد" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /آیا پارچه/ })).toHaveCount(0);
});
