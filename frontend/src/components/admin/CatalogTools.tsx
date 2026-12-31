"use client";

import { useState, useEffect, useRef, useTransition, type ReactNode } from "react";
import { ArrowDown, ArrowUp, GripVertical, SlidersHorizontal, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { apiFetch } from "@/lib/api";
import { english, store, number } from "@/lib/store";
import type { Product } from "@/lib/types";
import type { Named, Attribute, Category, Navigation } from "@/lib/commerce";
import { MatrixEditor } from "./MatrixEditor";
import "./catalog-tools.css";

const tr = (fa:string,en:string)=>english?en:fa;
const caps = store.commerce;
const groups = {
  categories:tr("دسته‌ها","Categories"), brands:tr("برندها","Brands"),
  collections:tr("مجموعه‌ها","Collections"), attributes:tr("ویژگی‌ها","Attributes"),
  products:tr("مشخصات و تنوع کالا","Product details and variants"),
};
type Group = keyof typeof groups;
type Rules = {category?:string;brand?:string;min_price?:number;max_price?:number;available?:boolean;discount?:boolean};
type Entry = Partial<Category & Attribute> & {rules?:Rules; template?:Record<string,boolean>};
type Meta = {collection_ids:string[];costs:Record<string,number|null>};
const kinds = {
  text:tr("متن","Text"),number:tr("عدد","Number"),boolean:tr("بله یا خیر","Yes or no"),select:tr("تک‌انتخابی","Single select"),
  multi:tr("چندانتخابی","Multiple select"),color:tr("رنگ","Color"),measurement:tr("اندازه","Measurement"),date:tr("تاریخ","Date"),
};
const base = "/admin/catalog";
const str = (f:FormData,k:string)=>String(f.get(k)||"").trim();
const split = (s:string)=>s.split(/[,،\n]/).map(v=>v.trim()).filter(Boolean);

export function CatalogTools({products,query,page,more,state=""}:{products:Product[];query:string;page:number;more:boolean;state?:string}) {
  const panel=useRef<HTMLDetailsElement>(null);
  const [active,setActive] = useState<Group>("products");
  const [choice,choose] = useState("");
  const [nav,setNav] = useState<Navigation>();
  const [revision,setRevision] = useState(0);
  const [error,setError] = useState("");
  const [saved,setSaved] = useState("");
  const [writing,setBusy] = useState(false);
  const [refreshing,transition] = useTransition();
  const busy = refreshing || writing;
  const router = useRouter();
  useEffect(()=>{
    let current=true;
    apiFetch<Navigation>(base).then(res=>{if(current)setNav(res)}).catch(e=>{if(current)setError(e.message)});
    return ()=>{current=false};
  },[]);
  function select(group:Group,id="") {
    setActive(group);choose(id);setSaved("");setError("");
  }
  useEffect(()=>{
    function openDetails(event:Event){
      if(!panel.current||busy)return;
      select("products",(event as CustomEvent<string>).detail);
      panel.current.open=true;
      panel.current.querySelector("summary")?.focus({preventScroll:true});
      panel.current.scrollIntoView({block:"start"});
    }
    window.addEventListener("merchant-edit-variant",openDetails);
    return ()=>window.removeEventListener("merchant-edit-variant",openDetails);
  },[busy]);
  async function send(path:string,body?:object) {
    setBusy(true);setError("");setSaved("");
    try {
      const result=await apiFetch<{id?:string}>(base+path,{method:body?"PUT":"DELETE",body:body?JSON.stringify(body):undefined});
      const definitions=active==="products"?null:await apiFetch<Navigation>(base);
      transition(()=>{
        router.refresh();
        if(definitions){
          setNav(definitions);
          if(path!=="/categories/order")choose(result.id && body?result.id:"");
        }
        setSaved(tr("تغییرات ذخیره شد","Changes saved"));
        setRevision(n=>n+1);
      });
    } catch(e) {setError((e as Error).message)}
    finally {setBusy(false)}
  }
  const product=products.find(p=>p.id===choice);
  const rows=active==="products"?products:nav?.[active]??[];
  const pageLink=(n:number)=>"?section=catalog&state="+state+"&catalog="+encodeURIComponent(query)+"&catalogPage="+n;
  return <section className="catalog-tools-admin">
    <form className="ct-line" role="search">
      <input type="hidden" name="section" value="catalog"/>
      <select aria-label={tr("وضعیت انتشار","Publication")} name="state" defaultValue={state} style={{width:"auto"}}>
        <option value="">{tr("همهٔ محصولات","All products")}</option>
        <option value="published">{tr("منتشر شده","Published")}</option>
        <option value="draft">{tr("پیش‌نویس","Drafts")}</option>
        <option value="scheduled">{tr("زمان‌بندی شده","Scheduled")}</option>
        <option value="archived">{tr("بایگانی","Archived")}</option>
      </select>
      <input type="search" maxLength={120} name="catalog" defaultValue={query} aria-label={tr("جستجوی کالا","Find a product")} placeholder={tr("نام، شناسه یا SKU","Name, slug or SKU")}/>
      <button>{tr("جستجوی کالا","Find product")}</button>
      {(query||state) && <a href="/admin?section=catalog">{tr("پاک کردن","Clear")}</a>}
      {page>1 && <a href={pageLink(page-1)}>{tr("قبلی","Previous")}</a>}
      {more && <a href={pageLink(page+1)}>{tr("بعدی","Next")}</a>}
    </form>
    {(caps.categories||caps.brands||caps.attributes||caps.variants||caps.collections)&&<details className="ct-panel" ref={panel} style={{scrollMarginBlockStart:"100px"}}>
      <summary><SlidersHorizontal size={19} aria-hidden/> {tr("مدیریت کاتالوگ","Catalog management")}</summary>
      <div className="ct-line">
        {(Object.keys(groups) as Group[]).filter(k=>k==="products"||caps[k]).map(k=>
          <button key={k} type="button" disabled={busy} aria-pressed={k===active} onClick={()=>select(k)}>{groups[k]}</button>)}
      </div>
      <label>{groups[active]}
        <select value={choice} disabled={busy} onChange={e=>select(active,e.target.value)}>
          <option value="">{active==="products"?tr("کالا را انتخاب کنید","Choose product"):tr("افزودن مورد جدید","Create new")}</option>
          {rows.map(v=><option key={v.id} value={v.id}>{v.name} · {v.slug}</option>)}
        </select>
      </label>
      <div role="status">{busy?tr("در حال ذخیره…","Saving…"):saved}</div>
      <fieldset disabled={busy} key={active+choice+revision+JSON.stringify(product?.category_ids)+JSON.stringify(product?.plans.map(p=>[p.id,p.price_irr,p.photo_ids]))}>
        {nav && (active==="products" ?
          product && <AssignmentForm product={product} nav={nav} send={send}/> :
          <DefinitionForm group={active} nav={nav} entry={rows.find(v=>v.id===choice) as Entry || {}} send={send}/>)}
      </fieldset>
      {error && <p role="alert">{error}</p>}
    </details>}
  </section>;
}

type Send = (path:string,body?:object)=>Promise<void>;
function Toggle({name,checked,children,value}:{name:string;checked?:boolean;children:ReactNode;value?:string}) {
  return <label className="ct-check"><input type="checkbox" name={name} value={value??"yes"} defaultChecked={checked}/>{children}</label>;
}
function list(rows:Named[],slug=false){
  return rows.map(v=><option key={v.id} value={slug?v.slug:v.id}>{v.name}</option>);
}
function DefinitionForm({group,entry:e,nav,send}:{group:Exclude<Group,"products">;entry:Entry;nav:Navigation;send:Send}) {
  const [kind,setKind] = useState(e.kind??"text");
  const [auto,setAuto] = useState(!!Object.keys(e.rules||{}).length);
  const [replacement,replace]=useState("");
  const parents=nav.categories.filter(v=>v.id!==e.id);
  const path="/"+group;
  const [issue,setIssue]=useState("");
  return <form className="ct-stack" onSubmit={event=>{
    event.preventDefault();
    const f=new FormData(event.currentTarget);
    const data:Entry={id:e.id,name:str(f,"name"),slug:str(f,"slug"),sort_order:Number(f.get("order"))};
    if(group==="attributes"){
      Object.assign(data,{kind,unit:str(f,"unit"),group:str(f,"group"),choices:split(str(f,"choices")),
        comparable:f.has("comparable"),filterable:f.has("filterable"),searchable:f.has("searchable")});
    }else{
      Object.assign(data,{description:str(f,"description"),seo_title:str(f,"seo_title"),seo_description:str(f,"seo_description"),
        icon:str(f,"icon"),image:str(f,"image"),is_active:f.has("active")});
      if(group==="categories"){
        data.parent_id=str(f,"parent")||null;
        if(caps.attributes)data.template=Object.fromEntries(nav.attributes.filter(a=>str(f,a.id)).map(a=>[a.id,str(f,a.id)==="required"]));
      }
      if(group==="collections"){
        const rules:Rules={};
        if(auto){
          for(const k of ["category","brand"] as const)if(str(f,k))rules[k]=str(f,k);
          for(const k of ["min_price","max_price"] as const)if(str(f,k))rules[k]=Number(f.get(k));
          for(const k of ["available","discount"] as const)if(f.has(k))rules[k]=true;
          if(!Object.keys(rules).length){setIssue(tr("یک شرط مشخص کنید","Choose a rule"));return}
        }
        data.rules=rules;
      }
    }
    setIssue("");void send(path,data);
  }}>
    <div className="ct-grid">
      <label>{tr("نام","Name")}<input name="name" required maxLength={group==="brands"?60:100} defaultValue={e.name}/></label>
      <label>{tr("شناسهٔ ثابت در نشانی","Permanent URL slug")}<input name="slug" required readOnly={!!e.id} dir="ltr" maxLength={80} pattern="[a-z0-9][a-z0-9\-]*" defaultValue={e.slug}/></label>
      <label>{tr("ترتیب","Order")}<input name="order" type="number" defaultValue={e.sort_order??0}/></label>
      {group==="attributes"?<>
        <label>{tr("نوع","Type")}<select name="kind" value={kind} onChange={ev=>setKind(ev.target.value as Attribute["kind"])}>
          {Object.entries(kinds).map(([v,title])=><option key={v} value={v}>{title}</option>)}</select></label>
        <label>{tr("گروه مشخصات","Specification group")}<input name="group" defaultValue={e.group}/></label>
        <label>{tr("واحد","Unit")}<input name="unit" required={kind==="measurement"} defaultValue={e.unit}/></label>
        {["select","multi"].includes(kind)&&<label>{tr("گزینه‌ها با ویرگول","Choices, comma separated")}<input name="choices" required defaultValue={e.choices?.join(", ")}/></label>}
        <Toggle name="filterable" checked={e.filterable??true}>{tr("فیلتر","Filter")}</Toggle>
        <Toggle name="searchable" checked={e.searchable??true}>{tr("جستجو","Search")}</Toggle>
        <Toggle name="comparable" checked={e.comparable??true}>{tr("مقایسه","Compare")}</Toggle>
      </>:<>
        <Toggle name="active" checked={e.is_active??true}>{tr("نمایش عمومی","Visible")}</Toggle>
        <label>{tr("توضیحات","Description")}<textarea name="description" defaultValue={e.description}/></label>
        <label>{tr("نشانی تصویر","Image URL")}<input name="image" dir="ltr" defaultValue={e.image}/></label>
        <label>{tr("نشانی آیکون","Icon URL")}<input name="icon" dir="ltr" defaultValue={e.icon}/></label>
        <label>{tr("عنوان سئو","SEO title")}<input name="seo_title" defaultValue={e.seo_title}/></label>
        <label>{tr("توضیح سئو","SEO description")}<textarea name="seo_description" defaultValue={e.seo_description}/></label>
        {group==="categories"&&<label>{tr("دستهٔ مادر","Parent")}<select name="parent" defaultValue={e.parent_id||""}><option value="">—</option>{list(parents)}</select></label>}
      </>}
    </div>
    {group==="categories"&&e.id&&<SiblingOrder key={e.id} entry={e} nav={nav} send={send}/>}
    {group==="categories"&&caps.attributes&&<>
      <h3>{tr("الگوی ویژگی‌های دسته","Category template")}</h3>
      <div className="ct-grid">{nav.attributes.map(a=><label key={a.id}>{a.name}
        <select name={a.id} defaultValue={e.template?.[a.id]?"required":e.template?.[a.id]===false?"optional":""}>
          <option value="">—</option><option value="optional">{tr("اختیاری","Optional")}</option><option value="required">{tr("الزامی","Required")}</option>
        </select></label>)}</div>
    </>}
    {group==="collections"&&<>
      <label>{tr("عضویت","Membership")}<select value={auto?"auto":"manual"} onChange={v=>setAuto(v.target.value==="auto")}>
        <option value="manual">{tr("دستی از بخش مشخصات کالا","Manual from product details")}</option>
        <option value="auto">{tr("مطابق همهٔ شرط‌ها","Match all rules")}</option>
      </select></label>
      {auto&&<div className="ct-grid">
        {caps.categories&&<label>{groups.categories}<select name="category" defaultValue={e.rules?.category}><option value="">—</option>{list(nav.categories,true)}</select></label>}
        {caps.brands&&<label>{groups.brands}<select name="brand" defaultValue={e.rules?.brand}><option value="">—</option>{list(nav.brands,true)}</select></label>}
        <label>{tr("حداقل ریال","Minimum IRR")}<input name="min_price" type="number" min={0} defaultValue={e.rules?.min_price}/></label>
        <label>{tr("حداکثر ریال","Maximum IRR")}<input name="max_price" type="number" min={0} defaultValue={e.rules?.max_price}/></label>
        <Toggle name="available" checked={e.rules?.available}>{tr("موجود","Available")}</Toggle>
        <Toggle name="discount" checked={e.rules?.discount}>{tr("تخفیف‌دار","Discounted")}</Toggle>
      </div>}
    </>}
    {issue&&<p role="alert">{issue}</p>}
    <div className="ct-line"><button>{tr("ذخیره","Save")}</button>
      {e.id&&group==="categories"&&<label>{tr("جایگزین هنگام حذف","Replacement on deletion")}<select value={replacement} onChange={v=>replace(v.target.value)}>
        <option value="">—</option>{list(parents)}</select></label>}
      {e.id&&<button type="button" className="ct-remove" onClick={()=>{
        if(confirm(tr("این مورد حذف شود؟","Delete this entry?")))void send(path+"/"+e.id+(replacement?"?reassign="+replacement:""));
      }}><Trash2 size={16} aria-hidden/>{tr("حذف","Delete")}</button>}
    </div>
  </form>;
}

function Spec({a,values,required}:{a:Attribute;values:string[];required:boolean}){
  const options=a.kind==="boolean"?["true","false"]:a.choices;
  return <label>{a.name}{a.unit?" · "+a.unit:""}{required?" *":""}
    {["select","multi","boolean"].includes(a.kind)?
      <select name={a.id} multiple={a.kind==="multi"} required={required} defaultValue={a.kind==="multi"?values:values[0]||""}>
        {a.kind!=="multi"&&<option value="">—</option>}
        {options.map(v=><option key={v} value={v}>{a.kind==="boolean"?(v==="true"?tr("بله","Yes"):tr("خیر","No")):v}</option>)}
      </select>:
      <input name={a.id} required={required} type={a.kind==="date"?"date":"text"} defaultValue={values[0]}
        placeholder={a.kind==="color"?"#RRGGBB":undefined} inputMode={["number","measurement"].includes(a.kind)?"decimal":undefined}/>}
  </label>;
}

function AssignmentForm({product:p,nav,send}:{product:Product;nav:Navigation;send:Send}){
  const [meta,setMeta]=useState<Meta>();
  const [error,setError]=useState("");
  const [ids,setIds]=useState(p.category_ids);
  const path="/products/"+p.id;
  useEffect(()=>{apiFetch<Meta>(base+path).then(setMeta).catch(e=>setError(e.message))},[path]);
  if(!meta)return <p role="status">{error||tr("در حال دریافت…","Loading…")}</p>;
  const template:Record<string,boolean>={};
  for(const c of nav.categories.filter(c=>ids.includes(c.id))){
    for(const [id,required] of Object.entries((c as Entry).template||{}))template[id]=template[id]||required;
  }
  const field=(a:Attribute)=><Spec key={a.id} a={a} values={p.specifications.find(s=>s.attribute.id===a.id)?.values||[]} required={!!template[a.id]}/>;
  const manual=nav.collections.filter(v=>!Object.keys((v as Entry).rules||{}).length);
  return <div className="ct-stack">
    {(caps.categories||caps.brands||caps.collections||caps.attributes)&&<form className="ct-stack" onSubmit={event=>{
      event.preventDefault();
      const f=new FormData(event.currentTarget);
      void send(path,{
        brand_id:caps.brands?str(f,"brand")||null:undefined,
        category_ids:caps.categories?ids:undefined,
        collection_ids:caps.collections?f.getAll("collection"):undefined,
        specifications:caps.attributes?Object.fromEntries(nav.attributes.map(a=>[a.id,f.getAll(a.id).filter(Boolean)]).filter(([,values])=>values.length)):undefined,
      });
    }}>
      {caps.brands&&<label>{groups.brands}<select name="brand" defaultValue={p.brand_id||""}><option value="">—</option>{list(nav.brands)}</select></label>}
      {caps.categories&&<fieldset><legend>{groups.categories}</legend><div className="ct-line">
        {nav.categories.map(c=><label className="ct-check" key={c.id}><input type="checkbox" checked={ids.includes(c.id)}
          onChange={v=>setIds(v.target.checked?[...ids,c.id]:ids.filter(k=>k!==c.id))}/>{c.name}</label>)}
      </div></fieldset>}
      {manual.length>0&&<fieldset><legend>{groups.collections}</legend><div className="ct-line">
        {manual.map(c=><Toggle key={c.id} name="collection" value={c.id} checked={meta.collection_ids.includes(c.id)}>{c.name}</Toggle>)}
      </div></fieldset>}
      {caps.attributes&&<><h3>{groups.attributes}</h3>
        <div className="ct-grid">{nav.attributes.filter(a=>a.id in template||p.specifications.some(s=>s.attribute.id===a.id)).map(field)}</div>
        <details><summary>{tr("سایر ویژگی‌ها","Other attributes")} · {number(nav.attributes.filter(a=>!(a.id in template)&&!p.specifications.some(s=>s.attribute.id===a.id)).length)}</summary>
          <div className="ct-grid">{nav.attributes.filter(a=>!(a.id in template)&&!p.specifications.some(s=>s.attribute.id===a.id)).map(field)}</div></details>
      </>}
      <button>{tr("ذخیرهٔ مشخصات","Save specifications")}</button>
    </form>}
    {caps.variants&&<MatrixEditor product={p} costs={meta.costs} save={rows=>send(path+"/variants",{rows})}/>}
  </div>;
}

function SiblingOrder({entry, nav, send}:{entry:Entry;nav:Navigation;send:Send}) {
  const [rows,setRows]=useState(nav.categories.filter(v=>v.parent_id===entry.parent_id));
  function move(from:number,to:number){
    const next=[...rows];
    next.splice(to,0,...next.splice(from,1));
    setRows(next);
  }
  if(rows.length<2)return null;
  return <details>
    <summary>{tr("مرتب‌سازی دسته‌های هم‌سطح","Order sibling categories")}</summary>
    {rows.map((row,index)=><div key={row.id} className="ct-line" draggable
      onDragStart={event=>event.dataTransfer.setData("application/x-category",row.id)}
      onDragOver={event=>event.preventDefault()}
      onDrop={event=>{
        event.preventDefault();
        const id=event.dataTransfer.getData("application/x-category");
        const from=rows.findIndex(v=>v.id===id);
        if(from>=0&&from!==index)move(from,index);
      }}>
      <GripVertical size={18} aria-hidden/>
      <span className="grow">{row.name}</span>
      <button type="button" disabled={index===0} aria-label={tr("بالاتر ","Move up ")+row.name} onClick={()=>move(index,index-1)}><ArrowUp size={18}/></button>
      <button type="button" disabled={index===rows.length-1} aria-label={tr("پایین‌تر ","Move down ")+row.name} onClick={()=>move(index,index+1)}><ArrowDown size={18}/></button>
    </div>)}
    <button type="button" onClick={()=>send("/categories/order",{ids:rows.map(r=>r.id)})}>{tr("ثبت ترتیب دسته‌ها","Save order")}</button>
  </details>;
}
