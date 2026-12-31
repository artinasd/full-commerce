"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { toLatinDigits } from "@/lib/iran";
import { date, money } from "@/lib/store";
import { groceryState, groceryUnit, type GroceryRequest, type GroceryVariant } from "./types";
import "./grocery.css";

type DraftRow = { key:number; plan_id:string; quantity:string };

export function GroceryBuyer({initialPlan}:{initialPlan?:string}) {
  const [offers,setOffers] = useState<GroceryVariant[]>([]);
  const [requests,setRequests] = useState<GroceryRequest[]>([]);
  const [rows,setRows] = useState<DraftRow[]>([{key:0,plan_id:initialPlan || "",quantity:""}]);
  const [substitutes,setSubstitutes] = useState(false);
  const [busy,setBusy] = useState(false);
  const [notice,setNotice] = useState("");
  const [error,setError] = useState("");
  const [page,setPage] = useState(1);
  const [offerPage,setOfferPage] = useState(1);
  useEffect(()=>{
    const controller = new AbortController();
    const query = "/grocery/variants?page="+offerPage;
    const initial = initialPlan && offerPage===1
      ? apiFetch<GroceryVariant[]>("/grocery/variants?plan_id="+encodeURIComponent(initialPlan),{signal:controller.signal})
      : Promise.resolve([]);
    Promise.all([apiFetch<GroceryVariant[]>(query,{signal:controller.signal}),initial]).then(([list,selected])=>{
      const all = [...list,...selected.filter(row=>!list.some(item=>item.plan_id===row.plan_id))];
      setOffers(current=>[...current,...all.filter(row=>!current.some(item=>item.plan_id===row.plan_id))]);
      const def = selected.find(row=>row.available);
      if (def) setRows(prev=>prev.map(row=>row.plan_id===def.plan_id && !row.quantity
        ? {...row,quantity:def.minimum} : row));
    }).catch(err=>{if(!controller.signal.aborted) setError(err.message);});
    return ()=>controller.abort();
  },[initialPlan,offerPage]);
  useEffect(()=>{
    const controller = new AbortController();
    apiFetch<GroceryRequest[]>("/account/grocery?page="+page,{signal:controller.signal}).then(setRequests)
      .catch(err=>{if(!controller.signal.aborted) setError(err.message);});
    return ()=>controller.abort();
  },[page]);

  async function create() {
    setBusy(true);setError("");setNotice("");
    try {
      const row = await apiFetch<GroceryRequest>("/account/grocery",{
        method:"POST",body:JSON.stringify({substitutes,items:rows.map(item=>({
          plan_id:item.plan_id,quantity:toLatinDigits(item.quantity).replaceAll("٫","."),
        }))}),
      });
      setRequests(list=>[row,...list]);
      setRows([{key:0,plan_id:"",quantity:""}]);
      setSubstitutes(false);
      setNotice("درخواست ثبت شد. پس از آماده‌سازی، مقدار و مبلغ نهایی را بازبینی کنید.");
    } catch (err) {setError((err as Error).message);}
    finally {setBusy(false);}
  }
  async function update(row:GroceryRequest,action:"approve"|"cancel") {
    setBusy(true);setError("");setNotice("");
    try {
      const updated = await apiFetch<GroceryRequest>("/account/grocery/"+row.id+"/"+action,{
        method:"POST",body:JSON.stringify({revision:row.revision}),
      });
      setRequests(list=>list.map(item=>item.id===updated.id?updated:item));
    } catch (err) {setError((err as Error).message);}
    finally {setBusy(false);}
  }
  return <main className="grocery-page" dir="rtl">
    <h1>درخواست‌های خواربار</h1>
    <section className="grocery-card">
      <h2>درخواست آماده‌سازی</h2>
      <form onSubmit={event=>{event.preventDefault();void create();}}>
        {rows.map((row,index)=>{
          const offer = offers.find(item=>item.plan_id===row.plan_id);
          return <div key={row.key} className="grocery-row">
            <label>کالا
              <select required disabled={busy} value={row.plan_id} onChange={event=>{
                const plan_id=event.currentTarget.value;
                const quantity=offers.find(item=>item.plan_id===plan_id)?.minimum || "";
                setRows(list=>list.map(item=>item.key===row.key?{...item,plan_id,quantity}:item));
              }}>
                <option value="">انتخاب کالا</option>
                {offers.map(item=><option key={item.plan_id} value={item.plan_id}
                  disabled={!item.available || rows.some(i=>i.key!==row.key && i.plan_id===item.plan_id)}>
                  {item.product_name} · {item.plan_name}
                </option>)}
              </select>
            </label>
            <label>مقدار {offer && "("+groceryUnit[offer.unit]+")"}
              <input required inputMode="decimal" dir="ltr" maxLength={10} value={row.quantity} disabled={busy}
                onChange={event=>{
                  const quantity=event.currentTarget.value;
                  setRows(list=>list.map(item=>item.key===row.key?{...item,quantity}:item));
                }}/>
            </label>
            {index>0 && <button type="button" disabled={busy} onClick={()=>setRows(list=>list.filter(item=>item.key!==row.key))}>حذف</button>}
            {offer && <small>{money(offer.unit_price)} برای هر {groceryUnit[offer.unit]} · سفارش از {offer.minimum} تا {offer.maximum} با گام {offer.increment}</small>}
          </div>;
        })}
        <div className="flex flex-wrap gap-2">
          <button type="button" disabled={busy || rows.length>=24}
            onClick={()=>setRows(items=>[...items,{key:Math.max(...items.map(item=>item.key))+1,plan_id:"",quantity:""}])}>افزودن کالا</button>
          {offers.length>=60*offerPage && <button type="button" onClick={()=>setOfferPage(n=>n+1)}>کالاهای بیشتر</button>}
        </div>
        <label className="grocery-check">
          <input type="checkbox" checked={substitutes} onChange={event=>setSubstitutes(event.currentTarget.checked)}/>
          پیشنهاد کالای جایگزین مجاز است
        </label>
        <button type="submit" disabled={busy || !offers.some(row=>row.available)}>ثبت درخواست آماده‌سازی</button>
      </form>
    </section>
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert">{error}</p>}
    <section className="grocery-card">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2>درخواست‌های ثبت‌شده</h2>
        <button type="button" disabled={busy} onClick={async()=>{
          setError("");
          try {setRequests(await apiFetch("/account/grocery?page="+page));}
          catch (err) {setError((err as Error).message);}
        }}>به‌روزرسانی</button>
      </div>
      {!requests.length && <p>در این صفحه درخواستی وجود ندارد.</p>}
      {requests.map(row=><article key={row.id} className="grocery-card">
        <h3>{groceryState[row.state]}</h3>
        <ul>{row.requested.map(item=><li key={item.plan_id}>{item.product_name} · <bdi>{item.quantity}</bdi> {groceryUnit[item.unit]} · برآورد {money(item.amount_irr)}</li>)}</ul>
        {row.proposal && <>
          <ul>{row.proposal.map(item=><li key={item.plan_id}>
            {item.requested_plan_id!==item.plan_id ? "جایگزین پیشنهادی · " : "آماده‌شده · "}
            {item.product_name} · <bdi>{item.quantity}</bdi> {groceryUnit[item.unit]} · {money(item.amount_irr)}
          </li>)}</ul>
          <strong>جمع کالاها {money(row.proposal.reduce((sum,item)=>sum+item.amount_irr,0))}</strong>
        </>}
        {["requested","picked","approved"].includes(row.state) && <small>مهلت {date(row.expires_at)}</small>}
        {row.courier && <p>پیک {row.courier}</p>}
        <div className="flex flex-wrap gap-2">
          {row.state==="picked" && <button type="button" disabled={busy} onClick={()=>void update(row,"approve")}>
            تأیید کالاها و مقادیر آماده‌شده
          </button>}
          {row.state==="approved" && <a className="grocery-button" href={"/cart?grocery="+row.id}>ادامه به انتخاب تحویل و پرداخت</a>}
          {row.order_id && <a className="grocery-button" href={"/orders/"+row.order_id}>مشاهدهٔ سفارش و رهگیری</a>}
          {["requested","picked","approved"].includes(row.state) && <button type="button" disabled={busy} onClick={()=>void update(row,"cancel")}>
            انصراف از درخواست
          </button>}
        </div>
      </article>)}
      <div className="flex flex-wrap gap-2">
        {page>1 && <button type="button" onClick={()=>setPage(value=>value-1)}>صفحهٔ قبل</button>}
        {requests.length===30 && <button type="button" onClick={()=>setPage(value=>value+1)}>صفحهٔ بعد</button>}
      </div>
    </section>
  </main>;
}
