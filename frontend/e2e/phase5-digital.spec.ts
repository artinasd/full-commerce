import { mkdir, readFile, writeFile } from "node:fs/promises";
import { dirname } from "node:path";
import { expect, test } from "@playwright/test";

test.skip(process.env.E2E_DEMO !== "1" || process.env.E2E_DIGITAL !== "1", "Disposable digital preset");

test("merchant resumes an upload and delivers a private file to a paid buyer", async ({page,browser}, info)=>{
  test.setTimeout(180_000);
  page.setDefaultTimeout(20_000);
  const slug = "test-digital-" + Date.now();
  const productName = "آزمون بستهٔ فایل " + slug;
  const merchant = page.request;
  const admin = await merchant.post("/api/auth/login", {data:{
    email:process.env.E2E_ADMIN_EMAIL || "operator@example.com", password:process.env.E2E_ADMIN_PASSWORD,
  }});
  expect(admin.ok(),await admin.text()).toBe(true);
  const product = await merchant.post("/api/admin/products",{data:{name:productName,slug}});
  expect(product.ok(),await product.text()).toBe(true);
  const variant = await merchant.post("/api/admin/plans",{data:{
    name:"نسخهٔ دانلودی",product_id:(await product.json()).id,sku:slug,fulfillment:"download",
    duration_days:30,price_irr:2_000_000,
  }});
  expect(variant.ok(),await variant.text()).toBe(true);

  await page.setViewportSize({width:1440,height:960});
  const catalogReady = page.waitForResponse(response=>new URL(response.url()).pathname==="/api/admin/catalog" && response.ok());
  await page.goto("/admin?catalog="+slug,{waitUntil:"domcontentloaded"});
  await catalogReady;
  await page.getByText(/^تنوع‌ها و قیمت/).click();
  await page.getByText("فایل‌های محصول", {exact:true}).click();
  const editorReady = page.waitForResponse(response=>response.url().includes("/versions?page=1"));
  await page.getByRole("button",{name:"نمایش نسخه‌های منتشرشده"}).click();
  expect((await editorReady).ok()).toBe(true);
  const filename = slug + ".bin";
  const payload = Buffer.alloc(6 * 1024 ** 2, 0x7b);
  const source = info.outputPath(filename);
  await mkdir(dirname(source),{recursive:true});
  await writeFile(source,payload);
  await page.getByLabel("فایل خصوصی").setInputFiles(source);
  const chunks = "**/api/admin/digital/uploads/*?offset=*";
  await page.route(chunks,route=>route.request().url().endsWith("=0") ? route.continue() : route.abort());
  await page.getByRole("button",{name:"بارگذاری فایل",exact:true}).click();
  await expect(page.getByRole("alert").filter({hasText:"بارگذاری متوقف شد"})).toBeVisible();
  await page.unroute(chunks);
  await page.getByRole("button",{name:"ادامهٔ بارگذاری"}).click();
  await expect(page.getByText("فایل آماده است.", {exact:true})).toBeVisible();
  await page.getByLabel("نام نسخه").fill("نسخهٔ آزمون");
  await page.getByLabel("سقف دریافت هر فایل").fill("1");
  await page.getByRole("button",{name:"انتشار فایل‌ها"}).click();
  await expect(page.getByText("نسخه برای خریدهای جدید منتشر شد.")).toBeVisible();
  await expect(page.getByText("نسخهٔ فعلی")).toBeVisible();

  const baseURL = process.env.PLAYWRIGHT_BASE_URL ?? "http://localhost:3000";
  const buyer = await browser.newPage({baseURL,viewport:{width:375,height:844},acceptDownloads:true});
  buyer.setDefaultTimeout(20_000);
  try {
    const registration = await buyer.request.post("/api/auth/register",{data:{
      email:slug+"@example.com",password:"LocalDemoOnly123",
    }});
    expect(registration.ok(),await registration.text()).toBe(true);
    await buyer.goto("/products/"+slug,{waitUntil:"domcontentloaded"});
    await buyer.getByRole("button",{name:"افزودن به سبد خرید"}).click();
    await buyer.getByRole("link",{name:/مشاهده سبد خرید/}).click();
    await buyer.getByRole("button",{name:"ثبت و پرداخت سفارش"}).click();
    await buyer.waitForURL("**/orders/**");
    const orderId = new URL(buyer.url()).pathname.split("/").at(-1);
    const order = await buyer.request.get("/api/orders/"+orderId);
    expect(order.ok()).toBe(true);
    const receipt = await order.json();
    expect(receipt.status).toBe("delivered");

    await buyer.goto("/dashboard/downloads",{waitUntil:"domcontentloaded"});
    await expect(buyer.getByRole("heading",{name:"کتابخانهٔ دانلود"})).toBeVisible();
    await expect(buyer.getByText(productName)).toBeVisible();
    await buyer.getByRole("button",{name:"نمایش فایل‌های خریداری‌شده"}).click();
    await expect(buyer.getByText(filename,{exact:true})).toBeVisible();
    await buyer.getByRole("button",{name:"ساخت لینک دریافت"}).click();
    const link = buyer.getByRole("link",{name:/دانلود.*اعتبار/});
    const href = await link.getAttribute("href");
    const response = buyer.waitForEvent("download");
    await link.click();
    const downloaded = await response;
    expect(downloaded.suggestedFilename()).toBe(filename);
    expect((await readFile(await downloaded.path())).equals(payload)).toBe(true);
    const partial = await buyer.request.get(href!,{headers:{range:"bytes=1-3"}});
    expect(partial.status()).toBe(206);
    expect(await partial.body()).toEqual(payload.subarray(1,4));
    expect(await buyer.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);

    await page.goto("/admin?section=digital",{waitUntil:"domcontentloaded"});
    await page.getByRole("button",{name:"نمایش گزارش"}).click();
    await expect(page.getByRole("row",{name:new RegExp(filename)})).toContainText("۱");
    const refund = await merchant.post("/api/admin/orders/"+orderId+"/lines/"+receipt.lines[0].id+"/refund",{
      data:{reason:"تست بازپرداخت فایل",reference:slug},
    });
    expect(refund.ok(),await refund.text()).toBe(true);
    expect((await buyer.request.get(href!)).status()).toBe(404);
    await buyer.reload();
    await expect(buyer.getByText("بازپرداخت شده",{exact:true})).toBeVisible();
  } finally {
    await buyer.close();
  }
});
