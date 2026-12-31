"use client";

import { useState } from "react";
import { Barcode, Boxes, History, PackageCheck, TriangleAlert, Warehouse } from "lucide-react";
import type { InventoryItem } from "@/lib/types";
import { apiFetch } from "@/lib/api";
import { Field, Empty, Pager, Loading, Dialog } from "./MerchantUI";
import { usePeople, showDate, type PeopleProps } from "./PeopleUI";
import "./operations.css";

type Stock = {
  id:string; sku:string; product:string; name:string; barcode:string|null; fulfillment:string;
  available:number; reserved:number; damaged:number; sold:number; lost:number;
  threshold:number; override:number|null; low:boolean; value_irr:string|number; estimated:number; unknown:number;
};
type Depot = {id:string; name:string; address:string};
type Result = {items:Stock[]; more:boolean; warehouses:Depot[]; multi:boolean; default_threshold:number};
type Movement = {
  id:string; created_at:string; kind:string; quantity:number; delta:number; before_count:number|null;
  warehouse_id:string; to_warehouse_id:string|null; reason:string|null; supplier:string|null; receipt:string|null;
  unit_cost_irr:number|null; order_id:string|null;
};
type Event = {sku:string; name:string; product:string; actor:string|null; movement:Movement};
type Editor = {kind:"depot"|"correction"|"threshold"|"secret"|"single"; rows:Stock[]};

const base="/admin/operations";
const n=(x:number|string)=>BigInt(x).toLocaleString("fa-IR");
const operations:Record<string,string> = {
  correct:"اصلاح با شمارش", purchase:"رسید خرید", add:"افزایش", decrease:"کاهش",
  transfer:"انتقال بین انبارها", damage:"آسیب‌دیدگی", loss:"مفقودی", return:"بازگشت به انبار"
};
const movements:Record<string,string> = {...operations,available_reserved:"رزرو سفارش",
  reserved_available:"آزادسازی رزرو",reserved_sold:"فروش",sold_available:"بازگشت از فروش",
  sold_disabled:"خروج از چرخه فروش",available_sold:"کالای جایگزین"};

export function Inventory({query,queue,imports}:PeopleProps&{queue?:string;imports?:boolean}) {
  const [q,setQ]=useState(query);
  const [page,setPage]=useState(1);
  const [warehouse,setWarehouse]=useState("main");
  const [low,setLow]=useState(queue==="low");
  const [units,showUnits]=useState<Stock>();
  const [history,setHistory]=useState<Stock|"all"|"discrepancies">();
  const [checked,select]=useState<string[]>([]);
  const [version,refresh]=useState(0);
  const [edit,setEdit]=useState<Editor>();
  const [notice,setNotice]=useState("");
  const {data,failure}=usePeople<Result>(base+"/inventory?"+new URLSearchParams({
    q,warehouse,page:String(page),low:String(low)
  }),version);
  const changePage=(p=1)=>{setPage(p);select([]);setNotice("")};
  const depot=data?.warehouses.find(d=>d.id===warehouse);
  const selected=data?.items.filter(row=>checked.includes(row.id))||[];
  const physical=data?.items.filter(row=>row.fulfillment==="physical")||[];
  return <div className="ops-stack">
    <div className="m-between">
      <div className="m-row">
        {data?.multi && <><select aria-label="انتخاب انبار" value={warehouse} onChange={e=>{setWarehouse(e.target.value);changePage();setHistory(undefined)}}>
          {data.warehouses.map(d=><option key={d.id} value={d.id}>{d.name}</option>)}
        </select><button onClick={()=>setEdit({kind:"depot",rows:[]})}><Warehouse size={18}/> انبار جدید</button></>}
        {depot?.address && <small>{depot.address}</small>}
      </div>
      <div className="m-row">
        <button aria-pressed={!history} onClick={()=>setHistory(undefined)}><Boxes size={17}/> موجودی</button>
        <button aria-pressed={history==="all"} onClick={()=>setHistory("all")}><History size={17}/> گردش کالا</button>
        <button aria-pressed={history==="discrepancies"} onClick={()=>setHistory("discrepancies")}>مغایرت‌ها</button>
      </div>
    </div>
    {notice && <p role="status" className="m-card whitespace-pre-line">{notice}</p>}
    {failure || (!data ? <Loading/> : history ? <Ledger key={typeof history==="string"?history:history.id} history={history} depot={warehouse} warehouses={data.warehouses} close={()=>setHistory(undefined)}/> :
    <div className="m-card ops-stack">
      <div className="m-between">
        <form className="m-row" onSubmit={e=>{e.preventDefault();changePage();setQ(String(new FormData(e.currentTarget).get("search")||""))}}>
          <Field label="نام کالا، کد یا بارکد"><input name="search" defaultValue={q} type="search" maxLength={120} dir="auto"/></Field>
          <button><Barcode size={17}/> جستجو</button>
          <label><input type="checkbox" checked={low} onChange={e=>{setLow(e.target.checked);changePage()}}/> فقط کم‌موجودی</label>
        </form>
        {selected.length>0 && <button className="m-primary" onClick={()=>setEdit({kind:"correction",rows:selected})}>
          <PackageCheck size={17}/> تغییر {n(selected.length)} مدل
        </button>}
      </div>
      {!data.items.length ? <Empty>کالایی با این مشخصات پیدا نشد.</Empty> :
      <div className="m-table ops-responsive"><table>
        <thead><tr>
          <th><input type="checkbox" aria-label="انتخاب کالاهای فیزیکی این صفحه" disabled={!physical.length}
            checked={physical.length>0 && selected.length===physical.length}
            onChange={e=>select(e.target.checked?physical.map(row=>row.id):[])}/></th>
          <th>کالا و مدل</th><th>آزاد</th><th>رزرو</th><th>فروش</th><th>آسیب / مفقود</th><th>ارزش آزاد (ریال)</th><th>عملیات</th>
        </tr></thead>
        <tbody>{data.items.map(row=><tr key={row.id}>
          <td>{row.fulfillment==="physical" && <input type="checkbox" aria-label={"انتخاب "+row.sku} checked={checked.includes(row.id)}
            onChange={e=>select(e.target.checked?[...checked,row.id]:checked.filter(id=>id!==row.id))}/>}</td>
          <td><strong>{row.product}</strong> · {row.name}<small className="ops-meta"><bdi>{row.sku}</bdi> {row.barcode&&<> · <bdi>{row.barcode}</bdi></>}</small></td>
          <td data-label="آزاد"><strong>{n(row.available)}</strong>
            <button type="button" className="ops-meta" onClick={()=>setEdit({kind:"threshold",rows:[row]})}>
            {row.low && <TriangleAlert size={16}/>} {row.low?"کم‌موجودی":"هشدار"} · {n(row.threshold)}</button></td>
          <td data-label="رزرو">{n(row.reserved)}</td><td data-label="فروش">{n(row.sold)}</td>
          <td data-label="آسیب / مفقود">{n(row.damaged)} / {n(row.lost)}</td>
          <td data-label="ارزش آزاد (ریال)">{row.unknown>0 && row.unknown===row.available?"—":n(row.value_irr)}
            {row.unknown>0 && <small className="ops-meta">{n(row.unknown)} بدون بها</small>}
            {row.estimated>0 && <small className="ops-meta">{n(row.estimated)} با بهای مدل</small>}</td>
          <td><div className="m-row">{row.fulfillment!=="physical"&&<button onClick={()=>setEdit({kind:"single",rows:[row]})}>ثبت یک واحد</button>}
            {(imports||row.fulfillment==="physical")&&<button onClick={()=>setEdit({kind:row.fulfillment==="physical"?"correction":"secret",rows:[row]})}>
            {row.fulfillment==="physical"?"تغییر موجودی":"افزودن اطلاعات"}</button>}
            {row.fulfillment!=="physical"&&<button onClick={()=>showUnits(row)}>واحدها</button>}
            <button aria-label={"گردش "+row.sku} onClick={()=>setHistory(row)}><History size={17}/></button></div></td>
        </tr>)}</tbody>
      </table></div>}
      <Pager page={page} more={data.more} onChange={changePage}/>
    </div>)}
    {units&&<Units row={units} close={()=>showUnits(undefined)}/>}
    {edit && data && <StockDialog editor={edit} data={data} warehouse={warehouse} close={()=>setEdit(undefined)}
      save={msg=>{setNotice(msg);setEdit(undefined);select([]);refresh(v=>v+1)}}/>}
  </div>;
}

function Units({row,close}:{row:Stock;close:()=>void}){
  const [page,go]=useState(1);
  const [status,set]=useState("");
  const names:Record<string,string>={available:"آماده",reserved:"رزرو",sold:"فروخته‌شده",disabled:"غیرفعال"};
  const path="/admin/inventory?"+new URLSearchParams({plan_id:row.id,status,offset:String((page-1)*20),limit:"21"});
  const {data,failure}=usePeople<InventoryItem[]>(path);
  return <Dialog title={"واحدهای "+row.product+" · "+row.name} onClose={close}>
    <Field label="وضعیت واحد"><select value={status} onChange={e=>{set(e.target.value);go(1)}}>
      <option value="">همه</option>{Object.entries(names).map(([v,n])=><option key={v} value={v}>{n}</option>)}
    </select></Field>
    {failure||(!data?<Loading/>:data.length===0?<Empty>واحدی پیدا نشد</Empty>:<>
      {data.slice(0,20).map(item=><div key={item.id} className="ops-entry">
        <bdi>{item.id}</bdi> · {names[item.status]||item.status}
        <p>ثبت {showDate(item.created_at)} {item.sold_at&&" · فروش "+showDate(item.sold_at)}</p>
        {item.order_id&&<p>سفارش <bdi>{item.order_id}</bdi></p>}
        {item.reserved_until&&<p>پایان رزرو {showDate(item.reserved_until)}</p>}
        {item.warranty_until&&<p>پایان ضمانت {showDate(item.warranty_until)}</p>}
      </div>)}
      <Pager page={page} more={data.length>20} onChange={go}/>
    </>)}
  </Dialog>;
}

function StockDialog({editor,data,warehouse,close,save}:{editor:Editor;data:Result;warehouse:string;close:()=>void;save:(msg:string)=>void}) {
  const [kind,choose]=useState("correct");
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const {rows}=editor;
  const first=rows[0];
  const options=data.warehouses.filter(w=>w.id!==warehouse);
  const title={depot:"انبار جدید",correction:"ثبت تغییر موجودی",threshold:"حد هشدار موجودی",secret:"افزودن موجودی دیجیتال",single:"ثبت یک واحد دیجیتال"}[editor.kind];
  async function submit(form:FormData){
    if (busy) return;
    const values=Object.fromEntries(form);
    setBusy(true);setError("");
    try {
      if(editor.kind==="single"){
        await apiFetch("/admin/inventory",{method:"POST",body:JSON.stringify({plan_id:first.id,items:[values]})});
        save("یک واحد دیجیتال اضافه شد.");return;
      }
      if(editor.kind==="secret"){
        const res=await apiFetch<{added:number;errors:string[]}>("/admin/inventory/import",{method:"POST",
          body:JSON.stringify({plan_id:first.id,format:values.format==="lines"?"json":values.format,content:values.format==="lines"?JSON.stringify(String(values.content).split(/\r?\n/).filter(Boolean).map(line=>{const [email,password,totp_secret,...rest]=line.split("|");return {email,password,totp_secret,notes:rest.join("|")}})):values.content})});
        save([n(res.added)+" واحد افزوده شد.",...res.errors].join("\n")); return;
      }
      const body=editor.kind==="depot" ? values : editor.kind==="threshold" ?
        {threshold:values.threshold===""?null:Number(values.threshold)} : rows.map(row=>({
          kind,quantity:Number(values[row.id]),reason:values.reason,plan_id:row.id,expected_available:row.available,
          warehouse_id:warehouse,to_warehouse_id:values.destination,supplier:values.supplier,receipt:values.receipt,
          unit_cost_irr:values.cost===undefined?undefined:Number(values.cost)
        }));
      const path=editor.kind==="depot"?"/warehouses":editor.kind==="threshold"?"/threshold/"+first.id:"/adjust";
      await apiFetch(base+path,{method:editor.kind==="threshold"?"PUT":"POST",body:JSON.stringify(body)});
      save("تغییرات ثبت شد.");
    } catch(e){setError(e instanceof Error?e.message:"تغییر ثبت نشد. دوباره تلاش کنید.");setBusy(false)}
  }
  return <Dialog title={title} onClose={()=>{if(!busy) close()}}>
    <form className="ops-stack" autoComplete="off" onSubmit={e=>{e.preventDefault();void submit(new FormData(e.currentTarget))}}>
      {rows.length===1 && <p>{first.product} · {first.name} · <bdi>{first.sku}</bdi></p>}
      {editor.kind==="depot"?<>
        <Field label="نام انبار"><input required minLength={2} maxLength={100} name="name"/></Field>
        <Field label="نشانی"><input maxLength={300} name="address"/></Field>
      </>:editor.kind==="threshold"?<>
        <Field label="هشدار در این تعداد و کمتر"><input name="threshold" type="number" min={0} max={1000000} defaultValue={first.override??""}/></Field>
        <p>برای استفاده از حد پیش‌فرض فروشگاه ({n(data.default_threshold)}) این فیلد را خالی بگذارید.</p>
      </>:editor.kind==="single"?(first.fulfillment==="license"?
        <Field label="کلید مجوز"><input name="license_key" dir="ltr" type="password" autoComplete="new-password" maxLength={1024} required/></Field>
        :<>
          <Field label="ایمیل حساب"><input type="email" name="email" dir="ltr" maxLength={254} required/></Field>
          <Field label="رمز حساب"><input name="password" type="password" dir="ltr" autoComplete="new-password" required maxLength={1024}/></Field>
          <Field label="کلید رمز یک‌بارمصرف (اختیاری)"><input name="totp_secret" type="password" dir="ltr" autoComplete="new-password" maxLength={256}/></Field>
          <Field label="راهنمای ورود برای خریدار"><textarea name="notes" maxLength={1000}/></Field>
        </>
      ):editor.kind==="secret"?<>
        <Field label="قالب ورودی"><select name="format">{first.fulfillment==="account"&&<option value="lines">هر حساب در یک خط</option>}<option>csv</option><option>json</option></select></Field>
        {first.fulfillment==="account"&&<p>قالب هر حساب در یک خط <bdi dir="ltr">email|password|totp_secret|notes</bdi></p>}
        <p>هر واحد در یک ردیف جداگانه ثبت می‌شود. در CSV ردیف نخست را با این نام‌ها شروع کنید.</p>
        <code dir="ltr">{first.fulfillment==="license"?"license_key":"email,password,totp_secret,notes"}</code>
        <Field label="اطلاعات محرمانه"><textarea rows={7} required name="content" maxLength={1000000} dir="ltr" spellCheck={false}/></Field>
        <p>ردیف‌های معتبر ذخیره می‌شوند. برای رفع خطا تنها ردیف‌های نامعتبر را دوباره بفرستید.</p>
      </>:<>
        <strong>{data.warehouses.find(w=>w.id===warehouse)?.name}</strong>
        <Field label="نوع تغییر"><select value={kind} onChange={e=>choose(e.target.value)}>
          {Object.entries(operations).filter(([id])=>id!=="transfer"||options.length).map(([id,label])=><option key={id} value={id}>{label}</option>)}
        </select></Field>
        {kind==="correct"&&<p>فقط تعداد آزاد پس از شمارش را وارد کنید. واحدهای رزروشده را نشمارید.</p>}
        {kind==="transfer"&&<Field label="انبار مقصد"><select name="destination">{options.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select></Field>}
        {kind==="purchase"&&<div className="m-grid">
          <Field label="تأمین‌کننده و تماس"><input required maxLength={160} name="supplier"/></Field>
          <Field label="شماره رسید"><input required maxLength={100} name="receipt"/></Field>
          <Field label="بهای هر واحد (ریال)"><input required name="cost" type="number" min={0} max={Number.MAX_SAFE_INTEGER}/></Field>
        </div>}
        {rows.map(row=><Field key={row.id} label={<><bdi>{row.sku}</bdi> · آزاد {n(row.available)} · {kind==="correct"?"تعداد نهایی":"تعداد تغییر"}</>}>
          <input required name={row.id} type="number" min={kind==="correct"?0:1} max={kind==="correct"?row.available+50000:50000}/>
        </Field>)}
        <Field label="دلیل تغییر"><input name="reason" required maxLength={300}/></Field>
        <label><input required type="checkbox"/> تعدادها را کنترل کردم و ثبت در دفتر گردش را تأیید می‌کنم.</label>
      </>}
      {error&&<p role="alert">{error}</p>}
      <button className="m-primary" disabled={busy}>{busy?"در حال ثبت…":"ذخیره تغییرات"}</button>
    </form>
  </Dialog>;
}

function Ledger({history,depot,warehouses,close}:{history:Stock|"all"|"discrepancies";depot:string;warehouses:Depot[];close:()=>void}) {
  const [page,setPage]=useState(1);
  const product=typeof history==="string"?null:history;
  const {data,failure}=usePeople<{items:Event[];more:boolean}>(base+"/movements?"+new URLSearchParams({
    warehouse:depot,plan_id:product?.id||"",page:String(page),discrepancies:String(history==="discrepancies")
  }));
  const title=(id:string)=>warehouses.find(w=>w.id===id)?.name||id;
  return <div className="m-card ops-stack">
    <div className="m-between"><h2>{history==="discrepancies"?"اختلاف شمارش و سیستم":"گردش کالا"} · {product?.sku||title(depot)}</h2>
      <button onClick={close}>بازگشت به موجودی</button></div>
    {failure || (!data?<Loading/>:!data.items.length?<Empty>رویدادی ثبت نشده است.</Empty>:
      <><div className="m-table ops-responsive"><table>
        <thead><tr><th>زمان / ثبت‌کننده</th><th>کالا</th><th>رویداد</th><th>تغییر آزاد</th><th>شرح</th></tr></thead>
        <tbody>{data.items.map(({movement:m,sku,name,product,actor})=><tr key={m.id}>
          <td>{showDate(m.created_at)}<small className="ops-meta">{actor||m.order_id?.slice(0,8)||"سیستم"}</small></td>
          <td>{product} · {name}<small className="ops-meta"><bdi>{sku}</bdi></small></td>
          <td>{movements[m.kind]||m.kind} · {n(m.quantity)} {m.to_warehouse_id&&<p>{title(m.warehouse_id)} به {title(m.to_warehouse_id)}</p>}</td>
          <td data-label="تغییر آزاد"><bdi>{n(depot===m.to_warehouse_id?-m.delta:m.delta)}</bdi>
            {m.before_count!==null&&<small className="ops-meta">مبدأ پیش از تغییر {n(m.before_count)}</small>}</td>
          <td>{m.reason}{m.supplier&&<p>{m.supplier} · رسید {m.receipt} · هر واحد {n(m.unit_cost_irr!)} ریال</p>}</td>
        </tr>)}</tbody>
      </table></div><Pager page={page} more={data.more} onChange={setPage}/></>)}
  </div>;
}
