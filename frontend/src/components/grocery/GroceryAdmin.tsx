"use client";

import { useEffect, useState, type FormEvent } from "react";
import { apiFetch } from "@/lib/api";
import { toLatinDigits } from "@/lib/iran";
import { date, money } from "@/lib/store";
import { groceryState, groceryUnit, type GroceryRequest, type GroceryState, type GroceryVariant } from "./types";
import "./grocery.css";

type Batch = {
  id:string; plan_id:string; label:string; expires_on:string|null; quantity:string; remaining:string; quarantined:boolean;
};

const quantity=(value:FormDataEntryValue|null)=>toLatinDigits(String(value ?? "").trim()).replaceAll("٫",".");

function GroceryStock({catalog,inventory}:{catalog:boolean;inventory:boolean}) {
  const [offers,setOffers] = useState<GroceryVariant[]>([]);
  const [planId,setPlanId] = useState("");
  const [batches,setBatches] = useState<Batch[]>([]);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  const [batchPage,setBatchPage] = useState(1);
  function showPlan(id:string) {setPlanId(id);setBatchPage(1);}

  useEffect(()=>{
    const controller = new AbortController();
    apiFetch<GroceryVariant[]>("/grocery/variants",{signal:controller.signal}).then(setOffers)
      .catch(err=>{if(!controller.signal.aborted) setError(err.message);});
    return ()=>controller.abort();
  },[]);
  useEffect(()=>{
    const controller = new AbortController();
    if (inventory && /^[\w-]{1,36}$/.test(planId)) {
      apiFetch<Batch[]>("/admin/grocery/batches/"+encodeURIComponent(planId)+"?page="+batchPage,{signal:controller.signal})
        .then(setBatches).catch(err=>{if(!controller.signal.aborted) setError(err.message);});
    }
    return ()=>controller.abort();
  },[batchPage,inventory,planId]);

  async function submit(event:FormEvent<HTMLFormElement>,section:"variant"|"batch") {
    event.preventDefault();
    const form=event.currentTarget;
    const values=new FormData(form);
    const plan_id=String(values.get("plan_id")||"").trim();
    setBusy(true);setError("");setNotice("");
    try {
      if (section==="variant") {
        const view = await apiFetch<GroceryVariant>("/admin/grocery/variants/"+encodeURIComponent(plan_id),{
          method:"PUT",body:JSON.stringify({
            unit:values.get("unit"),minimum:quantity(values.get("minimum")),
            maximum:quantity(values.get("maximum")),increment:quantity(values.get("increment")),
          }),
        });
        setOffers(rows=>[view,...rows.filter(row=>row.plan_id!==view.plan_id)]);
        setNotice("واحد فروش و محدودهٔ مقدار ذخیره شد.");
      } else {
        const batch = await apiFetch<Batch>("/admin/grocery/batches",{
          method:"POST",body:JSON.stringify({
            plan_id,label:values.get("label"),quantity:quantity(values.get("quantity")),
            expires_on:values.get("expires_on")||null,
          }),
        });
        setBatches(rows=>[batch,...rows]);
        setNotice("بستهٔ موجودی ثبت شد.");
      }
      showPlan(plan_id);
    } catch (err) {setError((err as Error).message);}
    finally {setBusy(false);}
  }
  async function quarantine(batch:Batch) {
    if (!confirm("این بسته از فروش خارج شود؟")) return;
    setBusy(true);setError("");setNotice("");
    try {
      const updated=await apiFetch<Batch>("/admin/grocery/batches/"+batch.id+"/quarantine",{method:"POST"});
      setBatches(rows=>rows.map(row=>row.id===updated.id?updated:row));
      setNotice("بسته قرنطینه شد.");
    } catch (err) {setError((err as Error).message);}
    finally {setBusy(false);}
  }
  const offer=offers.find(row=>row.plan_id===planId);
  return <section className="grocery-card">
    <h2>واحد فروش و موجودی بسته‌ها</h2>
    <label>شناسهٔ مدل کالا
      <input value={planId} onChange={event=>showPlan(event.currentTarget.value)}
        list="grocery-variants" dir="ltr" maxLength={36} autoComplete="off"/>
      <small>برای مدل موجود از شناسهٔ مدل در نشانی صفحهٔ کالا استفاده کنید.</small>
    </label>
    <datalist id="grocery-variants">{offers.map(item=><option key={item.plan_id} value={item.plan_id}>{item.product_name} · {item.plan_name}</option>)}</datalist>
    {offer && <p>{offer.product_name} · {offer.plan_name} · {money(offer.unit_price)} برای هر {groceryUnit[offer.unit]}</p>}
    {catalog && <form onSubmit={event=>void submit(event,"variant")} key={offer?.plan_id || "new"}>
      <input type="hidden" name="plan_id" value={planId}/>
      <div className="grocery-row">
        <label>واحد فروش<select name="unit" defaultValue={offer?.unit || "kg"}>
          {Object.entries(groceryUnit).map(([key,label])=><option key={key} value={key}>{label}</option>)}
        </select></label>
        <label>حداقل<input required name="minimum" dir="ltr" inputMode="decimal" defaultValue={offer?.minimum || "0.25"}/></label>
        <label>حداکثر<input required name="maximum" dir="ltr" inputMode="decimal" defaultValue={offer?.maximum || "5"}/></label>
        <label>گام سفارش<input required name="increment" dir="ltr" inputMode="decimal" defaultValue={offer?.increment || "0.25"}/></label>
      </div>
      <button type="submit" disabled={!planId || busy}>ذخیرهٔ واحد فروش</button>
    </form>}
    {inventory && planId && <>
      <form onSubmit={event=>void submit(event,"batch")}>
        <input type="hidden" name="plan_id" value={planId}/>
        <div className="grocery-row">
          <label>شناسهٔ بسته<input required name="label" maxLength={100}/></label>
          <label>مقدار ورودی<input required name="quantity" inputMode="decimal" dir="ltr" maxLength={10}/></label>
          <label>تاریخ انقضا (میلادی)<input name="expires_on" type="date" dir="ltr"/></label>
        </div>
        <button type="submit" disabled={busy}>ثبت بستهٔ موجودی</button>
      </form>
      {batches.filter(batch=>batch.plan_id===planId).map(batch=><div key={batch.id} className="grocery-row">
        <span>{batch.label}</span>
        <span>موجودی {batch.remaining} از {batch.quantity}</span>
        <span>{batch.expires_on ? "انقضا "+batch.expires_on : "بدون تاریخ انقضا"}</span>
        {batch.quarantined ? <span>قرنطینه‌شده</span> : <button type="button" disabled={busy} onClick={()=>void quarantine(batch)}>قرنطینهٔ بسته</button>}
      </div>)}
      <div className="flex flex-wrap gap-2">
        {batchPage>1 && <button type="button" onClick={()=>setBatchPage(n=>n-1)}>صفحهٔ قبل</button>}
        {batches.length>=60 && <button type="button" onClick={()=>setBatchPage(n=>n+1)}>صفحهٔ بعد</button>}
      </div>
    </>}
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
  </section>;
}

function PickRequests() {
  const [rows,setRows] = useState<GroceryRequest[]>([]);
  const [options,setOptions] = useState<GroceryVariant[]>([]);
  const [status,setStatus] = useState<GroceryState|"">("");
  const [page,setPage] = useState(1);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [refresh,setRefresh] = useState(0);
  useEffect(()=>{
    const controller=new AbortController();
    const path="/admin/grocery/requests?page="+page+(status ? "&state="+status : "");
    apiFetch<GroceryRequest[]>(path,{signal:controller.signal}).then(setRows)
      .catch(err=>{if(!controller.signal.aborted) setError(err.message);});
    return ()=>controller.abort();
  },[page,refresh,status]);
  useEffect(()=>{
    const controller=new AbortController();
    apiFetch<GroceryVariant[]>("/grocery/variants",{signal:controller.signal}).then(setOptions)
      .catch(err=>{if(!controller.signal.aborted) setError(err.message);});
    return ()=>controller.abort();
  },[]);
  async function submit(row:GroceryRequest,action:string,method:string,body:object) {
    setBusy(true);setError("");
    try {
      const updated=await apiFetch<GroceryRequest>("/admin/grocery/requests/"+row.id+"/"+action,{
        method,body:JSON.stringify({...body,revision:row.revision}),
      });
      setRows(current=>current.map(item=>item.id===updated.id?updated:item));
    } catch (err) {setError((err as Error).message);}
    finally {setBusy(false);}
  }

  return <section className="grocery-card">
    <div className="grocery-row">
      <h2>آماده‌سازی و تحویل</h2>
      <label>وضعیت درخواست<select value={status} onChange={event=>{setStatus(event.currentTarget.value as GroceryState|"");setPage(1);}}>
        <option value="">همهٔ درخواست‌ها</option>
        {Object.entries(groceryState).map(([key,label])=><option value={key} key={key}>{label}</option>)}
      </select></label>
      <button type="button" onClick={()=>setRefresh(n=>n+1)}>به‌روزرسانی</button>
    </div>
    {error && <p role="alert">{error}</p>}
    {!rows.length && <p>در این صفحه درخواستی وجود ندارد.</p>}
    {rows.map(row=><article key={row.id} className="grocery-card">
      <h3>{groceryState[row.state]} · <bdi>{row.id.slice(0,8)}</bdi></h3>
      <ul>{row.requested.map(item=><li key={item.plan_id}>{item.product_name} · {item.quantity} {groceryUnit[item.unit]}</li>)}</ul>
      {row.proposal && <ul>{row.proposal.map(item=><li key={item.plan_id}>
        {item.product_name} · {item.quantity} {groceryUnit[item.unit]} · {money(item.amount_irr)}
      </li>)}</ul>}
      {row.order_id ? <a href={"/admin?section=orders&q="+row.order_id}>مشاهدهٔ سفارش</a> : <small>مهلت {date(row.expires_at)}</small>}
      {["requested","picked"].includes(row.state) && <form key={row.revision} onSubmit={event=>{
        event.preventDefault();
        const values=new FormData(event.currentTarget);
        const items=row.requested.map(item=>({
          requested_plan_id:item.plan_id,
          plan_id:String(values.get("plan-"+item.plan_id) || item.plan_id),
          quantity:quantity(values.get("qty-"+item.plan_id)),
        }));
        void submit(row,"pick","PUT",{items});
      }}>
        {row.requested.map(item=>{
          const picked=row.proposal?.find(proposed=>proposed.requested_plan_id===item.plan_id);
          return <fieldset key={item.plan_id} className="grocery-row">
            <legend>{item.product_name} · {item.plan_name}</legend>
            {row.substitutes && <label>کالای آماده‌شده
              <select name={"plan-"+item.plan_id} defaultValue={picked?.plan_id || item.plan_id}>
                <option value={item.plan_id}>{item.product_name}</option>
                {options.filter(option=>option.plan_id!==item.plan_id && option.unit===item.unit
                  && (option.available || option.plan_id===picked?.plan_id)).map(option=>
                  <option value={option.plan_id} key={option.plan_id}>{option.product_name} · {option.plan_name}</option>)}
              </select>
            </label>}
            <label>مقدار اندازه‌گیری‌شده ({groceryUnit[item.unit]})
              <input required name={"qty-"+item.plan_id} defaultValue={picked?.quantity || item.quantity}
                inputMode="decimal" dir="ltr" maxLength={10}/>
            </label>
          </fieldset>;
        })}
        <button type="submit" disabled={busy}>رزرو بسته‌ها و ارسال پیشنهاد</button>
      </form>}
      {["requested","picked","approved"].includes(row.state) && <button type="button" disabled={busy}
        onClick={()=>void submit(row,"cancel","POST",{})}>لغو درخواست و آزادسازی موجودی</button>}
      {row.state==="ordered" && ["processing","partially_refunded"].includes(row.order_status || "") && <button type="button" disabled={busy}
        onClick={()=>void submit(row,"fulfill","POST",{action:"pack"})}>تأیید بسته‌بندی</button>}
      {row.state==="packed" && <form onSubmit={event=>{
        event.preventDefault();
        const fields=new FormData(event.currentTarget);
        void submit(row,"fulfill","POST",{action:"ship",courier:fields.get("courier"),tracking:fields.get("tracking")});
      }}>
        <div className="grocery-row">
          <label>پیک یا محل تحویل<input required minLength={2} maxLength={80} name="courier"/></label>
          <label>شمارهٔ رهگیری<input required minLength={2} maxLength={100} name="tracking"/></label>
        </div>
        <button type="submit" disabled={busy}>ثبت ارسال یا آماده‌بودن برای دریافت</button>
      </form>}
      {row.state==="shipped" && <button type="button" disabled={busy}
        onClick={()=>void submit(row,"fulfill","POST",{action:"deliver"})}>تأیید تحویل</button>}
    </article>)}
    <div className="flex flex-wrap gap-2">
      {page>1 && <button type="button" onClick={()=>setPage(value=>value-1)}>صفحهٔ قبل</button>}
      {rows.length===30 && <button type="button" onClick={()=>setPage(value=>value+1)}>صفحهٔ بعد</button>}
    </div>
  </section>;
}

export function GroceryAdmin({catalog,inventory,orders}:{catalog:boolean;inventory:boolean;orders:boolean}) {
  return <main className="grocery-page mx-auto max-w-5xl px-4 pb-20 pt-24" dir="rtl">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h1>مدیریت خواربار</h1>
      <a href="/admin">پنل مدیریت</a>
    </div>
    {(catalog || inventory) && <GroceryStock catalog={catalog} inventory={inventory}/>}
    {orders && <PickRequests/>}
  </main>;
}
