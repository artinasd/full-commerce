"use client";

import { useState } from "react";

import { ApiError, apiFetch } from "@/lib/api";
import { date, english, number } from "@/lib/store";
import { t } from "@/lib/messages";

type DownloadFile = {id:string|null; filename:string; size_bytes?:number; remaining?:number|null};
type DownloadFiles = {version:string|null; files:DownloadFile[]};
type Ticket = {url:string; expires_at:string};
type Line = {
  order_id:string; line_id:string; fulfillment:"license"|"download"; status:"delivered"|"refunded";
  product:string; variant:string; expires_at:string|null;
};
export type Library = {items:Line[]; more:boolean};
const text = (fa: string, en: string) => english ? en : fa;
const actionStyle = "inline-flex min-h-11 w-fit items-center rounded-lg border border-line px-3 text-sm";

export function DownloadActions({path, legacyDirect=false}:{path:string; legacyDirect?:boolean}) {
  const [data,setData] = useState<DownloadFiles>();
  const [ticket,setTicket] = useState<{id:string; grant:Ticket}>();
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");

  async function run(action:()=>Promise<void>) {
    setBusy(true); setError("");
    try { await action(); }
    catch (issue) {
      setError(issue instanceof ApiError && issue.status === 429
        ? text("سقف دریافت این فایل پر شده است.", "This file's download limit was reached.")
        : text("دسترسی به فایل ممکن نیست.", "The file is unavailable."));
    } finally { setBusy(false); }
  }

  return <div className="grid min-w-0 gap-3">
    {legacyDirect && <a className="cart-buy" href={"/api"+path+"/access"} download>{t("download")}</a>}
    {!data && <button type="button" className={actionStyle} disabled={busy}
      onClick={()=>void run(async()=>setData(await apiFetch<DownloadFiles>(path+"/downloads")))}>
      {text("نمایش فایل‌های خریداری‌شده", "Show purchased files")}
    </button>}
    {data && <>
      {data.version && <p><bdi>{data.version}</bdi></p>}
      {!data.files.length && <p>{t("unavailable")}</p>}
      <ul className="grid gap-2">
        {data.files.map(file=><li className="flex flex-wrap items-center gap-2" key={file.id || file.filename}>
          <strong className="min-w-0 break-words"><bdi>{file.filename}</bdi></strong>
          {file.size_bytes!==undefined && <small>{number(Math.max(1, Math.ceil(file.size_bytes/1024)))} {text("کیبی‌بایت","KiB")}</small>}
          {file.remaining != null && <small>{text("دریافت باقی‌مانده", "Downloads left")} · {number(file.remaining)}</small>}
          {file.id && ticket?.id===file.id && Date.parse(ticket.grant.expires_at)>Date.now()
            ? <a className={actionStyle} href={ticket.grant.url} referrerPolicy="no-referrer" download>{t("download")} · {text("اعتبار تا", "Until")} {date(ticket.grant.expires_at)}</a>
            : file.id
              ? <button type="button" className={actionStyle} disabled={busy || file.remaining===0} onClick={()=>void run(async()=>{
                if (!file.id) return;
                setTicket({id:file.id, grant:await apiFetch<Ticket>(path+"/downloads/"+file.id+"/ticket",{method:"POST"})});
              })}>{text("ساخت لینک دریافت", "Create download link")}</button>
              : <a className="cart-buy" href={"/api"+path+"/access"} download>{t("download")}</a>}
        </li>)}
      </ul>
      <button type="button" className={actionStyle} disabled={busy} onClick={()=>void run(async()=>{
        setData(await apiFetch<DownloadFiles>(path+"/downloads"));
      })}>{text("تازه‌سازی سهمیه", "Refresh limits")}</button>
    </>}
    {error && <p role="alert">{error}</p>}
  </div>;
}

function LicenseAccess({path}:{path:string}) {
  const [state,setState] = useState<{license_key:string;kind?:string}>();
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState(false);
  return <div className="grid gap-2">
    <button type="button" className={actionStyle} disabled={busy} onClick={async()=>{
      if (state) { setState(undefined); return; }
      setBusy(true); setError(false);
      try { setState(await apiFetch<{license_key:string;kind?:string}>(path+"/access")); }
      catch { setError(true); }
      finally { setBusy(false); }
    }}>{state?t("hideAccess"):t("show")}</button>
    {state && <p>{state.kind==="gift_code" ? text("کد هدیه", "Gift code") : t("license")} · <bdi>{state.license_key}</bdi></p>}
    {error && <p role="alert">{t("unavailable")}</p>}
  </div>;
}

export function DownloadLibrary({initial, page}:{initial:Library; page:number}) {
  return <section className="grid min-w-0 gap-4" aria-labelledby="download-library-title">
    <h1 className="text-xl font-bold" id="download-library-title">{text("کتابخانهٔ دانلود", "Download library")}</h1>
    {!initial.items.length && <p>{text("فایل یا کدی برای این حساب ثبت نشده است.", "This account has no purchased files or codes.")}</p>}
    <ul className="grid min-w-0 gap-3">
      {initial.items.map(line=>{
        const path = "/orders/"+line.order_id+"/lines/"+line.line_id;
        const expired = line.expires_at && Date.parse(line.expires_at)<=Date.now();
        return <li className="grid min-w-0 gap-3 rounded-xl border border-line bg-surface-soft p-4" key={line.line_id}>
          <h2 className="break-words font-semibold"><bdi>{line.product}</bdi> · <bdi>{line.variant}</bdi></h2>
          {line.expires_at && <p>{text("پایان دسترسی", "Access expires")} · {date(line.expires_at)}</p>}
          {line.status==="refunded" ? <p>{text("بازپرداخت شده", "Refunded")}</p>
            : expired ? <p>{t("expired")}</p>
            : line.fulfillment==="download" ? <DownloadActions path={path}/>
            : <LicenseAccess path={path}/>}
          <a className={actionStyle} href={"/orders/"+line.order_id}>{text("رسید سفارش", "Order receipt")}</a>
        </li>;
      })}
    </ul>
    <nav className="flex flex-wrap gap-3" aria-label={text("صفحه‌های کتابخانه", "Library pages")}>
      {page>1 && <a href={"?page="+(page-1)}>{text("قبلی", "Previous")}</a>}
      {initial.more && <a href={"?page="+(page+1)}>{text("بعدی", "Next")}</a>}
    </nav>
  </section>;
}
