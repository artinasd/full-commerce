"use client";

import { useEffect, useState, type FormEvent } from "react";
import { apiFetch } from "@/lib/api";
import { date, number } from "@/lib/store";

type Target = "products" | "categories" | "brands" | "variants";
type Kind = "percentage" | "fixed" | "free_shipping" | "buy_x_get_y" | "bundle";
type Option = { id: string; name: string };
type Rules = {
  kind: Kind;
  value: number;
  targets: Record<Target, string[]>;
  minimum_irr: number;
  maximum_irr: number | null;
  customer_limit: number | null;
  global_limit: number | null;
  first_purchase: boolean;
  segments: string[];
  stackable: boolean;
  buy_get: { buy_quantity: number; reward_quantity: number; reward_bps: number; reward_variants: string[] } | null;
  bundle: { variants: Record<string, number>; price_irr: number } | null;
};
type Campaign = {
  id?: string;
  revision?: number;
  title: string;
  code: string | null;
  enabled: boolean;
  priority: number;
  starts_at: string | null;
  ends_at: string | null;
  rules: Rules;
};
type Report = {
  start: string;
  end: string;
  more: boolean;
  items: { id: string; title: string; orders: string; quota_used: number; merchandise_irr: string;
    freight_irr: string; reversed_merchandise_irr: string; reversed_freight_irr: string }[];
};

const path = "/admin/promotions";
const kinds: Record<Kind, string> = {
  percentage: "درصدی", fixed: "مبلغ ثابت", free_shipping: "ارسال رایگان",
  buy_x_get_y: "خرید با هدیه", bundle: "بسته با قیمت مشخص",
};
const targets: Record<Target, string> = { products: "کالاها", categories: "دسته‌ها", brands: "برندها", variants: "مدل‌ها" };
const defaults: Campaign = {
  title: "", code: null, enabled: false, priority: 0, starts_at: null, ends_at: null,
  rules: {
    kind: "percentage", value: 1000, minimum_irr: 0, maximum_irr: null, customer_limit: null, global_limit: null,
    first_purchase: false, segments: [], stackable: false, targets: { products: [], categories: [], brands: [], variants: [] },
    buy_get: null, bundle: null,
  },
};

function localDate(value: string | null) {
  if (!value) return "";
  const parsed = new Date(value);
  return new Date(parsed.getTime() - parsed.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

function Choices({ label, chosen, options, change }: {
  label: string; chosen: string[]; options: Option[]; change: (ids: string[]) => void;
}) {
  return <div className="m-stack">
    <label className="m-field">{label}
      <select value="" onChange={event=>{ if (event.target.value) change([...chosen,event.target.value]); }}>
        <option value="">انتخاب</option>
        {options.filter(option=>!chosen.includes(option.id)).map(option=><option key={option.id} value={option.id}>{option.name}</option>)}
      </select>
    </label>
    {chosen.map(id=><div key={id} className="m-between">
      <bdi>{options.find(item=>item.id===id)?.name || id}</bdi>
      <button type="button" className="m-plain" onClick={()=>change(chosen.filter(item=>item!==id))}>حذف</button>
    </div>)}
  </div>;
}

function CampaignEditor({ campaign, close, saved }: { campaign: Campaign; close: () => void; saved: () => void }) {
  const [form,setForm] = useState(campaign);
  const [options,setOptions] = useState<Record<Target, Option[]>>({products:[],categories:[],brands:[],variants:[]});
  const [optionNames,setOptionNames] = useState<Record<string, string>>({});
  const [search,setSearch] = useState("");
  const [segments,setSegments] = useState(campaign.rules.segments.join("، "));
  const [message,setMessage] = useState("");
  const [busy,setBusy] = useState(false);
  const rule = form.rules;
  const update = (patch: Partial<Campaign>) => setForm(value=>({...value,...patch}));
  const change = (patch: Partial<Rules>) => setForm(value=>({...value,rules:{...value.rules,...patch}}));

  useEffect(()=>{
    const controller = new AbortController();
    const timer = setTimeout(()=>{
      apiFetch<Record<Target,Option[]>>(path+"/options?q="+encodeURIComponent(search),{signal:controller.signal})
        .then(result=>{
          setOptions(result);
          setOptionNames(names=>({...names,...Object.fromEntries(Object.values(result).flat().map(x=>[x.id,x.name]))}));
        }).catch(()=>{if(!controller.signal.aborted) setMessage("جست‌وجوی کالا ناموفق بود.");});
    },250);
    return ()=>{clearTimeout(timer);controller.abort();};
  },[search]);

  function namedOptions(key: Target, ids: string[]) {
    return [...options[key], ...ids.filter(id=>!options[key].some(item=>item.id===id))
      .map(id=>({id,name:optionNames[id] || id}))];
  }

  function chooseKind(kind: Kind) {
    change({kind,value:kind==="fixed" ? 10000 : kind==="percentage" ? 1000 : 0,
      buy_get:kind==="buy_x_get_y" ? {buy_quantity:1,reward_quantity:1,reward_bps:10000,reward_variants:[]} : null,
      bundle:kind==="bundle" ? {price_irr:100000,variants:{}} : null});
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if(busy) return;
    const {id,revision,...input} = form;
    const payload = {...input,code:input.code?.trim().toUpperCase() || null,rules:{
      ...rule,segments:segments.split(/[،,]/).map(value=>value.trim()).filter(Boolean),
    }};
    setBusy(true);setMessage("");
    try {
      await apiFetch(id?`${path}/${id}?revision=${revision}`:path,{method:id?"PUT":"POST",body:JSON.stringify(payload)});
      saved();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "ذخیرهٔ کمپین ناموفق بود.");
      setBusy(false);
    }
  }

  return <form className="m-card m-stack" onSubmit={submit}>
    <h3>{campaign.id ? "ویرایش کمپین" : "کمپین جدید"}</h3>
    <fieldset className="m-stack" disabled={busy}>
      <div className="m-row">
        <label className="m-field">نام کمپین<input required maxLength={120} value={form.title}
          onChange={event=>update({title:event.target.value})}/></label>
        <label className="m-field">کد تخفیف (خالی برای اعمال خودکار)<input dir="ltr" maxLength={40}
          pattern="[A-Za-z0-9_\-]+" value={form.code || ""} onChange={event=>update({code:event.target.value})}/></label>
      </div>
      <div className="m-row">
        <label className="m-field">نوع تخفیف<select value={rule.kind} onChange={event=>chooseKind(event.target.value as Kind)}>
          {Object.entries(kinds).map(([kind,label])=><option key={kind} value={kind}>{label}</option>)}
        </select></label>
        {rule.kind==="percentage" && <label className="m-field">درصد تخفیف<input required type="number" min="0.01" max="100"
          step="0.01" value={rule.value/100} onChange={event=>change({value:Math.round(Number(event.target.value)*100)})}/></label>}
        {rule.kind==="fixed" && <label className="m-field">مبلغ تخفیف (ریال)<input required type="number" min="1"
          max={Number.MAX_SAFE_INTEGER} value={rule.value || ""} onChange={event=>change({value:Number(event.target.value)})}/></label>}
        <label className="m-field">اولویت (بیشتر زودتر اعمال می‌شود)<input required type="number" min="-10000" max="10000"
          value={form.priority} onChange={event=>update({priority:Number(event.target.value)})}/></label>
      </div>
      <div className="m-row">
        <label className="m-field">شروع (زمان دستگاه)<input dir="ltr" type="datetime-local" value={localDate(form.starts_at)}
          onChange={event=>update({starts_at:event.target.value ? new Date(event.target.value).toISOString() : null})}/></label>
        <label className="m-field">پایان (زمان دستگاه)<input dir="ltr" type="datetime-local" value={localDate(form.ends_at)}
          onChange={event=>update({ends_at:event.target.value ? new Date(event.target.value).toISOString() : null})}/></label>
      </div>
      <div className="m-row">
        <label className="m-check"><input type="checkbox" checked={form.enabled} onChange={event=>update({enabled:event.target.checked})}/> فعال</label>
        <label className="m-check"><input type="checkbox" checked={rule.stackable} onChange={event=>change({stackable:event.target.checked})}/> قابل جمع با تخفیف‌های قابل ترکیب</label>
        <label className="m-check"><input type="checkbox" checked={rule.first_purchase} onChange={event=>change({first_purchase:event.target.checked})}/> فقط نخستین خرید</label>
      </div>
      <details open={rule.kind==="buy_x_get_y" || rule.kind==="bundle" ? true : undefined}>
        <summary>شرایط کالا و مشتری</summary>
        <div className="m-stack">
          <label className="m-field">جست‌وجوی نام کالا، مدل، دسته یا برند<input maxLength={100} value={search}
            onChange={event=>setSearch(event.target.value)}/></label>
          <div className="m-row">{(Object.keys(targets) as Target[]).map(key=><Choices key={key} label={targets[key]}
            chosen={rule.targets[key]} options={namedOptions(key,rule.targets[key])}
            change={ids=>change({targets:{...rule.targets,[key]:ids}})}/>)}</div>
          <label className="m-field">برچسب مشتری (با ویرگول جدا کنید)<input maxLength={825} value={segments}
            onChange={event=>setSegments(event.target.value)}/></label>
          {rule.buy_get && <div className="m-stack">
            <Choices label="مدل‌های هدیه" chosen={rule.buy_get.reward_variants} options={namedOptions("variants",rule.buy_get.reward_variants)}
              change={ids=>change({buy_get:{...rule.buy_get!,reward_variants:ids}})}/>
            <div className="m-row">
              <label className="m-field">تعداد خرید<input required type="number" min="1" max="1000" value={rule.buy_get.buy_quantity}
                onChange={event=>change({buy_get:{...rule.buy_get!,buy_quantity:Number(event.target.value)}})}/></label>
              <label className="m-field">تعداد هدیه<input required type="number" min="1" max="1000" value={rule.buy_get.reward_quantity}
                onChange={event=>change({buy_get:{...rule.buy_get!,reward_quantity:Number(event.target.value)}})}/></label>
              <label className="m-field">درصد تخفیف هدیه<input required type="number" min="0.01" max="100" step="0.01"
                value={rule.buy_get.reward_bps/100} onChange={event=>change({buy_get:{...rule.buy_get!,reward_bps:Math.round(Number(event.target.value)*100)}})}/></label>
            </div>
            <small>خریدار باید مدل‌های هدیه را در سبد خود بگذارد.</small>
          </div>}
          {rule.bundle && <div className="m-stack">
            <Choices label="مدل‌های بسته" chosen={Object.keys(rule.bundle.variants)} options={namedOptions("variants",Object.keys(rule.bundle.variants))}
              change={ids=>change({bundle:{...rule.bundle!,variants:Object.fromEntries(ids.map(id=>[id,rule.bundle!.variants[id] || 1]))}})}/>
            <div className="m-row">
              {Object.entries(rule.bundle.variants).map(([id,quantity])=><label key={id} className="m-field">تعداد {optionNames[id] || id}
                <input required type="number" min="1" max="1000" value={quantity} onChange={event=>change({bundle:{...rule.bundle!,
                  variants:{...rule.bundle!.variants,[id]:Number(event.target.value)}}})}/></label>)}
              <label className="m-field">قیمت بسته (ریال)<input required type="number" min="1" max={Number.MAX_SAFE_INTEGER}
                value={rule.bundle.price_irr} onChange={event=>change({bundle:{...rule.bundle!,price_irr:Number(event.target.value)}})}/></label>
            </div>
          </div>}
        </div>
      </details>
      <div className="m-row">
        <label className="m-field">حداقل سبد (ریال)<input type="number" min="0" max={Number.MAX_SAFE_INTEGER}
          value={rule.minimum_irr || ""} onChange={event=>change({minimum_irr:Number(event.target.value)})}/></label>
        <label className="m-field">سقف تخفیف (ریال)<input type="number" min="1" max={Number.MAX_SAFE_INTEGER}
          value={rule.maximum_irr ?? ""} onChange={event=>change({maximum_irr:event.target.valueAsNumber || null})}/></label>
        <label className="m-field">سقف برای هر مشتری<input type="number" min="1" max="100000"
          value={rule.customer_limit ?? ""} onChange={event=>change({customer_limit:event.target.valueAsNumber || null})}/></label>
        <label className="m-field">سقف کل استفاده<input type="number" min="1" max="100000000"
          value={rule.global_limit ?? ""} onChange={event=>change({global_limit:event.target.valueAsNumber || null})}/></label>
      </div>
      <div className="m-row"><button type="submit">ذخیرهٔ کمپین</button><button type="button" className="m-plain" onClick={close}>بستن</button></div>
    </fieldset>
    {message && <p role="alert">{message}</p>}
  </form>;
}

function CampaignReport() {
  const [stats,setStats] = useState<Report>();
  const [filter,setFilter] = useState({start:"",end:"",page:1});
  const [error,setError] = useState("");
  const [busy,setBusy] = useState(false);
  async function load(page: number) {
    const params = new URLSearchParams({page:String(page)});
    if (filter.start) params.set("start",filter.start);
    if (filter.end) params.set("end",filter.end);
    setBusy(true);setError("");
    try {
      const result = await apiFetch<Report>(path+"/report?"+params);
      setStats(result);setFilter({start:result.start,end:result.end,page});
    } catch (error) {setError(error instanceof Error ? error.message : "گزارش در دسترس نیست.");}
    finally {setBusy(false);}
  }
  const value = (amount: string | number) => new Intl.NumberFormat("fa-IR").format(BigInt(amount));
  return <section className="m-card m-stack" aria-label="گزارش کمپین‌ها">
    <h3>عملکرد کمپین‌ها</h3>
    <form className="m-row" onSubmit={event=>{event.preventDefault();void load(1);}}>
      <label className="m-field">از تاریخ<input type="date" value={filter.start} onChange={event=>setFilter({...filter,start:event.target.value})}/></label>
      <label className="m-field">تا تاریخ<input type="date" value={filter.end} onChange={event=>setFilter({...filter,end:event.target.value})}/></label>
      <button disabled={busy}>نمایش گزارش</button>
    </form>
    {error && <p role="alert">{error}</p>}
    {stats && <>
      <div className="m-table"><table><thead><tr>{["کمپین","سفارش پرداخت‌شده","مصرف سهمیه","تخفیف کالا (ریال)",
        "تخفیف ارسال (ریال)","تخفیف کالاهای مرجوعی (ریال)","تخفیف ارسال‌های مرجوعی (ریال)"].map(label=><th key={label} scope="col">{label}</th>)}</tr></thead>
        <tbody>{stats.items.map(row=><tr key={row.id}><th scope="row">{row.title}</th>
          <td>{value(row.orders)}</td><td>{value(row.quota_used)}</td><td>{value(row.merchandise_irr)}</td>
          <td>{value(row.freight_irr)}</td><td>{value(row.reversed_merchandise_irr)}</td><td>{value(row.reversed_freight_irr)}</td></tr>)}</tbody>
      </table></div>
      <div className="m-row">
        <button type="button" disabled={busy || filter.page===1} onClick={()=>load(filter.page-1)}>قبلی</button>
        <button type="button" disabled={busy || !stats.more} onClick={()=>load(filter.page+1)}>بعدی</button>
      </div>
    </>}
  </section>;
}

export function PromotionCampaigns({ canReport = false }: { canReport?: boolean }) {
  const [listing,setListing] = useState<{items:Campaign[];more:boolean}>({items:[],more:false});
  const [selected,setSelected] = useState<Campaign>();
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  const [page,setPage] = useState(1);
  const [revision,reload] = useState(0);
  useEffect(()=>{
    const controller = new AbortController();
    apiFetch<typeof listing>(path+"?page="+page,{signal:controller.signal}).then(value=>{setListing(value);setError("");})
      .catch(()=>{if(!controller.signal.aborted) setError("فهرست کمپین‌ها در دسترس نیست.");});
    return ()=>controller.abort();
  },[page,revision]);
  return <div dir="rtl" className="m-stack">
    <section className="m-card m-stack">
      <div className="m-between"><h2>کمپین‌های تخفیف سبد</h2><button onClick={()=>{setNotice("");setSelected(defaults);}}>کمپین جدید</button></div>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      <ul className="m-stack">{listing.items.map(campaign=><li className="m-between" key={campaign.id}>
        <div><strong>{campaign.title}</strong><p>{kinds[campaign.rules.kind]} · {campaign.enabled ? "روشن" : "خاموش"}
          {campaign.code ? <> · <bdi>{campaign.code}</bdi></> : " · خودکار"}
          {!!campaign.priority && <> · اولویت {number(campaign.priority)}</>}
          {campaign.starts_at && <> · شروع {date(campaign.starts_at)}</>}
          {campaign.ends_at && <> · پایان {date(campaign.ends_at)}</>}
        </p></div><button onClick={()=>{setNotice("");setSelected(campaign);}}>ویرایش</button>
      </li>)}</ul>
      {!listing.items.length && !error && <p>کمپینی ثبت نشده است.</p>}
      {(page>1 || listing.more) && <div className="m-row"><button disabled={page===1} onClick={()=>setPage(page-1)}>قبلی</button>
        <button disabled={!listing.more} onClick={()=>setPage(page+1)}>بعدی</button></div>}
    </section>
    {selected && <CampaignEditor key={selected.id || "new"} campaign={selected} close={()=>setSelected(undefined)}
      saved={()=>{setSelected(undefined);setNotice("کمپین ذخیره شد.");reload(value=>value+1);}}/>}
    {canReport && <CampaignReport/>}
  </div>;
}
