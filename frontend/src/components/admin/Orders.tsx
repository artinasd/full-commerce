"use client";

import { useState } from "react";
import { ClipboardList, Download, FileText, Plus, Printer, Truck } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { english, store } from "@/lib/store";
import { ORDER_STATUS, formatToman, statusLabel, statusTone } from "@/lib/format";
import { link } from "@/lib/merchant";
import { statusText } from "@/lib/messages";
import type { Order, OrderLine } from "@/lib/types";
import { Refunds } from "@/components/cart/Cart";
import { DateRange, period, type Period } from "./DateRange";
import { Field, Empty, Pager, Loading, Dialog } from "./MerchantUI";
import { usePeople, useChange, showDate, type PeopleProps } from "./PeopleUI";
import "./operations.css";

type Row=Pick<Order,"id"|"lines"|"shipment"|"status"|"currency"|"is_cart"|"payment_method"|"amount_irr"|"amount_usdt"|"created_at"|"paid_at"|"product_name"|"plan_name">&{customer:string};
type Info={items:Row[];more:boolean;can_create:boolean};
type Payment={id:string;gateway:string;amount:number;currency:string;status:string;verified_at:string|null;reference:string|null;created_at:string};
type Review=Payment&{order_id:string|null;order_status:string|null;kind:string;settlement_id:string|null;outcome:string|null;evidence:string|null};
type Details={
  customer:{id:string;email:string|null;phone:string|null;name:string|null};
  customer_note?:string|null;
  events:{at:string;action:string;info:string}[];
  notes:{at:string;staff:string;body:string}[];
  payments:Payment[]; refunds:Record<string,string>; warehouses:Record<string,string>;
};
type Offer={id:string;sku:string|null;name:string;product:string;fulfillment:string};
type Editor={kind:"manual"}|{kind:"detail";order:Row}|{kind:"dispatch";orders:Row[];ship:boolean};
const base="/admin/operations";
const total=(r:Row)=>r.currency==="USDT"?r.amount_usdt+" USDT":formatToman(r.amount_irr)+" تومان";
const received=(p:Payment)=>p.currency==="IRR"?p.amount.toLocaleString("fa-IR")+" ریال":(p.amount/100).toFixed(2)+" USDT";
const outcomes:Record<string,string>={matched:"تطبیق با صورت‌حساب",external_refund:"بازگشت وجه در درگاه",resolved:"رفع مغایرت خارج از سامانه"};
const actions:Record<string,string>={created:"ثبت سفارش",order_manual:"ثبت دستی",line_refund:"ثبت بازپرداخت",order_cancel:"لغو توسط همکار",order_note:"ثبت یادداشت داخلی"};
const stages=["processing","shipped","return_requested","return_approved","returned","return_declined","replacement_shipped","replaced","refunded"];
const eligible=(r:Row,ship:boolean)=>r.lines.filter(l=>l.fulfillment==="physical" && (ship?l.status==="processing":["shipped","replacement_shipped"].includes(l.status)));
const label=(l:OrderLine)=><>{l.product_name} · {l.plan_name} · <bdi>{l.sku}</bdi></>;

export function Orders({query,permissions,queue}:PeopleProps&{queue?:string}) {
  const [filters,set]=useState({q:query,status:"",line_status:queue==="processing"||queue==="return_requested"?queue:"",method:"",guest:"false"});
  const [range,dates]=useState<Period>();
  const [version,refresh]=useState(0);
  const [page,go]=useState(1);
  const [checked,select]=useState<string[]>([]);
  const [editor,edit]=useState<Editor>();
  const [payments,review]=useState(queue==="payments");
  const [notice,announce]=useState("");
  const financial=permissions.includes("finance");
  const params=new URLSearchParams({...filters,...range});
  const {data,failure}=usePeople<Info>(base+"/orders?"+params+"&page="+page,version);
  const rows=data?.items.filter(order=>checked.includes(order.id))||[];
  const eligibleRows=(ship:boolean)=>rows.filter(r=>eligible(r,ship).length);
  function changePage(next=1){go(next);select([]);announce("")}
  function filter(values:Partial<typeof filters>){set({...filters,...values});changePage()}
  function done(){edit(undefined);select([]);announce("تغییرات ثبت شد.");refresh(v=>v+1)}
  if(payments && financial)return <ReviewQueue back={()=>review(false)}/>;
  return <div className="ops-stack">
    <div className="m-between">
      <div className="m-row">
        {data?.can_create&&<button className="m-primary" onClick={()=>edit({kind:"manual"})}><Plus size={18}/> ثبت سفارش دستی</button>}
        {financial&&<button onClick={()=>review(true)}><ClipboardList size={17}/> بررسی و تطبیق پرداخت‌ها</button>}
        {permissions.includes("exports")&&<a className="ops-link" href={"/api"+base+"/export?"+params} download><Download size={17}/> خروجی CSV</a>}
      </div>
      <div className="m-row">
        {range?<><DateRange range={range} apply={v=>{dates(v);changePage()}}/><button onClick={()=>{dates(undefined);changePage()}}>همه تاریخ‌ها</button></>:
          <button onClick={()=>{dates(period(30));changePage()}}>فیلتر تاریخ شمسی</button>}
      </div>
    </div>
    {notice&&<p role="status">{notice}</p>}
    <div className="m-card ops-stack">
      <form className="ops-filter" onSubmit={e=>{e.preventDefault();filter({q:String(new FormData(e.currentTarget).get("q")||"")})}}>
        <Field label="شماره، مشتری، کالا یا رهگیری"><input type="search" dir="auto" defaultValue={filters.q} maxLength={255} name="q"/></Field>
        <Field label="وضعیت سفارش"><select value={filters.status} onChange={e=>filter({status:e.target.value})}><option value="">همه</option>
          {Object.entries(ORDER_STATUS).map(([v,s])=><option key={v} value={v}>{s.label}</option>)}</select></Field>
        <Field label="مرحله تحویل کالا"><select value={filters.line_status} onChange={e=>filter({line_status:e.target.value})}><option value="">همه</option>
          {stages.map(k=><option key={k} value={k}>{statusText(k)}</option>)}</select></Field>
        <Field label="روش پرداخت"><select value={filters.method} onChange={e=>filter({method:e.target.value})}><option value="">همه</option>
          {store.providers.map(v=><option key={v} value={v}>{statusText(v)}</option>)}</select></Field>
        <label><input type="checkbox" checked={filters.guest==="true"} onChange={e=>filter({guest:String(e.target.checked)})}/> فقط مهمان</label>
        <button>جستجو</button>
      </form>
      {rows.length>0&&<div className="m-row"><strong>{rows.length.toLocaleString("fa-IR")} سفارش انتخاب شد</strong>
        {[true,false].map(ship=><button key={String(ship)} disabled={!eligibleRows(ship).length}
          onClick={()=>edit({kind:"dispatch",orders:eligibleRows(ship),ship})}>
          <Truck size={16}/> {ship?"گروه‌بندی و ارسال":"ثبت تحویل"} ({eligibleRows(ship).length.toLocaleString("fa-IR")})</button>)}</div>}
      {failure||(!data?<Loading/>:!data.items.length?<Empty>سفارشی با این مشخصات پیدا نشد.</Empty>:
        <div className="m-table ops-responsive"><table>
          <thead><tr><th><input type="checkbox" aria-label="انتخاب همه سفارش‌های صفحه" checked={rows.length===data.items.length}
            onChange={e=>select(e.target.checked?data.items.map(r=>r.id):[])}/></th>
            <th>سفارش و زمان</th><th>مشتری</th><th>کالا</th><th>مبلغ و روش</th><th>وضعیت</th><th>اقدام</th>
          </tr></thead>
          <tbody>{data.items.map(r=><tr key={r.id}>
            <td><input type="checkbox" aria-label={"انتخاب سفارش "+r.id} checked={checked.includes(r.id)}
              onChange={e=>select(e.target.checked?[...checked,r.id]:checked.filter(id=>id!==r.id))}/></td>
            <td><bdi>#{r.id.slice(0,8)}</bdi><small className="ops-meta">{showDate(r.created_at)}</small></td>
            <td><bdi>{r.customer}</bdi>{r.shipment?.guest&&<small className="ops-meta">مهمان</small>}</td>
            <td>{r.product_name}<small className="ops-meta">{r.plan_name}</small></td>
            <td data-label="مبلغ"><strong>{total(r)}</strong><small className="ops-meta">{statusText(r.payment_method)}</small></td>
            <td data-label="وضعیت"><span className="ops-state" data-tone={statusTone(r.status)}>{statusLabel(r.status)}</span></td>
            <td><button onClick={()=>edit({kind:"detail",order:r})}>جزئیات و پردازش</button>
              {english&&r.is_cart&&<Refunds order={r} canRefund={financial}/>}</td>
          </tr>)}</tbody>
        </table></div>)}
      {data&&<Pager page={page} more={data.more} onChange={changePage}/>}
    </div>
    {editor?.kind==="dispatch"&&<Dispatch orders={editor.orders} ship={editor.ship} close={()=>edit(undefined)} done={done}/>}
    {editor?.kind==="manual"&&<Manual close={()=>edit(undefined)}/>}
    {editor?.kind==="detail"&&<OrderDetails order={editor.order} close={()=>edit(undefined)} financial={financial} done={done}
      dispatch={ship=>edit({kind:"dispatch",orders:[editor.order],ship})}/>}
  </div>;
}

function Dispatch({orders,ship,close,done}:{orders:Row[];ship:boolean;close:()=>void;done:()=>void}) {
  const {change,busy,problem}=useChange(done);
  return <Dialog title={ship?"ارسال مرسوله‌ها":"ثبت تحویل به گیرنده"} onClose={()=>{if(!busy)close()}}>
    <form className="ops-stack" onSubmit={e=>{
      e.preventDefault();
      const f=new FormData(e.currentTarget);
      const parcels=orders.map(r=>({order_id:r.id,lines:f.getAll(r.id),carrier:f.get("carrier"+r.id),tracking:f.get("tracking"+r.id)})).filter(p=>p.lines.length);
      void change("POST",base+"/dispatch",{action:ship?"ship":"deliver",parcels});
    }}>
      <p>{ship?"کالاهای هر سفارش که با هم ارسال می‌شوند را انتخاب کنید. برای بسته بعدی، ارسال جداگانه ثبت کنید.":"فقط کالاهای تحویل‌شده را انتخاب کنید."}</p>
      {orders.map(r=><fieldset className="m-card ops-stack" key={r.id}><legend>{r.customer} · <bdi>#{r.id.slice(0,8)}</bdi></legend>
        {eligible(r,ship).map(line=><label key={line.id}><input type="checkbox" name={r.id} value={line.id} defaultChecked/>
          <span>{label(line)} · <bdi>{line.id.slice(0,8)}</bdi> <bdi>{line.replacement?.tracking||line.tracking}</bdi></span></label>)}
        {ship&&<div className="m-grid">
          <Field label="شرکت حمل"><input name={"carrier"+r.id} required maxLength={80}/></Field>
          <Field label="کد رهگیری"><input name={"tracking"+r.id} required maxLength={100}/></Field>
        </div>}
      </fieldset>)}
      {problem}
      <button className="m-primary" disabled={busy}>{busy?"در حال ثبت…":ship?"تأیید ارسال":"تأیید تحویل"}</button>
    </form>
  </Dialog>;
}

function OrderDetails({order:r,financial,close,dispatch,done}:{order:Row;financial:boolean;close:()=>void;dispatch:(ship:boolean)=>void;done:()=>void}) {
  const [version,refresh]=useState(0);
  const [cancel,setCancel]=useState(false);
  const [exchange,choose]=useState<OrderLine>();
  const [note,write]=useState("");
  const [carrierCode,setCarrierCode]=useState<"manual"|"tipax"|"iran_post">("manual");
  const [bookingBusy,setBookingBusy]=useState(false);
  const [bookingErr,setBookingErr]=useState("");
  const [actionForm,setActionForm]=useState<
    | {kind:"cod_collect"}
    | {kind:"cod_fail"}
    | {kind:"resolve"; paymentId:string; action:"fulfill"|"credit_wallet"|"reverse_gateway"|"external_refund"}
  >();
  const [actionRef,setActionRef]=useState("");
  const [actionMethod,setActionMethod]=useState<"pos"|"cash"|"bank_transfer"|"carrier">("pos");
  const [actionText,setActionText]=useState("");
  const path=base+"/orders/"+r.id;
  const {data:d,failure}=usePeople<Details>(path,version);
  const {data:trackData}=usePeople<{shipments:{id:string;carrier_code:string;carrier_label:string;direction:string;tracking_number:string|null;status:string;status_label:string}[]}>(r.shipment?"/orders/"+r.id+"/tracking":"",version);
  const {change,busy,problem}=useChange(()=>{if(cancel||exchange)done();else {write("");refresh(v=>v+1)}});
  const invoice="/api/orders/"+r.id+"/invoice";
  const canShip=eligible(r,true).length>0;
  const canDeliver=eligible(r,false).length>0;
  const codes=Array.from(new Set(eligible(r,false).map(line=>line.replacement?.tracking||line.tracking).filter(Boolean)));
  const address=r.shipment?.address;
  return <Dialog title={"سفارش "+r.id.slice(0,8)} onClose={()=>{if(!busy)close()}}>
    <div className="ops-stack">
      <p><bdi>{r.id}</bdi> · {statusLabel(r.status)} · {total(r)}</p>
      <div className="m-row">
        <a className="ops-link" href={invoice} target="_blank" rel="noopener"><FileText size={17}/> فاکتور</a>
        {(canShip||canDeliver)&&<a className="ops-link" href={invoice+"?packing=true"} target="_blank" rel="noopener"><Printer size={17}/> برگه بسته‌بندی</a>}
        {codes.map(code=><a className="ops-link" key={code} href={invoice+"?packing=true&tracking="+encodeURIComponent(code!)} target="_blank" rel="noopener">بسته {code}</a>)}
      </div>
      {failure||(!d?<Loading/>:<>
        <section>
          <h3>{r.customer} {r.shipment?.guest?" · مهمان":""}</h3>
          <p><bdi>{address?.phone||d.customer.phone}</bdi> <bdi>{address?.email||d.customer.email}</bdi></p>
          {address&&<p>{address.region}، {address.city}، {address.street} · {address.postal}</p>}
          {d.customer_note&&<p>یادداشت خریدار · <bdi>{d.customer_note}</bdi></p>}
        </section>
        <div className="m-row">
          {canShip&&<button className="m-primary" onClick={()=>dispatch(true)}><Truck size={16}/> گروه‌بندی و ارسال</button>}
          {canShip&&<span className="m-row">
            <select aria-label="انتخاب حامل" value={carrierCode} onChange={e=>setCarrierCode(e.target.value as "manual"|"tipax"|"iran_post")}>
              <option value="manual">ارسال دستی</option>
              <option value="tipax">تیپاکس</option>
              <option value="iran_post">پست ایران</option>
            </select>
            <button type="button" disabled={bookingBusy} onClick={async()=>{
              setBookingBusy(true);setBookingErr("");
              try{
                await apiFetch("/admin/carriers/shipments",{
                  method:"POST",
                  headers:{"Idempotency-Key":crypto.randomUUID()},
                  body:JSON.stringify({order_id:r.id,carrier_code:carrierCode,direction:"outbound",line_ids:eligible(r,true).map(l=>l.id)}),
                });
                done();
              }catch(e){setBookingErr((e as Error).message||"خطا در ثبت مرسوله");}
              finally{setBookingBusy(false);}
            }}>{bookingBusy?"در حال ثبت…":"ثبت در حامل و صدور برچسب"}</button>
          </span>}
          {canDeliver&&<button onClick={()=>dispatch(false)}>ثبت تحویل</button>}
          {r.payment_method==="cod" && r.status!=="cancelled" && !r.paid_at && (
            <>
              {financial && (
                <button type="button" className="m-primary" disabled={busy} onClick={()=>{
                  setActionRef(""); setActionMethod("pos"); setActionForm({kind:"cod_collect"});
                }}>ثبت وصول و تحویل در محل</button>
              )}
              <button type="button" disabled={busy} onClick={()=>{
                setActionText(""); setActionForm({kind:"cod_fail"});
              }}>ثبت عدم تحویل</button>
            </>
          )}
        </div>
        {actionForm && (
          <form className="m-card ops-stack" onSubmit={e=>{
            e.preventDefault();
            if (actionForm.kind==="cod_collect") {
              void change("POST", base + "/cod/" + r.id, { action: "collect_and_deliver", reference: actionRef.trim(), collection_method: actionMethod });
            } else if (actionForm.kind==="cod_fail") {
              void change("POST", base + "/cod/" + r.id, { action: "fail_delivery", reason: actionText.trim(), restock: true });
            } else {
              void change("POST", base + "/payments/" + actionForm.paymentId + "/resolve", {
                action: actionForm.action,
                evidence: actionText.trim(),
                ...(actionForm.action==="external_refund" ? { reference: actionRef.trim() } : {}),
                reason: actionForm.action==="fulfill" ? "تحویل سفارش پس از بررسی"
                  : actionForm.action==="credit_wallet" ? "استرداد به کیف پول"
                  : actionForm.action==="reverse_gateway" ? "ریورس درگاه" : "استرداد بانکی دستی",
              });
            }
            setActionForm(undefined);
          }}>
            {actionForm.kind==="cod_collect" && <>
              <Field label="روش وصول">
                <select value={actionMethod} onChange={e=>setActionMethod(e.target.value as "pos"|"cash"|"bank_transfer"|"carrier")}>
                  <option value="pos">کارت‌خوان (POS)</option>
                  <option value="cash">نقدی</option>
                  <option value="bank_transfer">کارت‌به‌کارت / شبا</option>
                  <option value="carrier">تسویه شرکت حمل</option>
                </select>
              </Field>
              <Field label="شماره مرجع رسید یا تسویه"><input required minLength={3} maxLength={120} value={actionRef} onChange={e=>setActionRef(e.target.value)}/></Field>
            </>}
            {actionForm.kind==="cod_fail" && (
              <Field label="علت عدم موفقیت در تحویل"><input required minLength={3} maxLength={300} value={actionText} onChange={e=>setActionText(e.target.value)}/></Field>
            )}
            {actionForm.kind==="resolve" && <>
              {actionForm.action==="external_refund" && (
                <Field label="شماره پیگیری شبا / استرداد بانکی"><input required minLength={3} maxLength={125} value={actionRef} onChange={e=>setActionRef(e.target.value)}/></Field>
              )}
              <Field label="مستند و توضیح تعیین تکلیف"><input required minLength={5} maxLength={300} value={actionText} onChange={e=>setActionText(e.target.value)}/></Field>
            </>}
            <div className="m-row">
              <button className="m-primary" type="submit" disabled={busy}>ثبت</button>
              <button type="button" onClick={()=>setActionForm(undefined)}>انصراف</button>
            </div>
          </form>
        )}
        {bookingErr&&<p role="alert">{bookingErr}</p>}
        {trackData?.shipments && trackData.shipments.length>0 && (
          <section>
            <h3>مرسوله‌های ثبت‌شده</h3>
            {trackData.shipments.map(s=>(
              <div className="ops-entry m-between" key={s.id}>
                <span>{s.carrier_label} · {s.status_label} · <bdi>{s.tracking_number||"—"}</bdi></span>
                {!s.id.startsWith("line-") && (
                  <a className="ops-link" href={"/api/admin/carriers/shipments/"+s.id+"/label"} target="_blank" rel="noopener">
                    <Printer size={16}/> چاپ برچسب پستی
                  </a>
                )}
              </div>
            ))}
          </section>
        )}
        <section>
          {r.lines.map(l=><div className="ops-entry" key={l.id}>
            {label(l)} · {statusText(l.status)} · <bdi>{l.id.slice(0,8)}</bdi>
            {d.warehouses[l.id]&&<p>{d.warehouses[l.id]}</p>}
            {d.refunds[l.id]&&<p>مرجع بازپرداخت <bdi>{d.refunds[l.id]}</bdi></p>}
            {financial&&l.status==="returned"&&store.commerce.fulfillments.includes("physical")&&
              <button onClick={()=>choose(l)}>تعویض یا جایگزینی</button>}
          </div>)}
          {r.is_cart&&<Refunds order={r} canRefund={financial}/>}
        </section>
        {exchange&&<Exchange line={exchange} cancel={()=>choose(undefined)} busy={busy} submit={payload=>void change("POST",base+"/exchange/"+r.id+"/"+exchange.id,payload)}/>}
        {!exchange&&<form className="ops-stack" onSubmit={e=>{e.preventDefault();void change("POST",path+(cancel?"/cancel":"/note"),{body:note})}}>
          <Field label={cancel?"دلیل لغو سفارش":"یادداشت داخلی همکاران"}><textarea value={note} onChange={e=>write(e.target.value)} required minLength={2} maxLength={1200}/></Field>
          {cancel&&<label><input type="checkbox" required/> لغو و آزادسازی موجودی را تأیید می‌کنم.</label>}
          <div className="m-row"><button disabled={busy}>{cancel?"ثبت لغو سفارش":"افزودن یادداشت"}</button>
            {r.status==="pending_payment"&&<button type="button" onClick={()=>{setCancel(!cancel);write("")}}>{cancel?"انصراف":"لغو سفارش"}</button>}</div>
          {d.notes.map((note,i)=><div className="ops-entry" key={i}>{note.body}<small className="ops-meta">{note.staff} · {showDate(note.at)}</small></div>)}
        </form>}
        {problem}
        {financial&&<section><h3>تراکنش‌ها</h3>{d.payments.map(p=><div key={p.id} className="ops-entry">
          {statusText(p.gateway)} · {received(p)} · {statusText(p.status)} · {showDate(p.verified_at||p.created_at)}
          <small className="ops-meta">شناسه <bdi>{p.id}</bdi> · مرجع <bdi>{p.reference||"—"}</bdi></small>
          {p.status==="payment_review" && (
            <div className="m-row">
              <button type="button" disabled={busy} onClick={()=>{ setActionText(""); setActionForm({kind:"resolve", paymentId:p.id, action:"fulfill"}); }}>تحویل سفارش</button>
              <button type="button" disabled={busy} onClick={()=>{ setActionText(""); setActionForm({kind:"resolve", paymentId:p.id, action:"credit_wallet"}); }}>شارژ کیف پول</button>
              <button type="button" disabled={busy} onClick={()=>{ setActionText(""); setActionForm({kind:"resolve", paymentId:p.id, action:"reverse_gateway"}); }}>ریورس درگاه</button>
              <button type="button" disabled={busy} onClick={()=>{ setActionRef(""); setActionText(""); setActionForm({kind:"resolve", paymentId:p.id, action:"external_refund"}); }}>ثبت استرداد بانکی</button>
            </div>
          )}
        </div>)}</section>}
        <section><h3>رویدادهای سفارش</h3>{d.events.map((ev,i)=><p key={i} className="ops-entry">
          {actions[ev.action]||statusText(ev.action.replace(/^shipping_/,""))} · {showDate(ev.at)} <bdi>{ev.info}</bdi></p>)}</section>
      </>)}
    </div>
  </Dialog>;
}


function Picker({select,physical=false}:{select:(item:Offer)=>void;physical?:boolean}) {
  const [query,search]=useState("");
  const [items,set]=useState<Offer[]>();
  const [busy,wait]=useState(false);
  const [error,fail]=useState("");
  async function find(){
    wait(true);fail("");set(undefined);
    try {
      const result=await apiFetch<Offer[]>(base+"/offers?q="+encodeURIComponent(query));
      set(result.filter(item=>!physical||item.fulfillment==="physical"));
    } catch {fail("دریافت کالا ناموفق بود.")}finally{wait(false)}
  }
  return <div>
    <div className="m-row">
      <Field label="نام، کد یا بارکد کالا"><input type="search" value={query} maxLength={120} onChange={e=>search(e.target.value)}
        onKeyDown={e=>{if(e.key==="Enter"){e.preventDefault();if(!busy&&query)void find()}}}/></Field>
      <button type="button" disabled={!query||busy} onClick={find}>یافتن کالا</button>
    </div>
    {error&&<p role="alert">{error}</p>}
    {items&&(!items.length?<p>کالا پیدا نشد.</p>:<div className="m-row">{items.map(item=><button type="button" key={item.id}
      onClick={()=>{select(item);set(undefined);search("")}}>{item.product} · {item.name} · <bdi>{item.sku}</bdi></button>)}</div>)}
  </div>;
}

function Exchange({line,cancel,submit,busy}:{line:OrderLine;cancel:()=>void;submit:(v:unknown)=>void;busy:boolean}){
  const [other,select]=useState<Offer>();
  return <form className="m-card ops-stack" onSubmit={e=>{e.preventDefault();submit({...Object.fromEntries(new FormData(e.currentTarget)),plan_id:other?.id||line.plan_id})}}>
    <h3>ارسال جایگزین · <bdi>{line.sku}</bdi></h3>
    <p>برای تعویض با مدل دیگر، کالایی هم‌قیمت انتخاب کنید.</p>
    <Picker select={select} physical/>
    <strong>جایگزین · {other?other.product+" "+other.name:line.plan_name} · <bdi>{other?.sku||line.sku}</bdi></strong>
    <Field label="شرکت حمل"><input name="carrier" required maxLength={80}/></Field>
    <Field label="کد رهگیری"><input name="tracking" required maxLength={100}/></Field>
    <Field label="دلیل تعویض"><input name="reason" required minLength={2} maxLength={300}/></Field>
    <label><input required type="checkbox"/> ارسال جایگزین بدون بازپرداخت را تأیید می‌کنم.</label>
    <div className="m-row"><button disabled={busy}>ثبت ارسال جایگزین</button><button type="button" onClick={cancel}>انصراف</button></div>
  </form>;
}

type Quote={quote_id:string;amounts:{rial?:number};shipping:{options:{id:string;label:string}[];fees:{rial?:number};taxes:{rial?:number}}|null};
function Manual({close}:{close:()=>void}) {
  const [rows,add]=useState<(Offer&{quantity:number})[]>([]);
  const [zone,area]=useState("");
  const [quote,set]=useState<Quote>();
  const [error,fail]=useState("");
  const [key,intent]=useState("");
  const [busy,wait]=useState(false);
  const delivery=rows.some(r=>r.fulfillment==="physical");
  const basket={destination:zone||undefined,items:rows.map(r=>({plan_id:r.id,quantity:r.quantity}))};
  function update(items:typeof rows){set(undefined);add(items);area("");fail("")}
  async function price(destination?:string){
    fail("");wait(true);
    try {
      const result=await apiFetch<Quote>("/cart/quote",{method:"POST",body:JSON.stringify({...basket,destination:destination||undefined})});
      set(result);intent(crypto.randomUUID());
    } catch {fail("قیمت، تعداد و موجودی کالاها را بازبینی کنید.")}
    finally{wait(false)}
  }
  async function submit(form:FormData) {
    if(!quote?.amounts.rial||busy)return;
    const {buyer,...address}=Object.fromEntries(form);
    wait(true);fail("");
    try{
      const response=await apiFetch<{id:string}>(base+"/manual",{method:"POST",headers:{"Idempotency-Key":key},
        body:JSON.stringify({...basket,email:buyer,address:delivery?address:undefined,payment_method:"rial",quote_id:quote.quote_id,expected_amount:quote.amounts.rial})});
      window.location.assign(link("orders",response.id));
    } catch(e){fail(e instanceof Error?e.message:"سفارش ثبت نشد.");wait(false)}
  }
  return <Dialog title="ثبت سفارش دستی" onClose={()=>{if(!busy)close()}}>
    <form className="ops-stack" onSubmit={e=>{e.preventDefault();void submit(new FormData(e.currentTarget))}}>
      <p>مبلغ از کیف پول برداشت نمی‌شود. مشتری از حساب خود در بخش سفارش‌ها، پرداخت بانکی را انجام می‌دهد.</p>
      <Field label="ایمیل حساب مشتری"><input dir="ltr" type="email" name="buyer" required/></Field>
      <fieldset disabled={busy} className="ops-stack">
        <Picker select={item=>update([...rows.filter(r=>r.id!==item.id),{...item,quantity:1}])}/>
        {rows.map(r=><div key={r.id} className="m-between">
          <Field label={r.product+" · "+r.name+" · تعداد"}><input type="number" min={1} required max={store.commerce.max_cart_units} value={r.quantity||""}
            onChange={e=>update(rows.map(i=>i.id===r.id?{...i,quantity:Number(e.target.value)}:i))}/></Field>
          <button type="button" onClick={()=>update(rows.filter(i=>i.id!==r.id))}>حذف</button></div>)}
        {rows.length>0&&<button type="button" onClick={()=>price(zone)}>محاسبه هزینه و بررسی موجودی</button>}
        {quote?.shipping&&<Field label="محدوده ارسال"><select required value={zone} onChange={e=>{set(undefined);area(e.target.value);void price(e.target.value)}}>
          <option value="">انتخاب کنید</option>{quote.shipping.options.map(o=><option key={o.id} value={o.id}>{o.label}</option>)}</select></Field>}
        {delivery&&<div className="m-grid">
          {Object.entries({name:"نام گیرنده",email:"ایمیل گیرنده",phone:"تلفن",region:"استان",city:"شهر",street:"نشانی",postal:"کد پستی"})
            .map(([k,v])=><Field key={k} label={v}><input name={k} required dir="auto" type={k==="email"?"email":"text"}/></Field>)}
        </div>}
      </fieldset>
      {quote?.amounts.rial?<><strong>مبلغ نهایی {formatToman(quote.amounts.rial)} تومان</strong>
        {quote.shipping&&<p>ارسال {formatToman(quote.shipping.fees.rial||0)} · مالیات {formatToman(quote.shipping.taxes.rial||0)} تومان</p>}
        <button className="m-primary" disabled={busy}>تأیید سفارش و رزرو کالا</button></>:quote&&(!delivery||zone)?<p role="alert">پرداخت بانکی برای این سفارش در دسترس نیست.</p>:null}
      {error&&<p role="alert">{error}</p>}
    </form>
  </Dialog>;
}

function ReviewQueue({back}:{back:()=>void}) {
  const [mode,set]=useState("review");
  const [page,go]=useState(1);
  const [q,search]=useState("");
  const [version,refresh]=useState(0);
  const [selected,select]=useState<Review>();
  const {data,failure}=usePeople<{items:Review[];more:boolean}>(base+"/payments?"+new URLSearchParams({q,mode,page:String(page)}),version);
  const {change,busy,problem,clear}=useChange(()=>{select(undefined);go(1);refresh(v=>v+1)});
  return <section className="m-card ops-stack">
    <div className="m-between"><h2>تطبیق تراکنش‌ها</h2><button onClick={back}>بازگشت به سفارش‌ها</button></div>
    <form className="ops-filter" onSubmit={e=>{e.preventDefault();go(1);search(String(new FormData(e.currentTarget).get("q")||""))}}>
      <Field label="صف بررسی"><select value={mode} onChange={e=>{go(1);set(e.target.value)}}>
        <option value="review">پرداخت‌های نیازمند رسیدگی</option><option value="open">همه تراکنش‌های تطبیق‌نیافته</option><option value="closed">بررسی‌شده</option>
      </select></Field>
      <Field label="شناسه تراکنش، سفارش یا مرجع"><input type="search" name="q" dir="ltr" maxLength={160}/></Field>
      <button>جستجو</button>
    </form>
    {failure||(!data?<Loading/>:!data.items.length?<Empty>تراکنشی در این صف نیست.</Empty>:<>
      {data.items.map(p=><article key={p.id} className="ops-entry">
        <div className="m-between">
          <strong>{received(p)} · {statusText(p.gateway)} · {statusText(p.status)} {p.verified_at&&showDate(p.verified_at)}</strong>
          {p.outcome?<span>{outcomes[p.outcome]} · {p.evidence}</span>:<button onClick={()=>{clear();select(p)}}>ثبت نتیجه</button>}
        </div>
        <p>شناسه <bdi>{p.id}</bdi> · مرجع <bdi>{p.settlement_id||"—"}</bdi></p>
        {p.order_id?<a className="ops-link" href={link("orders",p.order_id)}>سفارش <bdi>{p.order_id}</bdi> · {statusLabel(p.order_status||"")}</a>:<p>افزایش موجودی کیف پول</p>}
      </article>)}
      <Pager page={page} more={data.more} onChange={go}/>
    </>)}
    {selected&&<Dialog title="ثبت نتیجه بررسی" onClose={()=>{if(!busy)select(undefined)}}>
      <form className="ops-stack" onSubmit={e=>{e.preventDefault();void change("POST",base+"/payments/"+selected.id,Object.fromEntries(new FormData(e.currentTarget)))}}>
        <p>{received(selected)} · <bdi>{selected.settlement_id||selected.id}</bdi></p>
        <p>این ثبت نهایی است. بابت این اقدام وجهی منتقل نمی‌شود و وضعیت سفارش و دسترسی خریدار تغییری نمی‌کند.</p>
        <Field label="نتیجه"><select name="outcome">{Object.entries(outcomes).filter(([k])=>
          (k!=="matched")===(selected.status==="payment_review"||selected.order_status==="payment_review")).map(([k,v])=>
          <option key={k} value={k}>{v}</option>)}</select></Field>
        <Field label="شماره سند یا شواهد رسیدگی"><input name="evidence" required minLength={5} maxLength={300}/></Field>
        {problem}
        <button className="m-primary" disabled={busy}>تأیید و بستن بررسی</button>
      </form>
    </Dialog>}
  </section>;
}

