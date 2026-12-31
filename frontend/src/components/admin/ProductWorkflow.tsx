"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Bold, CalendarClock, Copy, Eye, Heading, ImagePlus, Italic, List } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { date, money, photoUrl } from "@/lib/store";
import type { Product } from "@/lib/types";
import { Markdown } from "@/components/blog/Markdown";
import { PhotoEditor } from "@/components/store/PhotoEditor";
import { Dialog, Field } from "./MerchantUI";

const actions={
  preview:"پیش‌نمایش", photos:"تصاویر", duplicate:"ساخت کپی", schedule:"زمان‌بندی انتشار",
  archive:"بایگانی",restore:"بازگردانی به پیش‌نویس",publish:"انتشار",draft:"بازگشت به پیش‌نویس",
};
type Action=keyof typeof actions;
const icons = { preview:Eye, photos:ImagePlus, duplicate:Copy, schedule:CalendarClock };

export function DescriptionEditor({value,onChange}:{value:string;onChange:(s:string)=>void}){
  const field=useRef<HTMLTextAreaElement>(null);
  const [preview,setPreview]=useState(false);
  function insert(start:string,end=""){
    const input=field.current!;
    const left=input.selectionStart,right=input.selectionEnd;
    const prefix=(!end&&left&&value[left-1]!=="\n"?"\n":"")+start;
    const text=value.slice(left,right)||"متن";
    onChange(value.slice(0,left)+prefix+text+end+value.slice(right));
    requestAnimationFrame(()=>{
      input.focus();
      input.setSelectionRange(left+prefix.length,left+prefix.length+text.length);
    });
  }
  return <div className="space-y-2">
    <label htmlFor="p-desc">توضیحات</label>
    <div className="m-row">
      <button type="button" aria-label="پررنگ" onClick={()=>insert("**","**")}><Bold size={16}/></button>
      <button type="button" aria-label="مورب" onClick={()=>insert("*","*")}><Italic size={16}/></button>
      <button type="button" aria-label="عنوان" onClick={()=>insert("### ")}><Heading size={16}/></button>
      <button type="button" aria-label="فهرست" onClick={()=>insert("- ")}><List size={16}/></button>
      <button type="button" aria-pressed={preview} onClick={()=>setPreview(!preview)}><Eye size={16}/> پیش‌نمایش متن</button>
    </div>
    <textarea id="p-desc" name="p-desc" rows={6} ref={field} value={value} onChange={e=>onChange(e.target.value)}/>
    {preview&&<Markdown content={value}/>}
  </div>;
}

export function ProductWorkflow({product:p}:{product:Product}){
  const [action,setAction]=useState<Action>();
  const [error,setError]=useState("");
  const [busy,setBusy]=useState(false);
  const [when,setWhen]=useState("");
  const [selected,select]=useState("");
  const plan=p.plans.find(v=>v.id===selected)||p.plans[0];
  const photos=plan?.photo_ids.length?plan.photo_ids.flatMap(k=>p.photos.filter(v=>v.id===k)):p.photos;
  const router=useRouter();
  const options:Action[]=p.archived?["preview","duplicate","restore"]:["preview","photos","duplicate",
    ...(p.is_active?["draft" as const]:p.publish_at?["draft" as const,"publish" as const]:["publish" as const,"schedule" as const]),"archive"];
  async function submit(data:FormData){
    setBusy(true);setError("");
    try{
      const copy=action==="duplicate";
      const slug=String(data.get("slug")||"").trim();
      await apiFetch("/admin/catalog/products/"+p.id+(copy?"/duplicate":"/publication"),{
        method:copy?"POST":"PUT",body:JSON.stringify(copy?{slug}:{action,publish_at:action==="schedule"?new Date(when).toISOString():undefined}),
      });
      setAction(undefined);
      if(copy) router.push("/admin?section=catalog&catalog="+encodeURIComponent(slug));
      router.refresh();
    }catch(e){setError((e as Error).message)}
    finally{setBusy(false)}
  }
  return <>
    <div className="m-row product-workflow">{options.map(key=>{
      const Icon=icons[key as keyof typeof icons];
      return <button type="button" key={key} className={key==="publish"?"m-primary":""}
        onClick={()=>{setAction(key);setError("");setWhen("")}}>
        {Icon&&<Icon aria-hidden size={16}/>}{actions[key]}
      </button>;
    })}</div>
    {action&&<Dialog title={actions[action]+" · "+p.name} onClose={()=>{if(!busy)setAction(undefined)}}>
      {action==="photos"?<PhotoEditor product={p}/>:action==="preview"?<section className="space-y-4">
        <div className="m-row">{photos.map(photo=><img key={photo.id} width={148} height={148} alt={photo.alt||p.name} src={photoUrl(photo.id,true)}/>)}</div>
        <h3>{p.name}</h3><p>{p.tagline}</p>
        <Markdown content={p.description}/>
        {p.features.map((feature,i)=><p key={i}>{feature}</p>)}
        {p.specifications.map(s=><p key={s.attribute.id}>{s.attribute.name} · {s.values.join("، ")} {s.attribute.unit}</p>)}
        {plan&&<Field label="تنوع کالا">
          <select value={plan.id} onChange={e=>select(e.target.value)}>
            {p.plans.map(v=><option value={v.id} key={v.id}>{v.name} · {money(v.price_irr)} {v.is_active?"":"· غیرفعال"}</option>)}
          </select>
        </Field>}
        {p.is_active&&<a href={"/products/"+encodeURIComponent(p.slug)} target="_blank" rel="noopener noreferrer">مشاهده محصول در فروشگاه</a>}
      </section>:<form className="space-y-4" onSubmit={e=>{e.preventDefault();void submit(new FormData(e.currentTarget))}}>
        {action==="duplicate"?<>
          <p>کپی به صورت پیش‌نویس با تصاویر و تنوع‌ها ساخته می‌شود. موجودی، بارکد و فایل خصوصی منتقل نمی‌شوند.</p>
          <Field label="نشانی جدید"><input name="slug" required dir="ltr" minLength={2} maxLength={80}
            defaultValue={p.slug.slice(0,75)+"-copy"}/></Field>
        </>:action==="schedule"?<>
          <Field label="تاریخ و ساعت محلی دستگاه"><input type="datetime-local" value={when} onChange={e=>setWhen(e.target.value)} required/></Field>
          {when&&<p>زمان انتشار در فروشگاه · {date(new Date(when).toISOString())}</p>}
        </>:<p>{action==="publish"?"این محصول در فروشگاه منتشر شود؟":action==="restore"?"محصول بدون انتشار به فهرست بازگردد؟":"محصول از فروش خارج و زمان‌بندی لغو شود؟"}</p>}
        {error&&<p role="alert">{error}</p>}
        <button type="submit" className="m-primary" disabled={busy}>{busy?"در حال ثبت…":"تأیید"}</button>
      </form>}
    </Dialog>}
  </>;
}
