"use client";

import { useState } from "react";
import { BadgeCheck, MapPin, Search } from "lucide-react";
import { statusText } from "@/lib/messages";
import { Dialog, Empty, Field, Loading, Pager } from "./MerchantUI";
import { Confirm, showDate, useChange, usePeople, type Confirmation, type PeopleProps } from "./PeopleUI";

type Customer = {
  id:string; email:string|null; name:string|null; phone:string|null; telegram:string|null;
  active:boolean; guest:boolean; tags:string[]; created_at:string; email_verified:boolean; phone_verified:boolean;
};
type Row = Customer & {purchases:number; ltv:number|string};
type Address = Record<string,string>;
type Detail = Customer & {
  can_save:boolean; more:boolean; more_notes:boolean;
  addresses:{id:string;address:Address}[];
  notes:{id:string;name:string|null;created_at:string;body:string}[];
  orders:{id:string;product:string|null;created_at:string;status:string;currency:string;amount:number|string;address:Address|null}[];
};
const root = "/admin/customers";
const segments = {
  all:"همه مشتریان", registered:"دارای حساب", guest:"خرید مهمان", repeat:"خریدار تکراری",
  new:"یک خرید", no_order:"بدون خرید", inactive:"حساب معلق", verified:"تماس تأییدشده",
};
const formFields = [
  ["name","نام گیرنده",2,100],["phone","تلفن",6,24],["email","ایمیل",3,254],
  ["region","استان",1,80],["city","شهر",2,80],["postal","کد پستی",2,20],["street","نشانی کامل",3,180],
] as const;
const rial = (amount:number|string)=>BigInt(amount).toLocaleString("fa-IR")+" ریال";
const display = (row:Customer)=>row.guest?"مشتری مهمان":row.name||row.email||row.phone||row.telegram||"بدون نام";
const state = (row:Customer)=>row.guest?"مهمان":row.active?"فعال":"معلق";
const verification = (yes:boolean)=>yes ? <small className="inline-flex items-center gap-1"><BadgeCheck aria-hidden size={16}/> تأییدشده</small> : <small>تأیید نشده</small>;

function ShippingAddress({address:a}:{address:Address}) {
  return <div className="min-w-0 break-words leading-7">
    <strong><bdi>{a.name}</bdi></strong> · <bdi>{a.phone}</bdi> · <bdi>{a.email}</bdi>
    <p>{[a.region,a.city,a.street,a.postal].join("، ")}</p>
  </div>;
}

function Profile({id,permissions,onClose}:{id:string;permissions:string[];onClose:()=>void}) {
  const path=root+"/"+id;
  const [page,setPage]=useState(1);
  const [notes,setNotes]=useState(1);
  const [version,refresh]=useState(0);
  const [confirm,ask]=useState<Confirmation>();
  const [tab,select]=useState<"info"|"orders"|"address"|"notes">("info");
  const [notice,setNotice]=useState("");
  const {data:user,failure}=usePeople<Detail>(path+"?page="+page+"&notes_page="+notes,version);
  const {change,busy,problem,clear}=useChange(()=>{refresh(v=>v+1);setNotice("تغییرات ثبت شد")});
  return <Dialog title="پرونده مشتری" onClose={()=>{if(!busy)onClose()}}>
    {failure || (!user ? <Loading/> : <div className="grid min-w-0 gap-4 pt-3 [overflow-wrap:anywhere]">
      <div className="m-between">
        <h3><bdi>{display(user)}</bdi> · {state(user)}</h3>
        <small>عضویت {showDate(user.created_at)}</small>
      </div>
      <div className="m-row">{([["info","مشخصات"],["orders","سفارش‌ها"],["notes","یادداشت"],["address","نشانی‌ها"]] as const)
        .filter(([key])=>key!=="address" || user.can_save)
        .map(([key,title])=><button key={key} className={tab===key?"m-primary":""} aria-pressed={tab===key}
          onClick={()=>{select(key);clear();setNotice("")}}>{title}</button>)}
      </div>
      {tab==="info" && <>
        <div className="grid gap-2 leading-7">
          <div>شناسه · <bdi>{user.id}</bdi></div>
          {user.email && <div className="m-row">ایمیل <bdi>{user.email}</bdi>{verification(user.email_verified)}</div>}
          {user.phone && <div className="m-row">تلفن <bdi>{user.phone}</bdi>{verification(user.phone_verified)}</div>}
          {user.telegram && <div>تلگرام · <bdi dir="ltr">@{user.telegram}</bdi></div>}
          {user.guest && <p>اطلاعات گیرنده در سفارش ثبت شده است. این خرید به حساب دیگری متصل نمی‌شود.</p>}
        </div>
        <form className="grid gap-3" onSubmit={async e=>{
          e.preventDefault();
          const tags=String(new FormData(e.currentTarget).get("tags")||"").split(/[،,]/).map(s=>s.trim()).filter(Boolean);
          setNotice("");
          await change("PATCH",path,{tags});
        }}>
          <Field label="برچسب‌ها با ویرگول"><input name="tags" maxLength={1160} defaultValue={user.tags.join("، ")} placeholder="وفادار، خرید عمده"/></Field>
          <div className="m-row">
            <button disabled={busy} className="m-primary">ثبت برچسب‌ها</button>
            {!user.guest && permissions.includes("customer_status") && <button type="button" disabled={busy} onClick={()=>{
              clear();setNotice("");
              ask({title:user.active?"تعلیق مشتری":"بازیابی حساب",detail:user.active?
                "دسترسی این مشتری به حساب بسته می‌شود. سوابق خرید او محفوظ می‌ماند. ادامه می‌دهید؟":
                "دسترسی به حساب و خریدهای قبلی برقرار شود؟",
                run:()=>change("PATCH","/admin/users/"+id+"/status",{is_active:!user.active})});
            }}>{user.active?"تعلیق حساب":"بازیابی حساب"}</button>}
          </div>
        </form>
      </>}
      {tab==="notes" && <>
        <form className="grid gap-3" onSubmit={async e=>{
          e.preventDefault();
          const note=String(new FormData(e.currentTarget).get("note")||"").trim();
          setNotice("");
          if(await change("PATCH",path,{note})) setNotes(1);
        }}>
          <Field label="یادداشت داخلی"><textarea required name="note" maxLength={1000} rows={3}/></Field>
          <small>فقط همکاران دارای دسترسی به پرونده‌ها می‌بینند. رمز و اطلاعات کارت را وارد نکنید.</small>
          <button className="m-primary" disabled={busy}>ثبت یادداشت</button>
        </form>
        {!user.notes.length && <Empty>یادداشتی ثبت نشده است</Empty>}
        {user.notes.map(n=><article key={n.id} className="m-card">
          <small>{n.name || "همکار"} · {showDate(n.created_at)}</small><p className="whitespace-pre-wrap">{n.body}</p>
        </article>)}
        {(notes>1 || user.more_notes) && <Pager page={notes} more={user.more_notes} onChange={setNotes}/>}
      </>}
      {tab==="orders" && <>
        {!user.orders.length && <Empty>سفارشی وجود ندارد</Empty>}
        {user.orders.map(o=><article key={o.id} className="m-card grid gap-2">
          <div className="m-between"><strong>{o.product || "سبد خرید"}</strong>
            <span>{o.currency==="IRR"?rial(o.amount):o.amount+" "+o.currency}</span>
          </div>
          <small>{showDate(o.created_at)} · {statusText(o.status)}</small>
          <bdi>{o.id}</bdi>
          {o.address && <ShippingAddress address={o.address}/>}
          {permissions.includes("orders") && <a className="underline" href={"/admin?section=orders&q="+encodeURIComponent(o.id)}>مدیریت سفارش</a>}
        </article>)}
        {(page>1 || user.more) && <Pager page={page} more={user.more} onChange={setPage}/>}
      </>}
      {tab==="address" && <>
        {user.addresses.map(a=><article className="m-card grid gap-2" key={a.id}>
          <ShippingAddress address={a.address}/>
          <button disabled={busy} onClick={()=>{clear();ask({title:"حذف نشانی",detail:"نشانی ذخیره‌شده حذف شود؟ نشانی سفارش‌های قبلی تغییری نمی‌کند.",
            run:()=>change("DELETE",path+"/addresses/"+a.id)})}}>حذف نشانی</button>
        </article>)}
        {!user.addresses.length && <Empty>نشانی ذخیره‌شده‌ای وجود ندارد</Empty>}
        <form className="grid gap-3" onSubmit={async e=>{
          e.preventDefault();setNotice("");
          await change("POST",path+"/addresses",Object.fromEntries(new FormData(e.currentTarget)));
        }}>
          <div className="m-grid">
            {formFields.map(([key,label,min,max])=><Field key={key} label={label}>
              <input dir="auto" required name={key} minLength={min} maxLength={max} autoComplete="off"
                type={key==="email"?"email":key==="phone"?"tel":"text"}
                defaultValue={key==="name"?user.name||"":key==="email"?user.email||"":key==="phone"?user.phone||"":""}/>
            </Field>)}
          </div>
          <button disabled={busy} className="m-primary"><MapPin aria-hidden size={16}/>ذخیره نشانی</button>
        </form>
      </>}
      {notice && <p role="status">{notice}</p>}
      {confirm ? <Confirm close={()=>{ask(undefined);clear()}} action={confirm} problem={problem} busy={busy}/> : problem}
    </div>)}
  </Dialog>;
}

export function Customers({query,permissions}:PeopleProps) {
  const [filters,setFilters]=useState({q:query,tag:"",segment:"all"});
  const [page,setPage]=useState(1);
  const [version,refresh]=useState(0);
  const [profile,setProfile]=useState("");
  const {data,failure}=usePeople<{items:Row[];more:boolean}>(root+"?"+new URLSearchParams({...filters,page:String(page)}),version);
  return <section className="m-card grid min-w-0 gap-4">
    <form className="m-row" onSubmit={e=>{
      e.preventDefault();
      const f=new FormData(e.currentTarget);
      setFilters({q:String(f.get("q")||""),tag:String(f.get("tag")||""),segment:String(f.get("segment"))});
      setPage(1);
    }}>
      <Field label="نام، تماس یا شناسه سفارش"><input name="q" dir="auto" type="search" defaultValue={filters.q} maxLength={120}/></Field>
      <Field label="گروه مشتری"><select name="segment" defaultValue={filters.segment}>
        {Object.entries(segments).map(([k,label])=><option key={k} value={k}>{label}</option>)}
      </select></Field>
      <Field label="برچسب"><input name="tag" defaultValue={filters.tag} maxLength={36}/></Field>
      <button className="m-primary"><Search size={16} aria-hidden/>جست‌وجو</button>
    </form>
    <small>ارزش خرید شامل مبالغ پرداخت‌شده ریالی پس از کسر بازپرداخت‌ها است. مهمان را با شناسه سفارش پیدا کنید.</small>
    {failure || (!data ? <Loading/> : <>
      {!data.items.length ? <Empty>مشتری‌ای با این مشخصات پیدا نشد</Empty> : <div className="m-table">
        <table><thead><tr><th>مشتری</th><th>وضعیت</th><th>خرید</th><th>ارزش خرید</th><th>برچسب‌ها</th></tr></thead>
          <tbody>{data.items.map(u=><tr key={u.id}>
            <td><button onClick={()=>setProfile(u.id)}><bdi>{display(u)}</bdi></button>
              <br/><small><bdi>{u.guest?u.id.slice(0,8):u.phone||u.email||u.id}</bdi></small></td>
            <td>{state(u)}</td><td>{u.purchases.toLocaleString("fa-IR")}</td><td>{rial(u.ltv)}</td>
            <td>{u.tags.join("، ")||"—"}</td>
          </tr>)}</tbody>
        </table>
      </div>}
      <Pager page={page} more={data.more} onChange={setPage}/>
    </>)}
    {profile && <Profile id={profile} permissions={permissions} onClose={()=>{setProfile("");refresh(v=>v+1)}}/>}
  </section>;
}
export default Customers;
