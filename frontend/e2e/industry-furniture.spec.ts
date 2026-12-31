import { expect, test } from "@playwright/test";

test.skip(process.env.E2E_DEMO !== "1" || process.env.E2E_INDUSTRY !== "furniture", "Disposable furniture preset required");

test("quoted furniture delivery retains installation and production details through checkout", async ({ page, browser, baseURL }) => {
  test.setTimeout(120_000);
  const staffLogin = await page.request.post("/api/auth/login", { data: {
    email: process.env.E2E_ADMIN_EMAIL || "operator@example.com", password: process.env.E2E_ADMIN_PASSWORD,
  }});
  expect(staffLogin.ok(),await staffLogin.text()).toBe(true);
  await page.setViewportSize({width:1440,height:1000});
  const buyer = await browser.newPage({baseURL,viewport:{width:375,height:844}});
  try {
    const email = `furniture-${Date.now()}@example.com`;
    const signup = await buyer.request.post("/api/auth/register", {data:{email,password:"Phase5FurnitureDemo123!",first_name:"خریدار نمونه"}});
    expect(signup.ok(),await signup.text()).toBe(true);

    await buyer.goto("/products/entryway-bench");
    await buyer.getByLabel("نصب در محل").selectOption("install");
    await buyer.getByRole("button",{name:"افزودن به سبد خرید"}).click();
    await expect(buyer.getByRole("link",{name:/مشاهده سبد خرید/})).toBeVisible();
    await buyer.getByRole("link",{name:"استعلام هزینهٔ ارسال این مدل"}).click();
    await buyer.getByLabel("استان",{exact:true}).fill("تهران");
    await buyer.getByLabel("شهر",{exact:true}).fill("تهران");
    await buyer.getByLabel("کدپستی").fill("1557312345");
    const notes = `تست نصب ${Date.now()}`;
    await buyer.getByLabel("توضیحات ارسال یا نصب").fill(notes);
    await buyer.getByRole("button",{name:"ثبت استعلام"}).click();
    await expect(buyer.getByText("در انتظار بررسی فروشگاه")).toBeVisible();

    await page.goto("/admin?section=industry");
    await page.getByRole("button",{name:"نمایش استعلام‌ها"}).click();
    const quote = page.locator("form").filter({hasText:notes});
    await quote.getByLabel("روش ارسال").selectOption("bulky");
    await quote.getByLabel("هزینه ارسال (ریال)").fill("2500001");
    await quote.getByRole("button",{name:"ارسال قیمت به مشتری"}).click();
    await expect(quote.getByText(/معتبر|تا /)).toBeVisible();

    await buyer.reload();
    await buyer.getByRole("link",{name:"بررسی قیمت و ادامهٔ خرید"}).click();
    await expect(buyer.getByText("با نصب",{exact:false})).toBeVisible();
    for (const [key,value] of Object.entries({name:"خریدار آزمایشی",phone:"09121234567",street:"خیابان نمونه پلاک ۳"})) {
      await buyer.locator(`input[name="${key}"]`).fill(value);
    }
    await buyer.getByRole("button",{name:"ثبت و پرداخت سفارش"}).click();
    await expect(buyer.getByRole("heading",{name:"در حال آماده‌سازی"})).toBeVisible({timeout:25_000});
    await expect(buyer.getByText(/در صف ساخت/)).toBeVisible();
    expect(await buyer.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);

    await page.getByRole("button",{name:"نمایش سفارش‌های ساخت"}).click();
    const orderId = new URL(buyer.url()).pathname.split("/").at(-1);
    const production = page.locator("article").filter({has:page.locator(`a[href$="${orderId}"]`)});
    await production.getByRole("button",{name:"شروع ساخت"}).click();
    await production.getByRole("button",{name:"آمادهٔ ارسال"}).click();
    await expect(production.getByText(/آماده ارسال/)).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(1440);

    const receipt = await buyer.request.get(`/api/orders/${orderId}`);
    expect(receipt.ok(),await receipt.text()).toBe(true);
    const lineId = (await receipt.json()).lines[0].id;
    const staffLine = `/api/admin/orders/${orderId}/lines/${lineId}`;
    for (const data of [{action:"ship",carrier:"پیک آزمایشی",tracking:`demo-${Date.now()}`},{action:"deliver"}]) {
      const update = await page.request.post(staffLine+"/shipping",{data});
      expect(update.ok(),await update.text()).toBe(true);
    }
    const request = await buyer.request.post(`/api/orders/${orderId}/lines/${lineId}/return`,{data:{reason:"بازگشت آزمایشی"}});
    expect(request.ok(),await request.text()).toBe(true);
    for (const data of [{action:"approve",reply:"تحویل به انبار"},{action:"receive",restock:true}]) {
      const update = await page.request.post(staffLine+"/shipping",{data});
      expect(update.ok(),await update.text()).toBe(true);
    }
    const refund = await page.request.post(staffLine+"/refund",{data:{
      method:"manual_bank",reference:`mock-${Date.now()}`,reason:"بازپرداخت آزمایشی",
    }});
    expect(refund.ok(),await refund.text()).toBe(true);
    expect((await refund.json()).status).toBe("refunded");
  } finally {
    await buyer.close();
  }
});
