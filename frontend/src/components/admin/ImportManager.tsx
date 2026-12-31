"use client";

import { useState, useEffect } from "react";
import { Download, FileSpreadsheet, Upload } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { date, number, store } from "@/lib/store";
import { Dialog, Empty, Field, Loading, Pager } from "./MerchantUI";

const titles = { products:"محصولات", variants:"تنوع و قیمت", customers:"مشتریان", inventory:"اصلاح موجودی" };
const hints = {
  products:"کالای جدید با نام و نشانی ثابت به صورت پیش‌نویس ایجاد می‌شود. برای ویرایش، شناسه محصول، نشانی یا SKU موجود را وارد کنید.",
  variants:"ابتدا محصول را ثبت کنید. نشانی ثابت، نام، SKU، قیمت ریالی و روش تحویل را برای تنوع جدید بنویسید. قیمت‌های قبلی را با SKU به‌روز کنید.",
  customers:"برای مشتری جدید یک ایمیل یا شماره همراه ثبت کنید. اطلاعات تماس مشتری فعلی تغییر نمی‌کند. برچسب‌های واردشده جایگزین قبلی‌ها می‌شوند.",
  inventory:"موجودی آزاد نهایی را برای هر کد کالای فیزیکی وارد کنید. ستون خالی انبار به معنی انبار اصلی است. دلیل اصلاح الزامی است.",
};
const states = {uploaded:"بارگذاری شد",ready:"آماده ثبت",invalid:"نیاز به اصلاح",completed:"ثبت نهایی",expired:"منقضی",discarded:"لغو شده"};
type Kind = keyof typeof titles;
type Batch = {id:string; status:keyof typeof states; total:number; errors:number; created_at:string; revision:number};
type Detail = Batch & {
  headers:string[];fields:Record<string,string>;sample:[number,string[]][];mapping:Record<string,string>;
  results:{row:number;action?:string;label?:string;error?:string}[];
};

export function ImportManager({permissions}:{permissions:string[]}) {
  const available=(Object.keys(titles) as Kind[]).filter(kind=>{
    if(kind==="inventory") return permissions.includes(kind)&&store.commerce.fulfillments.includes("physical");
    if(kind==="customers") return permissions.includes(kind);
    return permissions.includes("catalog")&&(kind!=="variants"||store.commerce.variants);
  });
  const [kind,setKind]=useState(available[0]);
  if(!kind)return <Empty>دسترسی به ورود فایل ندارید.</Empty>;
  return <div className="space-y-5">
    <div className="m-row">{available.map(key=><button type="button" key={key} aria-pressed={kind===key}
      className={kind===key?"m-primary":""} onClick={()=>setKind(key)}>{titles[key]}</button>)}</div>
    <Workspace key={kind} kind={kind} canExport={permissions.includes("exports")}/>
  </div>;
}

function Workspace({kind,canExport}:{kind:Kind;canExport:boolean}) {
  const path="/admin/imports/"+kind;
  const [batch,setBatch]=useState<Detail>();
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  const [notice,setNotice]=useState("");
  const [confirm,setConfirm]=useState<"commit"|"discard">();
  const [history,setHistory]=useState<Batch[]>();
  const [page,setPage]=useState(1);
  const [part,setPart]=useState("1");
  const [version,refresh]=useState(0);
  const [errorsOnly,setErrorsOnly]=useState(false);
  const [format,setFormat]=useState("xlsx");
  useEffect(()=>{
    let current=true;
    apiFetch<Batch[]>(path+"/history?page="+page)
      .then(rows=>{if(current)setHistory(rows)}).catch(e=>{if(current)setError(e.message)});
    return ()=>{current=false};
  },[path,page,version]);
  async function run(task:()=>Promise<void>){
    setBusy(true);setError("");setNotice("");
    try{await task();refresh(n=>n+1)}
    catch(e){setError((e as Error).message)}
    finally{setBusy(false)}
  }
  async function download(type:"template"|"export") {
    const res=await fetch("/api"+path+"/"+type+"?format="+format+"&page="+Number(part));
    if(!res.ok)throw new Error(res.status===404?"این صفحه داده‌ای ندارد.":"دریافت فایل ناموفق بود.");
    const link=document.createElement("a");
    link.href=URL.createObjectURL(await res.blob());
    link.download=kind+"-"+type+"-"+part+"."+format;
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),10000);
  }
  const endpoint=path+"/batch/"+batch?.id;
  return <div className="space-y-5">
    <section className="m-card space-y-4">
      <h2 className="m-row"><FileSpreadsheet aria-hidden size={21}/>{titles[kind]}</h2>
      <p>{hints[kind]}</p>
      {kind==="variants"&&<p>روش‌های تحویل مجاز <bdi>{store.commerce.fulfillments.join("، ")}</bdi></p>}
      <div className="m-row">
        <select aria-label="قالب فایل" value={format} onChange={e=>setFormat(e.target.value)}>
          <option value="xlsx">Excel · XLSX</option><option value="csv">CSV · UTF-8</option></select>
        <button disabled={busy} onClick={()=>run(()=>download("template"))}><Download size={17}/> دریافت الگوی فارسی</button>
        {canExport&&kind!=="inventory"&&<>
          <Field label="صفحه خروجی (۵۰۰ ردیف)">
            <input type="number" min={1} max={100000} value={part} onChange={e=>setPart(e.target.value)}/>
          </Field>
          <button disabled={busy||!Number.isInteger(+part)||+part<1||+part>100000} onClick={()=>run(()=>download("export"))}>
            <Download size={17}/> دریافت خروجی
          </button>
        </>}
      </div>
      <form className="m-row" onSubmit={e=>{
        e.preventDefault();
        const body=new FormData(e.currentTarget);
        void run(async()=>{
          setBatch(await apiFetch<Detail>(path+"/upload",{method:"POST",body}));setPage(1);setErrorsOnly(false);
        });
      }}>
        <Field label="فایل CSV یا XLSX · حداکثر ۲ مگابایت و ۵۰۰ ردیف">
          <input type="file" accept=".csv,.xlsx" required name="file"/>
        </Field>
        <button className="m-primary" disabled={busy}><Upload size={17}/> بارگذاری و تطبیق ستون‌ها</button>
      </form>
      {busy&&<Loading/>}
      {error&&<p role="alert">{error}</p>}
      {notice&&<p role="status">{notice}</p>}
    </section>
    {batch&&<section className="m-card space-y-4">
      <h2>تطبیق ستون‌ها · {number(batch.total)} ردیف</h2>
      <p>برای هر فیلد، ستون فایل را انتخاب کنید. سلول‌های خالی تغییری ایجاد نمی‌کنند.</p>
      <div className="m-table"><table>
        <thead><tr><th>ردیف</th>{batch.headers.map(v=><th key={v}>{v}</th>)}</tr></thead>
        <tbody>{batch.sample.map(([n,values])=><tr key={n}><td>{number(n)}</td>
          {values.map((v,i)=><td key={i}><bdi>{v.slice(0,100)}</bdi></td>)}</tr>)}</tbody>
      </table></div>
      <div className="m-grid">{Object.entries(batch.fields).map(([field,label])=>
        <Field key={field} label={label}>
          <select disabled={busy} value={batch.mapping[field]||""} onChange={e=>{
            const mapping={...batch.mapping};
            if(e.target.value)mapping[field]=e.target.value;else delete mapping[field];
            setBatch({...batch,mapping,results:[],status:"uploaded"});
          }}>
            <option value="">نادیده گرفتن</option>{batch.headers.map(v=><option key={v}>{v}</option>)}
          </select>
        </Field>)}</div>
      <div className="m-row">
        <button disabled={busy||!Object.keys(batch.mapping).length} onClick={()=>run(async()=>{
          setBatch(await apiFetch<Detail>(endpoint+"/preview",{method:"POST",body:JSON.stringify({revision:batch.revision,mapping:batch.mapping})}));
          setErrorsOnly(false);
        })}>اعتبارسنجی و پیش‌نمایش</button>
        <button disabled={busy} onClick={()=>setConfirm("discard")}>لغو این پیش‌نویس</button>
      </div>
      {!!batch.results.length&&<>
        <div className="m-row">
          <strong role="status">{number(batch.total-batch.errors)} ردیف معتبر و {number(batch.errors)} خطا</strong>
          {batch.errors>0?<label><input type="checkbox" checked={errorsOnly} onChange={e=>setErrorsOnly(e.target.checked)}/> فقط خطاها</label>:
            <button disabled={busy} className="m-primary" onClick={()=>setConfirm("commit")}>ثبت نهایی</button>}
        </div>
        {!!batch.errors&&<p>هنوز تغییری ثبت نشده است. تطبیق ستون‌ها را عوض کنید یا فایل اصلاح‌شده را بارگذاری کنید.</p>}
        <div className="m-table max-h-96"><table>
          <thead><tr><th>ردیف</th><th>مورد</th><th>نتیجه</th></tr></thead>
          <tbody>{batch.results.filter(r=>!errorsOnly||r.error).map(r=><tr key={r.row}>
            <td>{number(r.row)}</td><td><bdi>{r.label||"—"}</bdi></td><td>{r.error?"خطا · "+r.error:r.action}</td>
          </tr>)}</tbody>
        </table></div>
      </>}
    </section>}
    <section className="m-card space-y-4">
      <h2>سوابق من</h2>
      <p>پیش‌نویس‌های ناتمام تا هفت روز قابل بازیابی هستند.</p>
      {!history?<Loading/>:!history.length?<Empty>هنوز فایلی بارگذاری نشده است.</Empty>:
        <div className="m-table"><table>
          <thead><tr><th>تاریخ</th><th>وضعیت</th><th>ردیف</th><th>خطا</th><th>عملیات</th></tr></thead>
          <tbody>{history.slice(0,10).map(row=><tr key={row.id}>
            <td>{date(row.created_at)}</td><td>{states[row.status]}</td><td>{number(row.total)}</td><td>{number(row.errors)}</td>
            <td>{["uploaded","ready","invalid"].includes(row.status)&&<button disabled={busy} onClick={()=>run(async()=>{
              setBatch(await apiFetch<Detail>(path+"/batch/"+row.id));setErrorsOnly(false);
              window.scrollTo({top:0});
            })}>ادامه</button>}</td>
          </tr>)}</tbody>
        </table></div>}
      <Pager page={page} more={!!history&&history.length>10} onChange={setPage}/>
    </section>
    {confirm&&batch&&<Dialog title={confirm==="commit"?"ثبت تغییرات":"لغو پیش‌نویس"} onClose={()=>setConfirm(undefined)}>
      <p>{confirm==="commit"?number(batch.total)+" ردیف ثبت شود؟ تغییرات بلافاصله اعمال خواهد شد.":"اطلاعات فایل حذف شود؟"}</p>
      <div className="m-row">
        <button className="m-primary" disabled={busy} onClick={()=>run(async()=>{
          setConfirm(undefined);
          await apiFetch(endpoint+"/"+confirm,{method:"POST",body:JSON.stringify({revision:batch.revision})});
          setNotice(confirm==="commit"?"تغییرات ثبت شد.":"پیش‌نویس لغو شد.");setBatch(undefined);setPage(1);window.scrollTo({top:0});
        })}>تأیید</button>
        <button onClick={()=>setConfirm(undefined)}>بازگشت</button>
      </div>
    </Dialog>}
  </div>;
}
