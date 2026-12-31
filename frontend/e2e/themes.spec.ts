import { expect, test } from "@playwright/test";

const profile = process.env.STORE_PROFILE;
const clothing = profile === "clothing";
test.skip(process.env.E2E_DEMO !== "1" || (!clothing && profile !== "ava"), "Persian retail demos");

test("branded Persian shop, product discovery, variants and guest checkout", async ({page})=>{
  await page.setViewportSize({width:375,height:812});
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("dir","rtl");
  await expect(page.locator(".merchant")).toHaveAttribute("data-store-theme",clothing?"clothing":"hooshcard");
  await expect(page.locator(".product-grid")).toHaveCSS("display","grid");
  await expect(page.locator("header")).toContainText(clothing ? "تار و پود" : "آوا");
  await expect(page.locator("body")).not.toContainText("هوش کارت");
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  if (clothing) {
    await page.getByRole("button",{name:"محصول بعدی"}).click();
    await expect(page.locator(".photo-caption")).toContainText("بافت شیری");
  } else {
    await page.locator(".showcase-choice").nth(1).click();
    await expect(page.locator(".glass-hero h2")).toContainText("ایرباد پالس");
  }
  await page.getByRole("link",{name:"همه محصولات"}).click();
  await page.getByRole("searchbox").fill(clothing ? "پالتو" : "ایرباد");
  await expect(page.locator(".product-tile")).toHaveCount(1);
  await page.locator(".product-tile").click();
  await expect(page.locator(".detail-photo img")).toBeVisible();
  if (clothing) await page.getByRole("button",{name:"M",exact:true}).click();
  await page.getByRole("button",{name:"افزودن به سبد خرید"}).click();
  await page.getByRole("link",{name:/مشاهده سبد خرید/}).click();
  await expect(page.locator(".cart-row").first()).toContainText(clothing?"M":"سرمه‌ای");
  await page.getByLabel("محدوده ارسال").selectOption("IR");
  for (const [key,value] of Object.entries({
    name:"خریدار نمونه",email:"shop"+Date.now()+"@example.com",phone:"+989120000000",
    street:"خیابان نمونه",region:"تهران",city:"تهران",postal:"1476685461",
  })) await page.locator('input[name="'+key+'"]').fill(value);
  await page.getByRole("button",{name:"خرید مهمان"}).click();
  await expect(page.getByRole("heading",{name:"در حال آماده‌سازی"})).toBeVisible({timeout:15000});
});
