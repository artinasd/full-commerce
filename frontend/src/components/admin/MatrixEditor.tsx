"use client";

import {useState} from "react";
import {Plus, Trash2} from "lucide-react";
import {english, number, photoUrl, store} from "@/lib/store";
import {t} from "@/lib/messages";
import type {Fulfillment, Plan, Product} from "@/lib/types";

const tr=(fa:string,en:string)=>english?en:fa;
const maximum=250;
type Pair={key:string;value:string;swatch:string};
type Draft={key:string;plan?:Plan;name:string;sku:string;price:string;cost:string;compare:string;kind:Fulfillment;options:Pair[];photos:string[]};
function draft(plan:Plan,cost:number|null):Draft{
  return {key:plan.id,plan,name:plan.name,sku:plan.sku||"",price:String(plan.price_irr),cost:String(cost??""),
    compare:String(plan.compare_at_price_irr??""),kind:plan.fulfillment,
    options:Object.entries(plan.options).map(([key,value])=>({key,value,swatch:plan.swatches[key]||""})),photos:plan.photo_ids};
}
const signature=(pairs:Pair[])=>JSON.stringify(pairs.map(p=>[p.key,p.value]).sort());
const prices={price:tr("فروش · ریال","Price · IRR"),cost:tr("هزینه · ریال","Cost · IRR"),compare:tr("قبل از تخفیف · ریال","Compare at · IRR")};
const columns=Object.keys(prices) as (keyof typeof prices)[];

export function MatrixEditor({product:p,costs,save}:{product:Product;costs:Record<string,number|null>;save:(rows:object[])=>Promise<void>}){
  const [offset,setOffset]=useState(0);
  const initial=(start:number)=>p.plans.slice(start,start+maximum).map(v=>draft(v,costs[v.id]));
  const [rows,setRows]=useState(()=>initial(0));
  const [axes,setAxes]=useState([{name:"",values:""}]);
  const [issue,setIssue]=useState("");
  const [bulk,setBulk]=useState({price:"",cost:"",compare:""});
  const [prefix,setPrefix]=useState("");
  const [kind,setKind]=useState<Fulfillment>(store.commerce.fulfillments[0]);
  function update(i:number,values:Partial<Draft>){setRows(rows.map((r,j)=>i===j?{...r,...values}:r))}
  function generate(){
    setIssue("");
    const seen=new Set<string>();
    let combinations:Pair[][]=[[]];
    for(const axis of axes){
      const name=axis.name.trim();
      const values=Array.from(new Set(axis.values.split(/[,،]/).map(s=>s.trim()).filter(Boolean)));
      if(!name||name.includes(":")||!values.length||seen.has(name)){
        setIssue(tr("نام هر محور باید یکتا باشد و حداقل یک گزینه داشته باشد.","Each axis needs a unique name and at least one choice."));return;
      }
      seen.add(name);
      if(combinations.length*values.length>maximum){
        setIssue(tr("در هر نوبت حداکثر ۲۵۰ ترکیب بسازید.","Generate up to 250 combinations per batch."));return;
      }
      combinations=combinations.flatMap(old=>values.map(value=>[...old,{key:name,value,swatch:""}]));
    }
    const existing=new Set(rows.map(r=>signature(r.options)));
    for(const plan of p.plans)if(!rows.some(row=>row.plan?.id===plan.id))existing.add(signature(draft(plan,null).options));
    const added=combinations.filter(pairs=>!existing.has(signature(pairs))).map((options,i)=>({
      ...bulk,options,kind,photos:[],key:crypto.randomUUID(),sku:prefix?prefix+"-"+(i+1):"",name:options.map(v=>v.value).join(" · ")
    }));
    if(!added.length){setIssue(tr("این ترکیب‌ها از قبل وجود دارند.","All combinations already exist."));return}
    if(rows.length+added.length>maximum){setIssue(tr("یک دستهٔ تازه برای ثبت تنوع‌ها باز کنید.","Start a fresh batch for these variants."));return}
    setRows([...rows,...added]);
  }
  return <section className="ct-stack">
    <h3>{tr("تنوع‌های کالا","Variants")} · {number(rows.length)}</h3>
    {p.plans.length>0&&<div className="ct-line">
      {Array.from({length:Math.ceil(p.plans.length/maximum)},(_,i)=><button type="button" key={i} aria-pressed={offset===i*maximum}
        onClick={()=>{setOffset(i*maximum);setRows(initial(i*maximum))}}>{number(i+1)}</button>)}
      <button type="button" onClick={()=>{setOffset(p.plans.length);setRows([])}}>{tr("دستهٔ تازه","New batch")}</button>
    </div>}
    <div className="ct-grid">{columns.map(k=><label key={k}>{prices[k]}
      <input type="number" min={k==="price"?1:0} max={Number.MAX_SAFE_INTEGER} value={bulk[k]} onChange={e=>setBulk({...bulk,[k]:e.target.value})}/>
    </label>)}</div>
    <div className="ct-line">
      <button type="button" disabled={!rows.length||!columns.some(k=>bulk[k])} onClick={()=>{
        const values=Object.fromEntries(columns.filter(k=>bulk[k]).map(k=>[k,bulk[k]]));
        setRows(rows.map(row=>({...row,...values})));
      }}>{tr("اعمال قیمت‌ها روی تمام ردیف‌های این صفحه","Apply filled prices to this page")}</button>
    </div>
    <details className="ct-builder">
      <summary>{tr("ساخت خودکار ترکیب‌ها","Generate combinations")}</summary>
      <div className="ct-stack">
        <div className="ct-grid">
          <label>{tr("پیشوند SKU اختیاری","Optional SKU prefix")}<input dir="ltr" value={prefix} onChange={e=>setPrefix(e.target.value)}/></label>
          <label>{t("delivery")}<select value={kind} onChange={e=>setKind(e.target.value as Fulfillment)}>
            {store.commerce.fulfillments.map(v=><option key={v} value={v}>{t(v==="account"?"credentials":v)}</option>)}
          </select></label>
        </div>
        {axes.map((a,i)=><div className="ct-line" key={i}>
          <label>{tr("محور","Axis")}<input maxLength={60} placeholder={tr("رنگ","Color")} value={a.name} onChange={e=>setAxes(axes.map((v,j)=>j===i?{...v,name:e.target.value}:v))}/></label>
          <label>{tr("گزینه‌ها با ویرگول","Choices, comma separated")}<input placeholder={tr("کرم، آبی","Cream, Blue")} value={a.values} onChange={e=>setAxes(axes.map((v,j)=>j===i?{...v,values:e.target.value}:v))}/></label>
          <button type="button" className="ct-remove" aria-label={tr("حذف محور","Remove axis")} disabled={axes.length===1} onClick={()=>setAxes(axes.filter((_,j)=>i!==j))}><Trash2 size={16}/></button>
        </div>)}
        <div className="ct-line">
          <button type="button" disabled={axes.length>=6} onClick={()=>setAxes([...axes,{name:"",values:""}])}><Plus size={16}/>{tr("محور دیگر","Add axis")}</button>
          <button type="button" onClick={generate}>{tr("پیش‌نمایش ترکیب‌ها","Preview combinations")}</button>
        </div>
      </div>
    </details>
    {issue&&<p role="alert">{issue}</p>}
    {!!rows.length&&<form className="ct-stack" onSubmit={event=>{
      event.preventDefault();
      const data=new FormData(event.currentTarget);
      const edits=rows.map(r=>{
        const get=(k:string)=>String(data.get(r.key+k)||"").trim();
        return {
          id:r.plan?.id, product_id:p.id, name:r.name, sku:r.sku||null, barcode:get("barcode")||null, fulfillment:r.kind,
          is_active:data.has(r.key+"active"),sort_order:Number(get("order")),price_irr:Number(r.price),
          compare_at_price_irr:r.compare?Number(r.compare):null,cost_irr:r.cost?Number(r.cost):null,
          duration_days:Number(get("days")), price_usdt:get("usdt")||r.plan?.price_usdt||"0",
          weight_g:Number(get("weight"))||null,dimensions_mm:["x","y","z"].map(get).filter(Boolean).map(Number),
          photo_ids:r.photos,options:Object.fromEntries(r.options.map(o=>[o.key.trim(),o.value.trim()])),
          swatches:Object.fromEntries(r.options.filter(o=>o.swatch).map(o=>[o.key.trim(),o.swatch])),
        };
      });
      if(edits.some((e,i)=>Object.keys(e.options).length!==rows[i].options.length||![0,3].includes(e.dimensions_mm.length))){
        setIssue(tr("محورها باید یکتا باشند. ابعاد را کامل وارد کنید.","Use unique axes and fill all three dimensions."));return;
      }
      setIssue("");void save(edits);
    }}>
      {rows.map((r,i)=>{
        const plan=r.plan;
        function option(j:number,patch:Partial<Pair>){update(i,{options:r.options.map((o,k)=>j===k?{...o,...patch}:o)})}
        return <details key={r.key} className="ct-row" open={!plan||undefined}>
          <summary><bdi>{r.name}</bdi> · {number(Number(r.price))} IRR · {plan?t("stock")+" "+number(plan.stock):tr("جدید","New")}</summary>
          <div className="ct-grid">
            <label>{t("name")}<input maxLength={120} required value={r.name} onChange={e=>update(i,{name:e.target.value})}/></label>
            <label>SKU<input dir="ltr" maxLength={80} value={r.sku} onChange={e=>update(i,{sku:e.target.value})}/></label>
            <label>{tr("بارکد","Barcode")}<input dir="ltr" name={r.key+"barcode"} maxLength={80} defaultValue={plan?.barcode||""}/></label>
            {columns.map(k=><label key={k}>{prices[k]}<input type="number" max={Number.MAX_SAFE_INTEGER} min={k==="price"?1:0} required={k==="price"} value={r[k]} onChange={e=>update(i,{[k]:e.target.value})}/></label>)}
            {store.providers.includes("crypto")&&<label>{t("tokenPrice")}<input type="number" step="0.01" min={store.currency==="USDT"?"0.01":"0"} name={r.key+"usdt"} defaultValue={plan?.price_usdt||"0"}/></label>}
            {["account","download"].includes(r.kind)&&<label>{t("days")}<input type="number" name={r.key+"days"} required min={1} max={36500} defaultValue={plan?.duration_days??30}/></label>}
            <label>{tr("ترتیب","Order")}<input type="number" name={r.key+"order"} defaultValue={plan?.sort_order??offset+i}/></label>
            <label>{tr("وزن · گرم","Weight · g")}<input type="number" min={1} name={r.key+"weight"} defaultValue={plan?.weight_g||""}/></label>
            {["x","y","z"].map((k,j)=><label key={k}>{(english?["Length","Width","Height"]:["طول","عرض","ارتفاع"])[j]} · mm<input name={r.key+k} type="number" min={1} defaultValue={plan?.dimensions_mm[j]}/></label>)}
            <label className="ct-check"><input name={r.key+"active"} type="checkbox" defaultChecked={plan?.is_active??true}/>{t("active")}</label>
          </div>
          {r.options.map((o,j)=><div key={j} className="ct-line">
            <label>{tr("محور","Axis")}<input maxLength={60} value={o.key} required onChange={e=>option(j,{key:e.target.value})}/></label>
            <label>{tr("مقدار","Value")}<input maxLength={80} value={o.value} required onChange={e=>option(j,{value:e.target.value})}/></label>
            <label>{tr("کد رنگ اختیاری","Optional swatch")}<input dir="ltr" placeholder="#RRGGBB" pattern="#[a-fA-F0-9]{6}" value={o.swatch} onChange={e=>option(j,{swatch:e.target.value})}/></label>
            <button type="button" aria-label={tr("حذف محور","Remove axis")} className="ct-remove" onClick={()=>update(i,{options:r.options.filter((_,k)=>k!==j)})}><Trash2 size={16}/></button>
          </div>)}
          <div className="ct-line">
            <button type="button" disabled={r.options.length>=6} onClick={()=>update(i,{options:[...r.options,{key:"",value:"",swatch:""}]})}>{tr("افزودن محور","Add axis")}</button>
            {!plan&&<button type="button" className="ct-remove" onClick={()=>setRows(rows.filter(v=>v!==r))}>{tr("حذف ردیف","Remove row")}</button>}
          </div>
          {p.photos.length>0&&<fieldset>
            <legend>{tr("تصاویر را به ترتیب انتخاب کنید. اولین تصویر روی جلد است","Gallery in selection order, first image is the cover")}</legend>
            <div className="ct-line">{p.photos.map(photo=><label className="ct-check" key={photo.id}>
              <input type="checkbox" checked={r.photos.includes(photo.id)} onChange={e=>update(i,{photos:e.target.checked?[...r.photos,photo.id]:r.photos.filter(v=>v!==photo.id)})}/>
              <img src={photoUrl(photo.id,true)} alt={photo.alt||p.name} width={48} height={48}/>{r.photos.includes(photo.id)&&number(r.photos.indexOf(photo.id)+1)}
            </label>)}</div>
          </fieldset>}
        </details>;
      })}
      <button>{tr("ذخیرهٔ تنوع‌ها","Save variants")} · {number(rows.length)}</button>
    </form>}
  </section>;
}
