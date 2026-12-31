"use client";

import { useState } from "react";

import { ApiError, apiFetch } from "@/lib/api";
import { english, number, store } from "@/lib/store";

export type StoredFile = {id:string; filename:string; size_bytes:number; content_type:string};
type Upload = {id:string; offset_bytes:number; size_bytes:number; chunk_bytes:number};

function storageKey(file: File, planId?: string) {
  return ["private-upload", store.id, planId || "library", file.name, file.size, file.lastModified].join(":");
}

function readResume(key: string) {
  try { return sessionStorage.getItem(key); } catch { return null; }
}

function saveResume(key: string, id?: string) {
  try {
    if (id) sessionStorage.setItem(key, id);
    else sessionStorage.removeItem(key);
  } catch { /* Uploads can continue without browser storage. */ }
}

export function FileUploader({planId, onUploaded}:{planId?:string; onUploaded:(file:StoredFile)=>void}) {
  const [file, selectFile] = useState<File>();
  const [offset, setOffset] = useState(0);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [finishing, setFinishing] = useState(false);
  const [error, setError] = useState("");

  async function send() {
    if (!file?.size || busy) return;
    setBusy(true);
    setDone(false);
    setError("");
    const key = storageKey(file, planId);
    const base = "/admin/digital/uploads";
    try {
      let upload: Upload | undefined;
      const recent = readResume(key);
      if (recent) {
        try {
          upload = await apiFetch<Upload>(base + "/" + recent);
        } catch (issue) {
          if (!(issue instanceof ApiError) || issue.status !== 404) throw issue;
          saveResume(key);
        }
      }
      if (!upload) {
        upload = await apiFetch<Upload>(base, {method:"POST", body:JSON.stringify({
          filename:file.name, size_bytes:file.size, content_type:file.type || "application/octet-stream",
          plan_id:planId,
        })});
        saveResume(key, upload.id);
      }
      const path = base + "/" + upload.id;
      setOffset(upload.offset_bytes);
      let retries = 0;
      while (upload.offset_bytes < file.size) {
        const start: number = upload.offset_bytes;
        const bytes = file.slice(start, start + upload.chunk_bytes);
        try {
          upload = await apiFetch<Upload>(path + "?offset=" + start, {
            method:"PATCH", headers:{"Content-Type":"application/octet-stream"}, body:bytes,
          });
          retries = 0;
        } catch (issue) {
          if (retries++ >= 2 || (issue instanceof ApiError && ![409, 502, 503, 504].includes(issue.status))) throw issue;
          upload = await apiFetch<Upload>(path);
          if (upload.offset_bytes > start) retries = 0;
        }
        setOffset(upload.offset_bytes);
      }
      setFinishing(true);
      const complete = await apiFetch<StoredFile>(path + "/finish", {method:"POST"});
      saveResume(key);
      setDone(true);
      onUploaded(complete);
    } catch (issue) {
      setError(issue instanceof ApiError && issue.status === 413
        ? (english ? "The file exceeds the configured size limit." : "حجم فایل از سقف تنظیم‌شده بیشتر است.")
        : (english ? "Upload interrupted. Retry with the same file to resume." : "بارگذاری متوقف شد. برای ادامه، همین فایل را دوباره انتخاب و تلاش کنید."));
    } finally {
      setFinishing(false);
      setBusy(false);
    }
  }

  return <div className="m-stack">
    <label>{english ? "Private file" : "فایل خصوصی"}
      <input type="file" disabled={busy} onChange={event=>{
        selectFile(event.target.files?.[0]);
        setDone(false); setOffset(0); setError("");
      }}/>
    </label>
    <div className="m-row">
      <button type="button" className="m-secondary" onClick={()=>void send()} disabled={!file?.size || busy || done}>
        {error ? (english ? "Resume upload" : "ادامهٔ بارگذاری") : (english ? "Upload file" : "بارگذاری فایل")}
      </button>
      {file && (busy || offset > 0) && <>
        <progress value={offset} max={file.size} aria-label={english ? "Upload progress" : "پیشرفت بارگذاری"}/>
        <span>{number(Math.floor(offset / file.size * 100))}٪</span>
      </>}
    </div>
    {finishing && <p role="status">{english ? "Saving to private storage…" : "در حال ذخیره در فضای خصوصی…"}</p>}
    {done && <p role="status">{english ? "File is ready." : "فایل آماده است."}</p>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
