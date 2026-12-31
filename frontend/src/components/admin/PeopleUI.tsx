"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";
import { store } from "@/lib/store";
import { Dialog } from "./MerchantUI";

export type PeopleProps = { query: string; permissions: string[] };
export const showDate = (time:string) => new Date(/[Z+]|-\d\d:\d\d$/.test(time) ? time : time+"Z")
  .toLocaleString("fa-IR", { dateStyle:"medium", timeStyle:"short", timeZone:store.timezone });

export function usePeople<T>(path:string, version=0) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setData(undefined);
    setError("");
    apiFetch<T>(path, { signal:controller.signal })
      .then(result => {if (!controller.signal.aborted) setData(result);})
      .catch(e => {if (!controller.signal.aborted) setError(e.message);});
    return () => controller.abort();
  }, [path, retry, version]);
  return { data, failure:error && <p role="alert">{error} <button type="button" onClick={()=>setRetry(r=>r+1)}>تلاش دوباره</button></p> };
}

export function useChange(refresh:()=>void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function change<T = {ok:boolean}>(method:string, path:string, data?:unknown) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const result = await apiFetch<T>(path,{method, body:data ? JSON.stringify(data) : undefined});
      refresh();
      return result;
    } catch (e) { setError(e instanceof Error ? e.message : "ثبت تغییرات انجام نشد"); }
    finally { setBusy(false); }
  }
  return { busy, change, clear:()=>setError(""), problem:error && <p role="alert">{error}</p> };
}

export type Confirmation = {title:string; detail:string; run:()=>Promise<unknown>};
export function Confirm({action,close,problem,busy}:{
  action:Confirmation; close:()=>void; problem:React.ReactNode; busy:boolean;
}) {
  return <Dialog title={action.title} onClose={()=>{if(!busy)close()}}>
    <p className="my-4 break-words">{action.detail}</p>
    {problem}
    <div className="m-row">
      <button disabled={busy} className="m-primary" onClick={async()=>{if(await action.run()) close()}}>تأیید</button>
      <button disabled={busy} onClick={close}>انصراف</button>
    </div>
  </Dialog>;
}
