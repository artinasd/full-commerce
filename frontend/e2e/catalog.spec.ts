import { expect, test, type Page } from "@playwright/test";

test.skip(process.env.STORE_PROFILE !== "retail" || process.env.E2E_DEMO !== "1", "Disposable Persian retail profile");

async function fits(page:Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
}

test("nested categories, brand, comparison and server filters", async ({ page }) => {
  await page.setViewportSize({ width:1440, height:940 });
  await page.goto("/products");
  await expect(page.locator("html")).toHaveAttribute("dir","rtl");
  await expect(page.locator(".desktop-filters")).toBeVisible();
  await fits(page);
  await page.getByRole("button",{name:"فهرست محصولات"}).click();
  await page.locator("dialog[open] a[href='/categories/shirts']").click();
  await expect(page.locator(".catalog-trail a[href='/categories/clothing']")).toBeVisible();
  await page.locator(".catalog-trail a[href='/categories/clothing']").click();
  await expect(page.locator(".product-tile[href='/products/linen-shirt']")).toBeVisible();
  await expect(page.locator(".product-tile[href='/products/cotton-shirt']")).toBeVisible();
  for (const slug of ["linen-shirt","cotton-shirt"]) {
    await page.locator(".catalog-result").filter({has:page.locator("a[href='/products/"+slug+"']")})
      .getByRole("checkbox").check();
  }
  await page.locator(".catalog-overview a").click();
  await expect(page.locator(".catalog-specs")).toContainText("کتان");
  await expect(page.locator(".catalog-specs")).toContainText("پنبه");
  await page.goto("/brands/mah");
  await page.locator(".desktop-filters").getByRole("checkbox",{name:/کتان/}).check();
  await expect(page).toHaveURL(/attr=material/);
  await expect(page.locator(".product-tile")).toHaveCount(1);
  await page.reload();
  await expect(page.locator(".product-tile")).toContainText("پیراهن");
  await page.locator(".catalog-chips a").click();
  await expect(page.locator(".product-tile")).toHaveCount(2);
  await page.getByRole("searchbox").fill("پيراهن");
  await expect(page.locator(".catalog-suggest")).toContainText("پیراهن");
  await expect(page.locator(".product-tile")).toHaveCount(1);
});

test("mobile filters, variant deep links, gallery and cart", async ({ page }) => {
  await page.setViewportSize({width:375,height:812});
  await page.emulateMedia({reducedMotion:"reduce"});
  await page.goto("/products");
  await fits(page);
  await page.getByRole("button",{name:"فیلترها"}).click();
  const panel = page.getByRole("dialog");
  await panel.getByRole("checkbox",{name:/کرم/}).check();
  await expect(page).toHaveURL(/option=/);
  await page.keyboard.press("Escape");
  await expect(panel).not.toBeVisible();
  await page.locator(".product-tile[href^='/products/linen-shirt']").click();
  const choice = (name:string) => page.getByRole("button",{name,exact:true});
  await expect(choice("کرم")).toHaveAttribute("aria-pressed","true");
  const cover = await page.locator(".detail-photo img").getAttribute("src");
  await choice("آبی").click();
  await expect(page.locator(".detail-photo img")).not.toHaveAttribute("src",cover!);
  await choice("M").click();
  await page.reload();
  await expect(choice("M")).toHaveAttribute("aria-pressed","true");
  await expect(choice("آبی")).toHaveAttribute("aria-pressed","true");
  await expect(page.locator(".catalog-specs")).toContainText("جنس");
  await fits(page);
  await choice("افزودن به سبد خرید").click();
  await page.getByRole("link",{name:/مشاهده سبد خرید/}).click();
  await expect(page.locator(".cart-row").first()).toContainText("آبی");
  for (const width of [768,1024]) {
    await page.setViewportSize({width,height:640});
    await page.goto("/products");
    await fits(page);
  }
});

async function openCart(page: Page) {
  await page.getByRole("button", {name:"افزودن به سبد خرید"}).click();
  await page.getByRole("link", {name:/مشاهده سبد خرید/}).click();
}

test("physical checkout snapshots the selected SKU and axes in the guest invoice", async ({page}) => {
  await page.goto("/products/linen-shirt");
  await page.getByRole("button",{name:"آبی",exact:true}).click();
  await page.getByRole("button",{name:"M",exact:true}).click();
  await openCart(page);
  await page.getByLabel("محدوده ارسال").selectOption("IR");
  for (const [key,value] of Object.entries({
    name:"خریدار نمونه",email:"shop"+Date.now()+"@example.com",phone:"+989120000000",
    street:"خیابان نمونه",region:"تهران",city:"تهران",postal:"1234567890",
  })) await page.locator('input[name="'+key+'"]').fill(value);
  await page.getByRole("button",{name:"خرید مهمان"}).click();
  await expect(page.getByRole("heading",{name:"در حال آماده‌سازی"})).toBeVisible({timeout:15000});
  await expect(page.locator("body")).toContainText("LIN-0-M");
  const href = await page.getByRole("link",{name:"مشاهده فاکتور"}).getAttribute("href");
  const invoice = await page.request.get(href!);
  expect(invoice.ok()).toBe(true);
  const html = await invoice.text();
  expect(html).toContain("LIN-0-M");
  expect(html).toContain("رنگ: آبی");
});

test("a private download needs no shipping and stays bound to its buyer", async ({page,request}) => {
  const signup = await page.request.post("/api/auth/register", {
    data:{email:"shop"+Date.now()+"@example.com",password:"LocalDemoOnly123"},
  });
  expect(signup.ok()).toBe(true);
  await page.goto("/products/guide");
  await openCart(page);
  await expect(page.getByLabel("محدوده ارسال")).toHaveCount(0);
  await page.getByRole("button",{name:"ثبت و پرداخت سفارش"}).click();
  await page.waitForURL("**/orders/**");
  const href = await page.getByRole("link",{name:"دانلود",exact:true}).getAttribute("href");
  const file = await page.request.get(href!);
  expect(file.ok()).toBe(true);
  expect(await file.text()).toContain("نمایشگر");
  expect([401,403,404]).toContain((await request.get(href!)).status());
});
