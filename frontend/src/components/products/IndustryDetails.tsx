"use client";

import { AddCart } from "@/components/cart/Cart";
import type { PublicDetails, ReceiptDetails, Warranty } from "@/lib/industry";
import { date, money, number } from "@/lib/store";
import type { Plan } from "@/lib/types";
import { useState } from "react";

const relationNames = {
  coordinates:"ست پیشنهادی", routine:"روتین پیشنهادی", compatible:"مدل سازگار", series:"عنوان هم‌مجموعه", complementary:"کالای مکمل",
};

export function WarrantyTerms({warranty}:{warranty:Warranty}) {
  return <div><h3>گارانتی</h3><p>{warranty.provider} · {number(warranty.days)} روز</p>
    {warranty.ends_at && <p>تا {date(warranty.ends_at)}</p>}
    {warranty.terms && <p className="whitespace-pre-line">{warranty.terms}</p>}
  </div>;
}

export function IndustryReceipt({details}:{details:ReceiptDetails}) {
  const stages = {queued:"در صف ساخت",producing:"در حال ساخت",ready:"آماده ارسال"};
  return <div className="stack">
    {!!details.customization?.length && <dl>{details.customization.map(choice=><div key={choice.label}>
      <dt>{choice.label}</dt><dd><bdi>{choice.value}</bdi>{choice.surcharge_irr > 0 && ` · ${money(choice.surcharge_irr)}`}</dd>
    </div>)}</dl>}
    {details.lead_days && <p>{number(details.lead_days)} روز برای ساخت{details.production_status && ` · ${stages[details.production_status]}`}</p>}
    {details.warranty && <WarrantyTerms warranty={details.warranty}/>}
    {details.serial_number && <p>شماره سریال <bdi>{details.serial_number}</bdi></p>}
    {details.batch_code && <p>شماره بچ <bdi>{details.batch_code}</bdi></p>}
    {details.expires_on && <p>انقضا {date(details.expires_on + "T12:00:00Z")}</p>}
  </div>;
}

export function CustomCart({details, plan, slug}:{details:PublicDetails;plan:Plan;slug:string}) {
  const [values,setValues] = useState<Record<string,string>>({});
  const selected = Object.fromEntries(Object.entries(values).filter(([,value])=>value.trim()));
  const surcharge = details.customization.reduce((cost,field)=>cost + (!selected[field.key] ? 0 : field.kind==="text"
    ? field.text_surcharge_irr : field.choices.find(choice=>choice.value===selected[field.key])?.surcharge_irr || 0),0);
  const ready = details.customization.every(field=>!field.required || !!selected[field.key]);
  return <div className="stack">
    {!!details.customization.length && <fieldset className="stack">
      <legend>سفارشی‌سازی</legend>
      {details.customization.map(field=><label key={field.key}>{field.label}{field.required && " *"}
        {field.kind==="choice" ? <select required={field.required} value={values[field.key] || ""}
          onChange={event=>setValues({...values,[field.key]:event.target.value})}>
          <option value="">انتخاب کنید</option>
          {field.choices.map(choice=><option key={choice.value} value={choice.value}>
            {choice.label}{choice.surcharge_irr>0 && ` (+${money(choice.surcharge_irr)})`}
          </option>)}
        </select> : <input required={field.required} maxLength={160} value={values[field.key] || ""}
          onChange={event=>setValues({...values,[field.key]:event.target.value})}/>}
        {field.instructions && <small>{field.instructions}</small>}
      </label>)}
      <p aria-live="polite">قیمت با گزینه‌ها <strong>{money(plan.price_irr + surcharge)}</strong></p>
    </fieldset>}
    <AddCart plan={plan} slug={slug} customizations={selected} unavailable={!ready}/>
  </div>;
}

export function ProductIndustryDetails({details,plans,plan,onSelect,signedIn}:{
  details:PublicDetails;plans:Plan[];plan:Plan;onSelect:(id:string)=>void;signedIn:boolean;
}) {
  const {size_axis:size,color_axis:color}=details;
  const sized = plans.filter(variant=>variant.fulfillment==="physical" && variant.options[size]);
  const sizes = [...new Set(sized.map(variant=>variant.options[size]))];
  const colors = [...new Set(sized.map(variant=>variant.options[color] || ""))];
  const measurements = [...new Set(details.sizes.flatMap(row=>Object.keys(row.measurements_cm)))];
  const related = details.relationships.filter(link=>!link.plan_id || link.plan_id===plan.id);
  const quotePath = "/dashboard/delivery-quotes?plan="+encodeURIComponent(plan.id);
  return <div className="stack">
    {(details.fit_guide || details.sizes.length>0) && <details open><summary>راهنمای اندازه و تن‌خور</summary>
      {details.fit_guide && <p className="whitespace-pre-line">{details.fit_guide}</p>}
      {!!details.sizes.length && <div className="overflow-x-auto"><table cellPadding={8}>
        <caption>اندازه‌ها به سانتی‌متر</caption>
        <thead><tr><th scope="col">اندازه</th>{measurements.map(key=><th key={key} scope="col">{key}</th>)}</tr></thead>
        <tbody>{details.sizes.map(row=><tr key={row.size}><th scope="row">{row.size}</th>
          {measurements.map(key=><td key={key}>{row.measurements_cm[key] ? number(row.measurements_cm[key]) : "—"}</td>)}
        </tr>)}</tbody>
      </table></div>}
    </details>}
    {details.industry==="fashion" && !!sizes.length && <details><summary>موجودی اندازه و رنگ</summary>
      <div className="overflow-x-auto"><table cellPadding={8}>
        <thead><tr><th scope="col">رنگ</th>{sizes.map(value=><th key={value} scope="col">{value}</th>)}</tr></thead>
        <tbody>{colors.map(value=><tr key={value}><th scope="row">{value || "—"}</th>{sizes.map(dimension=>{
          const variant=sized.find(row=>row.options[size]===dimension && (row.options[color] || "")===value &&
            Object.entries(plan.options).every(([key,option])=>key===size || key===color || row.options[key]===option));
          return <td key={dimension}>{variant?.stock ? <button type="button" className="plain" aria-pressed={variant.id===plan.id}
            onClick={()=>onSelect(variant.id)}>{number(variant.stock)}</button> : "—"}</td>;
        })}</tr>)}</tbody>
      </table></div>
    </details>}
    {details.ingredients && <div><h3>ترکیبات</h3><p className="whitespace-pre-line">{details.ingredients}</p></div>}
    {details.usage && <div><h3>روش مصرف</h3><p className="whitespace-pre-line">{details.usage}</p></div>}
    {!!details.warnings.length && <div><h3>هشدارهای محصول</h3><ul>{details.warnings.map(value=><li key={value}>{value}</li>)}</ul></div>}
    {details.lead_days && <p>زمان ساخت پس از ثبت سفارش {number(details.lead_days)} روز</p>}
    {details.delivery_quote && <a className="action" href={signedIn ? quotePath : "/login?next="+encodeURIComponent(quotePath)}>
      استعلام هزینهٔ ارسال این مدل
    </a>}
    {details.warranty[plan.id] && <WarrantyTerms warranty={details.warranty[plan.id]}/>}
    {!!related.length && <div className="stack"><h3>مدل‌های مرتبط</h3>
      {related.map(link=><a key={link.kind+link.target_plan_id} href={`/products/${encodeURIComponent(link.slug)}?plan=${encodeURIComponent(link.target_plan_id)}`}>
        {relationNames[link.kind]} · {link.product} · {link.plan}{!link.available && " · ناموجود"}
      </a>)}
    </div>}
  </div>;
}
