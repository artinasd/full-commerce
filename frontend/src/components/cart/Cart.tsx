"use client";

import { useEffect, useRef, useState } from "react";
import { ShoppingBag } from "lucide-react";
import { api, apiFetch, ApiError } from "@/lib/api";
import { safePaymentUrl } from "@/lib/safe-url";
import { classic, date, enabled, english, industryEnabled, money, number, store } from "@/lib/store";
import { physicalModules, type DeliveryQuote, type ReceiptDetails } from "@/lib/industry";
import { IndustryReceipt } from "@/components/products/IndustryDetails";
import { t, statusText } from "@/lib/messages";
import type { Order, OrderCreated, OrderLine, Plan, User } from "@/lib/types";
import { useCheckout } from "@/lib/useCheckout";
import { IranLocationPicker } from "@/components/ui/IranLocationPicker";
import { GroceryRequestLink } from "@/components/grocery/GroceryRequestLink";
import { DownloadActions } from "@/components/digital/DownloadLibrary";
import { groceryUnit, type GroceryRequest } from "@/components/grocery/types";
import { formatIranAddress, toLatinDigits } from "@/lib/iran";
import { cartEntries, countItems as count, moveToSaved, refreshCart, restoreItems, sameCustomizations, updateCart, useCartState } from "./cartState";
import type { CartItem } from "./cartState";
import "./cart.css";

type Method = "wallet" | "rial" | "crypto" | "cod" | "free";
type Amounts = Partial<Record<Method, number>>;
type SlotOption = {
  date:string; slot_id:string; label:string; short_label:string; jalali_date:string;
  surcharge_irr:number; remaining:number; available:boolean;
};
type EligibleMethod = {
  id:string; name:string; description:string; kind:string; carrier_code:string;
  fee_irr:number; is_free:boolean; estimate_label:string; cod_allowed:boolean;
  pickup_address?:string; pickup_hours?:string; available_slots?:SlotOption[];
};
type QuoteGroup = {
  method_id:string; method_name:string; kind:string; fee_irr:number;
  estimate_label:string|null; slot_date:string|null; slot_id:string|null; slot_label:string|null;
  pickup_address?:string; pickup_hours?:string; eligible_methods:EligibleMethod[];
};
type Quote = {
  shipping:null|{
    options:{id:string;label:string}[]; guest:boolean; zone:string|null; return_days:number;
    fees:Amounts; taxes:Amounts; tax_bps?:number; cod_fee?:number; cod_allow_guests?:boolean;
    mobile_guest_checkout?:boolean;
    grocery_available?:boolean;
    groups?:Record<string,QuoteGroup>; method_id?:string|null; method_name?:string|null; estimate_label?:string|null;
  };
  quote_id:string; amounts:Amounts;
  subtotal_irr:number;
  discounts:{ merchandise_irr:number; freight_irr:number };
  coupon_status:"applied"|"ineligible"|null;
  promotions:{id:string;title:string;merchandise_irr:number;freight_irr:number}[];
  items: { product_name:string; plan_name:string; fulfillment:Plan["fulfillment"]; duration_days:number|null;
    options:Record<string,string>; sku:string; barcode:string|null; amounts:Amounts; net_irr?:number[]; industry?:ReceiptDetails }[];
};
const maxUnits = store.commerce.max_cart_units;

export async function restoreCart(items:CartItem[]) {
  await restoreItems(items);
  window.location.assign("/cart");
}

export function CartLink() {
  const units = count(useCartState().state?.items || []);
  return <a className="bag-link" href="/cart" aria-label={t("cart") + " " + number(units)}>
    <ShoppingBag size={19} aria-hidden />{!classic && t("cart")}{units > 0 && <strong>{number(units)}</strong>}
  </a>;
}

export function AddCart({plan,slug,customizations,unavailable=false}:{
  plan:Plan;slug:string;customizations?:Record<string,string>;unavailable?:boolean;
}) {
  const [message,set] = useState("");
  const [adding,setAdding] = useState(false);
  const items = useCartState().state?.items;
  const exists = items?.some(i => i.plan_id === plan.id);
  if (plan.grocery) return <GroceryRequestLink planId={plan.id}/>;
  return <div className="cart-actions">
    {(!exists || !plan.unlimited) && <button type="button" className="cart-add" disabled={adding || unavailable} onClick={async()=>{
      setAdding(true);set("");
      try {
        await updateCart(state=>{
          const row = state.items.find(item=>item.plan_id===plan.id);
          if (row && !sameCustomizations(row.customizations,customizations)) {
            throw new Error("برای ثبت گزینه‌های جدید، مدل را از سبد حذف کنید.");
          }
          if (count(state.items)>=maxUnits) throw new Error(t("cartLimit"));
          if ((row?.quantity || 0) >= plan.stock || (row && plan.unlimited)) throw new Error(t("reviewCart"));
          const items = row ? state.items.map(item=>item===row ? {...item,quantity:item.quantity+1} : item)
            : [...state.items,{plan_id:plan.id,quantity:1,slug,name:plan.name,single:!!plan.unlimited,customizations}];
          return {...state,items};
        });
      } catch(error) { set(error instanceof Error ? error.message : t("error")); }
      finally { setAdding(false); }
    }}><ShoppingBag size={18}/>{t("addCart")}</button>}
    {exists && <a href="/cart">{t("added")} ({number(count(items || []))})</a>}
    {message && <p role="alert">{message}</p>}
  </div>;
}

function VariantPicker({row,disabled,choose}:{row:CartItem;disabled:boolean;choose:(plan:Plan)=>void}) {
  const [variants,setVariants] = useState<Plan[]>();
  const [loading,setLoading] = useState(false);
  const [error,setError] = useState(false);
  if (!row.slug) return null;
  return <div className="grid gap-2">
    {!variants && <button className="cart-secondary" type="button" disabled={disabled || loading} onClick={async()=>{
      setLoading(true);setError(false);
      try {setVariants((await api.product(encodeURIComponent(row.slug))).plans);}
      catch {setError(true);}
      finally {setLoading(false);}
    }}>{english ? "Change variant" : "تغییر مدل"}</button>}
    {error && <small role="alert">{t("error")}</small>}
    {variants && <label>{english ? "Available variants" : "مدل‌های موجود"}
      <select value={row.plan_id} disabled={disabled} onChange={event=>{
        const selected = variants.find(plan=>plan.id===event.target.value);
        if (selected) choose(selected);
      }}>
        {variants.map(plan=><option key={plan.id} value={plan.id}
          disabled={plan.id!==row.plan_id && (plan.stock<row.quantity || (!!plan.unlimited && row.quantity>1))}>
          {plan.name} · {Object.values(plan.options || {}).join(" / ") || plan.sku || plan.id}
        </option>)}
      </select>
    </label>}
  </div>;
}

function redirect(result:OrderCreated) {
  const {order,payment} = result;
  const target = payment?.status==="pending" ? safePaymentUrl(payment.payment_url) : null;
  window.location.assign(target || "/orders/" + order.id);
}

const addressFields = [
  ["name","recipient","name",2,100], ["email","email","email",3,254], ["phone","phoneNumber","tel",6,28],
  ["street","street","street-address",3,180], ["city","city","address-level2",2,80],
  ["region","region","address-level1",1,80], ["postal","postal","postal-code",2,24],
] as const;

type Address = Record<string,string>;
type Saved = {id:string;is_default?:boolean;address:Address};
function AddressBook({address,choose,reset}:{address:Address;choose:(a:Address)=>void;reset:Address}) {
  const [book,setBook] = useState<Saved[]>([]);
  const [busy,setBusy] = useState(false);
  const [notice,setNotice] = useState("");
  const [selected,setSelected] = useState("");
  const path = "/account/addresses";
  const applied = useRef(false);
  useEffect(()=>{
    const controller=new AbortController();
    apiFetch<Saved[]>(path,{signal:controller.signal}).then(list=>{
      setBook(list);
      if(!applied.current && list.length){
        const def=list.find(x=>x.is_default)||list[0];
        applied.current=true;
        setSelected(def.id);
        choose(def.address);
      }
    }).catch(()=>{
      if(!controller.signal.aborted) setNotice(t("error"));
    });
    return ()=>controller.abort();
  },[choose]);
  async function update(remove:boolean) {
    if(busy || (remove && (!selected || !confirm(english?"Remove saved address?":"نشانی ذخیره‌شده حذف شود؟")))) return;
    setBusy(true);
    setNotice("");
    try {
      const result = await apiFetch<Saved[]>(remove ? path+"/"+selected : path,
        remove ? {method:"DELETE"} : {method:"POST",body:JSON.stringify(address)});
      setBook(result);
      setSelected(remove?"":result.at(-1)?.id||"");
      setNotice(english?"Address book updated":"دفتر نشانی به‌روز شد");
    } catch(e) {setNotice(t(e instanceof ApiError && e.status===422?"checkAddress":"error"));}
    finally {setBusy(false);}
  }
  return <div className="wide grid gap-2">
    {book.length>0 && <label>{english?"Saved addresses":"نشانی‌های ذخیره‌شده"}
      <select value={selected} disabled={busy} onChange={event=>{
        const key=event.currentTarget.value;
        setSelected(key);setNotice("");
        choose(book.find(item=>item.id===key)?.address||reset);
      }}>
        <option value="">{english?"New address":"نشانی جدید"}</option>
        {book.map(item=><option key={item.id} value={item.id}>{item.address.name} · {item.address.city} · {item.address.street}</option>)}
      </select>
    </label>}
    <div className="flex flex-wrap gap-2">
      <button type="button" className="cart-secondary" disabled={busy} onClick={()=>update(false)}>
        {english?"Save as new address":"ذخیره به‌عنوان نشانی جدید"}
      </button>
      {selected && <button type="button" className="cart-secondary" disabled={busy} onClick={()=>update(true)}>
        {english?"Remove saved address":"حذف نشانی انتخاب‌شده"}
      </button>}
    </div>
    {notice && <small role="status">{notice}</small>}
  </div>;
}

export function Cart({user,groceryRequest,deliveryQuote}:{
  user:(Pick<User,"id"|"email"|"wallet_balance">&{phone?:string|null;phone_verified?:boolean})|null;
  groceryRequest?:GroceryRequest;
  deliveryQuote?:DeliveryQuote;
}) {
  const {state:cart, error:syncFailed} = useCartState();
  const normalItem = cart?.items.find(row=>row.plan_id===deliveryQuote?.plan_id);
  const specialOrder = !!groceryRequest || !!deliveryQuote;
  const rows:CartItem[]|undefined = deliveryQuote ? (cart || syncFailed ? [{...normalItem,plan_id:deliveryQuote.plan_id,
    quantity:deliveryQuote.quantity,slug:normalItem?.slug || "",name:normalItem?.name || "مبلمان",single:true}] : undefined)
    : groceryRequest ? groceryRequest.proposal?.map(row=>({
    plan_id:row.plan_id, quantity:1, slug:row.slug, name:row.plan_name, single:true,
  })) : cart?.items;
  const [quote,setQuote] = useState<Quote>();
  const [error,setError] = useState("");
  const [loading,setLoading] = useState(false);
  const [editing,setEditing] = useState(false);
  const [gateway,choose] = useState<Method>();
  const [couponInput,setCouponInput] = useState("");
  const [coupon,setCoupon] = useState("");
  const [couponError,setCouponError] = useState(false);
  const [customerNote,setCustomerNote] = useState("");
  const campaignEnabled = enabled("promotions") && store.currency !== "USDT";
  const submit = useCheckout();
  const locked = useRef(false);
  const items = rows && cartEntries(rows);
  const [area,setArea] = useState({plans:"",zone:""});
  const [address,setAddress] = useState<Record<string,string>>({email:user?.email || "",phone:user?.phone || "",
    ...(deliveryQuote && {region:deliveryQuote.location.province,city:deliveryQuote.location.city,postal:deliveryQuote.location.postal}),
  });
  const [guestPhoneProof,setGuestPhoneProof] = useState("");
  const [guestOtpSent,setGuestOtpSent] = useState(false);
  const [guestOtpCode,setGuestOtpCode] = useState("");
  const [guestDevCode,setGuestDevCode] = useState<string|null>(null);
  const [guestOtpBusy,setGuestOtpBusy] = useState(false);
  const [guestOtpMsg,setGuestOtpMsg] = useState("");
  const [shippingSel,setShippingSel] = useState<Record<string,{method_id:string;slot_date?:string;slot_id?:string}>>({});
  const plans = JSON.stringify(items?.map(row=>row.plan_id));
  const destination = deliveryQuote?.zone || (area.plans===plans ? area.zone || undefined : undefined);
  const isIranDest = !!destination && destination.startsWith("IR");
  const locationParam = isIranDest && (address.region?.trim() || address.city?.trim() || address.postal?.trim())
    ? {
        province: address.region?.trim() || undefined,
        city: address.city?.trim() || undefined,
        postal: address.postal?.trim() ? toLatinDigits(address.postal.trim()) : undefined,
      }
    : undefined;
  const request = JSON.stringify({
    items,
    grocery_request: groceryRequest?.id,
    delivery_quote: deliveryQuote?.id,
    destination,
    coupon: coupon || undefined,
    location: locationParam,
    shipping_selection: Object.keys(shippingSel).length ? shippingSel : undefined,
  });
  const [priced,setPriced] = useState("");
  const [version,refresh] = useState(0);
  useEffect(()=>{
    let current = true;
    const timer = setTimeout(()=>{
      setError("");
      const basket = JSON.parse(request).items;
      if (basket?.length && count(basket) > maxUnits) { setQuote(undefined); setError(t("cartLimit")); }
      else if (basket?.length) {
        apiFetch<Quote>("/cart/quote",{method:"POST",body:request}).then(q=>{
          if (current) { setQuote(q); setPriced(request); }
        }).catch(e=>{ if(current) {
          if (!groceryRequest) setQuote(undefined);
          setError(specialOrder && e instanceof ApiError ? e.message : e instanceof ApiError && e.status===409
            ? t("unavailableCart") : t("error"));
        } });
      }
    }, locationParam ? 250 : 0);
    return ()=>{current=false;clearTimeout(timer);};
  // eslint-disable-next-line react-hooks/exhaustive-deps
  },[request,version]);
  const active = request===priced ? quote : undefined;
  const delivery = active?.shipping ?? (groceryRequest ? quote?.shipping : undefined);
  const deliveryGroups = Object.values(delivery?.groups || {});
  const groceryDeliveryReady = !groceryRequest || (
    delivery?.grocery_available !== false && !!locationParam?.city && deliveryGroups.length > 0
    && deliveryGroups.every(group=>group.kind==="pickup" || (group.kind==="scheduled" && !!group.slot_id))
  );
  const guest = !user && delivery?.guest;
  const methods = (["rial","cod","crypto","wallet","free"] as const).filter(m=>active?.amounts[m]!==undefined && !(guest && (m==="wallet" || (m==="cod" && !delivery?.cod_allow_guests))));
  const method = methods.find(m=>m===gateway) || methods[0];
  const total = active?.amounts[method];
  const codFee = method === "cod" ? (delivery?.cod_fee || 0) : 0;
  const invalidCoupon = active?.coupon_status === "ineligible";
  const itemDiscount = active?.discounts.merchandise_irr || 0;
  const shippingDiscount = active?.discounts.freight_irr || 0;
  function applyCoupon() {
    const code = couponInput.trim().toUpperCase();
    const valid = /^[A-Z0-9_-]{1,40}$/.test(code);
    setCouponError(!valid);
    if (valid) setCoupon(code);
  }
  function change(index:number,quantity:number) {
    const id = rows?.[index]?.plan_id;
    if (!id) return;
    edit(state=>{
      const items = state.items.map(row=>row.plan_id===id?{...row,quantity}:row).filter(row=>row.quantity);
      if (count(items)>maxUnits && count(items)>=count(state.items)) throw new Error(t("cartLimit"));
      return {...state,items};
    });
  }
  function edit(update:Parameters<typeof updateCart>[0]) {
    if (loading || editing) return;
    setEditing(true);setError("");
    updateCart(update).catch(error=>setError(error instanceof Error ? error.message : t("error")))
      .finally(()=>setEditing(false));
  }
  function replaceVariant(row:CartItem, plan:Plan) {
    edit(state=>{
      const current = state.items.find(item=>item.plan_id===row.plan_id);
      if (!current || row.plan_id===plan.id) return state;
      const present = state.items.find(item=>item.plan_id===plan.id);
      if (present && !sameCustomizations(present.customizations,current.customizations)) throw new Error(t("reviewCart"));
      const quantity = current.quantity + (present?.quantity || 0);
      if (quantity>plan.stock || (plan.unlimited && quantity>1)) throw new Error(t("reviewCart"));
      const replacement = {...current,plan_id:plan.id,name:plan.name,quantity,single:!!plan.unlimited};
      return {...state,items:state.items.filter(item=>item!==present).map(item=>item===current ? replacement : item)};
    });
  }
  function moveBack(row:CartItem) {
    edit(state=>{
      const current = state.saved.find(item=>item.plan_id===row.plan_id);
      if (!current) return state;
      const present = state.items.find(item=>item.plan_id===row.plan_id);
      if (present && !sameCustomizations(present.customizations,current.customizations)) throw new Error(t("reviewCart"));
      const quantity = current.single ? 1 : Math.max(current.quantity,present?.quantity || 0);
      if (count(state.items)-(present?.quantity || 0)+quantity>maxUnits) throw new Error(t("cartLimit"));
      const items = present ? state.items.map(item=>item===present ? {...item,quantity} : item) : [...state.items,{...current,quantity}];
      return {...state,items,saved:state.saved.filter(item=>item!==current)};
    });
  }
  async function purchase() {
    if (locked.current || editing || !active || invalidCoupon || (!user && !guest)
        || total===undefined || !groceryDeliveryReady) return;
    locked.current=true; setLoading(true); setError("");
    const cleanAddr = delivery ? {
      ...address,
      phone: toLatinDigits((address.phone || "").trim()),
      postal: toLatinDigits((address.postal || "").trim()),
      email: (address.email || "").trim() || undefined,
    } : undefined;
    const body = {
      items,
      grocery_request:groceryRequest?.id,
      delivery_quote:deliveryQuote?.id,
      destination,
      coupon: coupon || undefined,
      location: locationParam,
      shipping_selection: Object.keys(shippingSel).length ? shippingSel : undefined,
      quote_id:active.quote_id,
      cart_revision:user && !specialOrder ? cart?.revision ?? undefined : undefined,
      payment_method:method,
      expected_amount:total,
      guest_phone_proof:guest && guestPhoneProof ? guestPhoneProof : undefined,
    };
    try {
      const note = customerNote.trim();
      const fingerprint = note ? Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(note)))) : undefined;
      const result = await submit([user?.id || "guest","cart",body,fingerprint],id=>apiFetch<OrderCreated>(guest?"/cart/guest":"/cart/checkout",{
        method:"POST",headers:{"Idempotency-Key":id},body:JSON.stringify({...body,address:cleanAddr,customer_note:note || undefined}),
      }));
      if (!user) {
        try { await updateCart(state=>state.revision===null && JSON.stringify(state.items)===JSON.stringify(rows)
          ? {...state,items:[]} : state); } catch { /* order already exists */ }
      }
      redirect(result);
    } catch (e) {
      if (groceryRequest && e instanceof ApiError) setError(e.message);
      else if (e instanceof ApiError && e.status===409) { setQuote(undefined); setError(t("priceChanged")); void refreshCart(); }
      else setError(e instanceof ApiError && e.status===422 ? (e.message || t("checkAddress")) : t("error"));
      locked.current=false; setLoading(false);
    }
  }
  return <section className={"commerce " + (classic?"classic-commerce":"")}>
    <h1>{t("cart")}</h1>
    {groceryRequest && <p>خرید خواربار با مقادیر تأییدشده · <a href="/dashboard/grocery">درخواست‌های من</a></p>}
    {deliveryQuote && <p>استعلام ارسال مبلمان · {money(deliveryQuote.fee_irr || 0)} · <a href="/dashboard/delivery-quotes">استعلام‌ها</a></p>}
    {syncFailed && !specialOrder && <p role="alert">{english ? "Cart synchronization is unavailable." : "همگام‌سازی سبد انجام نشد."}
      <button type="button" className="cart-secondary" onClick={()=>void refreshCart()}>{t("refresh")}</button></p>}
    {rows && (!rows.length ? <p>{t("emptyCart")} {user && <a href="/dashboard/orders">{english ? "Your orders" : "سفارش‌های شما"}</a>}</p>
      : <form className="basket-grid" onSubmit={event=>{event.preventDefault();void purchase();}}>
      <div>{rows.map((row,index)=>{
        const item = active?.items[index];
        const picked = groceryRequest?.proposal?.[index];
        const unit = item?.amounts[method];
        const lineTotal = item?.net_irr ? item.net_irr.reduce((sum,value)=>sum+value,0)
          : unit === undefined ? undefined : unit*row.quantity;
        return <article className="cart-row" key={row.plan_id}>
          <div className="cart-between">{row.slug ? <a href={"/products/"+encodeURIComponent(row.slug)+"?plan="+encodeURIComponent(row.plan_id)}>
            <strong>{item?.product_name || row.slug}</strong></a> : <strong>{row.name}</strong>}
            {lineTotal !== undefined && <strong>{money(lineTotal,method==="crypto")}</strong>}</div>
          <p>{item?.plan_name || row.name}{item?.duration_days ? " · "+number(item.duration_days)+" "+t("days") : null}</p>
          {picked && <p>مقدار نهایی <bdi>{picked.quantity}</bdi> {groceryUnit[picked.unit]}</p>}
          {item && !picked && <VariantDetails line={item}/>}
          {item?.industry && <IndustryReceipt details={item.industry}/>}
          {deliveryQuote && <p>تعداد تأییدشده {number(row.quantity)}</p>}
          {!picked && !deliveryQuote && <><div className="cart-between">
            {row.single ? <small>{t("readOnly")}</small> : <label>{t("quantity")}
              {maxUnits > 100 ? <input type="number" inputMode="numeric" min={1} required
                max={Math.max(1, maxUnits - count(rows) + row.quantity)}
                aria-label={t("quantity")+" "+row.name} disabled={loading || editing}
                defaultValue={row.quantity} onChange={event=>{
                  if (event.currentTarget.validity.valid) change(index, event.currentTarget.valueAsNumber);
                }} onBlur={event=>{event.currentTarget.value=String(row.quantity);}}/>
                : <select aria-label={t("quantity")+" "+row.name} disabled={loading || editing} value={row.quantity}
                onChange={event=>change(index,Number(event.target.value))}>
                {row.quantity > maxUnits && <option disabled value={row.quantity}>{number(row.quantity)}</option>}
                {Array.from({length:maxUnits},(_,i)=><option key={i} value={i+1}>{number(i+1)}</option>)}
              </select>}</label>}
            <button type="button" disabled={loading || editing} className="cart-secondary" onClick={()=>change(index,0)}>{t("remove")}</button>
          </div>
          <div className="cart-actions">
            {store.commerce.variants && <VariantPicker row={row} disabled={loading || editing} choose={plan=>replaceVariant(row,plan)}/>}
            <button type="button" className="cart-secondary" disabled={loading || editing}
              onClick={()=>edit(state=>{
                const current = state.items.find(item=>item.plan_id===row.plan_id);
                return current ? moveToSaved(state,current) : state;
              })}>{english ? "Save for later" : "ذخیره برای بعد"}</button>
          </div></>}
        </article>;
      })}
      {delivery && <fieldset className="cart-row address-fields" disabled={loading}>
        <legend>{t("shippingAddress")}</legend>
        <label className="wide">{t("destination")}
          <select required value={destination || ""} disabled={!!deliveryQuote} onChange={event=>setArea({plans,zone:event.target.value})}>
            <option value="">{t("selectArea")}</option>
            {delivery.options.map(o=><option key={o.id} value={o.id}>{o.label}</option>)}
          </select>
        </label>
        {destination && user && !deliveryQuote && <AddressBook key={user.id} address={address} choose={setAddress} reset={{email:user.email||""}}/>}
        {destination && (user || guest) && isIranDest && !english && (
          <IranLocationPicker
            province={address.region || ""}
            city={address.city || ""}
            onProvinceChange={(v)=>setAddress(prev=>({...prev,region:v}))}
            onCityChange={(v)=>setAddress(prev=>({...prev,city:v}))}
            disabled={loading || !!deliveryQuote}
          />
        )}
        {destination && (user || guest) && addressFields.map(([key,label,autocomplete,min,max])=>{
          if (key==="region" && destination.includes("-")) return null;
          if (isIranDest && !english && (key==="region" || key==="city")) return null;
          const emailOptional = key==="email" && ((user && user.phone_verified && !user.email) || (guest && !!guestPhoneProof));
          return <label key={key} className={key==="street"?"wide":""}>{t(label)}{emailOptional ? " (اختیاری)" : ""}
            <input name={key} required={!emailOptional} minLength={min} maxLength={max} autoComplete={"shipping "+autocomplete}
              type={key==="email"?"email":key==="phone"?"tel":"text"} dir="auto"
              readOnly={!!deliveryQuote && ["region","city","postal"].includes(key)}
              value={address[key] || ""} onChange={e=>{
                const val = e.target.value;
                setAddress({...address,[key]:val});
                if (key==="phone" && guestPhoneProof) { setGuestPhoneProof(""); setGuestOtpSent(false); setGuestOtpCode(""); setGuestOtpMsg(""); }
              }}/>
          </label>;
        })}
        {destination && guest && delivery.mobile_guest_checkout && isIranDest && !english && (
          <div className="wide grid gap-2 rounded-lg border border-black/15 p-2.5">
            <small>تأیید شماره موبایل مهمان (در صورت تأیید، وارد کردن ایمیل اختیاری است)</small>
            <div className="flex flex-wrap items-center gap-2">
              <button type="button" className="cart-secondary" disabled={guestOtpBusy || !(address.phone || "").trim()} onClick={async()=>{
                setGuestOtpBusy(true); setGuestOtpMsg("");
                try {
                  const res = await apiFetch<{phone:string;dev_code?:string|null}>("/auth/mobile/request",{
                    method:"POST",body:JSON.stringify({phone:toLatinDigits((address.phone||"").trim()),purpose:"guest_verify"}),
                  });
                  setAddress(prev=>({...prev,phone:res.phone}));
                  setGuestOtpSent(true); setGuestDevCode(res.dev_code||null);
                  setGuestOtpMsg("کد تأیید پیامک شد.");
                } catch(e) { setGuestOtpMsg(e instanceof Error ? e.message : t("error")); }
                finally { setGuestOtpBusy(false); }
              }}>{guestOtpSent ? "ارسال مجدد کد تأیید" : "ارسال کد تأیید موبایل"}</button>
              {guestOtpSent && !guestPhoneProof && <>
                <input type="text" inputMode="numeric" dir="ltr" maxLength={8} placeholder="کد تأیید"
                  value={guestOtpCode} onChange={e=>setGuestOtpCode(e.target.value)}/>
                <button type="button" className="cart-secondary" disabled={guestOtpBusy || guestOtpCode.trim().length<4} onClick={async()=>{
                  setGuestOtpBusy(true); setGuestOtpMsg("");
                  try {
                    const res = await apiFetch<{guest_phone_proof:string;phone:string}>("/cart/guest/otp/verify",{
                      method:"POST",body:JSON.stringify({phone:toLatinDigits((address.phone||"").trim()),code:toLatinDigits(guestOtpCode.trim())}),
                    });
                    setGuestPhoneProof(res.guest_phone_proof);
                    setGuestOtpMsg("شماره موبایل تأیید شد؛ ایمیل دیگر الزامی نیست.");
                  } catch(e) { setGuestOtpMsg(e instanceof Error ? e.message : t("error")); }
                  finally { setGuestOtpBusy(false); }
                }}>تأیید کد</button>
              </>}
            </div>
            {guestDevCode && !guestPhoneProof && <small dir="ltr">کد آزمایشی: {guestDevCode}</small>}
            {guestOtpMsg && <small role="status">{guestOtpMsg}</small>}
          </div>
        )}
        {destination && (user || guest) && isIranDest && !english && <>
          <label>پلاک<input name="building_number" maxLength={24} dir="auto"
            value={address.building_number || ""} onChange={e=>setAddress({...address,building_number:e.target.value})}/></label>
          <label>واحد<input name="unit" maxLength={24} dir="auto"
            value={address.unit || ""} onChange={e=>setAddress({...address,unit:e.target.value})}/></label>
          <label className="wide">توضیحات تحویل (اختیاری)<input name="delivery_instructions" maxLength={400}
            value={address.delivery_instructions || ""} onChange={e=>setAddress({...address,delivery_instructions:e.target.value})}/></label>
        </>}
        {delivery.groups && Object.keys(delivery.groups).length > 0 && (
          <div className="wide grid gap-3">
            {Object.entries(delivery.groups).map(([grpKey, grp]) => grp.eligible_methods.length > 0 && (
              <div key={grpKey} className="grid gap-2">
                <strong>{english ? "Shipping method" : "روش ارسال"}</strong>
                {grp.eligible_methods.map(m => {
                  const selected = grp.method_id === m.id;
                  return (
                    <div key={m.id} className="grid gap-1.5 rounded-lg border border-black/15 p-2.5">
                      <label className="cart-between cursor-pointer">
                        <span>
                          <input type="radio" name={`ship-${grpKey}`} checked={selected}
                            onChange={()=>setShippingSel(old=>({...old,[grpKey]:{method_id:m.id}}))}/>
                          {" "}<strong>{m.name}</strong>
                          {m.estimate_label && <small> · {m.estimate_label}</small>}
                        </span>
                        <strong>{m.is_free ? (english ? "Free" : "رایگان") : money(m.fee_irr)}</strong>
                      </label>
                      {m.pickup_address && selected && (
                        <small>{m.pickup_address}{m.pickup_hours ? ` · ${m.pickup_hours}` : ""}</small>
                      )}
                      {m.kind === "scheduled" && selected && m.available_slots && m.available_slots.length > 0 && (
                        <select aria-label={english ? "Delivery date and time" : "روز و بازهٔ زمانی تحویل"}
                          value={grp.slot_date && grp.slot_id ? `${grp.slot_date}|${grp.slot_id}` : ""}
                          onChange={e=>{
                            const [slot_date, slot_id] = e.target.value.split("|");
                            setShippingSel(old=>({...old,[grpKey]:{method_id:m.id,slot_date,slot_id}}));
                          }}>
                          <option value="">انتخاب روز و بازه زمانی تحویل</option>
                          {m.available_slots.map(s=>(
                            <option key={`${s.date}|${s.slot_id}`} value={`${s.date}|${s.slot_id}`} disabled={!s.available}>
                              {s.label}{s.surcharge_irr > 0 ? ` (+${money(s.surcharge_irr)})` : ""}{!s.available ? " (تکمیل)" : ""}
                            </option>
                          ))}
                        </select>
                      )}
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
        )}
        {guest && <small className="wide">{t("guestInfo")}</small>}
      </fieldset>}
      </div>
      <aside className="cart-summary" aria-live="polite">
        {delivery && <small>{delivery.return_days ? t("windowDays")+" · "+number(delivery.return_days) : t("noReturns")}</small>}
        {delivery && !destination && <p>{t("selectArea")}</p>}
        {campaignEnabled && <div className="grid gap-2">
          <label>{english ? "Discount code" : "کد تخفیف"}
            <input autoComplete="off" dir="ltr" value={couponInput} disabled={loading} maxLength={40}
              onChange={event=>{setCouponInput(event.target.value);setCouponError(false);}}
              onKeyDown={event=>{if(event.key==="Enter"){event.preventDefault();applyCoupon();}}}/>
          </label>
          <div className="flex flex-wrap gap-2">
            <button type="button" className="cart-secondary" disabled={loading} onClick={applyCoupon}>
              {english ? "Apply code" : "اعمال کد"}
            </button>
            {coupon && <button type="button" className="cart-secondary" disabled={loading} onClick={()=>{
              setCoupon("");setCouponInput("");setCouponError(false);
            }}>{english ? "Remove code" : "حذف کد"}</button>}
          </div>
          {(couponError || invalidCoupon) && <small role="alert">
            {english ? "This code is unavailable for this cart." : "کد تخفیف برای این سبد معتبر نیست."}
          </small>}
          {active?.promotions.map(promotion=><small key={promotion.id}>{promotion.title}</small>)}
        </div>}
        {total !== undefined && <><label>{t("payment")}<select disabled={loading} value={method} onChange={event=>choose(event.target.value as Method)}>
          {methods.map(m=><option key={m} value={m}>{t(m)}</option>)}</select></label>
          {(user || guest) && <label>{english ? "Order note (optional)" : "یادداشت سفارش (اختیاری)"}
            <textarea rows={2} maxLength={400} value={customerNote} disabled={loading}
              onChange={event=>setCustomerNote(event.target.value)}/></label>}
          {method==="wallet" && user && <p>{t("balance")} {money(user.wallet_balance)}</p>}
          {user && store.commerce.retention && store.providers.includes("wallet") &&
            <a href="/dashboard/rewards">{english ? "Rewards and store credit" : "پاداش‌ها و اعتبار فروشگاه"}</a>}
          <div className="cart-between">{t("subtotal")}<span>{method==="crypto"
            ? money(total-(delivery?.fees[method] || 0)-(delivery?.taxes[method] || 0),true)
            : money(active?.subtotal_irr || total)}</span></div>
          {itemDiscount > 0 && <div className="cart-between">{english ? "Item discounts" : "تخفیف کالا"}
            <bdi>−{money(itemDiscount)}</bdi></div>}
          {delivery && <>
            <div className="cart-between">{t("shipping")}<span>{money(delivery.fees[method]!+shippingDiscount,method==="crypto")}</span></div>
            {shippingDiscount > 0 && <div className="cart-between">{english ? "Shipping discount" : "تخفیف ارسال"}
              <bdi>−{money(shippingDiscount)}</bdi></div>}
            <div className="cart-between">{t("tax")} ({(delivery.tax_bps || 0)/100}%)<span>{money(delivery.taxes[method]!,method==="crypto")}</span></div>
            {codFee > 0 && <div className="cart-between">کارمزد پرداخت در محل<span>{money(codFee)}</span></div>}
          </>}
          <div className="cart-between"><strong>{t("total")}</strong><strong>{money(total,method==="crypto")}</strong></div>
          {enabled("renewals") && active?.items.some(i=>i.fulfillment==="account") && <small>{t("oneTime")}</small>}
          {groceryRequest && !groceryDeliveryReady && <small>{delivery?.grocery_available === false
            ? "موجودی آماده‌شده برای تاریخ تحویل در دسترس نیست"
            : "نشانی و بازهٔ تحویل یا دریافت حضوری را انتخاب کنید"}</small>}
          {(user || guest) && <button type="submit" disabled={loading || editing || invalidCoupon || !groceryDeliveryReady
            || (method==="wallet" && total>(user?.wallet_balance || 0))}>
            {loading?"…":groceryRequest?"تأیید مبلغ نهایی و ثبت سفارش":t(guest?"guestBuy":"checkout")}</button>}
          {!user && <a className={guest?"":"cart-buy"} href="/login?next=/cart">{t("signIn")}</a>}
        </>}
        {error && <><p role="alert">{error}</p><button type="button" onClick={()=>refresh(v=>v+1)}>{t("refresh")}</button></>}
        {!active && !error && <p role="status">…</p>}
      </aside>
    </form>)}
    {!rows?.length && error && <p role="alert">{error}</p>}
    {!specialOrder && !!cart?.saved.length && <section className="cart-row" aria-label={english ? "Saved for later" : "ذخیره برای بعد"}>
      <h2>{english ? "Saved for later" : "ذخیره برای بعد"}</h2>
      <ul>{cart.saved.map(row=><li className="cart-between" key={row.plan_id}>
        {row.slug ? <a href={"/products/"+encodeURIComponent(row.slug)+"?plan="+encodeURIComponent(row.plan_id)}>{row.name}</a> : <span>{row.name}</span>}
        <div className="cart-actions">
          <button type="button" className="cart-secondary" disabled={loading || editing || !row.slug}
            onClick={()=>moveBack(row)}>{english ? "Move to cart" : "انتقال به سبد"}</button>
          <button type="button" className="cart-secondary" disabled={loading || editing}
            onClick={()=>edit(state=>({...state,saved:state.saved.filter(item=>item.plan_id!==row.plan_id)}))}>{t("remove")}</button>
        </div>
      </li>)}</ul>
    </section>}
    <a className="cart-back" href="/products">{t("browse")}</a>
  </section>;
}

function Delivery({line,path}:{line:OrderLine;path:string}) {
  const [data,set] = useState<Record<string,string>>();
  const [error,fail] = useState(false);
  if (line.status!=="delivered") return null;
  if (line.expires_at && Date.parse(line.expires_at)<=Date.now()) return <p>{t("expired")}</p>;
  if (line.course_id) return <a className="cart-buy" href={"/dashboard/courses/"+line.course_id}>
    {english ? "Open course" : "ورود به دوره"}
  </a>;
  if (line.fulfillment==="download") return <DownloadActions path={path} legacyDirect={!industryEnabled("digital")}/>;
  const load = async (action:string) => {
    fail(false);
    try { set(await apiFetch<Record<string,string>>(path+"/"+action)); } catch { fail(true); }
  };
  return <div className="cart-actions">
    <button onClick={()=>data?set(undefined):load("access")}>{data?t("hideAccess"):t("show")}</button>
    {line.fulfillment==="account" && enabled("otp") && <button onClick={()=>load("otp")}>{t("otp")}</button>}
    {data && <div>{Object.entries({email:t("email"),password:t("password"),notes:"",code:t("code"),
      license_key:data.kind==="gift_code" ? (english ? "Gift code" : "کد هدیه") : t("license")})
      .map(([k,label])=>data[k] && <p key={k}>{label} <bdi>{data[k]}</bdi></p>)}</div>}
    {error && <p role="alert">{t("unavailable")}</p>}
  </div>;
}

function ShippingDetails({order}:{order:Pick<Order,"shipment"|"currency"|"lines">}) {
  if (!order.shipment) return null;
  const {address:a} = order.shipment;
  const total = (key:"tax"|"freight") => money(order.lines.reduce((sum,l)=>sum+l[key],0),order.currency==="USDT");
  const isIran = (a.country || "").toUpperCase() === "IR";
  const shipmentExt = order.shipment as unknown as {shipping_method_name?:string|null;cod_fee_irr?:number};
  const addrExt = a as Record<string, string | undefined>;
  return <div className="shipping-details">
    <strong>{t("shippingAddress")}</strong>
    <p dir="auto">{a.name}</p>
    <p dir="auto">{isIran && !english ? formatIranAddress(addrExt) : `${a.street}, ${a.city}, ${a.region} ${a.postal}, ${a.country}`}</p>
    {addrExt.delivery_instructions && <p><small>{addrExt.delivery_instructions}</small></p>}
    <p><bdi>{a.phone}</bdi></p>{a.email && <p><bdi>{a.email}</bdi></p>}
    {shipmentExt.shipping_method_name && <p>{english ? "Method" : "روش ارسال"} · {shipmentExt.shipping_method_name}</p>}
    <p>{t("shipping")} · {total("freight")}</p><p>{t("tax")} · {total("tax")}</p>
    {!!shipmentExt.cod_fee_irr && <p>کارمزد پرداخت در محل · {money(shipmentExt.cod_fee_irr)}</p>}
    {!english && <p><a href="/track">پیگیری مرسوله</a></p>}
  </div>;
}

function ShipmentActions({order,line,admin=false}:{order:Pick<Order,"id"|"shipment">;line:OrderLine;admin?:boolean}) {
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState(false);
  if (!order.shipment) return null;
  const days = order.shipment.return_days;
  const eligible = line.status==="delivered" && line.delivered_at && days>0 &&
    Date.now() < Date.parse(line.delivered_at) + days*86400000;
  const show = admin ? ["processing","shipped","return_requested","return_approved"].includes(line.status) : eligible;
  const path = "/orders/"+order.id+"/lines/"+line.id;
  return <>
    {line.carrier && <p>{line.carrier} · {t("tracking")} <bdi>{line.tracking}</bdi></p>}
    {line.shipped_at && <small>{t("shipped")} · {date(line.shipped_at)}</small>}
    {line.delivered_at && <small>{t("delivered")} · {date(line.delivered_at)}</small>}
    {line.return_reason && <p>{t("requestReturn")} · {line.return_reason}</p>}
    {line.return_reply && <p dir="auto">{line.return_reply}</p>}
    {line.returned_at && <small>{t("returned")} · {date(line.returned_at)} {admin && line.restocked && t("restock")}</small>}
    {line.replacement && <p>{line.replacement.product} · {line.replacement.name} · <bdi>{line.replacement.sku}</bdi>
      <br/>{line.replacement.carrier} · {t("tracking")} <bdi>{line.replacement.tracking}</bdi>
      <br/>{date(line.replacement.shipped_at)}</p>}
    {show && <form className="shipment-action" onSubmit={async event=>{
      event.preventDefault();
      if (busy) return;
      const fields = new FormData(event.currentTarget);
      const action = ((event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement)?.value;
      const payload = admin ? {action,carrier:fields.get("carrier"),tracking:fields.get("tracking"),
        reply:fields.get("reply"),restock:fields.has("restock")} : {reason:fields.get("reason")};
      setBusy(true);setError(false);
      try {
        await apiFetch(admin?"/admin"+path+"/shipping":path+"/return",{method:"POST",body:JSON.stringify(payload)});
        window.location.reload();
      } catch {setError(true);setBusy(false);}
    }}>
      {!admin ? <>
        <small>{t("windowDays")} · {number(days)}</small>
        <label>{t("reason")}<input name="reason" required minLength={3} maxLength={400}/></label>
        <button disabled={busy}>{t("requestReturn")}</button>
      </> : line.status==="processing" ? <>
        <label>{t("carrier")}<input required name="carrier" maxLength={80}/></label>
        <label>{t("tracking")}<input required name="tracking" maxLength={100}/></label>
        <button disabled={busy} value="ship">{t("ship")}</button>
      </> : line.status==="shipped" ? <button disabled={busy} value="deliver">{t("deliveredAction")}</button>
      : line.status==="return_requested" ? <>
        <label>{t("instructions")}<input required name="reply" minLength={3} maxLength={400}/></label>
        <button disabled={busy} value="approve">{t("approveReturn")}</button>
        <button disabled={busy} value="decline">{t("declineReturn")}</button>
      </> : <>
        <label><input type="checkbox" name="restock"/> {t("restock")}</label>
        <button disabled={busy} value="receive">{t("receive")}</button>
      </>}
      {error && <p role="alert">{t("error")}</p>}
    </form>}
  </>;
}

export function VariantDetails({line}:{line:Pick<OrderLine,"sku"|"options"|"barcode">}) {
  const details = [line.sku, line.barcode, ...Object.entries(line.options ?? {}).map(([axis,value])=>axis+" · "+value)].filter(Boolean);
  if (!details.length) return null;
  return <small className="flex flex-wrap gap-x-3 gap-y-1">
    {details.map((detail,index)=><bdi key={index}>{detail}</bdi>)}
  </small>;
}

export function CartReceipt({order,industryDetails}:{order:Order;industryDetails?:Record<string,ReceiptDetails>}) {
  const submit = useCheckout();
  const [busy,set] = useState(false);
  const [error,fail] = useState(false);
  const path = "/orders/"+order.id;
  const pending = order.status==="pending_payment";
  const payment = order.payments.find(p=>p.status==="pending" && p.payment_url);
  const expired = pending && !!order.payment_deadline && Date.parse(order.payment_deadline)<=Date.now();
  const gross = order.lines.reduce((a,l)=>a+l.amount,0);
  const refunded = order.lines.reduce((sum,line)=>sum+(line.refunded_at ? (line.refunded_amount ||
    (line.campaign_discount_irr ? 0 : line.amount)) : 0),0);
  const sum = (n:number)=>money(n,order.currency==="USDT");
  useEffect(()=>{
    if (!pending || expired) return;
    const timer=setTimeout(()=>window.location.reload(),15000);
    return ()=>clearTimeout(timer);
  },[pending,expired]);
  async function act(retry:boolean) {
    set(true);
    try {
      if (retry) redirect(await submit(["retry",order.id,order.payments.length],id=>apiFetch<OrderCreated>(path+"/retry",{
        method:"POST",headers:{"Idempotency-Key":id},
      })));
      else { await apiFetch(path+"/cancel",{method:"POST"}); window.location.reload(); }
    } catch { set(false); fail(true); }
  }
  return <section className={"commerce " + (classic?"classic-commerce":"")}>
    <h1>{statusText(expired?"expired":order.status)}</h1>
    <p>{t("number")} <bdi>{order.id}</bdi></p>
    <div className="basket-grid"><div>
      {order.lines.map(line=><article key={line.id} className="cart-row">
        <div className="cart-between"><strong>{line.product_name}</strong><strong>{sum(line.amount)}</strong></div>
        <p>{line.plan_name} · {statusText(expired?"expired":line.status)}</p><small dir="ltr">{line.id}</small>
        <VariantDetails line={line}/>
        {industryDetails?.[line.id] && <IndustryReceipt details={industryDetails[line.id]}/>}
        {line.expires_at && <p>{t("expires")} {date(line.expires_at)}</p>}
        {line.fulfillment==="physical" ? <ShipmentActions line={line} order={order}/> :
          <Delivery line={line} path={path+"/lines/"+line.id}/>}
      </article>)}
    </div><aside className="cart-summary">
      <ShippingDetails order={order}/>
      {order.customer_note && <p>{english ? "Order note" : "یادداشت سفارش"} · <bdi>{order.customer_note}</bdi></p>}
      {!!order.discount_irr && <p>{english ? "Item discounts" : "تخفیف کالا"} · {money(order.discount_irr)}</p>}
      <strong>{t("gross")} · {sum(gross)}</strong>
      {refunded>0 && <><p>{t("refunded")} · {sum(refunded)}</p><strong>{t("net")} · {sum(gross-refunded)}</strong></>}
      {order.paid_at && <a href={"/api"+path+"/invoice"}>{t("invoice")}</a>}
      {pending && !expired && <>
        {order.payment_deadline && <p>{t("paymentDue")} {date(order.payment_deadline)}</p>}
        {payment && <a className="cart-buy" href={payment.payment_url!}>{t("pay")}</a>}
        {!payment && order.payments.every(p=>p.status==="failed") && order.payments.length<5 &&
          <><p>{t("paymentFailed")}</p><button disabled={busy} onClick={()=>act(true)}>{t("retry")}</button></>}
        {order.payment_method === "rial" && order.payments.at(-1) && !english && (
          <button type="button" className="cart-secondary" disabled={busy} onClick={async()=>{
            set(true);
            try { await apiFetch(`/payments/${order.payments.at(-1)!.id}/check`, {method:"POST"}); window.location.reload(); }
            catch { fail(true); set(false); }
          }}>بررسی وضعیت پرداخت</button>
        )}
        <button disabled={busy} onClick={()=>act(false)} className="cart-secondary">{t("cancel")}</button>
      </>}
      {error && <p role="alert">{t("error")}</p>}
      {!order.shipment?.guest && <a href="/dashboard/orders">{t("orders")}</a>}
    </aside></div>
  </section>;
}

export function Refunds({order,canRefund=true}:{order:Pick<Order,"id"|"lines"|"shipment"|"payment_method"|"currency">;canRefund?:boolean}) {
  const [busy,set] = useState(false);
  const [error,fail] = useState(false);
  const [detail,setDetail] = useState<Record<string,ReceiptDetails>>();
  const [detailError,setDetailError] = useState(false);
  const local = order.payment_method==="wallet";
  return <details className="refund-list" onToggle={event=>{
    if (event.currentTarget.open && physicalModules.length && !detail && order.lines.some(line=>line.fulfillment==="physical")) {
      apiFetch<Record<string,ReceiptDetails>>("/admin/orders/"+order.id+"/industry-details")
        .then(rows=>{setDetail(rows);setDetailError(false);}).catch(()=>setDetailError(true));
    }
  }}><summary>{t("delivery")} · {number(order.lines.length)}</summary>
    <ShippingDetails order={order}/>
    {detailError && <p role="alert">جزئیات تخصصی دریافت نشد.</p>}
    {order.lines.map((line,i)=><div key={line.id}>
      <strong>{number(i+1)}. {line.product_name} · {line.plan_name} · {money(line.amount,order.currency==="USDT")}</strong>
      <p>{statusText(line.status)}</p><VariantDetails line={line}/><small dir="ltr">{line.id}</small>
      {detail?.[line.id] && <IndustryReceipt details={detail[line.id]}/>}
      {line.fulfillment==="physical" && <ShipmentActions line={line} order={order} admin/>}
      {canRefund && (line.fulfillment==="physical" ? ["processing","returned"].includes(line.status) : line.status==="delivered") && <form onSubmit={async event=>{
        event.preventDefault();
        const fields = new FormData(event.currentTarget);
        set(true);fail(false);
        try {
          const refundShipping = line.fulfillment === "physical" && line.status === "returned"
            ? fields.get("refund_shipping") !== "false"
            : true;
          await apiFetch("/admin/orders/"+order.id+"/lines/"+line.id+"/refund",{
            method:"POST",body:JSON.stringify({reason:fields.get("reason"),reference:fields.get("reference"),refund_shipping:refundShipping}),
          });
          window.location.reload();
        } catch {fail(true);set(false);}
      }}>
        <label>{t("reason")}<input name="reason" required minLength={3} maxLength={250}/></label>
        {!local && <label>{t("external")}<input required name="reference" minLength={3} maxLength={125}/></label>}
        {line.fulfillment==="physical" && line.status==="returned" && (
          <label>{english?"Refund scope":"دامنه بازپرداخت"}
            <select name="refund_shipping" defaultValue="true">
              <option value="true">{english?"Merchandise + shipping share":"کالا به‌همراه سهم هزینه ارسال"}</option>
              <option value="false">{english?"Merchandise only (exclude shipping)":"فقط بهای کالا (بدون هزینه ارسال)"}</option>
            </select>
          </label>
        )}
        <label><input type="checkbox" required/> {t(line.fulfillment==="physical"?"confirmPhysical":"confirm")}</label>
        <button disabled={busy}>{t(local?"walletRefund":"record")}</button>
      </form>}
    </div>)}
    {error && <p role="alert">{t("error")}</p>}
  </details>;
}
