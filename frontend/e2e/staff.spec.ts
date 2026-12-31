import { expect, test } from "@playwright/test";

test.skip(process.env.STORE_PROFILE !== "retail" || process.env.E2E_DEMO !== "1", "Disposable retail database");

test("owner invites a restricted analyst, checks isolation and revokes the session", async ({ page, browser })=>{
  const login=await page.request.post("/api/auth/login",{
    data:{email:process.env.E2E_ADMIN_EMAIL||"operator@example.com",password:process.env.E2E_ADMIN_PASSWORD},
  });
  expect(login.ok()).toBe(true);
  const credentials={email:"analyst-"+Date.now()+"@example.com",password:"disposable-analyst-pass"};
  await page.setViewportSize({width:768,height:1024});
  await page.goto("/admin?section=staff");
  await page.getByRole("button",{name:"دعوت همکار",exact:true}).click();
  const dialog=page.getByRole("dialog");
  await dialog.getByLabel("ایمیل کاری").fill(credentials.email);
  await dialog.getByLabel("نقش همکار").selectOption("analyst");
  await dialog.getByRole("button",{name:"ساخت دعوت‌نامه"}).click();
  const url=await dialog.getByLabel("پیوند خصوصی").inputValue();
  await dialog.getByRole("button",{name:"بستن"}).click();
  const staff=await browser.newPage({viewport:{width:375,height:812}});
  const origin=new URL(url).origin;
  try {
    await staff.goto(url);
    await staff.getByLabel("نام و نام خانوادگی").fill("کارشناس آزمایشی");
    await staff.getByLabel("رمز عبور",{exact:true}).fill(credentials.password);
    await staff.getByLabel("تکرار رمز عبور",{exact:true}).fill(credentials.password);
    await staff.getByRole("button",{name:"فعال‌سازی حساب"}).click();
    await expect(staff.getByText(/حساب کاری شما فعال شد/)).toBeVisible();
    const response=await staff.request.post(origin+"/api/auth/login",{data:credentials});
    expect(response.ok()).toBe(true);
    expect((await response.json()).user.permissions).toEqual(["analytics","dashboard","exports"]);
    await staff.goto(origin+"/admin");
    await expect(staff.locator(".m-app[data-theme]")).toBeVisible();
    await expect(staff.locator('a[href*="section=customers"]')).toHaveCount(0);
    for(const route of ["/admin/customers","/admin/staff","/admin/imports/customers/export","/admin/orders"]){
      expect((await staff.request.get(origin+"/api"+route)).status()).toBe(403);
    }
    for (const width of [375,768,1440]) {
      await staff.setViewportSize({width,height:900});
      expect(await staff.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    }
    await page.reload();
    const row=page.getByRole("row").filter({hasText:credentials.email});
    await row.getByRole("button",{name:"تعلیق",exact:true}).click();
    await page.getByRole("dialog").getByRole("button",{name:"تأیید",exact:true}).click();
    await expect(row).toContainText("معلق");
    expect((await staff.request.get(origin+"/api/auth/me")).ok()).toBe(false);
    expect((await staff.request.post(origin+"/api/auth/login",{data:credentials})).status()).toBe(403);
  } finally {await staff.close();}
});

test("customer tags, segmentation and private notes",async({page,browser})=>{
  const login=await page.request.post("/api/auth/login",{
    data:{email:process.env.E2E_ADMIN_EMAIL||"operator@example.com",password:process.env.E2E_ADMIN_PASSWORD},
  });
  expect(login.ok()).toBe(true);
  const id=Date.now();
  const email="customer-"+id+"@example.com";
  const buyer=await browser.newPage();
  try {
    const response=await buyer.request.post("/api/auth/register",{data:{email,password:"disposable-test-123"}});
    expect(response.ok()).toBe(true);
    await page.goto("/admin?section=customers&q="+encodeURIComponent(email));
    await page.getByRole("button",{name:email,exact:true}).click();
    const dialog=page.getByRole("dialog");
    const tag="نمونه"+id;
    await dialog.getByLabel("برچسب‌ها با ویرگول").fill(tag);
    await dialog.getByRole("button",{name:"ثبت برچسب‌ها"}).click();
    await expect(dialog.getByRole("status")).toHaveText("تغییرات ثبت شد");
    await dialog.getByRole("button",{name:"یادداشت",exact:true}).click();
    await dialog.getByLabel("یادداشت داخلی").fill("پیگیری تماس");
    await dialog.getByRole("button",{name:"ثبت یادداشت"}).click();
    await expect(dialog.getByText("پیگیری تماس")).toBeVisible();
    await dialog.getByRole("button",{name:"بستن"}).click();
    await page.getByLabel("برچسب",{exact:true}).fill(tag);
    await page.getByRole("button",{name:"جست‌وجو",exact:true}).last().click();
    await expect(page.getByRole("row").filter({hasText:email})).toContainText(tag);
  } finally {await buyer.close();}
});

