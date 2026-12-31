import { expect, test } from "@playwright/test";

test.skip(process.env.E2E_DEMO !== "1" || process.env.E2E_GROCERY !== "1", "Requires a disposable grocery fixture");

test("grocery shopper confirms picked quantity before paying and tracks the courier", async ({page:admin,browser,baseURL}) => {
  test.setTimeout(150_000);
  admin.setDefaultTimeout(20_000);
  admin.setDefaultNavigationTimeout(30_000);
  const adminEmail = process.env.E2E_GROCERY_ADMIN_EMAIL || "operator@example.com";
  const adminPassword = process.env.E2E_ADMIN_PASSWORD;
  expect(adminPassword).toBeTruthy();
  const login = await admin.request.post("/api/auth/login",{timeout:20_000,data:{email:adminEmail,password:adminPassword}});
  expect(login.status()).toBe(200);
  const offers = await admin.request.get("/api/grocery/variants");
  expect(offers.ok()).toBe(true);
  const apple = (await offers.json()).find((row:{slug:string;available:boolean})=>row.slug==="orchard-apple" && row.available);
  expect(apple).toBeTruthy();
  const buyer = await browser.newPage({baseURL,viewport:{width:375,height:852}});
  buyer.setDefaultTimeout(20_000);
  buyer.setDefaultNavigationTimeout(30_000);
  const email = "grocery-e2e-"+Date.now()+"@example.com";
  try {
    const registration = await buyer.request.post("/api/auth/register",{data:{
      email,password:"GroceryExample123!",first_name:"خریدار نمونه",
    }});
    expect(registration.ok()).toBe(true);
    await buyer.goto("/products/orchard-apple?plan="+apple.plan_id);
    await buyer.getByRole("link",{name:"درخواست مقدار خواربار"}).click();
    await expect(buyer.getByRole("heading",{name:"درخواست‌های خواربار"})).toBeVisible();
    await expect(buyer.getByRole("combobox",{name:"کالا",exact:true})).toHaveValue(apple.plan_id);
    await buyer.getByLabel(/مقدار \(/).fill("۱٫۲۵");
    await buyer.getByLabel("پیشنهاد کالای جایگزین مجاز است").check();
    const requested = buyer.waitForResponse(response=>response.url().endsWith("/api/account/grocery")
      && response.request().method()==="POST");
    await buyer.getByRole("button",{name:"ثبت درخواست آماده‌سازی"}).click();
    const requestResponse = await requested;
    expect(requestResponse.status()).toBe(201);
    const request = await requestResponse.json();

    await admin.goto("/admin/grocery");
    await expect(admin.getByRole("heading",{name:"مدیریت خواربار"})).toBeVisible();
    const adminCard = admin.locator("article").filter({hasText:request.id.slice(0,8)});
    await adminCard.getByLabel(/مقدار اندازه‌گیری‌شده/).fill("1.217");
    const proposal = admin.waitForResponse(response=>response.url().endsWith("/pick"));
    await adminCard.getByRole("button",{name:"رزرو بسته‌ها و ارسال پیشنهاد"}).click();
    expect((await proposal).status()).toBe(200);

    await buyer.getByRole("button",{name:"به‌روزرسانی",exact:true}).click();
    await expect(buyer.getByText("1.217",{exact:true})).toBeVisible();
    await buyer.getByRole("button",{name:"تأیید کالاها و مقادیر آماده‌شده"}).click();
    await buyer.getByRole("link",{name:"ادامه به انتخاب تحویل و پرداخت"}).click();
    await expect(buyer).toHaveURL(/\/cart\?grocery=/);
    await buyer.getByRole("combobox").filter({has:buyer.getByRole("option",{name:"سراسر ایران",exact:true})}).selectOption("IR");
    await buyer.locator("[name=region]").fill("تهران");
    await buyer.locator("[name=city]").fill("تهران");
    await buyer.locator("[name=name]").fill("خریدار نمونه");
    await buyer.locator("[name=phone]").fill("09123456789");
    await buyer.locator("[name=street]").fill("خیابان انقلاب پلاک ۵۵");
    await buyer.locator("[name=postal]").fill("1476685461");
    const addressBook = buyer.getByLabel("پلاک",{exact:true});
    if (await addressBook.isVisible()) await addressBook.fill("55");

    const slots = buyer.getByRole("combobox",{name:"روز و بازهٔ زمانی تحویل"});
    await expect(slots).toBeVisible();
    const slot = await slots.locator("option[value]:not([disabled])").evaluateAll(options=>
      options.find(option=>(option as HTMLOptionElement).value)?.getAttribute("value"));
    expect(slot).toBeTruthy();
    await slots.selectOption(slot!);
    const checkout = buyer.waitForResponse(response=>response.url().endsWith("/api/cart/checkout"));
    await buyer.getByRole("button",{name:"تأیید مبلغ نهایی و ثبت سفارش"}).click();
    const checkoutResponse = await checkout;
    expect(checkoutResponse.status()).toBe(201);
    await buyer.waitForURL(/\/orders\/.+paid=1/,{waitUntil:"domcontentloaded"});
    const receipt = await buyer.request.get("/api"+new URL(buyer.url()).pathname);
    expect(receipt.ok()).toBe(true);
    const order = await receipt.json();
    expect(order.payments.find((payment:{status:string})=>payment.status==="paid")?.amount).toBeGreaterThan(0);

    await admin.getByRole("button",{name:"به‌روزرسانی",exact:true}).click();
    await adminCard.getByRole("button",{name:"تأیید بسته‌بندی"}).click();
    await adminCard.getByLabel("پیک یا محل تحویل").fill("پیک نمونه");
    const tracking = "E2E-"+Date.now();
    await adminCard.getByLabel("شمارهٔ رهگیری").fill(tracking);
    await adminCard.getByRole("button",{name:"ثبت ارسال یا آماده‌بودن برای دریافت"}).click();
    await adminCard.getByRole("button",{name:"تأیید تحویل"}).click();
    await expect(adminCard.getByRole("heading")).toContainText("تحویل‌شده");
    await buyer.reload();
    await expect(buyer.getByText(tracking,{exact:true})).toBeVisible();
  } finally {
    await buyer.close();
  }
});
