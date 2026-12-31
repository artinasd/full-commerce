import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { join } from "node:path";

test.skip(process.env.STORE_PROFILE !== "gadgets" || process.env.E2E_DEMO !== "1", "Disposable Gadgets stack only");

test("Gadgets has an independent catalog, identity and routes", async ({ page, request }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("lang", "en-US");
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await expect(page).toHaveTitle(/Flux Audio/);
  await expect(page.getByRole("link", { name: /Mix Lab/ })).toContainText("12.50 USDT");
  await expect(page.locator("header img")).toHaveAttribute("src", "/stores/gadgets.svg");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  const domain = process.env.NEXT_PUBLIC_SITE_URL || "https://gadgets.example";
  const sitemap = await (await request.get("/sitemap.xml")).text();
  expect(sitemap).toContain(domain + "/products/sound-school");
  expect(sitemap).not.toMatch(/finder|compare|prompts|blog|chatgpt/i);
  const manifest = await (await request.get("/manifest.webmanifest")).json();
  expect(manifest.name).toBe("Flux Audio");
  for (const path of ["/finder", "/compare", "/prompts", "/blog", "/api/compare", "/api/blog/posts"]) {
    expect((await request.get(path)).status(), path).toBe(404);
  }
  await page.getByRole("link", { name: /Mix Lab/ }).click();
  await expect(page.getByRole("heading", { name: "Mix Lab" })).toBeVisible();
  expect(await page.content()).not.toMatch(/هوش کارت|ChatGPT|OpenAI|hoshcard\.ir/);
  await expect(page.locator('link[rel=canonical]')).toHaveAttribute("href", domain + "/products/mix-lab");
  await expect(page.getByLabel("Payment method").locator("option")).toHaveText(["USDT · TRC20"]);
});

test("registration, mock USDT purchase, invoice, renewal and account recovery", async ({ page }) => {
  const email = "shop" + Date.now() + "@example.com";
  const password = "LocalTestOnly!123";
  await page.goto("/products/sound-school");
  await page.getByLabel("Plan").selectOption({index:1});
  await page.getByRole("button", {name:"Sign in"}).click();
  await page.getByRole("link", {name:"Create account"}).click();
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", {exact:true}).fill(password);
  await page.getByRole("button", {name:"Create account"}).click();
  await expect(page.getByText("24.00 USDT", {exact:true})).toBeVisible();
  await expect(page.getByText("Discount code")).toHaveCount(0);
  await page.getByRole("button", {name:"Buy now"}).click();
  await expect(page.getByText("Your access details")).toBeVisible();
  const link = await page.getByRole("link", {name:"View invoice"}).getAttribute("href");
  const receipt = await (await page.request.get(link!)).text();
  expect(receipt).toContain("Flux Audio");
  expect(receipt).toContain("24.00 USDT");
  expect(receipt).not.toMatch(/هوش کارت|ChatGPT/);
  const previous = page.url();
  await page.getByRole("button", {name:"Renew"}).click();
  await expect(page).not.toHaveURL(previous);
  await expect(page.getByText("Your access details")).toBeVisible();
  await page.goto("/dashboard");
  await expect(page.locator('a[href^="/orders/"]')).toHaveCount(2);
  await page.getByRole("button", {name:"Sign out"}).click();
  await page.waitForURL("**/");
  await page.goto("/login");
  await page.getByRole("button", {name:"Forgot password?"}).click();
  await page.getByLabel("Email address").fill(email);
  await page.getByRole("button", {name:"Reset password"}).click();
  await expect(page.getByRole("status")).toContainText("Check your inbox");
  const file = join(process.env.E2E_MAIL_DIR!, email + ".reset-password");
  await expect.poll(() => readFile(file, "utf8").catch(() => ""), {timeout:15000}).toContain("?token=");
  await page.goto(await readFile(file, "utf8"));
  await page.getByLabel("New password").fill(password + "2");
  await page.getByRole("button", {name:"Reset password"}).click();
  await expect(page.getByRole("status")).toHaveText("Done");
});

test("operator can create a hidden product, stock a plan and publish it", async ({ page }) => {
  const login = await page.request.post("/api/auth/login", {
    data: { email:"operator@example.com", password:process.env.E2E_ADMIN_PASSWORD },
  });
  expect(login.ok()).toBe(true);
  await page.goto("/admin");
  const slug = "audio-" + Date.now();
  await page.getByText("New product", {exact:true}).click();
  await page.getByLabel("Name", {exact:true}).filter({visible:true}).fill(slug);
  await page.getByLabel("URL slug").fill(slug);
  await page.getByLabel("Description", {exact:true}).filter({visible:true}).fill("A studio session.");
  await page.getByRole("button", {name:"Save", exact:true}).click();
  const summary = page.locator("summary").filter({hasText:slug});
  await summary.click();
  const editor = page.locator(".photo-editor:visible");
  await editor.getByLabel("Add photos").setInputFiles(["public/stores/photos/1.jpg", "public/stores/photos/4.jpg"]);
  await expect(editor.locator(".photo-entry")).toHaveCount(2);
  await editor.getByLabel("Image description").last().fill("Headphones");
  await editor.getByText("Make cover").click();
  await editor.getByText("Save photos").click();
  await expect(editor.getByRole("status")).toHaveText("Photos saved");
  await page.getByText("New plan", {exact:true}).filter({visible:true}).click();
  await page.getByLabel("Name", {exact:true}).filter({visible:true}).fill("Trial");
  await page.getByLabel("Base price in IRR").filter({visible:true}).fill("4000000");
  await page.getByLabel("USDT price").filter({visible:true}).fill("4.25");
  await page.getByRole("button", {name:"Save", exact:true}).click();
  await expect(page.getByText("Trial · 0 available")).toHaveCount(1);
  await summary.click();
  await page.getByText("Trial · 0 available").click();
  await page.getByLabel("Email address").filter({visible:true}).fill("trial@example.com");
  await page.getByLabel("Password", {exact:true}).filter({visible:true}).fill("SyntheticPass123");
  await page.getByRole("button", {name:"Add inventory"}).click();
  await expect(page.getByText("Trial · 1 available")).toHaveCount(1);
  expect((await page.request.get("/api/products/" + slug)).status()).toBe(404);
  await summary.click();
  await page.getByRole("button", {name:"Publish",exact:true}).click();
  await expect(summary).toContainText("Published");
  await page.goto("/products/" + slug);
  await expect(page.getByText("4.25 USDT")).toBeVisible();
  await expect(page.locator(".detail-photo img")).toHaveAttribute("alt", "Headphones");
  await page.locator(".photo-strip button").last().click();
  await expect(page.locator(".detail-photo img")).toHaveAttribute("alt", slug);
});
