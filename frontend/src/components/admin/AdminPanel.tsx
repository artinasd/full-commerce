"use client";

import { Bell, BookOpen, Boxes, ChartNoAxesCombined, ChevronDown, ChevronLeft, CircleCheck,
  CircleUserRound, FileSpreadsheet, Headset, LayoutDashboard, LogOut, Mail, Menu, MessageSquare,
  Moon, Package, PanelRightClose, PanelRightOpen, RefreshCcw, Search, Settings, ShieldCheck,
  ShoppingBag, Store, Sun, Users, type LucideIcon } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { api,apiFetch } from "@/lib/api";
import { link, titles, type MerchantData } from "@/lib/merchant";
import { store } from "@/lib/store";
import { faDigits,formatDateTime } from "@/lib/format";
import type { Replacement } from "@/lib/types";
import { Dialog, Empty, Loading } from "./MerchantUI";

const icons:Record<string,LucideIcon>={dashboard:LayoutDashboard,catalog:Package,orders:ShoppingBag,
  inventory:Boxes,customers:Users,imports:FileSpreadsheet,reports:ChartNoAxesCombined,replacements:RefreshCcw,
  reviews:MessageSquare,blog:BookOpen,support:Headset,notifications:Mail,staff:ShieldCheck,settings:Settings,
  content:Store,campaigns:ShoppingBag,retention:Users,experience:MessageSquare,
  industry:Settings,courses:BookOpen,digital:ChartNoAxesCombined,grocery:ShoppingBag};
const groups=[
  ["فروشگاه","dashboard","orders","catalog","inventory","customers"],
  ["ابزارها","industry","courses","digital","grocery","reports","imports","blog","reviews","support","replacements"],
  ["بازاریابی","content","campaigns","retention","experience"],
  ["مدیریت","notifications","staff","settings"],
];

type Hit={section:string;label:string;query:string};
function Finder({allowed}:{allowed:string[]}) {
  const [text,set]=useState("");
  const q=text.trim();
  const [results,show]=useState<Hit[]>([]);
  const [status,update]=useState("");
  useEffect(()=>{
    if(q.length<2||!allowed.includes("dashboard"))return;
    const controller=new AbortController();
    const timer=setTimeout(async()=>{
      try{
        const items=await apiFetch<Hit[]>("/admin/merchant/search?q="+encodeURIComponent(q),{signal:controller.signal});
        if(!controller.signal.aborted){show(items);update(items.length?"":"نتیجه‌ای پیدا نشد")}
      }catch{if(!controller.signal.aborted)update("جستجو ناموفق بود")}
    },250);
    return ()=>{clearTimeout(timer);controller.abort()};
  },[q,allowed]);
  return <div className="m-stack">
    <input type="search" autoFocus maxLength={80} aria-label="جستجوی سراسری" placeholder="نام کالا، کد سفارش یا مشتری"
      value={text} onChange={e=>{set(e.target.value);show([]);update(e.target.value.trim().length<2?"":"در حال جستجو…")}}/>
    <div>{allowed.filter(s=>titles[s].includes(q)).map(s=><a key={s} className="m-list" href={link(s)}>{titles[s]}<ChevronLeft size={16}/></a>)}
      {results.map((r,i)=><a key={i} className="m-list" href={link(r.section,r.query)}><bdi>{r.label}</bdi><small>{titles[r.section]}</small></a>)}
      <p role="status">{status}</p>
    </div>
  </div>;
}

export function Alerts({data}:{data:MerchantData}){
  return data.alerts.length?<div>{data.alerts.map(a=><a key={a.label} className="m-list" href={link(a.section)+(a.queue?"&queue="+encodeURIComponent(a.queue):"")}>
    <span className="m-row"><i className="m-dot"/>{a.label}</span>
    <span className="m-row"><b>{faDigits(a.count)}</b><ChevronLeft size={16}/></span>
  </a>)}</div>:<div className="m-empty"><CircleCheck size={30}/>کار فوری در صف نیست</div>;
}

export function AdminPanel({data,account,allowed,section,children}:{data:MerchantData|null;account:string;
  allowed:string[];section:string;children:ReactNode}){
  const [panel,set]=useState("");
  const [dark,theme]=useState(false);
  const [compact,collapse]=useState(false);
  const [error,warn]=useState("");
  const identity=data?.identity??store;
  useEffect(()=>{
    theme(localStorage.getItem("admin-theme")==="dark");
    collapse(localStorage.getItem("admin-nav")==="mini");
    const keys=(event:KeyboardEvent)=>{
      if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==="k"){
        event.preventDefault();set("search");
      }
    };
    document.addEventListener("keydown",keys);
    return ()=>document.removeEventListener("keydown",keys);
  },[]);
  const nav=<nav aria-label="بخش‌های مدیریت">{groups.map(([group,...keys])=>{
    const visible=keys.filter(k=>allowed.includes(k));
    return visible.length?<div key={group} className="m-group"><small>{group}</small>
      {visible.map(k=>{
        const Icon=icons[k];
        return <a key={k} id={k==="catalog"?"admin-tab-products":undefined} aria-current={section===k?"page":undefined}
          title={titles[k]} aria-label={titles[k]} href={link(k)}><Icon size={19}/><span>{titles[k]}</span></a>
      })}</div>:null;
  })}</nav>;
  const notices=data?.alerts.length||0;
  return <div dir="rtl" lang="fa" className="m-app" data-theme={dark?"dark":"light"} data-mini={compact}>
    <a className="m-skip" href="#workspace">رفتن به محتوای پنل</a>
    <aside className="m-sidebar">
      <a href="/admin" className="m-store" title={identity.name}>
        <img src={identity.logo} width={36} height={36} alt=""/><span><strong>{identity.name}</strong><small>مدیریت فروشگاه</small></span>
      </a>
      {nav}
      <a href="/" className="m-visit" title="مشاهده فروشگاه"><Store size={18}/><span>مشاهده فروشگاه</span></a>
    </aside>
    <div className="m-work">
      <div className="m-head">
        <button className="m-icon m-wide" aria-label={compact?"گسترش منو":"جمع کردن منو"} onClick={()=>{
          collapse(!compact);localStorage.setItem("admin-nav",compact?"wide":"mini");
        }}>{compact?<PanelRightOpen size={20}/>:<PanelRightClose size={20}/>}</button>
        <button className="m-icon m-mobile" aria-label="منوی مدیریت" onClick={()=>set("nav")}><Menu size={23}/></button>
        <nav className="m-crumb" aria-label="مسیر صفحه"><a href="/admin">مدیریت</a><ChevronLeft size={14}/><b>{titles[section]}</b></nav>
        <button className="m-find" onClick={()=>set("search")} aria-label="جستجو"><Search size={19}/><span>جستجو در فروشگاه</span><kbd dir="ltr">Ctrl K</kbd></button>
        <button className="m-icon" aria-label={dark?"حالت روشن":"حالت تیره"} onClick={()=>{
          theme(!dark);localStorage.setItem("admin-theme",dark?"light":"dark");
        }}>{dark?<Sun size={20}/>:<Moon size={20}/>}</button>
        <button className="m-icon" aria-label="مرکز اعلان‌ها" onClick={()=>set("alerts")}><Bell size={20}/>{notices>0&&<i className="m-dot"/>}</button>
        <button className="m-account" onClick={()=>set("account")} aria-label="حساب من"><b>{account.slice(0,1).toUpperCase()}</b>
          <span dir="auto">{account.split("@")[0]}</span><ChevronDown size={16}/></button>
      </div>
      <div className="m-content" id="workspace" tabIndex={-1}>
        {section!=="dashboard"&&section!=="reports"&&<h1>{titles[section]}</h1>}
        {children}
      </div>
    </div>
    {panel&&<Dialog title={({nav:identity.name,alerts:"مرکز اعلان‌ها",search:"جستجو",account:"حساب من"} as Record<string,string>)[panel]} onClose={()=>set("")}>
      {panel==="nav"&&<>{nav}<a href="/" className="m-list">مشاهده فروشگاه <Store size={19}/></a></>}
      {panel==="search"&&<Finder allowed={allowed}/>}
      {panel==="alerts"&&<>{data?<Alerts data={data}/>:<a href={link("support")}>پشتیبانی</a>}
        {allowed.includes("notifications")&&<a href={link("notifications")} className="m-list">تاریخچه ارسال پیام‌ها <ChevronLeft size={16}/></a>}</>}
      {panel==="account"&&<><strong dir="auto">{account}</strong>
        <a className="m-list" href="/dashboard"><CircleUserRound size={19}/> مدیریت حساب کاربری</a>
        {data&&<form className="m-stack" onSubmit={async e=>{
          e.preventDefault();
          const fields=Object.fromEntries(new FormData(e.currentTarget));
          if(fields.password!==fields.repeat){warn("تکرار رمز یکسان نیست");return}
          try{
            await apiFetch("/admin/merchant/account",{method:"PATCH",body:JSON.stringify({
              name:fields.name,current:fields.current||null,password:fields.password||null
            })});
            if(fields.password){await fetch("/api/auth/logout",{method:"POST"});location.assign("/login")}
            else location.reload();
          }catch(e){warn((e as Error).message)}
        }}>
          <label className="m-field">نام نمایشی<input required name="name" maxLength={120} defaultValue={account}/></label>
          <details><summary>تغییر رمز و خروج از همه نشست‌ها</summary>
            <label className="m-field">رمز فعلی<input type="password" autoComplete="current-password" name="current"/></label>
            <label className="m-field">رمز جدید<input type="password" minLength={12} autoComplete="new-password" name="password"/></label>
            <label className="m-field">تکرار رمز جدید<input type="password" autoComplete="new-password" name="repeat"/></label>
          </details>
          <button className="m-primary">ذخیره حساب</button>
        </form>}
        <a className="m-list" href="/"><Store size={19}/> مشاهده فروشگاه</a>
        <button onClick={async()=>{try{await apiFetch("/auth/logout",{method:"POST"});location.assign("/")}catch{warn("خروج ناموفق بود")}}}><LogOut size={18}/>خروج از حساب</button>
        {error&&<p role="alert">{error}</p>}</>}
    </Dialog>}
  </div>;
}

export function Replacements(){
  const [rows,set]=useState<Replacement[]>();
  const [error,warn]=useState("");
  const [busy,block]=useState(false);
  useEffect(()=>{api.adminReplacements().then(set).catch(e=>warn(e.message))},[]);
  async function resolve(id:string,approve:boolean){
    if(!confirm(approve?"حساب جایگزین تحویل شود؟":"درخواست رد شود؟"))return;
    block(true);warn("");
    try{
      const changed=await (approve?api.adminApproveReplacement:api.adminRejectReplacement)(id);
      set(rows=>rows?.map(r=>r.id===id?changed:r));
    }catch(e){warn((e as Error).message)}finally{block(false)}
  }
  return <div className="m-stack">{error&&<p role="alert">{error}</p>}
    {!rows?!error&&<Loading/>:!rows.length?<Empty>درخواستی ثبت نشده است</Empty>:rows.map(r=><section className="m-card" key={r.id}>
      <a href={link("orders",r.order_id)}>{r.order_id}</a><p>{r.reason}</p><small>{formatDateTime(r.created_at)}</small>
      {r.status==="pending"?<div className="m-row"><button disabled={busy} onClick={()=>resolve(r.id,true)}>تأیید</button>
        <button disabled={busy} onClick={()=>resolve(r.id,false)}>رد درخواست</button></div>:<p>{r.status==="approved"?"تأیید شد":"رد شد"}</p>}
    </section>)}
  </div>;
}

