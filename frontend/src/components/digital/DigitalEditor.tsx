"use client";

import { useState, type FormEvent } from "react";

import { FileUploader, type StoredFile } from "@/components/digital/FileUploader";
import { ApiError, apiFetch } from "@/lib/api";
import { date, english, industryEnabled, number } from "@/lib/store";

type Version = {id:string; label:string; created_at:string; limit:number|null; files:StoredFile[]};
type Versions = {current:string|null; more:boolean; versions:Version[]};
type StoredFiles = {items:StoredFile[]; more:boolean};
const text = (fa: string, en: string) => english ? en : fa;

export function DigitalEditor({planId, onPublished}:{planId:string; onPublished:()=>void}) {
  const advanced = industryEnabled("digital");
  const base = "/admin/digital/plans/" + planId + "/versions";
  const [files, setFiles] = useState<StoredFile[]>([]);
  const [versions, setVersions] = useState<Versions>();
  const [stored, setStored] = useState<StoredFiles>();
  const [storedPage, setStoredPage] = useState(1);
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function run(action:()=>Promise<void>) {
    setBusy(true); setError(""); setMessage("");
    try { await action(); }
    catch { setError(text("ثبت تغییر ناموفق بود. دسترسی و فایل‌ها را بررسی کنید.", "Unable to save. Check permissions and your files.")); }
    finally { setBusy(false); }
  }

  async function load(next: number) {
    setVersions(await apiFetch<Versions>(base + "?page=" + next));
    setPage(next);
  }

  async function loadFiles(next: number) {
    setStored(await apiFetch<StoredFiles>("/admin/digital/files?page="+next));
    setStoredPage(next);
  }

  function addFile(file: StoredFile) {
    setFiles(current=>!advanced ? [file] : current.some(item=>item.id===file.id) ? current : [...current,file]);
  }

  async function publish(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    await run(async()=>{
      const limit = data.get("limit");
      await apiFetch(base, {method:"POST", body:JSON.stringify({
        label:data.get("label") || files[0]?.filename.slice(0, 80),
        file_ids:files.map(file=>file.id), download_limit:limit ? Number(limit) : null,
      })});
      setFiles([]);
      setMessage(text("نسخه برای خریدهای جدید منتشر شد.", "Version published for new purchases."));
      if (advanced) await load(1);
      else onPublished();
    });
  }

  return <div className="m-stack">
    <FileUploader planId={planId} onUploaded={addFile}/>
    {advanced && <div className="m-stack">
      <button type="button" disabled={busy} onClick={()=>void run(()=>loadFiles(1))}>
        {text("انتخاب از فایل‌های ذخیره‌شده", "Choose stored files")}
      </button>
      {stored && <>
        {!stored.items.length && <p>{text("هنوز فایلی ذخیره نشده است.", "No files are stored yet.")}</p>}
        <ul className="m-stack">
          {stored.items.map(file=><li className="m-row" key={file.id}>
            <bdi>{file.filename}</bdi>
            <button type="button" disabled={files.some(item=>item.id===file.id)} onClick={()=>addFile(file)}>
              {text("افزودن به نسخه", "Add to version")}
            </button>
          </li>)}
        </ul>
        <div className="m-row">
          {storedPage>1 && <button type="button" disabled={busy} onClick={()=>void run(()=>loadFiles(storedPage-1))}>{text("قبلی", "Previous")}</button>}
          {stored.more && <button type="button" disabled={busy} onClick={()=>void run(()=>loadFiles(storedPage+1))}>{text("بعدی", "Next")}</button>}
        </div>
      </>}
    </div>}
    {!!files.length && <form className="m-stack" onSubmit={publish}>
      <ul className="m-stack">
        {files.map(file=><li key={file.id} className="m-row">
          <bdi>{file.filename}</bdi>
          <button type="button" onClick={()=>setFiles(current=>current.filter(item=>item.id!==file.id))}>
            {text("حذف از نسخه", "Remove from version")}
          </button>
        </li>)}
      </ul>
      {advanced && <div className="m-row">
        <label>{text("نام نسخه", "Version label")}<input name="label" maxLength={80} required/></label>
        <label>{text("سقف دریافت هر فایل", "Download limit per file")}<input name="limit" type="number" min={1} max={10000}/></label>
      </div>}
      <button className="m-primary" disabled={busy}>{text("انتشار فایل‌ها", "Publish files")}</button>
    </form>}
    {advanced && <div className="m-stack">
      <button type="button" disabled={busy} onClick={()=>void run(()=>load(1))}>
        {text("نمایش نسخه‌های منتشرشده", "Show published versions")}
      </button>
      {versions && <>
        <ul className="m-stack">
          {versions.versions.map(version=><li key={version.id} className="m-card">
            <strong><bdi>{version.label}</bdi></strong> · {date(version.created_at)}
            <p>{version.files.map(file=>file.filename).join("، ")}</p>
            <p>{text("سقف دریافت", "Download limit")} · {version.limit ? number(version.limit) : text("نامحدود", "Unlimited")}</p>
            <div className="m-row">
              {versions.current===version.id
                ? <span>{text("نسخهٔ فعلی", "Current version")}</span>
                : <button type="button" disabled={busy} onClick={()=>void run(async()=>{
                    await apiFetch(base+"/"+version.id+"/activate", {method:"POST"});
                    await load(page);
                  })}>{text("انتشار مجدد", "Republish")}</button>}
              <button type="button" disabled={busy} onClick={()=>setFiles(version.files)}>
                {text("ایجاد نسخه از این فایل‌ها", "Use files in a new version")}
              </button>
            </div>
          </li>)}
        </ul>
        <div className="m-row">
          {page>1 && <button type="button" disabled={busy} onClick={()=>void run(()=>load(page-1))}>{text("قبلی", "Previous")}</button>}
          {versions.more && <button type="button" disabled={busy} onClick={()=>void run(()=>load(page+1))}>{text("بعدی", "Next")}</button>}
        </div>
      </>}
    </div>}
    {message && <p role="status">{message}</p>}
    {error && <p role="alert">{error}</p>}
  </div>;
}

export function LicenseEditor({planId, inventory, catalog}:{planId:string; inventory:boolean; catalog:boolean}) {
  const [policy,setPolicy] = useState<{access_days:number|null}>();
  const [notice,setNotice] = useState("");
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  const path = "/admin/digital/plans/" + planId + "/license-policy";

  async function run(action:()=>Promise<void>) {
    setBusy(true); setError(""); setNotice("");
    try { await action(); }
    catch (issue) {
      setError(issue instanceof ApiError && issue.status === 409
        ? text("کلید تکراری است. موجودی تغییر نکرد.", "Duplicate code. Inventory was unchanged.")
        : text("ثبت تغییر ناموفق بود.", "Unable to save."));
    } finally { setBusy(false); }
  }

  return <div className="m-stack">
    {inventory && <form className="m-stack" onSubmit={event=>{
      event.preventDefault();
      const form = event.currentTarget;
      const input = new FormData(form);
      const field = input.get("kind")==="gift_code" ? "gift_code" : "license_key";
      const items = String(input.get("items") || "").split(/\r?\n/).map(code=>code.trim()).filter(Boolean);
      if (!items.length) return;
      void run(async()=>{
        const result = await apiFetch<{added:number}>("/admin/inventory", {
          method:"POST", body:JSON.stringify({plan_id:planId, items:items.map(code=>({[field]:code}))}),
        });
        form.reset();
        setNotice(text("موجودی افزوده شد", "Stock added") + " · " + number(result.added));
      });
    }}>
      <label>{text("نوع کد", "Code type")}<select name="kind">
        <option value="license_key">{text("کلید مجوز", "License key")}</option>
        <option value="gift_code">{text("کد هدیه", "Gift code")}</option>
      </select></label>
      <label>{text("کدها، هر کد در یک سطر", "Codes, one per line")}
        <textarea name="items" required dir="ltr" rows={4} maxLength={500_000} autoComplete="off" spellCheck={false}/>
      </label>
      <button className="m-primary" disabled={busy}>{text("افزودن کدها", "Import codes")}</button>
    </form>}
    {catalog && !policy && <button type="button" disabled={busy} onClick={()=>void run(async()=>{
      setPolicy(await apiFetch<{access_days:number|null}>(path));
    })}>{text("تنظیم اعتبار کد", "Configure access expiry")}</button>}
    {catalog && policy && <form className="m-row" onSubmit={event=>{
      event.preventDefault();
      const input = new FormData(event.currentTarget).get("access");
      void run(async()=>{
        setPolicy(await apiFetch<{access_days:number|null}>(path,{
          method:"PUT", body:JSON.stringify({access_days:input ? Number(input) : null}),
        }));
        setNotice(text("اعتبار دسترسی ذخیره شد.", "Access policy saved."));
      });
    }}>
      <label>{text("مدت دسترسی به روز، خالی یعنی نامحدود", "Access in days, blank for unlimited")}
        <input type="number" name="access" min={1} max={36500} defaultValue={policy.access_days ?? ""}/>
      </label>
      <button className="m-primary" disabled={busy}>{text("ذخیره", "Save")}</button>
    </form>}
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert">{error}</p>}
  </div>;
}
