import { expect,test } from "@playwright/test";

test.skip(process.env.STORE_PROFILE!=="retail"||process.env.E2E_DEMO!=="1","Disposable retail shop");

test("merchant corrects stock, dispatches, receives and refunds a physical item",async({page,browser})=>{
  test.setTimeout(120000);
  const sku="ops-"+Date.now();
  const post=async(path:string,data:object)=>{
    const response=await page.request.post("/api/"+path,{data});
    expect(response.ok(),await response.text()).toBe(true);
    return response.json();
  };
  await post("auth/login",{email:"operator@example.com",password:process.env.E2E_ADMIN_PASSWORD});
  const product=await post("admin/products",{name:"دفتر آزمایشی",slug:sku});
  await post("admin/plans",{product_id:product.id,name:"سبز",sku,price_irr:530000,fulfillment:"physical"});
  const button=(name:string)=>page.getByRole("button",{name,exact:true});
  const dialog=page.getByRole("dialog");
  await page.setViewportSize({width:375,height:844});
  await page.goto("/admin?section=inventory&q="+sku);
  await button("تغییر موجودی").click();
  await dialog.getByRole("spinbutton").fill("3");
  await dialog.getByLabel("دلیل تغییر").fill("شمارش آغاز دوره");
  await dialog.getByRole("checkbox").check();
  await button("ذخیره تغییرات").click();
  await expect(page.locator("td[data-label=آزاد] strong")).toHaveText("۳");

  const customer=await browser.newPage({baseURL:process.env.PLAYWRIGHT_BASE_URL});
  try {
    await customer.goto("/products/"+sku);
    await customer.getByRole("button",{name:"افزودن به سبد خرید"}).click();
    await customer.getByRole("link",{name:/مشاهده سبد خرید/}).click();
    await customer.getByLabel("محدوده ارسال").selectOption("IR");
    for(const [key,value] of Object.entries({name:"خریدار نمونه",email:"shop"+Date.now()+"@example.com",phone:"+989120000000",
      street:"خیابان نمونه",region:"تهران",city:"تهران",postal:"1476685461"})){
      await customer.locator('input[name="'+key+'"]').fill(value);
    }
    await customer.getByRole("button",{name:"خرید مهمان"}).click();
    await expect(customer.getByRole("heading",{name:"در حال آماده‌سازی"})).toBeVisible({timeout:15000});
    const id=new URL(customer.url()).pathname.split("/").pop();
    await page.setViewportSize({width:1440,height:960});
    await page.goto("/admin?section=orders&q="+id);
    const open=async()=>{
      await button("جزئیات و پردازش").click();
      await expect(dialog.getByText("تراکنش‌ها",{exact:true})).toBeVisible();
    };
    await open();
    await button("گروه‌بندی و ارسال").click();
    await dialog.getByLabel("شرکت حمل").fill("پست");
    await dialog.getByLabel("کد رهگیری").fill("TRK123");
    await button("تأیید ارسال").click();
    await expect(dialog).toHaveCount(0);
    await open();
    await button("ثبت تحویل").click();
    await button("تأیید تحویل").click();
    await expect(dialog).toHaveCount(0);
    await customer.reload();
    await customer.getByLabel("علت").fill("رنگ متفاوت");
    const sent=customer.waitForResponse(r=>r.url().endsWith("/return"));
    await customer.getByRole("button",{name:"درخواست مرجوعی"}).click();
    expect((await sent).ok()).toBe(true);
    for(const action of ["تأیید مرجوعی","تأیید دریافت","ثبت بازپرداخت انجام‌شده"]){
      await page.goto("/admin?section=orders&q="+id);
      await open();
      const panel=dialog.locator(".refund-list");
      await panel.locator("summary").click();
      if(action==="تأیید مرجوعی")await panel.locator("input[name=reply]").fill("بازگشت به انبار");
      else if(action==="تأیید دریافت")await panel.getByLabel("بازگشت به موجودی").check();
      else {
        await panel.getByLabel("علت",{exact:true}).fill("مرجوعی");
        await panel.locator("input[name=reference]").fill(sku);
        await panel.getByRole("checkbox").check();
      }
      const result=page.waitForResponse(r=>r.request().method()==="POST"&&r.url().includes("/api/admin/orders/"));
      await panel.getByRole("button",{name:action,exact:true}).click();
      expect((await result).ok()).toBe(true);
      await expect(dialog).toHaveCount(0);
    }
    const current=await customer.request.get("/api/orders/"+id);
    expect((await current.json()).status).toBe("refunded");
  }finally{await customer.close()}
});

test("dashboard, Jalali date range, Excel sales and IRR journal",async({page})=>{
  expect((await page.request.post("/api/auth/login",{data:{email:"operator@example.com",password:process.env.E2E_ADMIN_PASSWORD}})).ok()).toBe(true);
  await page.goto("/admin");
  await expect(page.locator(".m-metrics section")).toHaveCount(4);
  await page.getByRole("button",{name:"جمع کردن منو"}).click();
  await expect(page.locator(".m-app[data-theme]")).toHaveAttribute("data-mini","true");
  await page.keyboard.press("Control+k");
  await page.getByRole("searchbox").fill("LIN-0-M");
  await expect(page.locator("dialog a")).not.toHaveCount(0);
  await page.keyboard.press("Escape");
  await page.getByRole("link",{name:"گزارش کامل"}).click();
  await page.locator(".m-date").click();
  await page.getByRole("button",{name:"۳۰ روز اخیر"}).click();
  await expect(page.getByText("سود ناخالص",{exact:true})).toBeVisible();
  for(const name of ["خروجی اکسل","سند CSV"]){
    const download=page.waitForEvent("download");
    await page.getByRole("button",{name}).click();
    expect(await (await download).failure()).toBeNull();
  }
  for(const width of [1440,768,375]){
    await page.setViewportSize({width,height:900});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  }
  await page.getByRole("button",{name:"حالت تیره"}).click();
  await expect(page.locator(".m-app[data-theme]")).toHaveAttribute("data-theme","dark");
  await page.getByRole("button",{name:"منوی مدیریت"}).click();
  await page.getByRole("dialog").getByRole("link",{name:"تنظیمات فروشگاه"}).click();
  await page.getByLabel("پایان‌نوشت فاکتور").fill("سپاس از خرید شما");
  await page.getByRole("button",{name:"ذخیره تنظیمات"}).click();
  await page.getByRole("button",{name:"تأیید و ذخیره"}).click();
  await expect(page.getByText("تنظیمات ذخیره شد.")).toBeVisible();
  await expect(page.getByLabel("پایان‌نوشت فاکتور")).toHaveValue("سپاس از خرید شما");
});

test("warehouse receipt, transfer and disabled workspace tools", async ({page}) => {
  test.setTimeout(90000);
  const api = page.request;
  expect((await api.post("/api/auth/login", {data:{
    email:"operator@example.com", password:process.env.E2E_ADMIN_PASSWORD
  }})).ok()).toBe(true);
  const url = "/api/admin/merchant/settings";
  const initial = (await (await api.get(url)).json()).values;
  const depot = "شعبه " + Date.now();
  const dialog = page.getByRole("dialog");
  const button = (name:string) => page.getByRole("button",{name,exact:true});
  await page.goto("/admin?section=settings");
  await page.getByLabel("چند انبار").check();
  await page.getByRole("checkbox",{name:"ورود و خروج فایل",exact:true}).uncheck();
  await page.getByRole("checkbox",{name:"گزارش فروش",exact:true}).uncheck();
  await button("ذخیره تنظیمات").click();
  await button("تأیید و ذخیره").click();
  await expect(page.getByText("تنظیمات ذخیره شد.")).toBeVisible();
  try {
    expect((await api.get("/api/admin/imports/products/template")).status()).toBe(404);
    expect((await api.get("/api/admin/merchant/report?start=2026-03-20&end=2026-03-21")).status()).toBe(404);
    await page.goto("/admin?section=inventory&q=LIN-0-M");
    await expect(page.getByRole("link",{name:"گزارش‌ها"})).toHaveCount(0);
    await button("انبار جدید").click();
    await dialog.getByLabel("نام انبار").fill(depot);
    await button("ذخیره تغییرات").click();
    await expect(dialog).toHaveCount(0);
    const select = page.getByLabel("انتخاب انبار");
    await select.selectOption({label:depot});
    const available = page.locator("td[data-label=آزاد] strong");
    await expect(available).toHaveText("۰");
    for (const kind of ["purchase","transfer"]) {
      await button("تغییر موجودی").click();
      await dialog.getByLabel("نوع تغییر").selectOption(kind);
      if(kind==="purchase"){
        await dialog.getByLabel("تأمین‌کننده و تماس").fill("تولیدی محلی");
        await dialog.getByLabel("شماره رسید").fill("RC-28");
        await dialog.getByLabel("بهای هر واحد").fill("180000");
      } else {
        await dialog.getByLabel("انبار مقصد").selectOption("main");
      }
      await dialog.getByLabel(/تعداد تغییر/).fill("2");
      await dialog.getByLabel("دلیل تغییر").fill("خرید نمونه");
      await dialog.getByRole("checkbox").check();
      const saved = page.waitForResponse(r=>r.url().endsWith("/api/admin/operations/adjust"));
      await button("ذخیره تغییرات").click();
      const result = await saved;
      expect(result.ok(),await result.text()).toBe(true);
      await expect(available).toHaveText(kind==="purchase"?"۲":"۰");
    }
    await button("گردش کالا").click();
    await expect(page.getByText(/RC-28/)).toBeVisible();
  } finally {
    const current = (await (await api.get(url)).json()).values;
    const restore = await api.put(url,{data:{...initial,revision:current.revision}});
    expect(restore.ok(),await restore.text()).toBe(true);
  }
});
