import { expect, test } from "@playwright/test";

test.skip(process.env.STORE_PROFILE !== "retail" || process.env.E2E_DEMO !== "1", "Disposable retail checkout");

test("merchant creates a coupon and a guest cart follows the buyer across devices", async ({page,browser})=>{
  const baseURL = process.env.PLAYWRIGHT_BASE_URL ?? "http://localhost:3000";
  const stamp = Date.now();
  const slug = `campaign-cart-${stamp}`;
  const title = `تخفیف سفارش ${stamp}`;
  const coupon = `CART${stamp}`;
  const identity = {email:`campaign-${stamp}@example.com`,password:"LocalOnly123"};
  const admin = page.request;
  const loggedIn = await admin.post("/api/auth/login",{data:{
    email:process.env.E2E_ADMIN_EMAIL || "operator@example.com",password:process.env.E2E_ADMIN_PASSWORD,
  }});
  expect(loggedIn.ok()).toBe(true);
  const product = await admin.post("/api/admin/products",{data:{name:"مجوز آزمایشی",slug}});
  expect(product.ok(),await product.text()).toBe(true);
  const plan = await admin.post("/api/admin/plans",{data:{product_id:(await product.json()).id,
    name:"نسخه دیجیتال",price_irr:1_200_000,sku:slug,fulfillment:"license",
  }});
  expect(plan.ok(),await plan.text()).toBe(true);
  const stock = await admin.post("/api/admin/inventory",{data:{plan_id:(await plan.json()).id,items:[{license_key:`DEMO-${stamp}`}]}});
  expect(stock.ok(),await stock.text()).toBe(true);

  await page.setViewportSize({width:1440,height:960});
  await page.goto("/admin?section=campaigns");
  await page.getByRole("button",{name:"کمپین جدید"}).click();
  await page.getByLabel("نام کمپین").fill(title);
  await page.getByLabel("کد تخفیف (خالی برای اعمال خودکار)").fill(coupon);
  await page.getByLabel("نوع تخفیف").selectOption("fixed");
  await page.getByLabel("مبلغ تخفیف (ریال)").fill("250000");
  await page.getByLabel("فعال",{exact:true}).check();
  await page.getByRole("button",{name:"ذخیرهٔ کمپین"}).click();
  await expect(page.getByText(title,{exact:true})).toBeVisible();

  const buyer = await browser.newPage({baseURL,viewport:{width:375,height:844}});
  const second = await browser.newPage({baseURL,viewport:{width:768,height:960}});
  try {
    await buyer.goto(`/products/${slug}`);
    await buyer.getByRole("button",{name:"افزودن به سبد خرید"}).click();
    await buyer.getByRole("link",{name:/مشاهده سبد خرید/}).click();
    await expect(buyer.getByRole("link",{name:"مجوز آزمایشی"})).toBeVisible();
    const registration = await buyer.request.post("/api/auth/register",{data:identity});
    expect(registration.ok(),await registration.text()).toBe(true);
    await buyer.reload();
    await expect(buyer.getByRole("button",{name:"ثبت و پرداخت سفارش"})).toBeEnabled();
    const secondLogin = await second.request.post("/api/auth/login",{data:identity});
    expect(secondLogin.ok(),await secondLogin.text()).toBe(true);
    await second.goto("/cart");
    await expect(second.getByRole("link",{name:"مجوز آزمایشی"})).toBeVisible();
    const saved = second.waitForResponse(response=>response.url().endsWith("/api/account/cart") && response.request().method()==="PUT");
    await second.getByRole("button",{name:"ذخیره برای بعد"}).click();
    expect((await saved).ok()).toBe(true);
    await buyer.reload();
    await buyer.getByRole("button",{name:"انتقال به سبد"}).click();
    await buyer.getByLabel("کد تخفیف",{exact:true}).fill(coupon);
    await buyer.getByRole("button",{name:"اعمال کد",exact:true}).click();
    await expect(buyer.getByText(title,{exact:true})).toBeVisible();
    await expect(buyer.locator(".cart-between").filter({hasText:"تخفیف کالا"})).toContainText("۲۵٬۰۰۰");
    await buyer.getByLabel("یادداشت سفارش (اختیاری)").fill("یادداشت خریدار آزمایشی");
    expect(await buyer.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
    await buyer.getByRole("button",{name:"ثبت و پرداخت سفارش"}).click();
    await buyer.waitForURL("**/orders/**");
    const orderId = new URL(buyer.url()).pathname.split("/").at(-1);
    const order = await (await buyer.request.get(`/api/orders/${orderId}`)).json();
    expect(order).toMatchObject({amount_irr:950000,discount_irr:250000,status:"delivered",customer_note:"یادداشت خریدار آزمایشی"});
    await second.reload();
    await expect(second.getByText("سبد خرید شما خالی است.")).toBeVisible();
    expect(await second.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(768);
    const report = await (await admin.get("/api/admin/promotions/report")).json();
    expect(report.items.find((row:{title:string})=>row.title===title)).toMatchObject({orders:"1",merchandise_irr:"250000"});
  } finally {
    await buyer.close();
    await second.close();
  }
});
