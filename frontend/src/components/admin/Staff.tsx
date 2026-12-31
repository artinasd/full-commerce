"use client";

import { useState } from "react";
import { Copy, History, ShieldCheck, UserPlus } from "lucide-react";
import { Dialog, Empty, Field, Loading, Pager } from "./MerchantUI";
import { Confirm, showDate, useChange, usePeople, type Confirmation, type PeopleProps } from "./PeopleUI";

type Role = { id:string; name:string; permissions:string[]; custom:boolean };
type Member = { id:string; name:string|null; role:string; email:string|null; active:boolean };
type Directory = {
  users:Member[]; more:boolean; permissions:Record<string,string>; actor:string;
  invitations:{ id:string; email:string; expires_at:string; role:string; emailed:boolean }[];
  roles:Role[]; can_email:boolean;
};
type Log = {id:string; actor:string|null; action:string; entity:string; target:string|null; created_at:string};
const actions:Record<string,string> = {
  staff_invite:"دعوت همکار", staff_cancel:"لغو دعوت", staff_join:"پیوستن همکار", staff_role:"تغییر نقش",
  role_save:"ثبت نقش", role_delete:"حذف نقش", staff_suspend:"تعلیق همکار", staff_activate:"بازیابی همکار",
  staff_revoke:"خروج از نشست‌ها", customer_tags:"تغییر برچسب", customer_note:"ثبت یادداشت",
  address_add:"ثبت نشانی",address_delete:"حذف نشانی", user_ban:"تعلیق مشتری",user_unban:"بازیابی مشتری",
  product_create:"افزودن کالا",product_update:"ویرایش کالا",plan_create:"افزودن تنوع",plan_update:"ویرایش تنوع",
  inventory_add:"ورود موجودی", line_refund:"بازپرداخت", notification_retry:"ارسال دوباره اعلان",
};
const path = "/admin/staff";
const blank:Role={id:"",name:"",permissions:["dashboard"],custom:true};

function Audit({query}:{query:string}) {
  const [page,setPage]=useState(1);
  const {data,failure}=usePeople<{items:Log[];more:boolean}>(path+"/audit?q="+encodeURIComponent(query)+"&page="+page);
  if (!data) return failure || <Loading/>;
  return <section className="m-card">
    {!data.items.length ? <Empty>رویدادی پیدا نشد</Empty> : <div className="m-table">
      <table><thead><tr><th>زمان</th><th>همکار</th><th>رویداد</th><th>شناسه رکورد</th></tr></thead>
        <tbody>{data.items.map(item=><tr key={item.id}>
          <td>{showDate(item.created_at)}</td><td><bdi>{item.actor || "سامانه"}</bdi></td>
          <td>{actions[item.action] || <bdi>{item.action}</bdi>}</td>
          <td><bdi>{item.target || item.entity || "—"}</bdi></td>
        </tr>)}</tbody>
      </table>
    </div>}
    <Pager page={page} more={data.more} onChange={setPage}/>
  </section>;
}

export function Staff({query}:PeopleProps) {
  const [tab,setTab]=useState<"people"|"roles"|"audit">("people");
  const [q,setQ]=useState(query);
  const [page,setPage]=useState(1);
  const [version,refresh]=useState(0);
  const {data,failure}=usePeople<Directory>(path+"?q="+encodeURIComponent(q)+"&page="+page,version);
  const {change,busy,problem,clear}=useChange(()=>refresh(v=>v+1));
  const [editor,setEditor]=useState<Role>();
  const [invite,setInvite]=useState(false);
  const [link,setLink]=useState("");
  const [notice,setNotice]=useState("");
  const [confirm,ask]=useState<Confirmation>();
  const [member,setMember]=useState<Member>();
  const [copy,setCopy]=useState("");
  const close=()=>{clear();ask(undefined);setEditor(undefined);setInvite(false);setMember(undefined);setLink("");setCopy("")};
  const roles=data?.roles || [];
  const nameOf=(role:string)=>roles.find(r=>r.id===role)?.name || role;
  function access(u:Member,action:"suspend"|"activate"|"revoke",title:string) {
    clear();
    ask({title,detail:"همه نشست‌های "+(u.email || u.name || "این حساب")+" بسته می‌شوند. ادامه می‌دهید؟",
      run:async()=>{
        const result=await change("PATCH",path+"/"+u.id,{action});
        if (result && data?.actor===u.id) location.assign("/login");
        return result;
      }});
  }
  return <div className="grid min-w-0 gap-4">
    <div className="m-between">
      <div className="m-row">{([["people","همکاران"],["roles","نقش‌ها"],["audit","رویدادها"]] as const).map(([key,title])=>
        <button key={key} aria-pressed={tab===key} className={tab===key?"m-primary":""}
          onClick={()=>{setTab(key);setPage(1);setQ("");setNotice("")}}>
          {key==="audit" && <History aria-hidden size={16}/>}{title}
        </button>)}</div>
      {tab==="people" && <button className="m-primary" disabled={!data} onClick={()=>{setInvite(true);setNotice("")}}>
        <UserPlus size={18} aria-hidden/>دعوت همکار</button>}
      {tab==="roles" && <button className="m-primary" disabled={!data} onClick={()=>setEditor(blank)}>
        <ShieldCheck aria-hidden size={17}/>نقش جدید</button>}
    </div>
    {notice && <p role="status">{notice}</p>}
    {tab!=="roles" && <form className="m-row" onSubmit={e=>{e.preventDefault();setPage(1);setQ(String(new FormData(e.currentTarget).get("q") || ""))}}>
      <Field label={tab==="audit"?"جست‌وجوی همکار، شناسه یا کد رویداد":"نام، ایمیل یا شناسه همکار"}>
        <input key={tab} type="search" dir="auto" defaultValue={q} maxLength={120} name="q"/>
      </Field>
      <button>جست‌وجو</button>
    </form>}
    {tab==="audit" ? <Audit query={q} key={q}/> : !data ? failure || <Loading/> : <>
      {tab==="people" && <section className="m-card">
        <h2>دسترسی همکاران</h2>
        {!data.users.length && !data.invitations.length ? <Empty>همکاری پیدا نشد</Empty> : <div className="m-table">
          <table><thead><tr><th>همکار</th><th>نقش</th><th>وضعیت</th><th>مدیریت دسترسی</th></tr></thead>
            <tbody>{data.invitations.map(i=><tr key={i.id}>
              <td><bdi>{i.email}</bdi></td><td>{nameOf(i.role)}</td>
              <td>{i.emailed?"دعوت ایمیلی":"دعوت با پیوند"}<br/><small>اعتبار تا {showDate(i.expires_at)}</small></td>
              <td><button onClick={()=>ask({title:"لغو دعوت", detail:"پیوند "+i.email+" باطل شود؟",
                run:()=>change("DELETE",path+"/invitations/"+i.id)})}>لغو دعوت</button></td>
            </tr>)}
            {data.users.map(u=><tr key={u.id}>
              <td><strong><bdi>{u.name || "بدون نام"}</bdi>{u.id===data.actor && " (شما)"}</strong>
                <br/><small><bdi>{u.email || u.id}</bdi></small></td>
              <td>{nameOf(u.role)}</td><td>{u.active?"فعال":"معلق"}</td>
              <td><div className="m-row">{u.role!=="owner" && <>
                <button onClick={()=>setMember(u)}>تغییر نقش</button>
                <button onClick={()=>access(u,u.active?"suspend":"activate",u.active?"تعلیق حساب":"بازیابی حساب")}>
                  {u.active?"تعلیق":"بازیابی"}</button></>}
                {u.active && <button onClick={()=>access(u,"revoke","بستن همه نشست‌ها")}>پایان نشست‌ها</button>}
              </div></td>
            </tr>)}</tbody>
          </table>
        </div>}
        <Pager page={page} more={data.more} onChange={setPage}/>
      </section>}
      {tab==="roles" && <div className="grid gap-3 md:grid-cols-2">{roles.map(role=>
        <section key={role.id} className="m-card">
          <div className="m-between"><h2>{role.name}</h2><small>{role.custom?"سفارشی":"پیش‌فرض"}</small></div>
          <p className="my-3 leading-7">{role.permissions.map(key=>data.permissions[key]).join("، ")}</p>
          {role.custom && <div className="m-row">
            <button onClick={()=>setEditor(role)}>ویرایش</button>
            <button onClick={()=>ask({title:"حذف نقش",detail:"نقش «"+role.name+"» حذف شود؟",
              run:()=>change("DELETE",path+"/roles/"+role.id)})}>حذف</button>
          </div>}
        </section>)}</div>}
    </>}
    {confirm && <Confirm action={confirm} close={close} busy={busy} problem={problem}/>}
    {link && <Dialog title="پیوند دعوت آماده است" onClose={close}>
      <p className="my-4">این پیوند یک‌بارمصرف تا ۲۴ ساعت معتبر است و فقط همین‌جا نمایش داده می‌شود. آن را خصوصی برای همکار بفرستید.</p>
      <Field label="پیوند خصوصی"><input dir="ltr" readOnly value={link} onFocus={e=>e.target.select()}/></Field>
      <button className="m-primary" onClick={async()=>{try{await navigator.clipboard.writeText(link);setCopy("کپی شد")}catch{setCopy("پیوند را دستی کپی کنید")}}}>
        <Copy size={16} aria-hidden/>کپی پیوند</button>
      {copy && <p role="status">{copy}</p>}
    </Dialog>}
    {(invite || member) && <Dialog title={member?"تغییر نقش همکار":"دعوت همکار"} onClose={()=>{if(!busy)close()}}>
      <form className="grid min-w-0 gap-4 pt-4" onSubmit={async e=>{
        e.preventDefault();
        const form=new FormData(e.currentTarget);
        const role=form.get("role");
        if(member) {
          if(await change("PATCH",path+"/"+member.id,{action:"role",role})) close();
        } else {
          const result=await change<{path:string|null}>("POST",path+"/invitations",{email:form.get("email"),role,email_delivery:form.has("mail")});
          if(!result) return;
          close();setQ("");setPage(1);
          if(result.path) setLink(location.origin+result.path);
          else setNotice("دعوت‌نامه در صف ارسال ایمیل قرار گرفت.");
        }
      }}>
        {member ? <p>نشست‌های <bdi>{member.email}</bdi> با تغییر نقش بسته می‌شوند.</p> : <>
          <Field label="ایمیل کاری"><input name="email" autoComplete="off" type="email" dir="ltr" maxLength={254} required/></Field>
          <small>برای حفظ سوابق، ایمیل باید جدا از حساب‌های مشتریان باشد.</small>
        </>}
        <Field label="نقش همکار"><select name="role" required defaultValue={member?.role || ""}>
          <option value="" disabled>نقش را انتخاب کنید</option>
          {roles.filter(r=>r.id!=="owner").map(r=><option key={r.id} value={r.id}>{r.name}</option>)}
        </select></Field>
        {invite && data?.can_email && <label className="m-row"><input name="mail" type="checkbox"/>ارسال از طریق ایمیل فروشگاه</label>}
        {problem}
        <button className="m-primary" disabled={busy}>{member?"ثبت تغییر نقش":"ساخت دعوت‌نامه"}</button>
      </form>
    </Dialog>}
    {editor && <Dialog title={editor.id?"ویرایش نقش":"نقش جدید"} onClose={()=>{if(!busy)close()}}>
      <form className="grid gap-4 pt-4" onSubmit={async e=>{
        e.preventDefault();
        const form=new FormData(e.currentTarget);
        const permissions=form.getAll("permissions");
        if(await change("PUT",path+"/roles",{id:editor.id || undefined,name:form.get("name"),permissions:["dashboard",...permissions]})) close();
      }}>
        <Field label="نام نقش"><input name="name" minLength={2} maxLength={60} required defaultValue={editor.name}/></Field>
        <p>پیشخوان برای همه فعال است. تعلیق مشتری به دسترسی پرونده مشتری و بازپرداخت به دسترسی سفارش و تراکنش نیاز دارد.</p>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">{Object.entries(data?.permissions || {}).filter(([k])=>!["staff","dashboard"].includes(k)).map(([key,label])=>
          <label className="m-row min-h-11" key={key}><input name="permissions" value={key} type="checkbox" defaultChecked={editor.permissions.includes(key)}/>{label}</label>)}</div>
        {editor.id && <p>تغییر دسترسی‌ها تمام نشست‌ها و دعوت‌های باز این نقش را باطل می‌کند.</p>}
        {problem}
        <button className="m-primary" disabled={busy}>ذخیره نقش</button>
      </form>
    </Dialog>}
  </div>;
}

export default Staff;
