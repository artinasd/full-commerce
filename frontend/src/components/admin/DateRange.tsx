"use client";

import { CalendarDays, ChevronDown, ChevronLeft, ChevronRight } from "lucide-react";
import { useState } from "react";
import { store } from "@/lib/store";
import { Dialog } from "./MerchantUI";

export type Period={start:string;end:string};
const calendar=new Intl.DateTimeFormat("fa-IR-u-nu-latn",{day:"numeric",timeZone:"UTC"});
const day=(stamp:string)=>Number(calendar.format(new Date(stamp)));
const shift=(stamp:string,n:number)=>new Date(Date.parse(stamp)+86400000*n).toISOString().slice(0,10);
export const jalali=(stamp:string,year=true)=>new Date(stamp).toLocaleDateString("fa-IR",{
  day:"numeric",month:year?"long":"short",year:year?"numeric":undefined,timeZone:"UTC"});
function thisMonth(stamp:string){return shift(stamp,1-day(stamp))}
export function period(days=7):Period{
  const end=new Intl.DateTimeFormat("sv-SE",{timeZone:store.timezone}).format(new Date());
  return {start:days?shift(end,1-days):thisMonth(end),end};
}

function Calendar({range,apply,close}:{range:Period;apply:(v:Period)=>void;close:()=>void}) {
  const [month,show]=useState(thisMonth(range.end));
  const [draft,set]=useState(range);
  const [last,until]=useState(false);
  const offset=(new Date(month).getUTCDay()+1)%7;
  const next=thisMonth(shift(month,32));
  const length=(Date.parse(next)-Date.parse(month))/86400000;
  const valid=draft.end>=draft.start&&Date.parse(draft.end)-Date.parse(draft.start)<366*86400000;
  function submit(value:Period){apply(value);close()}
  return <Dialog title="بازهٔ گزارش" onClose={close}>
    <div className="m-row">{[[1,"امروز"],[7,"۷ روز اخیر"],[30,"۳۰ روز اخیر"],[0,"این ماه"]].map(([n,label])=>
      <button key={n} onClick={()=>submit(period(Number(n)))}>{label}</button>)}</div>
    <div className="m-between m-period">
      <button aria-pressed={!last} onClick={()=>until(false)}>از {jalali(draft.start)}</button>
      <button aria-pressed={last} onClick={()=>until(true)}>تا {jalali(draft.end)}</button>
    </div>
    <div className="m-between">
      <button aria-label="ماه قبل" onClick={()=>show(thisMonth(shift(month,-1)))}><ChevronRight size={18}/></button>
      <strong>{new Date(month).toLocaleDateString("fa-IR",{month:"long",year:"numeric",timeZone:"UTC"})}</strong>
      <button aria-label="ماه بعد" onClick={()=>show(next)}><ChevronLeft size={18}/></button>
    </div>
    <div className="m-calendar">
      {["ش","ی","د","س","چ","پ","ج"].map(d=><span key={d}>{d}</span>)}
      {Array.from({length:offset},(_,i)=><span key={i}/>)}
      {Array.from({length},(_,i)=>{
        const date=shift(month,i);
        return <button key={date} aria-label={jalali(date)} aria-pressed={date===draft.start||date===draft.end}
          data-between={date>draft.start&&date<draft.end} onClick={()=>{
            set(last?{...draft,end:date}:{start:date,end:date>draft.end?date:draft.end});until(!last);
          }}>{(i+1).toLocaleString("fa-IR")}</button>
      })}
    </div>
    {!valid&&<p role="alert">بازه‌ای بین یک تا ۳۶۶ روز انتخاب کنید.</p>}
    <button className="m-primary" disabled={!valid} onClick={()=>submit(draft)}>اعمال بازه</button>
  </Dialog>;
}

export function DateRange({range,apply}:{range:Period;apply:(v:Period)=>void}){
  const [open,set]=useState(false);
  return <><button className="m-date" onClick={()=>set(true)}><CalendarDays size={17}/>
    {jalali(range.start, false)} تا {jalali(range.end)}<ChevronDown size={16}/></button>
    {open&&<Calendar range={range} apply={apply} close={()=>set(false)}/>}</>;
}

