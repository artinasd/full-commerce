import { test, expect } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { join } from "node:path";

test.skip(process.env.E2E_DEMO !== "1", "Disposable shop only");

test("Persian guest order collects a province and charges one shipping fee", async ({page,request})=>{
  test.skip(process.env.STORE_PROFILE !== "hooshcard", "HooshCard only");
  expect((await request.post("/api/auth/login",{
    data:{email:"operator@example.com",password:process.env.E2E_ADMIN_PASSWORD},
  })).ok()).toBe(true);
  const slug="notebook-"+Date.now();
  const product=await request.post("/api/admin/products",{data:{name:"دفتر",slug}});
  const plan=await request.post("/api/admin/plans",{data:{
    product_id:(await product.json()).id,name:"سبز",sku:slug,price_irr:200000,price_usdt:"2.25",fulfillment:"physical",
  }});
  const stock=await request.post("/api/admin/inventory",{data:{plan_id:(await plan.json()).id,items:[{},{}]}});
  expect(stock.ok()).toBe(true);
  await page.goto("/products/"+slug);
  await page.getByRole("button",{name:"افزودن به سبد خرید"}).click();
  await page.getByRole("link",{name:/مشاهده سبد خرید/}).click();
  await page.locator("article select").selectOption("2");
  await page.getByLabel("محدوده ارسال").selectOption("IR");
  for (const [key,value] of Object.entries({
    name:"خریدار نمونه",email:"shop"+Date.now()+"@example.com",phone:"+989120000000",
    street:"خیابان نمونه",region:"تهران",city:"تهران",postal:"1476685461",
  })) await page.locator('input[name="'+key+'"]').fill(value);
  await page.locator(".cart-summary select").selectOption("rial");
  await page.getByRole("button",{name:"خرید مهمان"}).click();
  await page.waitForURL("**/orders/**",{timeout:15000});
  await expect(page.getByRole("heading",{name:"در حال آماده‌سازی"})).toBeVisible();
  const order=await (await page.request.get("/api"+new URL(page.url()).pathname)).json();
  expect(order.amount_irr).toBe(800000);
  expect(order.lines).toHaveLength(2);
  expect(order.shipment.address.region).toBe("تهران");
});

test("guest shipment, private recovery, dispatch, return and refund", async ({page,browser}) => {
  test.skip(process.env.STORE_PROFILE !== "gadgets", "Gadgets only");
  test.setTimeout(75000);
  const stamp=Date.now();
  const email="shop"+stamp+"@example.com";
  await page.setViewportSize({width:375,height:812});
  await page.goto("/products/arc");
  await page.getByRole("button",{name:"Add to cart"}).click();
  await page.getByRole("link",{name:/View cart/}).click();
  const area=page.getByLabel("Delivery area");
  await area.selectOption("US-NY");
  await expect(page.locator("aside")).toContainText("17.50 USDT");
  await area.selectOption("US-CA");
  await expect(page.locator("aside")).toContainText("15.80 USDT");
  for (const [key,value] of Object.entries({
    name:"Sam Sample",email,phone:"+14155550155",street:"123 Demo Road",city:"San Francisco",postal:"94103",
  })) await page.locator('input[name="'+key+'"]').fill(value);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await page.getByRole("button",{name:"Check out as guest"}).click();
  await page.waitForURL("**/orders/**",{timeout:15000});
  const path=new URL(page.url()).pathname;
  const orderId=path.split("/").pop();
  await expect(page.getByRole("heading",{name:"Preparing to ship"})).toBeVisible();
  expect(await page.evaluate(()=>JSON.stringify([localStorage,sessionStorage]))).not.toContain("Demo Road");
  const invoice=await page.request.get("/api"+path+"/invoice");
  expect(await invoice.text()).toContain("Tax 0.80 USDT");
  await page.context().clearCookies();
  expect((await page.request.get("/api"+path)).status()).toBe(401);
  let link="";
  await expect.poll(async ()=>{
    link=await readFile(join(process.env.E2E_MAIL_DIR!,email+".guest"),"utf8").catch(()=>"");
    return Boolean(link);
  },{timeout:15000}).toBe(true);
  await page.goto(link);
  await page.waitForURL("**"+path);
  await expect(page.getByText("Sam Sample")).toBeVisible();

  const staff=await browser.newPage({baseURL:process.env.PLAYWRIGHT_BASE_URL});
  try {
    expect((await staff.request.post("/api/auth/login",{
      data:{email:"operator@example.com",password:process.env.E2E_ADMIN_PASSWORD},
    })).ok()).toBe(true);
    const panel=staff.locator(".refund-list");
    async function open() {
      await staff.goto("/admin?q="+orderId);
      await panel.locator("summary").click();
    }
    async function act(name:string){
      const response=staff.waitForResponse(r=>r.request().method()==="POST" && r.url().includes("/api/admin/orders/"));
      await panel.getByRole("button",{name}).click();
      expect((await response).ok()).toBe(true);
      await expect(panel.locator("summary")).toBeVisible();
      await expect(panel).not.toHaveAttribute("open","");
    }
    await open();
    await panel.getByLabel("Carrier").fill("Test Post");
    await panel.getByLabel("Tracking number").fill("SHIP123");
    await act("Mark shipped");
    await page.reload();
    await expect(page.getByText(/SHIP123/)).toBeVisible();
    await open();
    await act("Confirm delivery");
    await page.reload();
    await page.getByLabel("Reason").fill("Wrong color");
    await page.getByRole("button",{name:"Request return"}).click();
    await expect(page.getByText("Return in progress")).toBeVisible();
    await open();
    await panel.getByLabel(/Return instructions/).fill("Bring the headset to reception");
    await act("Approve return");
    await open();
    await panel.getByLabel("Return to stock").check();
    await act("Confirm receipt");
    await open();
    await panel.getByLabel("Reason",{exact:true}).fill("Headset exchange");
    await panel.getByLabel("Confirmed provider refund reference").fill("ship-"+stamp);
    await panel.getByRole("checkbox").check();
    await act("Record completed refund");
    await page.reload();
    await expect(page.getByRole("heading",{name:"Refunded"})).toBeVisible();
  } finally { await staff.close(); }
});
