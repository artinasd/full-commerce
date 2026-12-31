"use client";

import { useState, type FormEvent } from "react";
import { apiFetch } from "@/lib/api";
import { toLatinDigits } from "@/lib/iran";
import type { DeliveryQuote } from "@/lib/industry";
import { date, money, number, store } from "@/lib/store";

type Initial = {quotes:DeliveryQuote[];zones:{id:string;label:string}[];product:string|null};

export function DeliveryQuotes({initial,plan}:{initial:Initial;plan?:string}) {
  const [quotes,setQuotes] = useState(initial.quotes);
  const [saving,setSaving] = useState(false);
  const [error,setError] = useState("");
  async function submit(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = Object.fromEntries(new FormData(form));
    setSaving(true);setError("");
    try {
      const quote = await apiFetch<DeliveryQuote>("/account/industry/delivery-quotes",{method:"POST",body:JSON.stringify({
        ...data, quantity:Number(data.quantity), postal:toLatinDigits(String(data.postal)), plan_id:plan,
      })});
      setQuotes(current=>[quote,...current]);form.reset();
    } catch (reason) {setError((reason as Error).message);}
    finally {setSaving(false);}
  }
  return <section className="stack" dir="rtl">
    <h1>استعلام ارسال مبلمان</h1>
    {initial.product && initial.zones.length>0 && <form className="box stack" onSubmit={submit}>
      <h2>{initial.product}</h2>
      <label>تعداد<input required name="quantity" type="number" min={1} max={store.commerce.max_cart_units} defaultValue={1}/></label>
      <label>منطقه ارسال<select name="zone" required>{initial.zones.map(zone=><option key={zone.id} value={zone.id}>{zone.label}</option>)}</select></label>
      <label>استان<input name="province" required maxLength={80}/></label>
      <label>شهر<input name="city" required maxLength={80}/></label>
      <label>کدپستی<input dir="ltr" name="postal" required inputMode="numeric" maxLength={10} minLength={10}/></label>
      <label>توضیحات ارسال یا نصب<textarea name="notes" maxLength={500}/></label>
      <button disabled={saving}>ثبت استعلام</button>{error && <p role="alert">{error}</p>}
    </form>}
    {!quotes.length && <p>هنوز استعلامی ثبت نشده است.</p>}
    {quotes.map(quote=><article key={quote.id} className="box stack">
      <strong>{quote.location.city} · {number(quote.quantity)} واحد · {date(quote.created_at)}</strong>
      {quote.notes && <p>{quote.notes}</p>}
      {quote.order_id ? <a href={"/orders/"+quote.order_id}>مشاهدهٔ سفارش</a> : quote.fee_irr===null ? <p>در انتظار بررسی فروشگاه</p> : <>
        <p>هزینه ارسال {money(quote.fee_irr)} {quote.expires_at && ` · معتبر تا ${date(quote.expires_at)}`}</p>
        {quote.expires_at && Date.parse(quote.expires_at)>Date.now()
          ? <a className="action" href={"/cart?delivery_quote="+quote.id}>بررسی قیمت و ادامهٔ خرید</a> : <p>اعتبار استعلام پایان یافته است.</p>}
      </>}
    </article>)}
  </section>;
}
