"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { apiFetch } from "@/lib/api";
import { store } from "@/lib/store";
import { useToast } from "@/components/ui/Toast";
import type { Product } from "@/lib/types";
import { Dialog, Field } from "./MerchantUI";

export function PriceEditor({products}:{products:Product[]}) {
  const router=useRouter();
  const {toast}=useToast();
  const [open,show]=useState(false);
  const [busy,block]=useState(false);
  const [selected,select]=useState<string[]>([]);
  const [amount,enter]=useState("");
  const [mode,set]=useState("fixed");
  const [error,warn]=useState("");
  const plans=products.flatMap(p=>p.plans.filter(v=>store.commerce.fulfillments.includes(v.fulfillment))
    .map(v=>({...v,product:p.name})));
  function price(current:number){
    if(!/^-?\d{1,16}$/.test(amount))return 0;
    const value=BigInt(amount);
    return Number(mode==="fixed"?value:mode==="add"?BigInt(current)+value:
      (BigInt(current)*(100n+value)+50n)/100n);
  }
  const rows=plans.filter(v=>selected.includes(v.id)).map(v=>({id:v.id,expected_irr:v.price_irr,price_irr:price(v.price_irr)}));
  async function save(){
    if(!confirm("قیمت‌های جدید روی تنوع‌های انتخاب‌شده ثبت شوند؟"))return;
    block(true);warn("");
    try{
      await apiFetch("/admin/catalog/prices",{method:"PUT",body:JSON.stringify({rows})});
      show(false);select([]);enter("");router.refresh();toast("قیمت‌ها ثبت شدند","success");
    }catch(e){warn((e as Error).message)}finally{block(false)}
  }
  return <><button type="button" onClick={()=>show(true)}>تغییر گروهی قیمت</button>
    {open&&<Dialog title="تغییر گروهی قیمت به ریال" onClose={()=>{if(!busy)show(false)}}>
      <div className="m-grid"><Field label="روش تغییر"><select value={mode} onChange={e=>set(e.target.value)}>
        <option value="fixed">قیمت یکسان</option><option value="add">تغییر مبلغ</option><option value="percent">تغییر درصدی</option>
      </select></Field><Field label={mode==="percent"?"درصد صحیح":"مبلغ ریالی"}><input type="number" value={amount} onChange={e=>enter(e.target.value)}/></Field></div>
      <p>برای کاهش، مقدار منفی وارد کنید. حداکثر ۲۵۰ تنوع در یک مرحله.</p>
      <label className="m-row"><input type="checkbox" checked={selected.length===plans.length} onChange={e=>select(e.target.checked?plans.map(v=>v.id):[])}/>همه تنوع‌های این صفحه</label>
      <div className="m-table"><table><thead><tr><th>کالا</th><th>فعلی</th><th>جدید</th></tr></thead>
        <tbody>{plans.map(v=><tr key={v.id}><td><label className="m-row"><input type="checkbox" checked={selected.includes(v.id)}
          onChange={e=>select(e.target.checked?[...selected,v.id]:selected.filter(id=>id!==v.id))}/>{v.product} · {v.name} · {v.sku}</label></td>
          <td>{v.price_irr.toLocaleString("fa-IR")}</td><td>{selected.includes(v.id)&&amount?price(v.price_irr).toLocaleString("fa-IR"):"—"}</td></tr>)}</tbody>
      </table></div>
      {error&&<p role="alert">{error}</p>}
      <button className="m-primary" disabled={busy||!rows.length||rows.length>250||rows.some(r=>r.price_irr<=0||!Number.isSafeInteger(r.price_irr))} onClick={save}>ثبت قیمت‌های جدید</button>
    </Dialog>}</>;
}
