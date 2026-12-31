import { expect, test, type Page } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { join } from "node:path";

test.skip((process.env.STORE_PROFILE || "hooshcard") !== "hooshcard", "HooshCard theme only");
// Run write flows only against a disposable seeded development stack.
test.skip(process.env.E2E_DEMO !== "1", "Requires disposable demo data");
const password = "LocalTestOnly!123";

async function register(page: Page, next: string) {
  const email = "shop" + Date.now() + "@example.com";
  await page.goto("/login?mode=register&next=" + encodeURIComponent(next));
  await page.locator("input[type=email]").fill(email);
  await page.locator("input[type=password]").fill(password);
  await page.locator("form button[type=submit]").click();
  await page.waitForURL("**" + next);
  return email;
}

test("checkout resumes after session rotation and logout clears both cookies", async ({ page, context, request }) => {
  const referrer = await request.post("/api/auth/register", {
    data: { email: "ref" + Date.now() + "@example.com", password },
  });
  expect(referrer.ok()).toBe(true);
  const referral = (await (await request.get("/api/referral")).json());
  expect(referral.link).toContain("/login?mode=register&ref=");
  await page.goto("/?ref=" + referral.code);
  await page.setViewportSize({ width: 375, height: 812 });
  await register(page, "/products/chatgpt-plus");
  const refresh = async () => (await context.cookies()).find(c => c.name === "hoosh_refresh");
  const before = await refresh();
  expect(before?.httpOnly).toBe(true);
  await context.clearCookies({ name: "hoosh_token" });
  await page.reload();
  await expect(page.getByRole("button", { name: "پرداخت و تحویل آنی" })).toBeVisible();
  expect((await refresh())?.value).toBeTruthy();
  expect((await refresh())?.value).not.toEqual(before?.value);
  await page.getByRole("button", { name: "پرداخت و تحویل آنی" }).click();
  await page.waitForURL("**/orders/**");
  await expect(page.getByText("تمدید اشتراک", { exact: true })).toBeVisible();
  const invoice = page.getByRole("link", { name: "مشاهده و چاپ فاکتور" });
  const result = await page.request.get((await invoice.getAttribute("href"))!);
  expect(await result.text()).toContain("ChatGPT Plus");
  const toggle = page.getByRole("checkbox", { name: /تمدید خودکار/ });
  const saved = page.waitForResponse(response => response.url().endsWith("/auto-renew"));
  await toggle.check();
  expect((await saved).ok()).toBe(true);
  await page.reload();
  await expect(toggle).toBeChecked();
  const summary = await (await request.get("/api/referral")).json();
  expect(summary.invited_count).toBe(1);
  expect(summary.rewards).toHaveLength(1);
  await page.request.post("/api/auth/logout");
  expect(await refresh()).toBeUndefined();
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/login/);
});

test("mobile authentication consumes the development OTP once", async ({ page }) => {
  await page.goto("/login");
  await page.getByRole("button", { name: /شماره موبایل/ }).click();
  const phone = "091" + Date.now().toString().slice(-8);
  await page.locator("[name=phone]").fill(phone);
  await page.locator("form button[type=submit]").click();
  const code = await page.getByText(/کد آزمایشی توسعه/).locator("span").innerText();
  await page.locator("[name=otp]").fill(code);
  await page.locator("form button[type=submit]").click();
  await page.waitForURL("**/dashboard");
  expect((await page.request.post("/api/auth/mobile/verify", { data: { phone, code } })).status()).toBe(401);
});

test("email links verify, reset, reject reuse, and allow login with the new password", async ({ page }) => {
  const email = await register(page, "/dashboard");
  async function link(kind: string) {
    const path = join(process.env.E2E_MAIL_DIR!, email + "." + kind);
    await expect.poll(() => readFile(path, "utf8").catch(() => ""), { timeout: 10000 }).toContain("?token=");
    return readFile(path, "utf8");
  }
  await page.getByRole("button", { name: "ارسال لینک تأیید ایمیل" }).click();
  await page.goto(await link("verify-email"));
  await page.locator("form button[type=submit]").click();
  await expect(page.getByText("ایمیل شما تأیید شد.")).toBeVisible();
  await page.request.post("/api/auth/logout");
  await page.goto("/login");
  await page.locator("input[type=email]").fill(email);
  await page.getByRole("button", { name: /فراموشی رمز/ }).click();
  const reset = await link("reset-password");
  for (const reused of [false, true]) {
    await page.goto(reset);
    await page.locator("[name=password]").fill(password + "2");
    await page.locator("[name=confirm]").fill(password + "2");
    await page.locator("form button[type=submit]").click();
    await expect(page.getByText(reused ? /نامعتبر یا منقضی/ : /رمز عبور تغییر کرد/)).toBeVisible();
  }
  await page.goto("/login");
  await page.locator("input[type=email]").fill(email);
  await page.locator("input[type=password]").fill(password + "2");
  await page.locator("form button[type=submit]").click();
  await page.waitForURL("**/dashboard");
});

test("admin can unpublish, reload, and restore an item", async ({ page }) => {
  const login = await page.request.post("/api/auth/login", {
    data: { email: "operator@example.com", password: process.env.E2E_ADMIN_PASSWORD },
  });
  expect(login.ok()).toBe(true);
  await page.goto("/admin");
  for (const active of [false, true]) {
    await page.locator("#admin-tab-products").click();
    await page.getByRole("button", { name: "ویرایش محصول" }).first().click();
    const enabled = page.getByRole("checkbox", { name: "محصول فعال باشد" });
    await expect(enabled).toBeChecked({ checked: !active });
    await enabled.setChecked(active);
    const saved = page.waitForResponse(response => response.url().includes("/api/admin/products/") &&
      response.request().method() === "PUT");
    await page.getByRole("button", { name: "ذخیره تغییرات" }).click();
    const result = await saved;
    expect(result.ok()).toBe(true);
    const { id } = await result.json();
    const visible: { id: string }[] = await (await page.request.get("/api/products")).json();
    expect(visible.some(product => product.id === id)).toBe(active);
    await page.reload();
  }
});

test("operator allocates individual account stock without revealing credentials in the unit list", async ({ page }) => {
  const login = await page.request.post("/api/auth/login", {
    data: { email: "operator@example.com", password: process.env.E2E_ADMIN_PASSWORD },
  });
  expect(login.ok()).toBe(true);
  await page.goto("/admin?section=inventory");
  const unit = page.getByRole("row").filter({hasText:"ChatGPT Plus"}).first();
  await unit.getByRole("button", {name:"ثبت یک واحد"}).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("ایمیل حساب").fill("demo-stock@example.com");
  await dialog.getByLabel("رمز حساب").fill("DemoAccountForLocalOnly");
  const saved = page.waitForResponse(r => r.url().endsWith("/api/admin/inventory") && r.request().method()==="POST");
  await dialog.getByRole("button", {name:"ذخیره تغییرات"}).click();
  expect((await saved).ok()).toBe(true);
  await expect(page.getByText("یک واحد دیجیتال اضافه شد.")).toBeVisible();
  const units = page.waitForResponse(r => r.url().includes("/api/admin/inventory?"));
  await unit.getByRole("button", {name:"واحدها"}).click();
  const list = await units;
  expect(list.ok()).toBe(true);
  expect(await list.text()).not.toMatch(/DemoAccountForLocalOnly|demo-stock|encrypted_payload/);
  await expect(dialog.getByText(/ثبت /).first()).toBeVisible();
});
