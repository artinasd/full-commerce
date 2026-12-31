import { expect,test } from "@playwright/test";

test.skip(process.env.STORE_PROFILE!=="retail"||process.env.E2E_DEMO!=="1","Disposable retail database");

test("merchant edits a private draft, uploads photos and resumes a Persian XLSX",async({page})=>{
  const login=await page.request.post("/api/auth/login",{
    data:{email:process.env.E2E_ADMIN_EMAIL||"operator@example.com",password:process.env.E2E_ADMIN_PASSWORD},
  });
  expect(login.ok()).toBe(true);
  const slug="catalog-"+Date.now();
  await page.setViewportSize({width:768,height:1024});
  await page.goto("/admin?section=catalog");
  await page.getByRole("button",{name:"محصول جدید"}).click();
  const dialog=page.getByRole("dialog");
  await dialog.getByLabel("نام محصول",{exact:true}).fill(slug);
  await dialog.getByLabel("اسلاگ").fill(slug);
  await dialog.getByLabel("توضیحات",{exact:true}).fill("**سفال** <script>unsafe()</script>");
  await dialog.getByLabel("عنوان سئو").fill("ظروف سفالی");
  await dialog.getByRole("button",{name:"پیش‌نمایش متن"}).click();
  await expect(dialog.locator("strong")).toHaveText("سفال");
  await dialog.getByRole("button",{name:"ایجاد محصول"}).click();
  await expect(page).toHaveURL(new RegExp("catalog="+slug));
  await page.getByRole("button",{name:"تصاویر",exact:true}).first().click();
  await dialog.locator("input[type=file]").setInputFiles("public/stores/photos/8.jpg");
  await dialog.getByLabel("توضیح تصویر").fill("پوشاک");
  await dialog.getByRole("button",{name:"ذخیره تصاویر"}).click();
  await expect(dialog.getByText("تصاویر ذخیره شدند")).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(768);
  await page.reload();
  await page.getByRole("button",{name:"پیش‌نمایش",exact:true}).first().click();
  await expect(dialog.getByAltText("پوشاک")).toBeVisible();
  expect((await page.request.get("/api/products/"+slug)).status()).toBe(404);

  await page.setViewportSize({width:375,height:812});
  await page.goto("/admin?section=imports");
  const template=await page.request.get("/api/admin/imports/products/template");
  expect(template.ok()).toBe(true);
  await page.locator("input[type=file]").setInputFiles({name:"کالا.xlsx",buffer:await template.body(),
    mimeType:"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"});
  await page.getByRole("button",{name:"بارگذاری و تطبیق ستون‌ها"}).click();
  await page.getByRole("button",{name:"اعتبارسنجی و پیش‌نمایش"}).click();
  await expect(page.getByRole("button",{name:"ثبت نهایی"})).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await page.reload();
  await page.getByRole("button",{name:"ادامه",exact:true}).first().click();
  await page.getByRole("button",{name:"ثبت نهایی"}).click();
  await dialog.getByRole("button",{name:"تأیید"}).click();
  await expect(page.getByText("تغییرات ثبت شد.")).toBeVisible();
  const products=await (await page.request.get("/api/admin/products?q=sample-mug")).json();
  expect(products[0]).toMatchObject({name:"ماگ سرامیکی",is_active:false});
});
