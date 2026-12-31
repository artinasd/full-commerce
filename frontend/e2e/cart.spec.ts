import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";

test.skip(process.env.E2E_DEMO !== "1", "Requires disposable seeded shop and local mock checkout");
test.skip(!["gadgets","hooshcard"].includes(process.env.STORE_PROFILE || "hooshcard"),"Account-based demos");
const studio = process.env.STORE_PROFILE === "gadgets";

test("mobile cart retains quantities, submits one payment and delivers each unit", async ({page}) => {
  await page.setViewportSize({width:375,height:812});
  const registered = await page.request.post("/api/auth/register", {
    data:{email:"shop"+Date.now()+"@example.com",password:"LocalDemoOnly123"},
  });
  expect(registered.ok()).toBe(true);
  await page.goto(studio?"/products/mix-lab":"/products/chatgpt-plus");
  await page.getByRole("button",{name:studio?"Add to cart":"افزودن به سبد خرید"}).click();
  await page.getByRole("link",{name:studio?/View cart/:/مشاهده سبد خرید/}).click();
  const quantity = page.locator("article select");
  await quantity.selectOption("2");
  await page.reload();
  await expect(quantity).toHaveValue("2");
  const button = page.getByRole("button",{name:studio?"Place order":"ثبت و پرداخت سفارش"});
  await expect(button).toBeEnabled();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  if(studio) await expect(page.locator("aside")).toContainText("25.00 USDT");
  await button.click();
  await page.waitForURL("**/orders/**");
  await expect(page.locator(".cart-row")).toHaveCount(2);
  const reveal = page.getByRole("button",{name:studio?"Show access details":"نمایش اطلاعات دریافت"});
  await reveal.first().click();
  await expect(page.locator(".cart-row").first()).toContainText(".demo");
  await page.goto("/cart");
  await expect(page.getByText(studio?"Your cart is empty.":"سبد خرید شما خالی است.")).toBeVisible();
});

test("license and private file are delivered independently and an external refund revokes one", async ({page,request})=>{
  test.skip(!studio, "Gadgets digital products");
  const admin = await request.post("/api/auth/login",{
    data:{email:"operator@example.com",password:process.env.E2E_ADMIN_PASSWORD},
  });
  expect(admin.ok()).toBe(true);
  const stamp=Date.now();
  for(const kind of ["license","download"]){
    const slug=kind+"-"+stamp;
    const product=await request.post("/api/admin/products",{data:{name:slug,slug}});
    expect(product.ok()).toBe(true);
    const plan=await request.post("/api/admin/plans",{data:{
      product_id:(await product.json()).id,name:"Edition",sku:slug,price_irr:200000,price_usdt:"2.25",fulfillment:kind,
    }});
    expect(plan.ok()).toBe(true);
    const id=(await plan.json()).id;
    const stock=kind==="download"
      ? await request.post("/api/admin/plans/"+id+"/asset",{data:{filename:"notes.txt",data:Buffer.from("Sample").toString("base64")}})
      : await request.post("/api/admin/inventory",{data:{plan_id:id,items:[{license_key:"TEST-KEY"}]}});
    expect(stock.ok()).toBe(true);
    await page.goto("/products/"+slug);
    await page.getByRole("button",{name:"Add to cart"}).click();
    await expect(page.getByRole("link",{name:/View cart/})).toBeVisible();
  }
  await page.goto("/cart");
  await page.locator("aside").getByRole("link",{name:"Sign in"}).click();
  await page.getByRole("link",{name:"Create account"}).click();
  await page.getByLabel("Email address").fill("shop"+stamp+"@example.com");
  await page.getByLabel("Password",{exact:true}).fill("ShopLocalOnly123");
  await page.getByRole("button",{name:"Create account"}).click();
  await expect(page.locator("aside")).toContainText("4.50 USDT");
  await page.getByRole("button",{name:"Place order"}).click();
  await page.waitForURL("**/orders/**");
  await page.getByRole("button",{name:"Show access details"}).click();
  await expect(page.getByText("TEST-KEY")).toBeVisible();
  const file=page.getByRole("link",{name:"Download",exact:true});
  const href=await file.getAttribute("href");
  const download=page.waitForEvent("download");
  await file.click();
  const saved=await download;
  expect(saved.suggestedFilename()).toBe("notes.txt");
  expect(await readFile(await saved.path(),"utf8")).toBe("Sample");
  const orderId=new URL(page.url()).pathname.split("/").pop();
  const order=await (await page.request.get("/api/orders/"+orderId)).json();
  const refund=await request.post("/api/admin/orders/"+orderId+"/lines/"+order.lines[1].id+"/refund",{
    data:{reference:"demo-"+stamp,reason:"Confirmed test refund"},
  });
  expect(refund.ok()).toBe(true);
  await page.reload();
  await expect(page.getByRole("heading",{name:"Partially refunded"})).toBeVisible();
  await expect(file).toHaveCount(0);
  expect((await page.request.get(href!)).status()).toBe(404);
  await page.getByRole("button",{name:"Show access details"}).click();
  await expect(page.getByText("TEST-KEY")).toBeVisible();
});
