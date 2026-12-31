import { expect, test } from "@playwright/test";

test.skip(process.env.STORE_PROFILE !== "retail" || process.env.E2E_DEMO !== "1", "Disposable retail database");

test("merchant creates a category, assigns a product and saves a two-axis matrix", async ({page})=>{
  const login=await page.request.post("/api/auth/login",{
    data:{email:process.env.E2E_ADMIN_EMAIL||"operator@example.com",password:process.env.E2E_ADMIN_PASSWORD},
  });
  expect(login.ok()).toBe(true);
  const slug="sample-"+Date.now();
  const created=await page.request.post("/api/admin/products",{data:{name:slug,slug,is_active:false}});
  expect(created.ok()).toBe(true);
  const {id}=await created.json();
  await page.setViewportSize({width:375,height:812});
  await page.goto("/admin?catalog="+slug);
  const panel=page.locator(".ct-panel");
  await panel.locator("summary").first().click();
  await panel.getByRole("button",{name:"دسته‌ها"}).click();
  await panel.locator("input[name=name]").fill(slug);
  await panel.locator("input[name=slug]").fill(slug);
  await panel.getByRole("button",{name:"ذخیره",exact:true}).click();
  await expect(panel.getByRole("status").first()).toContainText("ذخیره شد");
  await panel.getByRole("button",{name:"مشخصات و تنوع کالا"}).click();
  await panel.locator("select").first().selectOption(id);
  await panel.getByRole("checkbox",{name:slug}).check();
  await panel.getByRole("button",{name:"ذخیرهٔ مشخصات"}).click();
  await expect(panel.getByRole("status").first()).toContainText("ذخیره شد");
  await expect(panel.getByRole("checkbox",{name:slug})).toBeChecked();
  await panel.getByLabel("فروش · ریال").first().fill("84000000");
  await panel.locator(".ct-builder summary").click();
  await panel.getByRole("button",{name:"محور دیگر"}).click();
  for(const [index,name,values] of [[0,"رنگ","آبی، سبز"],[1,"سایز","S, M"]] as const){
    await panel.getByLabel("محور",{exact:true}).nth(index).fill(name);
    await panel.getByLabel("گزینه‌ها با ویرگول").nth(index).fill(values);
  }
  await panel.getByRole("button",{name:"پیش‌نمایش ترکیب‌ها"}).click();
  await expect(panel.locator(".ct-row")).toHaveCount(4);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await panel.locator(".ct-row").first().getByLabel("بارکد").fill(slug);
  const response=page.waitForResponse(r=>r.url().endsWith("/variants")&&r.request().method()==="PUT");
  await panel.getByRole("button",{name:/ذخیرهٔ تنوع/}).click();
  const saved=await response;
  expect(saved.ok(),await saved.text()).toBe(true);
  await page.reload();
  const products=await (await page.request.get("/api/admin/products?q="+slug)).json();
  expect(products[0].category_ids).toHaveLength(1);
  expect(products[0].plans).toHaveLength(4);
  expect(products[0].plans[0]).toMatchObject({barcode:slug,price_irr:84000000,options:{"سایز":"S","رنگ":"آبی"}});
  expect((await page.request.get("/api/products/"+slug)).status()).toBe(404);
});
