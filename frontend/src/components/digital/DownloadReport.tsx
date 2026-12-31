"use client";

import { useState } from "react";

import { apiFetch } from "@/lib/api";
import { english, number, store } from "@/lib/store";

type Report = {items:{id:string;filename:string;starts:number}[];truncated:boolean};
const text = (fa: string, en: string) => english ? en : fa;

export function DownloadReport() {
  const [report,setReport] = useState<Report>();
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState(false);
  const today = new Intl.DateTimeFormat("sv-SE", {timeZone:store.timezone,dateStyle:"short"}).format(new Date());
  return <section className="m-card m-stack">
    <h2>{text("گزارش دریافت فایل‌ها", "File download report")}</h2>
    <form className="m-row" onSubmit={async event=>{
      event.preventDefault();
      const dates = new FormData(event.currentTarget);
      const params = new URLSearchParams({start:String(dates.get("start")),end:String(dates.get("end"))});
      setBusy(true); setError(false);
      try { setReport(await apiFetch<Report>("/admin/digital/report?"+params)); }
      catch { setError(true); }
      finally { setBusy(false); }
    }}>
      <label>{text("از تاریخ میلادی", "From (Gregorian)")}<input type="date" name="start" defaultValue={today} required/></label>
      <label>{text("تا تاریخ میلادی", "To (Gregorian)")}<input type="date" name="end" defaultValue={today} required/></label>
      <button className="m-primary" disabled={busy}>{text("نمایش گزارش", "Run report")}</button>
    </form>
    {report && <div className="m-table">
      <table>
        <thead><tr><th scope="col">{text("فایل", "File")}</th><th scope="col">{text("شروع دریافت", "Download starts")}</th></tr></thead>
        <tbody>
          {report.items.map(row=><tr key={row.id}><td><bdi>{row.filename}</bdi></td><td>{number(row.starts)}</td></tr>)}
        </tbody>
      </table>
      {!report.items.length && <p>{text("دریافتی در این بازه ثبت نشده است.", "No downloads started in this period.")}</p>}
      {report.truncated && <p>{text("۱۰۰ فایل پرتکرار نمایش داده شده‌اند.", "Showing the 100 most downloaded files.")}</p>}
    </div>}
    {error && <p role="alert">{text("دریافت گزارش ناموفق بود.", "Unable to load the report.")}</p>}
  </section>;
}
