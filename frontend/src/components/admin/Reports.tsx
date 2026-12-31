"use client";

import { ArrowLeft, ArrowUpLeft, BellRing, ChartNoAxesCombined, ChevronLeft, Download, FileSpreadsheet, Package, ReceiptText, ShoppingBag, UsersRound, Wallet } from "lucide-react";
import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { faDigits, formatDateTime, formatToman, statusLabel, statusTone } from "@/lib/format";
import { link, permitted, titles, type MerchantData } from "@/lib/merchant";
import { store } from "@/lib/store";
import { Alerts } from "./AdminPanel";
import { DateRange, jalali, period } from "./DateRange";
import { Empty, Loading, Pager } from "./MerchantUI";

type Row=Record<string,string|null>;
type Summary={summary:Row;daily:Row[];products:Row[];categories:Row[];brands:Row[];settlements:Row[];stock:Row[]};
const labels:Record<string,string>={
  gross:"فروش ناخالص",net:"فروش خالص",orders:"سفارش‌های پرداخت‌شده",average:"میانگین سفارش",new_customers:"خریداران جدید",
  repeat_customers:"خریداران تکراری",discount:"تخفیف",refund:"برگشت از فروش",shipping:"خالص کرایه",tax:"خالص مالیات",
  collected:"خالص دریافتی",cost:"بهای تمام‌شده",profit:"سود ناخالص",sold:"تعداد فروش",returned:"تعداد برگشت",turnover:"گردش موجودی",
  low_stock:"کم‌موجودی فعلی",abandoned:"سبد پرداخت‌نشده",unknown_cost:"فروش با هزینه نامعلوم",unknown_reversal:"برگشت با هزینه نامعلوم",
  opening:"موجودی اول دوره",closing:"موجودی پایان دوره"
};
const money=["gross","net","average","discount","refund","shipping","tax","collected","cost","profit"];
const metrics=["net","orders","average","new_customers"];
const unit=(key:string)=>money.includes(key)?"تومان":key==="turnover"?"بار":"";
function value(row:Row,key:string){
  const n=row[key];
  return n==null?"نامشخص":money.includes(key)?formatToman(n):key==="turnover"?faDigits(n):BigInt(n).toLocaleString("fa-IR");
}
function Trend({daily}:{daily:Row[]}){
  const [metric,select]=useState("net");
  const [active,focus]=useState<number|null>(null);
  const a=active===null?daily.length-1:Math.min(daily.length-1,active);
  const points=daily.map(r=>Number(r[metric]));
  const max=Math.max(0,...points),min=Math.min(0,...points);
  const span=max-min||1;
  const x=(i:number)=>daily.length===1?300:i*600/(daily.length-1);
  const y=(n:number)=>8+168*(max-n)/span;
  const path=points.map((n,i)=>(i?"L":"M")+x(i)+" "+y(n)).join(" ");
  const ticks=Array.from(new Set([0,1,2,3,4].map(n=>Math.round((points.length-1)*n/4))));
  const activeText=jalali(daily[a].name!,false)+" · "+value(daily[a],metric)+" "+unit(metric);
  return <section className="m-card m-trend">
    <div className="m-between"><h2><ChartNoAxesCombined size={19}/>روند فروش</h2>
      <select aria-label="معیار نمودار" value={metric} onChange={e=>select(e.target.value)}>
        {["net","orders","gross","refund"].map(k=><option key={k} value={k}>{labels[k]}</option>)}
      </select>
    </div>
    <output>{activeText}</output>
    <div dir="ltr" className="m-plot">
      {max===0&&min===0?<Empty>در این بازه رقمی برای نمایش نیست</Empty>:<>
        <div className="m-scale">{[max,(max+min)/2,min].map((n,i)=>
          <span key={i}>{new Intl.NumberFormat("fa-IR",{notation:"compact"}).format(n/(money.includes(metric)?10:1))}</span>)}</div>
        <div className="m-chart">
          <svg aria-hidden viewBox="0 0 600 184" preserveAspectRatio="none">
            <defs><linearGradient id="sales" x2="0" y2="1"><stop stopColor="currentColor" stopOpacity=".24"/><stop offset="100%" stopColor="currentColor" stopOpacity=".015"/></linearGradient></defs>
            {[8,50,92,134,176].map(v=><path key={v} d={"M0 "+v+"H600"} stroke="var(--line)" strokeDasharray="5 5"/>)}
            <path d={path+" L"+x(points.length-1)+" "+y(0)+" L"+x(0)+" "+y(0)+" Z"} fill="url(#sales)"/>
            <path d={path} fill="none" stroke="currentColor" strokeLinejoin="round" strokeWidth="3" vectorEffect="non-scaling-stroke"/>
            <path d={"M"+x(a)+" 8V176"} stroke="currentColor" strokeDasharray="4 3"/>
          </svg>
          <i style={{left:x(a)/6+"%",top:y(points[a])/1.84+"%"}}/>
          <input type="range" min={0} max={points.length-1} aria-label="روز نمودار" aria-valuetext={activeText} value={a}
            onChange={e=>focus(Number(e.target.value))} onPointerMove={e=>{
              const rect=e.currentTarget.getBoundingClientRect();
              focus(Math.max(0,Math.min(points.length-1,Math.round((e.clientX-rect.left)/rect.width*(points.length-1)))));
            }}/>
        </div>
      </>}
    </div>
    <div dir="ltr" className="m-between">{ticks.map(i=><small key={i}>{jalali(daily[i].name!,false)}</small>)}</div>
  </section>;
}

function Recent({data}:{data:MerchantData}){
  return <section className="m-card">
    <div className="m-between"><h2>آخرین سفارش‌ها</h2><a className="m-text" href={link("orders")}>همه سفارش‌ها <ArrowLeft size={16}/></a></div>
    {!data.recent.length?<Empty>هنوز سفارشی ثبت نشده است</Empty>:<div className="m-table"><table>
      <thead><tr><th>کد سفارش</th><th>کالا</th><th>زمان ثبت</th><th>وضعیت</th><th>مبلغ</th></tr></thead>
      <tbody>{data.recent.map(r=><tr key={r.id}>
        <td><a className="m-text" href={link("orders",r.id)}><bdi>#{r.id.slice(0,8)}</bdi><ArrowUpLeft size={14}/></a></td>
        <td>{r.product_label}</td><td>{formatDateTime(r.created_at)}</td>
        <td><span className="m-tag" data-tone={statusTone(r.status)}>{statusLabel(r.status)}</span></td>
        <td>{r.currency==="IRR"?formatToman(r.amount_irr)+" تومان":r.currency}</td></tr>)}</tbody>
    </table></div>}
  </section>;
}

const tabs={products:"کالاهای پرفروش",categories:"دسته‌بندی",brands:"برند",daily:"روزانه",settlements:"پرداخت‌های تأییدشده",stock:"کم‌موجودی"};
function Breakdown({report}:{report:Summary}){
  const [key,set]=useState<keyof typeof tabs>("products");
  const [page,go]=useState(1);
  const fields:Record<string,string>=key==="settlements"?{gateway:"درگاه",kind:"نوع",currency:"ارز",count:"تعداد",amount:"مبلغ در کوچک‌ترین واحد"}:
    key==="stock"?{name:"کالا",variant:"تنوع",sku:"کد کالا",quantity:"موجودی"}:
    {name:"عنوان",sold:"فروش",returned:"برگشت",gross:"ناخالص",net:"خالص",cost:"بهای تمام‌شده",profit:"سود"};
  const rows=report[key];
  const translations:Record<string,string>={order:"سفارش",wallet:"کیف پول",rial:"ریالی",topup:"شارژ",manual:"دستی"};
  return <section className="m-card">
    <div className="m-row">{(Object.keys(tabs) as (keyof typeof tabs)[]).filter(k=>
      (k!=="brands"||store.commerce.brands)&&(k!=="categories"||store.commerce.categories)).map(k=>
      <button key={k} aria-pressed={key===k} onClick={()=>{set(k);go(1)}}>{tabs[k]}</button>)}</div>
    <p>{key==="stock"?"حداکثر ۱۰۰ تنوع با کمترین موجودی فعلی":key==="settlements"?"بر اساس زمان تأیید پرداخت، جدا از فروش":"مبالغ به تومان"}</p>
    {!rows.length?<Empty>ردیفی برای نمایش نیست</Empty>:<div className="m-table"><table>
      <thead><tr>{Object.values(fields).map(label=><th key={label}>{label}</th>)}</tr></thead>
      <tbody>{rows.slice((page-1)*15,page*15).map((row,i)=><tr key={i}>
        {Object.keys(fields).map(k=><td key={k}>{key==="daily"&&k==="name"?jalali(row[k]!):
          ["name","variant","sku","currency"].includes(k)?row[k]||"—":["kind","gateway"].includes(k)?translations[row[k]!]||row[k]:value(row,k)}</td>)}
      </tr>)}</tbody></table></div>}
    {rows.length>15&&<Pager page={page} more={rows.length>page*15} onChange={go}/>}
  </section>;
}

export function Reports({data,permissions,full}:{data:MerchantData;permissions:string[];full:boolean}){
  const [range,set]=useState(()=>period());
  const [report,show]=useState<Summary>();
  const [error,warn]=useState("");
  const [busy,block]=useState(false);
  const allowed=permitted(permissions,data.modules);
  const enabled=allowed.includes("reports");
  const query=new URLSearchParams(range).toString();
  useEffect(()=>{
    if(!enabled)return;
    const controller=new AbortController();
    show(undefined);warn("");
    apiFetch<Summary>("/admin/merchant/report?"+query,{signal:controller.signal})
      .then(result=>{if(!controller.signal.aborted)show(result)})
      .catch(e=>{if(!controller.signal.aborted)warn(e.message)});
    return ()=>controller.abort();
  },[query,enabled]);
  async function download(type:string){
    warn("");block(true);
    try{
      const res=await fetch("/api/admin/merchant/"+(type==="report"?"report.xlsx?":"journal?adapter="+type+"&")+query);
      if(!res.ok)throw Error("دریافت فایل ناموفق بود. دسترسی و بازهٔ گزارش را بررسی کنید.");
      const url=URL.createObjectURL(await res.blob());
      const a=document.createElement("a");a.href=url;
      a.download=type==="report"?"sales-irr.xlsx":"journal-irr."+type;
      a.click();setTimeout(()=>URL.revokeObjectURL(url),60000);
    }catch(e){warn((e as Error).message)}finally{block(false)}
  }
  return <div className="m-stack">
    <div className="m-between"><h1>{full?"گزارش فروش":"نمای کلی فروشگاه"}</h1>
      {enabled&&<div className="m-row"><DateRange range={range} apply={set}/>
        {!full?<a className="m-primary" href={link("reports")}>گزارش کامل <ArrowLeft size={16}/></a>:
          permissions.includes("exports")&&<button disabled={busy} className="m-primary" onClick={()=>download("report")}><FileSpreadsheet size={16}/>خروجی اکسل</button>}
      </div>}
    </div>
    {error&&<p role="alert">{error}</p>}
    {enabled&&!report&&!error&&<Loading/>}
    {report&&<div className="m-metrics">{metrics.map((k,i)=>{
      const Icon=[Wallet,ShoppingBag,ReceiptText,UsersRound][i];
      return <section key={k}><span><i><Icon size={20}/></i>{labels[k]}</span>
        <strong><bdi>{value(report.summary,k)}</bdi> <small>{unit(k)}</small></strong></section>;
    })}</div>}
    <div className="m-columns">
      {report?<Trend daily={report.daily}/>:<section className="m-card"><h2><Package size={18}/>دسترسی سریع</h2>
        {allowed.filter(s=>s!=="dashboard").map(s=><a key={s} className="m-list" href={link(s)}>{titles[s]}<ChevronLeft size={16}/></a>)}</section>}
      <section className="m-card"><h2><BellRing size={18}/>نیازمند پیگیری</h2><Alerts data={data}/></section>
    </div>
    {!full&&allowed.includes("orders")&&<Recent data={data}/>}
    {report&&full&&<>
      <section className="m-card"><h2>عملکرد دوره</h2>
        <div className="m-facts">{Object.keys(labels).filter(k=>!metrics.includes(k)).map(k=>
          <div key={k}><span>{labels[k]}</span><strong><bdi>{value(report.summary,k)}</bdi> {unit(k)}</strong></div>)}</div>
        <p>فروش ریالی بدون مالیات و کرایه است. تخفیف در زمان فروش و برگشت در روز بازپرداخت ثبت می‌شود. سود فقط با هزینه‌های کامل محاسبه می‌شود.</p>
        <p>برای هر کالا اولین دسته به ترتیب نمایش محاسبه می‌شود. سبد پرداخت‌نشده شامل سفارش‌های سبد خرید لغو یا منقضی‌شده است.</p>
      </section>
      <Breakdown key={query} report={report}/>
      {data.modules.accounting&&permissions.includes("finance")&&permissions.includes("exports")&&<section className="m-card">
        <h2>انتقال به نرم‌افزار حسابداری</h2>
        <p>سند متوازن فروش و برگشت به ریال، با کدهای حساب فروشگاه و تاریخ میلادی</p>
        <div className="m-row">{["xlsx","csv"].map(fmt=><button key={fmt} disabled={busy} onClick={()=>download(fmt)}><Download size={17}/>سند {fmt.toUpperCase()}</button>)}</div>
      </section>}
    </>}
  </div>;
}

