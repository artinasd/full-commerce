"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { BadgeCheck, Building2, KeyRound, Landmark, Save, ShieldCheck, Truck, Wallet } from "lucide-react";
import { apiFetch } from "@/lib/api";
import { store } from "@/lib/store";
import { Dialog, Field, Loading } from "./MerchantUI";
import { usePeople } from "./PeopleUI";

type Zone={id:string;label:string;irr:number;usdt_cents:number;tax_bps:number};
type ShippingMethod={
  id:string;name:string;description?:string;kind:"standard"|"express"|"scheduled"|"pickup";
  carrier_code:"manual"|"tipax"|"iran_post"|"pickup";active?:boolean;
  pricing_mode:"flat"|"weight"|"volumetric"|"quantity"|"order_value"|"combined";
  base_irr:number;per_weight_step_irr?:number;free_over_irr?:number|null;
  provinces?:string[];cities?:string[];postal_prefixes?:string[];
  cod_allowed?:boolean;estimate_min_days?:number;estimate_max_days?:number;pickup_address?:string;
  [key:string]:unknown;
};
type Shipping={demo:boolean;guest:boolean;return_days:number;zones:Zone[];methods?:ShippingMethod[]};
const flags={multi_warehouse:"چند انبار",imports:"ورود و خروج فایل",analytics:"گزارش فروش",accounting:"اسناد حسابداری",
  stock_alerts:"اعلان کمبود موجودی",delivery_alerts:"اعلان سفارش‌های آمادهٔ ارسال"};
const accounts={clearing:"حساب واسط",sales:"فروش",freight:"کرایه",tax:"مالیات",discounts:"تخفیف",returns:"برگشت از فروش"};
const fields={name:"نام فروشگاه",legal_name:"نام قانونی",tax_id:"شناسه مالیاتی",contact:"ایمیل تماس",phone:"تلفن",address:"نشانی",invoice_footer:"پایان‌نوشت فاکتور"};
type AuthPrefs={login_mode:"combined"|"mobile_only"|"email_only";otp_resend_cooldown_seconds:number;otp_ttl_seconds:number;otp_max_attempts:number;mobile_guest_checkout:boolean};
type AddressPrefs={require_postal_code:boolean;allow_po_box_postal:boolean;require_building_number:boolean;require_national_id:boolean;enable_delivery_instructions:boolean;authoritative_postal_check:"off"|"advisory"|"required"};
type CodPrefs={enabled:boolean;min_order_irr:number;max_order_irr:number;fee_irr:number;fee_bps:number;eligible_provinces:string[];eligible_cities:string[];eligible_shipping_methods:string[];allow_guests:boolean;require_verified_phone:boolean;max_open_cod_orders:number;block_after_failed_deliveries:number};
type CarrierPrefs={enabled_carriers:("manual"|"tipax"|"iran_post")[];default_carrier:"manual"|"tipax"|"iran_post";auto_sync_tracking:boolean;origins:{id:string;name:string;warehouse_id:string;sender_name:string;phone:string;province:string;city:string;street:string;building_number:string;postal:string;is_default:boolean}[]};
type Values=Record<keyof typeof fields,string>&Record<keyof typeof flags,boolean>&{
  low_stock:number;revision:number;social:string[];logo:string;accent:string;shipping:Shipping|null;
  accounts:Record<keyof typeof accounts,string>;
  auth:AuthPrefs;address_rules:AddressPrefs;cod:CodPrefs;carriers:CarrierPrefs;
};
type Settings={values:Values;baseline:Shipping|null;smtp:boolean;sms?:{provider:string;enabled:boolean;mode:string};gnaf_configured?:boolean;cod_supported?:boolean;zarinpal:boolean;sandbox:boolean;minimum:number;maximum:number;environment:string};
const path="/admin/merchant/settings";
const keys=<T extends object>(o:T)=>Object.keys(o) as (keyof T)[];
const credFields:Record<"tipax"|"iran_post"|"gnaf"|"sms",{title:string;keys:[string,string,boolean][]}>={
  tipax:{title:"اعتبارنامه تیپاکس",keys:[["username","نام کاربری",false],["password","رمز عبور",true],["api_key","کلید API",true],["base_url","نشانی API (اختیاری)",false]]},
  iran_post:{title:"اعتبارنامه پست ایران",keys:[["base_url","نشانی API قراردادی",false],["api_key","کلید API",true],["username","نام کاربری",false],["password","رمز عبور",true],["contract_id","شناسه قرارداد",false],["shop_id","شناسه فروشگاه",false]]},
  gnaf:{title:"اعتبارنامه GNAF (استعلام کد پستی)",keys:[["base_url","نشانی API",false],["api_key","کلید API",true]]},
  sms:{title:"اعتبارنامه پیامک",keys:[["api_key","کلید API",true],["sender","شماره فرستنده",false],["template","نام یا شناسه قالب OTP",false]]},
};
const parseCsv=(s:string)=>s.split(",").map(v=>v.trim()).filter(Boolean);
function upload(file:File){
  return new Promise<string>((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(String(reader.result).split(",")[1]);
    reader.onerror=()=>reject(Error("خواندن تصویر ناموفق بود"));
    reader.readAsDataURL(file);
  });
}

export function MerchantSettings(){
  const {data,failure}=usePeople<Settings>(path);
  return failure||(!data?<Loading/>:<Editor data={data}/>);
}

function Editor({data}:{data:Settings}){
  const search=useSearchParams();
  const [values,set]=useState(data.values);
  const [social,links]=useState(values.social.join("\n"));
  const [error,warn]=useState("");
  const [saving,block]=useState(false);
  const [confirm,review]=useState(false);
  const [file,select]=useState<File>();
  const [credProvider,setCredProvider]=useState<"tipax"|"iran_post"|"gnaf"|"sms"|null>(null);
  const [credDraft,setCredDraft]=useState<Record<string,string>>({});
  const [credBusy,setCredBusy]=useState(false);
  const [credMsg,setCredMsg]=useState("");
  function change<K extends keyof Values>(k:K,v:Values[K]){set(old=>({...old,[k]:v}))}
  const rules=values.shipping||data.baseline;
  function zone(i:number,patch:Partial<Zone>){
    if(rules)change("shipping",{...rules,zones:rules.zones.map((z,j)=>j===i?{...z,...patch}:z)});
  }
  function updateMethod(i:number,patch:Partial<ShippingMethod>){
    if(!rules)return;
    const list=[...(rules.methods||[])];
    list[i]={...list[i],...patch};
    change("shipping",{...rules,methods:list});
  }
  async function saveCreds(){
    if(!credProvider)return;
    const secrets:Record<string,string|boolean>={};
    for(const [k,v] of Object.entries(credDraft)){if(v.trim())secrets[k]=v.trim();}
    if(!Object.keys(secrets).length){setCredMsg("حداقل یک مقدار وارد کنید.");return;}
    setCredBusy(true);setCredMsg("");
    try{
      await apiFetch("/admin/carriers/credentials/"+credProvider,{method:"PUT",body:JSON.stringify({secrets})});
      setCredDraft({});setCredProvider(null);setCredMsg("اعتبارنامه به‌صورت رمزنگاری‌شده ذخیره شد.");
    }catch(e){setCredMsg((e as Error).message);}
    finally{setCredBusy(false);}
  }
  async function save(){
    block(true);warn("");
    try{
      if(file&&file.size>2*1024*1024)throw Error("حجم تصویر نباید از دو مگابایت بیشتر باشد");
      await apiFetch(path,{method:"PUT",body:JSON.stringify({...values,social:social.split("\n").map(v=>v.trim()).filter(Boolean),
        upload:file?await upload(file):null})});
      location.assign("/admin?section=settings&saved=1");
    }catch(e){warn((e as Error).message);block(false);review(false)}
  }
  return <form className="m-stack" onSubmit={e=>{e.preventDefault();review(true)}}>
    {search.has("saved")&&<p role="status">تنظیمات ذخیره شد.</p>}
    <section className="m-card m-stack">
      <h2><Building2 size={20}/>هویت فروشگاه و فاکتور</h2>
      <div className="m-grid">{keys(fields).map(k=><Field key={k} label={fields[k]}>
        <input type={k==="contact"?"email":"text"} required={k==="name"||k==="contact"} dir="auto"
          value={values[k]} onChange={e=>change(k,e.target.value)}/>
      </Field>)}</div>
      <div className="m-row">
        <img src={values.logo} width={52} height={52} alt="نشان کنونی"/>
        <Field label="بارگذاری نشان (تا ۲ مگابایت)"><input type="file" accept="image/jpeg,image/png,image/webp,image/avif"
          onChange={e=>select(e.target.files?.[0])}/></Field>
        <Field label="رنگ برند"><input type="color" value={values.accent} onChange={e=>change("accent",e.target.value)}/></Field>
        <button type="button" onClick={()=>{change("logo",store.logo);change("accent",store.accent);select(undefined)}}>بازنشانی نشان و رنگ</button>
      </div>
      <Field label="شبکه‌های اجتماعی (در هر سطر یک نشانی با https)"><textarea value={social} dir="ltr" onChange={e=>links(e.target.value)}/></Field>
      <small>مشخصات عمومی در پنل و سربرگ و پابرگ قالب‌های فروشگاهی استفاده می‌شود. محتوای اختصاصی هوش کارت و عنوان‌های موتور جستجو از پروفایل انتشار می‌آید.</small>
    </section>
    <section className="m-card m-stack"><h2>بخش‌های فعال و اعلان‌ها</h2>
      <div className="m-grid">{keys(flags).map(k=><label key={k} className="m-row">
        <input type="checkbox" checked={values[k]} onChange={e=>change(k,e.target.checked)}/>{flags[k]}</label>)}
        <Field label="حد هشدار پیش‌فرض موجودی"><input type="number" min={0} required max={1000000} value={values.low_stock}
          onChange={e=>change("low_stock",e.target.valueAsNumber)}/></Field>
      </div>
      <p>ارسال ایمیل {data.smtp?"پیکربندی شده است":"پیکربندی نشده است"}. اعلان‌های این بخش در پیشخوان و مرکز اعلان‌ها نمایش داده می‌شوند.</p>
    </section>
    <section className="m-card m-stack"><h2><ShieldCheck size={19}/>احراز هویت و نشانی‌های مشتریان</h2>
      <div className="m-grid">
        <Field label="حالت ورود مشتریان">
          <select value={values.auth.login_mode} onChange={e=>change("auth",{...values.auth,login_mode:e.target.value as AuthPrefs["login_mode"]})}>
            <option value="combined">ترکیبی (موبایل و ایمیل)</option>
            <option value="mobile_only">فقط موبایل (مدیران همچنان با ایمیل)</option>
            <option value="email_only">فقط ایمیل</option>
          </select>
        </Field>
        <Field label="فاصله ارسال مجدد کد (ثانیه)">
          <input type="number" min={15} max={300} value={values.auth.otp_resend_cooldown_seconds}
            onChange={e=>change("auth",{...values.auth,otp_resend_cooldown_seconds:e.target.valueAsNumber})}/>
        </Field>
        <Field label="اعتبار کد پیامکی (ثانیه)">
          <input type="number" min={60} max={600} value={values.auth.otp_ttl_seconds}
            onChange={e=>change("auth",{...values.auth,otp_ttl_seconds:e.target.valueAsNumber})}/>
        </Field>
        <Field label="حداکثر تلاش اشتباه">
          <input type="number" min={3} max={10} value={values.auth.otp_max_attempts}
            onChange={e=>change("auth",{...values.auth,otp_max_attempts:e.target.valueAsNumber})}/>
        </Field>
      </div>
      <div className="m-row">
        <label className="m-row"><input type="checkbox" checked={values.auth.mobile_guest_checkout}
          onChange={e=>change("auth",{...values.auth,mobile_guest_checkout:e.target.checked})}/>خرید مهمان با موبایل تأییدشده (بدون نیاز به ایمیل)</label>
        <label className="m-row"><input type="checkbox" checked={values.address_rules.require_building_number}
          onChange={e=>change("address_rules",{...values.address_rules,require_building_number:e.target.checked})}/>الزام پلاک</label>
        <label className="m-row"><input type="checkbox" checked={values.address_rules.require_national_id}
          onChange={e=>change("address_rules",{...values.address_rules,require_national_id:e.target.checked})}/>الزام کد ملی</label>
        <label className="m-row"><input type="checkbox" checked={values.address_rules.allow_po_box_postal}
          onChange={e=>change("address_rules",{...values.address_rules,allow_po_box_postal:e.target.checked})}/>پذیرش کد صندوق پستی</label>
      </div>
      <Field label="استعلام رسمی کد پستی (GNAF)">
        <select value={values.address_rules.authoritative_postal_check}
          onChange={e=>change("address_rules",{...values.address_rules,authoritative_postal_check:e.target.value as AddressPrefs["authoritative_postal_check"]})}>
          <option value="off">فقط بررسی ساختار ۱۰ رقمی</option>
          <option value="advisory">پیشنهادی (در صورت تنظیم GNAF)</option>
          <option value="required">الزامی (نیازمند GNAF فعال)</option>
        </select>
      </Field>
      <small>وضعیت پیامک: {data.sms?.enabled ? `${data.sms.provider} (${data.sms.mode})` : "غیرفعال"} · استعلام رسمی GNAF: {data.gnaf_configured ? "پیکربندی شده" : "پیکربندی نشده (اعتبارسنجی فقط ساختاری است)"}</small>
    </section>

    <section className="m-card m-stack"><h2><BadgeCheck size={19}/>وضعیت پرداخت</h2>
      {store.providers.includes("rial")?<p>زرین‌پال · {!data.zarinpal?"شناسه پذیرنده تنظیم نشده است":data.sandbox?"محیط آزمایشی":"شناسه پذیرنده تنظیم شده است"} ·
        حد انتقال از {data.minimum.toLocaleString("fa-IR")} تا {data.maximum.toLocaleString("fa-IR")} ریال</p>:<p>پرداخت ریالی در این پروفایل فعال نیست.</p>}
      <small>این وضعیت فقط تنظیمات سرور را نشان می‌دهد. اتصال زنده و تسویه نیاز به بررسی درگاه دارد.</small>
    </section>

    {data.cod_supported && (
      <section className="m-card m-stack"><h2><Wallet size={19}/>پرداخت در محل (COD)</h2>
        <div className="m-row">
          <label className="m-row"><input type="checkbox" checked={values.cod.enabled}
            onChange={e=>change("cod",{...values.cod,enabled:e.target.checked})}/>فعال‌سازی پرداخت در محل برای کالاهای فیزیکی</label>
          <label className="m-row"><input type="checkbox" checked={values.cod.allow_guests}
            onChange={e=>change("cod",{...values.cod,allow_guests:e.target.checked})}/>مجاز برای مهمان</label>
          <label className="m-row"><input type="checkbox" checked={values.cod.require_verified_phone}
            onChange={e=>change("cod",{...values.cod,require_verified_phone:e.target.checked})}/>الزام موبایل تأییدشده</label>
        </div>
        <div className="m-grid">
          <Field label="حداقل مبلغ (ریال)"><input type="number" min={0} value={values.cod.min_order_irr}
            onChange={e=>change("cod",{...values.cod,min_order_irr:e.target.valueAsNumber||0})}/></Field>
          <Field label="حداکثر مبلغ (ریال)"><input type="number" min={0} value={values.cod.max_order_irr}
            onChange={e=>change("cod",{...values.cod,max_order_irr:e.target.valueAsNumber||0})}/></Field>
          <Field label="کارمزد ثابت (ریال)"><input type="number" min={0} value={values.cod.fee_irr}
            onChange={e=>change("cod",{...values.cod,fee_irr:e.target.valueAsNumber||0})}/></Field>
          <Field label="حداکثر سفارش باز در محل"><input type="number" min={1} max={20} value={values.cod.max_open_cod_orders}
            onChange={e=>change("cod",{...values.cod,max_open_cod_orders:e.target.valueAsNumber||1})}/></Field>
        </div>
        <small>برای خریدهای دیجیتال یا ترکیبی، پرداخت در محل به‌صورت خودکار غیرفعال است.</small>
      </section>
    )}

    <section className="m-card m-stack"><h2><KeyRound size={19}/>حامل‌ها و اعتبارنامهٔ رمزنگاری‌شده</h2>
      <div className="m-row">
        {(["manual","tipax","iran_post"] as const).map(c=>(
          <label key={c} className="m-row">
            <input type="checkbox" checked={values.carriers.enabled_carriers.includes(c)}
              onChange={e=>{
                const next = e.target.checked
                  ? Array.from(new Set([...values.carriers.enabled_carriers, c]))
                  : values.carriers.enabled_carriers.filter(x=>x!==c);
                if(next.length) change("carriers",{...values.carriers,enabled_carriers:next});
              }}/>
            {c==="manual"?"ارسال دستی":c==="tipax"?"تیپاکس":"پست ایران"}
          </label>
        ))}
        <label className="m-row"><input type="checkbox" checked={values.carriers.auto_sync_tracking}
          onChange={e=>change("carriers",{...values.carriers,auto_sync_tracking:e.target.checked})}/>همگام‌سازی خودکار رهگیری</label>
      </div>
      <Field label="حامل پیش‌فرض">
        <select value={values.carriers.default_carrier} onChange={e=>change("carriers",{...values.carriers,default_carrier:e.target.value as CarrierPrefs["default_carrier"]})}>
          <option value="manual">ارسال دستی</option>
          <option value="tipax">تیپاکس</option>
          <option value="iran_post">پست ایران</option>
        </select>
      </Field>
      <details className="m-stack">
        <summary>نشانی‌های مبدأ ارسال ({values.carriers.origins.length.toLocaleString("fa-IR")})</summary>
        {values.carriers.origins.map((o,i)=>(
          <div key={o.id||i} className="m-card m-stack">
            <div className="m-grid">
              <Field label="شناسه انبار مبدأ"><input dir="ltr" value={o.id} onChange={e=>{
                const origins=values.carriers.origins.map((x,j)=>j===i?{...x,id:e.target.value}:x);
                change("carriers",{...values.carriers,origins});
              }}/></Field>
              <Field label="عنوان مبدأ"><input value={o.name} onChange={e=>{
                const origins=values.carriers.origins.map((x,j)=>j===i?{...x,name:e.target.value}:x);
                change("carriers",{...values.carriers,origins});
              }}/></Field>
              <Field label="نام فرستنده"><input value={o.sender_name} onChange={e=>{
                const origins=values.carriers.origins.map((x,j)=>j===i?{...x,sender_name:e.target.value}:x);
                change("carriers",{...values.carriers,origins});
              }}/></Field>
              <Field label="تلفن فرستنده"><input dir="ltr" value={o.phone} onChange={e=>{
                const origins=values.carriers.origins.map((x,j)=>j===i?{...x,phone:e.target.value}:x);
                change("carriers",{...values.carriers,origins});
              }}/></Field>
              <Field label="استان"><input value={o.province} onChange={e=>{
                const origins=values.carriers.origins.map((x,j)=>j===i?{...x,province:e.target.value}:x);
                change("carriers",{...values.carriers,origins});
              }}/></Field>
              <Field label="شهر"><input value={o.city} onChange={e=>{
                const origins=values.carriers.origins.map((x,j)=>j===i?{...x,city:e.target.value}:x);
                change("carriers",{...values.carriers,origins});
              }}/></Field>
              <Field label="خیابان و نشانی"><input value={o.street} onChange={e=>{
                const origins=values.carriers.origins.map((x,j)=>j===i?{...x,street:e.target.value}:x);
                change("carriers",{...values.carriers,origins});
              }}/></Field>
              <Field label="کد پستی"><input dir="ltr" value={o.postal} onChange={e=>{
                const origins=values.carriers.origins.map((x,j)=>j===i?{...x,postal:e.target.value}:x);
                change("carriers",{...values.carriers,origins});
              }}/></Field>
            </div>
            <div className="m-row">
              <label className="m-row"><input type="checkbox" checked={o.is_default} onChange={e=>{
                const origins=values.carriers.origins.map((x,j)=>({...x,is_default:j===i?e.target.checked:false}));
                change("carriers",{...values.carriers,origins});
              }}/> مبدأ پیش‌فرض</label>
              <button type="button" onClick={()=>change("carriers",{...values.carriers,origins:values.carriers.origins.filter((_,j)=>j!==i)})}>حذف مبدأ</button>
            </div>
          </div>
        ))}
        <button type="button" onClick={()=>change("carriers",{...values.carriers,origins:[...values.carriers.origins,{
          id:"origin-"+(values.carriers.origins.length+1),name:"انبار جدید",warehouse_id:"main",
          sender_name:values.name,phone:values.phone,province:"تهران",city:"تهران",street:values.address,
          building_number:"",postal:"1476685461",is_default:values.carriers.origins.length===0,
        }]})}>افزودن نشانی مبدأ</button>
      </details>
      <div className="m-row">
        {(["tipax","iran_post","gnaf","sms"] as const).map(p=>(
          <button key={p} type="button" onClick={()=>{setCredDraft({});setCredMsg("");setCredProvider(p);}}>
            تنظیم {credFields[p].title}
          </button>
        ))}
      </div>
      {credMsg && !credProvider && <p role="status">{credMsg}</p>}
      <small>کلیدهای API تیپاکس، پست ایران و GNAF از طریق اندپوینت امن رمزنگاری‌شده ذخیره می‌شوند و هرگز در رابط کاربری نمایش داده نمی‌شوند.</small>
    </section>
    {rules&&<section className="m-card m-stack"><h2><Truck size={19}/>ارسال و مرجوعی {rules.demo&&"· آزمایشی"}</h2>
      <div className="m-row"><label className="m-row"><input type="checkbox" checked={rules.guest}
        onChange={e=>change("shipping",{...rules,guest:e.target.checked})}/>خرید مهمان</label>
        <Field label="مهلت مرجوعی به روز"><input type="number" min={0} max={365} value={rules.return_days} required
          onChange={e=>change("shipping",{...rules,return_days:e.target.valueAsNumber})}/></Field>
      </div>
      {rules.zones.map((z,i)=><div className="m-grid" key={i}>
        <Field label="کد کشور یا استان"><input required dir="ltr" value={z.id} onChange={e=>zone(i,{id:e.target.value.toUpperCase()})}/></Field>
        <Field label="مقصد"><input required value={z.label} onChange={e=>zone(i,{label:e.target.value})}/></Field>
        <Field label="کرایه به ریال"><input required type="number" min={0} max={Number.MAX_SAFE_INTEGER} value={z.irr} onChange={e=>zone(i,{irr:e.target.valueAsNumber})}/></Field>
        <Field label="مالیات (۱۰۰ برابر درصد)"><input required type="number" min={0} max={10000} value={z.tax_bps} onChange={e=>zone(i,{tax_bps:e.target.valueAsNumber})}/></Field>
        {rules.zones.length>1&&<button type="button" onClick={()=>change("shipping",{...rules,zones:rules.zones.filter((_,j)=>i!==j)})}>حذف مقصد</button>}
      </div>)}
      <small>کد IR کل ایران را پوشش می‌دهد. برای نرخ استانی، کد کشور را با کدهای استان مانند IR-23 جایگزین کنید.</small>
      <div className="m-row"><button type="button" onClick={()=>change("shipping",{...rules,zones:[...rules.zones,{id:"",label:"",irr:0,usdt_cents:0,tax_bps:0}]})}>افزودن مقصد</button>
        <button type="button" onClick={()=>change("shipping",null)}>بازگشت به قواعد پروفایل</button></div>
      <details className="m-stack">
        <summary>روش‌های ارسال پیشرفته ({(rules.methods?.length||0).toLocaleString("fa-IR")})</summary>
        {(rules.methods||[]).map((m,i)=>(
          <div className="m-card m-stack" key={m.id||i}>
            <div className="m-grid">
              <Field label="شناسه روش"><input dir="ltr" value={m.id} onChange={e=>updateMethod(i,{id:e.target.value})}/></Field>
              <Field label="نام روش"><input value={m.name} onChange={e=>updateMethod(i,{name:e.target.value})}/></Field>
              <Field label="نوع"><select value={m.kind} onChange={e=>updateMethod(i,{kind:e.target.value as ShippingMethod["kind"]})}>
                <option value="standard">عادی</option><option value="express">سریع</option>
                <option value="scheduled">زمان‌بندی‌شده</option><option value="pickup">تحویل حضوری</option>
              </select></Field>
              <Field label="حامل"><select value={m.carrier_code} onChange={e=>updateMethod(i,{carrier_code:e.target.value as ShippingMethod["carrier_code"]})}>
                <option value="manual">دستی</option><option value="tipax">تیپاکس</option>
                <option value="iran_post">پست ایران</option><option value="pickup">حضوری</option>
              </select></Field>
              <Field label="مدل قیمت‌گذاری"><select value={m.pricing_mode} onChange={e=>updateMethod(i,{pricing_mode:e.target.value as ShippingMethod["pricing_mode"]})}>
                <option value="flat">نرخ ثابت</option><option value="weight">وزنی</option>
                <option value="volumetric">حجمی</option><option value="quantity">تعدادی</option>
                <option value="order_value">ارزش سفارش</option><option value="combined">ترکیبی</option>
              </select></Field>
              <Field label="هزینه پایه (ریال)"><input type="number" min={0} value={m.base_irr||0} onChange={e=>updateMethod(i,{base_irr:e.target.valueAsNumber||0})}/></Field>
              <Field label="ارسال رایگان بالای (ریال)"><input type="number" min={0} value={m.free_over_irr??""} onChange={e=>updateMethod(i,{free_over_irr:e.target.value===""?null:e.target.valueAsNumber})}/></Field>
              <Field label="برآورد حداقل/حداکثر روز">
                <div className="m-row">
                  <input type="number" min={0} max={90} value={m.estimate_min_days??1} onChange={e=>updateMethod(i,{estimate_min_days:e.target.valueAsNumber||0})}/>
                  <input type="number" min={0} max={90} value={m.estimate_max_days??3} onChange={e=>updateMethod(i,{estimate_max_days:e.target.valueAsNumber||0})}/>
                </div>
              </Field>
              <Field label="استان‌های مجاز (با ویرگول)"><input value={(m.provinces||[]).join(", ")} onChange={e=>updateMethod(i,{provinces:parseCsv(e.target.value)})}/></Field>
              <Field label="شهرهای مجاز (با ویرگول)"><input value={(m.cities||[]).join(", ")} onChange={e=>updateMethod(i,{cities:parseCsv(e.target.value)})}/></Field>
            </div>
            <div className="m-row">
              <label className="m-row"><input type="checkbox" checked={m.active!==false} onChange={e=>updateMethod(i,{active:e.target.checked})}/> فعال</label>
              <label className="m-row"><input type="checkbox" checked={m.cod_allowed!==false} onChange={e=>updateMethod(i,{cod_allowed:e.target.checked})}/> مجاز برای COD</label>
              <button type="button" onClick={()=>change("shipping",{...rules,methods:(rules.methods||[]).filter((_,j)=>j!==i)})}>حذف روش</button>
            </div>
          </div>
        ))}
        <button type="button" onClick={()=>change("shipping",{...rules,methods:[...(rules.methods||[]),{
          id:"method-"+((rules.methods?.length||0)+1),name:"روش ارسال جدید",kind:"standard",
          carrier_code:"manual",active:true,pricing_mode:"flat",base_irr:0,cod_allowed:true,
          estimate_min_days:1,estimate_max_days:3,provinces:[],cities:[],
        }]})}>افزودن روش ارسال</button>
      </details>
    </section>}
    {values.analytics&&values.accounting&&<section className="m-card m-stack"><h2><Landmark size={19}/>کد حساب‌ها برای خروجی سند</h2>
      <div className="m-grid">{keys(accounts).map(k=><Field key={k} label={accounts[k]}><input required maxLength={32}
        dir="ltr" value={values.accounts[k]} onChange={e=>change("accounts",{...values.accounts,[k]:e.target.value})}/></Field>)}</div></section>}
    {error&&<p role="alert">{error}</p>}
    <div><button className="m-primary" disabled={saving}><Save size={18}/>ذخیره تنظیمات</button></div>
    {confirm&&<Dialog title="ذخیره تنظیمات فروشگاه" onClose={()=>review(false)}>
      <p>تغییرات برای همکاران و خریدهای جدید اعمال می‌شود. سفارش‌های قبلی بدون تغییر می‌مانند.</p>
      <button type="button" className="m-primary" disabled={saving} onClick={save}>تأیید و ذخیره</button>
    </Dialog>}
    {credProvider&&<Dialog title={credFields[credProvider].title} onClose={()=>{if(!credBusy)setCredProvider(null)}}>
      <div className="m-stack">
        <small>مقادیر به‌صورت فقط‌نوشتنی رمزنگاری می‌شوند و هرگز دوباره نمایش داده نمی‌شوند.</small>
        {credFields[credProvider].keys.map(([k,label,secret])=>(
          <Field key={k} label={label}>
            <input type={secret?"password":"text"} dir="ltr" autoComplete="new-password"
              value={credDraft[k]||""} onChange={e=>setCredDraft(prev=>({...prev,[k]:e.target.value}))}/>
          </Field>
        ))}
        {credMsg&&<p role="alert">{credMsg}</p>}
        <button type="button" className="m-primary" disabled={credBusy} onClick={saveCreds}>
          {credBusy?"در حال ذخیره…":"ذخیره رمزنگاری‌شده"}
        </button>
      </div>
    </Dialog>}
  </form>;
}

