import { expect, test } from "@playwright/test";

test.skip(process.env.E2E_DEMO !== "1", "Requires disposable seeded shop and local mock checkout");

test("merchant publishes a course and mobile buyer learns after payment until refund", async ({ page, request }) => {
  test.setTimeout(180_000);
  page.setDefaultTimeout(20_000);
  const store = await request.get("/api/store");
  expect(store.ok()).toBe(true);
  const profile = await store.json();
  test.skip(!profile.commerce.industries.includes("courses"), "Requires the courses module");
  const credentials = {
    email: process.env.E2E_ADMIN_EMAIL ?? "operator@example.com", password: process.env.E2E_ADMIN_PASSWORD,
  };
  const staffLogin = await request.post("/api/auth/login", { data: credentials });
  expect(staffLogin.ok(), await staffLogin.text()).toBe(true);
  const stamp = Date.now();
  const slug = "test-course-" + stamp;
  const title = "کارگاه طراحی " + stamp;
  const product = await request.post("/api/admin/products", { data: { name: title, slug } });
  expect(product.ok(), await product.text()).toBe(true);
  const plan = await request.post("/api/admin/plans", { data: {
    product_id: (await product.json()).id, name: "نسخهٔ آموزشی", sku: slug, price_irr: 500000,
    fulfillment: "download",
  } });
  expect(plan.ok(), await plan.text()).toBe(true);
  const planId = (await plan.json()).id;

  const editorLogin = await page.request.post("/api/auth/login", { data: credentials });
  expect(editorLogin.ok(), await editorLogin.text()).toBe(true);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/admin?section=courses", { waitUntil: "domcontentloaded" });
  await page.getByLabel("جست‌وجوی محصول یا گزینهٔ فروش دانلودی").fill(title);
  await page.getByRole("button", { name: new RegExp(title) }).click();
  await page.getByLabel("نام مدرس").fill("سارا رضایی");
  await page.getByRole("button", { name: "افزودن فصل" }).click();
  await page.getByLabel("عنوان فصل").fill("فصل اول");
  await page.getByText("درس جدید", { exact: true }).click();
  await page.getByLabel("عنوان درس").fill("تمرین مشاهده");
  await page.getByLabel("متن درس").fill("یک نمونه از محیط اطراف انتخاب کنید.");
  await page.getByLabel("پیش‌نمایش عمومی متن و ویدئو").check();
  await page.getByLabel("انتشار و فعال کردن فروش").check();
  await page.getByRole("button", { name: "ذخیرهٔ دوره" }).click();
  await expect(page.getByText("دوره ذخیره شد", { exact: true })).toBeVisible();
  const saved = await request.get("/api/admin/courses/offers/" + planId);
  expect(saved.ok()).toBe(true);
  const courseId = (await saved.json()).id;

  await page.context().clearCookies();
  await page.setViewportSize({ width: 375, height: 812 });
  expect((await page.goto("/products/" + slug, { waitUntil: "domcontentloaded" }))?.ok()).toBe(true);
  const outline = page.getByRole("region", { name: "برنامهٔ دوره‌های آموزشی" });
  await outline.getByText(/فصل اول/).click();
  await outline.getByText(/پیش‌نمایش رایگان/).click();
  await expect(outline.getByText("یک نمونه از محیط اطراف انتخاب کنید.")).toBeVisible();
  const joined = await page.request.post("/api/auth/register", { data: {
    email: "student-" + stamp + "@example.com", password: "LocalCourseDemo123!", first_name: "دانشجو",
  } });
  expect(joined.ok(), await joined.text()).toBe(true);
  await page.getByRole("button", { name: "افزودن به سبد خرید" }).click();
  await page.goto("/cart", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "ثبت و پرداخت سفارش" }).click();
  await page.waitForURL("**/orders/**", { waitUntil: "domcontentloaded" });
  const orderId = new URL(page.url()).pathname.split("/").pop();
  await page.getByRole("link", { name: "ورود به دوره" }).click();
  await expect(page.getByRole("heading", { name: title, exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "تمرین مشاهده" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await page.getByRole("button", { name: "علامت‌گذاری درس به‌عنوان تکمیل‌شده" }).click();
  await page.getByRole("button", { name: "دریافت گواهینامهٔ پایان دوره" }).click();
  await page.getByRole("link", { name: "نمایش گواهینامه" }).click();
  await expect(page.getByRole("heading", { name: "گواهینامهٔ پایان دوره" })).toBeVisible();

  const order = await (await page.request.get("/api/orders/" + orderId)).json();
  const refund = await request.post("/api/admin/orders/" + orderId + "/lines/" + order.lines[0].id + "/refund", {
    data: { reason: "بازپرداخت آزمایش محلی", method: "manual_bank", reference: "browser-" + stamp },
  });
  expect(refund.ok(), await refund.text()).toBe(true);
  expect((await page.request.get("/api/account/courses/" + courseId)).status()).toBe(404);
  await page.goto("/dashboard/courses", { waitUntil: "domcontentloaded" });
  await expect(page.getByText("هنوز دوره‌ای در کتابخانهٔ آموزشی شما ثبت نشده است.")).toBeVisible();
});
