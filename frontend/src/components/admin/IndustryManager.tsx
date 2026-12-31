"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import { apiFetch } from "@/lib/api";
import { physicalIndustries, physicalModules, type DeliveryQuote, type PhysicalIndustry, type ProductDetails, type ReceiptDetails } from "@/lib/industry";
import { date, industryEnabled, money, number } from "@/lib/store";
import type { Product } from "@/lib/types";
import { IndustryReceipt } from "@/components/products/IndustryDetails";

const root = "/admin/industry";
const dataOf = (form:HTMLFormElement)=>Object.fromEntries(new FormData(form));
const post = (body:unknown,method="POST")=>({method,body:JSON.stringify(body)});
const defaults = (industry:PhysicalIndustry):ProductDetails=>({industry,sizes:[],size_axis:"اندازه",color_axis:"رنگ",
  fit_guide:"",ingredients:"",usage:"",warnings:[],customization:[],lead_days:null,warranty:{},relationships:[],delivery_quote:false});

function JsonEditor({name,label,value,example}:{name:string;label:string;value:unknown;example:unknown}) {
  return <label>{label}<textarea name={name} defaultValue={JSON.stringify(value,null,2)} dir="ltr" rows={5}/>
    <small>نمونه ورودی <bdi>{JSON.stringify(example)}</bdi></small>
  </label>;
}

function Card({title,children}:{title:string;children:ReactNode}) {
  return <section className="m-card m-stack"><h2>{title}</h2>{children}</section>;
}

function ProductEditor({products}:{products:Product[]}) {
  const [id,setId]=useState("");
  const [settings,setSettings]=useState<ProductDetails>();
  const [status,setStatus]=useState("");
  const [busy,setBusy]=useState(false);
  const product=products.find(product=>product.id===id);
  const plans=product?.plans.filter(plan=>plan.fulfillment==="physical") || [];
  async function load(next:string) {
    setId(next);setStatus("");setSettings(undefined);
    if (!next) return;
    setBusy(true);
    try { setSettings((await apiFetch<ProductDetails|null>(root+"/products/"+next)) || defaults(physicalModules[0])); }
    catch(error) {setStatus((error as Error).message);}
    finally {setBusy(false);}
  }
  async function save(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!settings) return;
    const data=dataOf(event.currentTarget);
    setBusy(true);setStatus("");
    try {
      const payload=defaults(settings.industry);
      for (const key of ["size_axis","color_axis","fit_guide","ingredients","usage"] as const) {
        if (typeof data[key]==="string") payload[key]=data[key];
      }
      for (const key of ["sizes","customization","warranty","relationships"] as const) {
        if (data[key]) payload[key]=JSON.parse(String(data[key]));
      }
      if (data.warnings) payload.warnings=String(data.warnings).split("\n").map(text=>text.trim()).filter(Boolean);
      payload.lead_days=data.lead_days ? Number(data.lead_days) : null;
      payload.delivery_quote=!!data.delivery_quote;
      setSettings(await apiFetch<ProductDetails>(root+"/products/"+id,post(payload,"PUT")));setStatus("ذخیره شد");
    } catch (error) {setStatus((error as Error).message);}
    finally {setBusy(false);}
  }
  return <Card title="جزئیات تخصصی کالا">
    <label>کالای فیزیکی<select disabled={busy} value={id} onChange={event=>void load(event.target.value)}>
      <option value="">انتخاب کالا</option>{products.filter(item=>item.plans.some(plan=>plan.fulfillment==="physical"))
        .map(item=><option key={item.id} value={item.id}>{item.name}</option>)}
    </select></label>
    {settings && <form className="m-stack" key={id+settings.industry} onSubmit={save}>
      <label>نوع فعالیت<select value={settings.industry} onChange={event=>setSettings(defaults(event.target.value as PhysicalIndustry))}>
        {physicalModules.map(key=><option key={key} value={key}>{physicalIndustries[key]}</option>)}
      </select></label>
      {settings.industry==="fashion" && <>
        <label>محور اندازه<input name="size_axis" defaultValue={settings.size_axis}/></label>
        <label>محور رنگ<input name="color_axis" defaultValue={settings.color_axis}/></label>
        <label>راهنمای تن‌خور<textarea name="fit_guide" defaultValue={settings.fit_guide}/></label>
        <JsonEditor name="sizes" label="جدول اندازه (سانتی‌متر)" value={settings.sizes} example={[{size:"M",measurements_cm:{"دور سینه":94}}]}/>
      </>}
      {settings.industry==="cosmetics" && <>
        <label>ترکیبات<textarea name="ingredients" defaultValue={settings.ingredients}/></label>
        <label>روش مصرف<textarea name="usage" defaultValue={settings.usage}/></label>
        <label>هشدارها، هر مورد در یک سطر<textarea name="warnings" defaultValue={settings.warnings.join("\n")}/></label>
      </>}
      {["craft","furniture"].includes(settings.industry) && <>
        <label>زمان تولید به روز<input name="lead_days" type="number" min={1} max={730} defaultValue={settings.lead_days ?? ""}/></label>
        <JsonEditor name="customization" label="گزینه‌های سفارش و هزینهٔ ریالی" value={settings.customization}
          example={[{key:"engraving",label:"متن حکاکی",kind:"text",required:false,text_surcharge_irr:100000}]}/>
      </>}
      {settings.industry==="furniture" && <label><input type="checkbox" name="delivery_quote" defaultChecked={settings.delivery_quote}/>
        پیش از خرید این کالا، استعلام ارسال لازم است</label>}
      {settings.industry==="electronics" && <JsonEditor name="warranty" label="گارانتی مدل" value={settings.warranty}
        example={{[plans[0]?.id || "PLAN-ID"]:{provider:"گارانتی نمونه",days:365,terms:"همراه با شماره سریال"}}}/>}
      <JsonEditor name="relationships" label="ارتباط مدل‌ها" value={settings.relationships}
        example={[{plan_id:null,target_plan_id:"PLAN-ID",kind:"complementary"}]}/>
      {!!plans.length && <details><summary>شناسه مدل‌ها</summary>{plans.map(plan=><p key={plan.id}>{plan.name} · <bdi>{plan.id}</bdi></p>)}</details>}
      <button className="m-btn m-primary" disabled={busy}>ذخیرهٔ جزئیات</button>
    </form>}
    {status && <p role="status">{status}</p>}
  </Card>;
}

type StockRow = {id:string;warehouse_id:string;status:string;batch_code?:string;expires_on?:string;serial_number?:string;expired:boolean};
function StockEditor() {
  const [id,setId]=useState("");
  const [status,setStatus]=useState("");
  const [rows,setRows]=useState<StockRow[]>([]);
  const [page,setPage]=useState(0);
  const [busy,setBusy]=useState(false);
  async function load(page=0) {
    setRows(await apiFetch<StockRow[]>(root+"/stock/"+encodeURIComponent(id)+"?offset="+page*100));setPage(page);
  }
  async function perform(task:()=>Promise<unknown>) {
    if (!id.trim()) return;
    setBusy(true);setStatus("");
    try {await task();}catch(error){setStatus((error as Error).message);}
    finally {setBusy(false);}
  }
  return <Card title="ثبت بچ و سریال">
    <label>شناسهٔ مدل<input dir="ltr" value={id} maxLength={36} onChange={event=>{setId(event.target.value.trim());setRows([]);}}/></label>
    <form className="m-stack" onSubmit={event=>{
      event.preventDefault();
      const data=dataOf(event.currentTarget);
      void perform(async()=>{
        const serials=String(data.serials || "").split("\n").map(value=>value.trim()).filter(Boolean);
        await apiFetch(root+"/stock",post({plan_id:id, warehouse_id:data.warehouse_id || "main",
          quantity:serials.length || Number(data.quantity), batch_code:data.batch_code || null, expires_on:data.expires_on || null, serials}));
        setStatus("موجودی ثبت شد");await load();
      });
    }}>
      <label>شناسهٔ انبار<input name="warehouse_id" dir="ltr" defaultValue="main"/></label>
      <label>تعداد<input name="quantity" type="number" min={1} max={500} defaultValue={1}/></label>
      {industryEnabled("cosmetics") && <>
        <label>شماره بچ<input name="batch_code" maxLength={100}/></label>
        <label>تاریخ انقضا<input name="expires_on" type="date" dir="ltr"/></label>
      </>}
      {industryEnabled("electronics") && <label>شماره سریال، هر واحد در یک سطر<textarea name="serials" dir="ltr" rows={4}/></label>}
      <div className="m-row"><button className="m-btn m-primary" disabled={busy || !id}>ثبت موجودی</button>
        <button type="button" className="m-btn" disabled={busy || !id} onClick={()=>void perform(()=>load())}>نمایش موجودی رهگیری‌شده</button></div>
    </form>
    {status && <p role="status">{status}</p>}
    {rows.map(row=><p key={row.id}><bdi>{row.serial_number || row.batch_code}</bdi> · {row.expired ? "منقضی" : row.status} · <bdi>{row.warehouse_id}</bdi>
      {row.expires_on && ` · ${date(row.expires_on + "T12:00:00Z")}`}</p>)}
    {(page>0 || rows.length===100) && <div className="m-row">
      <button disabled={busy || !page} className="m-btn" onClick={()=>void perform(()=>load(page-1))}>قبلی</button>
      <button disabled={busy || rows.length<100} className="m-btn" onClick={()=>void perform(()=>load(page+1))}>بعدی</button>
    </div>}
  </Card>;
}

type ProductionRow = ReceiptDetails & {order_id:string;line_id:string;product:string;variant:string};
type QuoteQueue = {quotes:DeliveryQuote[];methods:{id:string;name:string}[]};
function Operations() {
  const [production,setProduction]=useState<ProductionRow[]>([]);
  const [delivery,setDelivery]=useState<QuoteQueue>();
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const [productionPage,setProductionPage]=useState(0);
  const [deliveryPage,setDeliveryPage]=useState(0);
  async function loadProduction(page=0) {
    setProduction(await apiFetch<ProductionRow[]>(root+"/production?offset="+page*60));setProductionPage(page);
  }
  async function loadDelivery(page=0) {
    setDelivery(await apiFetch<QuoteQueue>(root+"/delivery-quotes?offset="+page*60));setDeliveryPage(page);
  }
  async function run(task:()=>Promise<unknown>) {
    setBusy(true);setError("");
    try {await task();}catch(reason){setError((reason as Error).message);}
    finally {setBusy(false);}
  }
  return <>
    <Card title="صف ساخت سفارشی">
      <button className="m-btn" disabled={busy} onClick={()=>void run(()=>loadProduction())}>نمایش سفارش‌های ساخت</button>
      {production.map(row=><article className="m-card m-stack" key={row.line_id}>
        <a href={"/admin?section=orders&q="+row.order_id}>{row.product} · {row.variant}</a>
        <IndustryReceipt details={row}/>
        {row.production_status!=="ready" && <button className="m-btn" disabled={busy} onClick={()=>void run(async()=>{
          await apiFetch(root+`/production/${row.order_id}/${row.line_id}`,post({status:row.production_status==="queued"?"producing":"ready"},"PUT"));
          await loadProduction(productionPage);
        })}>{row.production_status==="queued"?"شروع ساخت":"آمادهٔ ارسال"}</button>}
      </article>)}
      {(productionPage>0 || production.length===60) && <div className="m-row">
        <button disabled={busy || !productionPage} className="m-btn" onClick={()=>void run(()=>loadProduction(productionPage-1))}>قبلی</button>
        <button disabled={busy || production.length<60} className="m-btn" onClick={()=>void run(()=>loadProduction(productionPage+1))}>بعدی</button>
      </div>}
    </Card>
    {industryEnabled("furniture") && <Card title="استعلام‌های ارسال مبلمان">
      <button className="m-btn" disabled={busy} onClick={()=>void run(()=>loadDelivery())}>نمایش استعلام‌ها</button>
      {delivery?.quotes.map(row=><form className="m-card m-stack" key={row.id} onSubmit={event=>{
        event.preventDefault();
        const data=dataOf(event.currentTarget);
        void run(async()=>{
          await apiFetch(root+"/delivery-quotes/"+row.id,post({fee_irr:Number(data.fee),method_id:data.method,valid_hours:Number(data.hours)},"PUT"));
          await loadDelivery(deliveryPage);
        });
      }}>
        <strong>{row.product} · {row.variant} · {number(row.quantity)} عدد</strong>
        <p>{row.zone} · {row.location.province} · {row.location.city} · <bdi>{row.location.postal}</bdi></p>
        {row.notes && <p>{row.notes}</p>}
        {row.fee_irr!==null && <p>{money(row.fee_irr)} {row.expires_at && `تا ${date(row.expires_at)}`}</p>}
        <label>روش ارسال<select name="method" defaultValue={row.method_id || undefined}>
          {delivery.methods.map(method=><option key={method.id} value={method.id}>{method.name}</option>)}
        </select></label>
        <label>هزینه ارسال (ریال)<input required name="fee" type="number" min={0} step={1} defaultValue={row.fee_irr ?? ""}/></label>
        <label>اعتبار به ساعت<input required name="hours" type="number" min={1} max={168} defaultValue={48}/></label>
        <button disabled={busy} className="m-btn m-primary">ارسال قیمت به مشتری</button>
      </form>)}
      {(deliveryPage>0 || delivery?.quotes.length===60) && <div className="m-row">
        <button disabled={busy || !deliveryPage} className="m-btn" onClick={()=>void run(()=>loadDelivery(deliveryPage-1))}>قبلی</button>
        <button disabled={busy || delivery?.quotes.length!==60} className="m-btn" onClick={()=>void run(()=>loadDelivery(deliveryPage+1))}>بعدی</button>
      </div>}
    </Card>}
    {error && <p role="alert">{error}</p>}
  </>;
}

export function IndustryManager({products,permissions}:{products:Product[];permissions:string[]}) {
  return <div className="m-stack" dir="rtl">
    {permissions.includes("catalog") && <ProductEditor products={products}/>}
    {permissions.includes("inventory") && (industryEnabled("cosmetics") || industryEnabled("electronics")) && <StockEditor/>}
    {permissions.includes("orders") && (industryEnabled("craft") || industryEnabled("furniture")) && <Operations/>}
  </div>;
}
