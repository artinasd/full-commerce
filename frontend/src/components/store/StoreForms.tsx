"use client";

import { setPlanUrl, VariantPicker } from "../products/VariantPicker";
import { PhotoEditor } from "./PhotoEditor";
import { AddCart } from "@/components/cart/Cart";
import { DigitalEditor, LicenseEditor } from "@/components/digital/DigitalEditor";
import { CustomCart } from "@/components/products/IndustryDetails";
import type { PublicDetails } from "@/lib/industry";
import { useState, useRef, useEffect, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { api, apiFetch, ApiError } from "@/lib/api";
import { useCheckout } from "@/lib/useCheckout";
import { safePaymentUrl } from "@/lib/safe-url";
import { enabled, english, industryEnabled, money, number, store } from "@/lib/store";
import { t } from "@/lib/messages";
import type { Order, Plan, Product, User } from "@/lib/types";

type Action = (fields: FormData) => Promise<string | void>;
const field = (data: FormData, key: string) => String(data.get(key) ?? "");
const reload = () => window.location.reload();

function Form({ children, submit, label, action, plain = false }: {
  children?: ReactNode; submit: Action; label: string; action?: string; plain?: boolean;
}) {
  const locked = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  return <form className="stack" onSubmit={async event => {
    event.preventDefault();
    if (locked.current) return;
    locked.current = true;
    setError(""); setNotice(""); setBusy(true);
    try {
      const result = await submit(new FormData(event.currentTarget));
      if (result) setNotice(result);
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      setError(status === 429 ? t("wait") : status === 409 ? t("conflict") :
        action === "token" && status === 400 ? t("invalidLink") :
        action === "purchase" && status === 400 ? t("priceChanged") :
        status >= 400 && status < 500 ? t("invalid") : t("error"));
    } finally { locked.current = false; setBusy(false); }
  }}>
    {children}
    <button className={plain ? "plain" : ""} type="submit" disabled={busy}>{label}</button>
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
  </form>;
}

export function SignOut() {
  return <Form plain label={t("signOut")} submit={async () => {
    await apiFetch("/auth/logout", { method:"POST" });
    window.location.assign("/");
  }} />;
}

import { toLatinDigits } from "@/lib/iran";

export function Login({
  register,
  next,
  referral,
  recovery,
  recoverySms = false,
  mobile = false,
  emailEnabled = true,
  loginMode = "combined",
  cooldownSeconds = 60,
}: {
  register: boolean;
  next: string;
  referral?: string;
  recovery: boolean;
  recoverySms?: boolean;
  mobile?: boolean;
  emailEnabled?: boolean;
  loginMode?: "combined" | "mobile_only" | "email_only";
  cooldownSeconds?: number;
}) {
  const [forgot, setForgot] = useState(false);
  const [channel, setChannel] = useState<"mobile" | "email">(
    mobile && loginMode === "mobile_only" ? "mobile" : "email",
  );
  const [phone, setPhone] = useState("");
  const [otp, setOtp] = useState("");
  const [otpSent, setOtpSent] = useState(false);
  const [devCode, setDevCode] = useState<string | null>(null);
  const [timer, setTimer] = useState(0);
  const [migrateCreds, setMigrateCreds] = useState<{ email: string; password: string } | null>(null);
  const [smsRecover, setSmsRecover] = useState(false);

  useEffect(() => {
    if (timer <= 0) return;
    const id = setInterval(() => setTimer((v) => Math.max(0, v - 1)), 1000);
    return () => clearInterval(id);
  }, [timer]);

  const title = migrateCreds
    ? "اتصال شماره موبایل به حساب"
    : smsRecover
      ? "بازیابی رمز با پیامک"
      : forgot
        ? t("reset")
        : register
          ? t("register")
          : t("signIn");

  const activeChannel = migrateCreds || smsRecover ? "mobile" : !emailEnabled && mobile ? "mobile" : channel;

  async function sendOtp(purpose: "login" | "link" | "recover") {
    const res = await apiFetch<{ phone: string; cooldown_seconds?: number; dev_code?: string | null }>(
      "/auth/mobile/request",
      {
        method: "POST",
        body: JSON.stringify({ phone: toLatinDigits(phone.trim()), purpose }),
      },
    );
    setPhone(res.phone);
    setOtpSent(true);
    setTimer(res.cooldown_seconds || cooldownSeconds);
    setDevCode(res.dev_code || null);
  }

  return <div className="narrow box stack"><h1>{title}</h1>
    {!migrateCreds && !smsRecover && !forgot && mobile && emailEnabled && (
      <div className="row" role="tablist">
        <button type="button" className={activeChannel==="mobile"?"":"plain"} onClick={()=>{setChannel("mobile");setOtpSent(false);}}>
          شماره موبایل (پیامک)
        </button>
        <button type="button" className={activeChannel==="email"?"":"plain"} onClick={()=>setChannel("email")}>
          ایمیل و رمز عبور
        </button>
      </div>
    )}
    {activeChannel === "mobile" ? (
      <Form
        key={`${title}-${otpSent}`}
        label={otpSent ? (smsRecover ? "تغییر رمز عبور" : "تأیید و ورود") : "ارسال کد تأیید"}
        submit={async data => {
          if (!otpSent) {
            await sendOtp(migrateCreds ? "link" : smsRecover ? "recover" : "login");
            return "کد تأیید پیامکی ارسال شد.";
          }
          const cleanPhone = toLatinDigits(phone.trim());
          const cleanCode = toLatinDigits(otp.trim());
          if (migrateCreds) {
            await apiFetch("/auth/migrate-mobile", {
              method: "POST",
              body: JSON.stringify({ ...migrateCreds, phone: cleanPhone, code: cleanCode }),
            });
            window.location.assign(next);
            return;
          }
          if (smsRecover) {
            await apiFetch("/auth/mobile/recover", {
              method: "POST",
              body: JSON.stringify({ phone: cleanPhone, code: cleanCode, new_password: field(data, "password") }),
            });
            setSmsRecover(false);
            setOtpSent(false);
            return "رمز عبور با موفقیت تغییر کرد.";
          }
          const result = await apiFetch<{ welcome_promo_code?: string }>("/auth/mobile/verify", {
            method: "POST",
            body: JSON.stringify({ phone: cleanPhone, code: cleanCode, referral_code: referral }),
          });
          if (result.welcome_promo_code) {
            try { sessionStorage.setItem("store-promo", result.welcome_promo_code); } catch { /* optional */ }
          }
          window.location.assign(next);
        }}
      >
        <label>شماره موبایل
          <input type="tel" dir="ltr" autoComplete="tel" required placeholder="09123456789"
            value={phone} onChange={e=>setPhone(e.target.value)} disabled={otpSent} />
        </label>
        {otpSent && <>
          {devCode && <small role="status">کد آزمایشی توسعه: <bdi>{devCode}</bdi></small>}
          <label>کد تأیید ۶ رقمی
            <input type="text" inputMode="numeric" dir="ltr" autoComplete="one-time-code" required
              placeholder="123456" value={otp} onChange={e=>setOtp(e.target.value)} />
          </label>
          {smsRecover && <label>{t("newPassword")}<input type="password" dir="ltr" name="password" required minLength={8} maxLength={128} /></label>}
          <div className="row">
            <button type="button" className="plain" onClick={()=>{setOtpSent(false);setOtp("");}}>تغییر شماره</button>
            {timer > 0 ? <small>ارسال مجدد تا {timer} ثانیه</small> :
              <button type="button" className="plain" onClick={()=>void sendOtp(migrateCreds?"link":smsRecover?"recover":"login")}>ارسال مجدد کد</button>}
          </div>
        </>}
      </Form>
    ) : (
      <Form key={title} label={title} submit={async data => {
        const email = field(data, "email").trim();
        const password = field(data, "password");
        if (forgot) { await api.forgotPassword(email); return t("mailSent"); }
        const res = await fetch(register ? "/api/auth/register" : "/api/auth/login", {
          method:"POST", headers:{"content-type":"application/json"},
          body:JSON.stringify({ email, password, referral_code:register ? referral : undefined }),
        });
        const body = await res.json().catch(() => ({}));
        if (!res.ok) {
          if (res.status === 403 && res.headers.get("x-auth-action") === "migration_required" && mobile) {
            setMigrateCreds({ email, password });
            setOtpSent(false);
            return;
          }
          throw new ApiError(typeof body.detail === "string" ? body.detail : t("invalid"), res.status);
        }
        if (body.welcome_promo_code) {
          try { sessionStorage.setItem("store-promo",body.welcome_promo_code); } catch { /* optional */ }
        }
        window.location.assign(next);
      }}>
        <label>{t("email")}<input type="email" autoComplete="email" dir="ltr" name="email" required /></label>
        {!forgot && <label>{t("password")}<input type="password" dir="ltr" name="password" required minLength={8}
          maxLength={128} autoComplete={register ? "new-password" : "current-password"} /></label>}
      </Form>
    )}
    <div className="row">
      {!migrateCreds && !smsRecover && emailEnabled && <a href={"/login?mode=" + (register || forgot ? "login" : "register") + "&next=" + encodeURIComponent(next)}>
        {register || forgot ? t("signIn") : t("register")}
      </a>}
      {!register && !forgot && !smsRecover && !migrateCreds && recovery && activeChannel === "email" &&
        <button className="plain" onClick={() => setForgot(true)}>{t("forgot")}</button>}
      {!register && !forgot && !smsRecover && !migrateCreds && recoverySms && activeChannel === "mobile" &&
        <button className="plain" onClick={() => { setSmsRecover(true); setOtpSent(false); }}>بازیابی رمز با پیامک</button>}
      {(smsRecover || migrateCreds) &&
        <button className="plain" onClick={() => { setSmsRecover(false); setMigrateCreds(null); setOtpSent(false); }}>بازگشت</button>}
    </div>
  </div>;
}

export function LinkAction({ token, reset }: { token: string; reset: boolean }) {
  const [done,setDone] = useState(false);
  const title = reset ? t("reset") : t("verify");
  return <div className="narrow box stack"><h1>{title}</h1>
    {done ? <p role="status">{t("success")}</p> : !token ? <p role="alert">{t("invalidLink")}</p> :
      <Form label={title} action="token" submit={async data => {
        if (reset) {
          await api.resetPassword(token,field(data,"password"));
          await fetch("/api/auth/logout",{method:"POST"}).catch(() => undefined);
        } else await api.verifyEmail(token);
        window.history.replaceState(null,"",window.location.pathname);
        setDone(true);
      }}>
        {reset && <label>{t("newPassword")}<input type="password" autoComplete="new-password" dir="ltr"
          name="password" required minLength={8} maxLength={128} /></label>}
      </Form>}
    <a href="/login">{t("signIn")}</a>
  </div>;
}

export function Verify() {
  return <Form plain label={t("resend")} submit={async () => { await api.sendVerification(); return t("mailSent"); }} />;
}

export function Purchase({ plans, slug, user, order, selected, onSelect, details }: {
  plans?: Plan[]; slug: string; user: User | null; order?: Order; selected?: string; onSelect?:(id:string)=>void;
  details?: PublicDetails|null;
}) {
  const choices = plans || [];
  const [id, setId] = useState(selected || (choices.find(p => p.stock) || choices[0])?.id);
  const plan = choices.find(p => p.id === id) || choices[0];
  const planId = order?.plan_id || plan?.id;
  const [code,setCode] = useState("");
  const [promo,setPromo] = useState<Awaited<ReturnType<typeof api.validatePromo>>>();
  const [gateway,setGateway] = useState<string>("");
  const [welcome, setWelcome] = useState("");
  const request = useRef(0);
  const submit = useCheckout();
  useEffect(() => {
    if (enabled("promotions") && !order) {
      try { setWelcome(sessionStorage.getItem("store-promo") || ""); } catch { /* optional */ }
    }
  },[order]);
  if (!planId) return <p>{t("soldOut")}</p>;
  const quote = order?.renewal_quote || promo?.quote || plan?.quote;
  const methods = (["rial","crypto","wallet","bnpl"] as const).filter(key => quote?.amounts[key] !== undefined);
  const method = methods.find(key => key === gateway) || methods[0];
  const amount = quote?.amounts[method];
  function selectVariant(next: string) {
    request.current++;
    setId(next);
    onSelect?.(next);
    setPlanUrl(next);
    setPromo(undefined);
    setCode("");
    setGateway("");
  }
  const matrix = choices.some(choice => Object.keys(choice.options).length > 0);
  const physical = choices.length > 0 && choices.every(choice => choice.fulfillment === "physical");
  const cartButton = plan && (details?.customization.length && plan.fulfillment==="physical"
    ? <CustomCart key={plan.id} details={details} plan={plan} slug={slug}/>
    : <AddCart key={plan.id} plan={plan} slug={slug}/>);
  return <div className="box stack">
    {plan && !order && matrix && <VariantPicker choices={choices} selected={plan} choose={selectVariant}/>}
    {plan && !order && !matrix && physical && <fieldset className="variant-list">
      <legend>{t(store.theme==="clothing" ? "size" : "variant")}</legend>
      {choices.map(option => <button key={option.id} type="button" aria-pressed={option.id===plan.id}
        onClick={()=>selectVariant(option.id)}>{option.name}{!option.stock && " · "+t("soldOut")}</button>)}
    </fieldset>}
    {plan && !order && !matrix && !physical && <label>{t("plan")}
      <select value={plan.id} onChange={event => selectVariant(event.target.value)}>{choices.map(p => <option key={p.id} value={p.id}>
        {p.name} · {p.course_id && p.duration_days === 0 ? (english ? "Lifetime access" : "دسترسی دائمی")
          : p.fulfillment==="physical" ? t("physical") : p.fulfillment==="license" ? t("license")
          : number(p.duration_days)+" "+t("days")}
      </option>)}</select>
    </label>}
    {plan && !order && !plan.stock ? <>
      <strong>{t("soldOut")}</strong>
      {enabled("stockAlerts") && <Form label={t("notify")} submit={async data => {
        const emailVal = field(data,"email").trim();
        const phoneVal = field(data,"phone").trim();
        if (!emailVal && !phoneVal) throw new ApiError(t("invalid"), 422);
        await apiFetch("/products/" + encodeURIComponent(slug) + "/stock-alert", {
          method:"POST",body:JSON.stringify({
            plan_id:planId,
            email:emailVal || undefined,
            phone:phoneVal ? toLatinDigits(phoneVal) : undefined,
          }),
        });
        return t("success");
      }}>
        <label>{t("email")}<input type="email" name="email" required={!(enabled("sms") && store.direction === "rtl")} defaultValue={user?.email || ""}/></label>
        {enabled("sms") && store.direction === "rtl" && (
          <label>شماره موبایل (پیامک)<input type="tel" name="phone" dir="ltr" placeholder="09123456789" defaultValue={user?.phone || ""}/></label>
        )}
      </Form>}
    </> : !quote || amount === undefined ? <>
      <p>{t("noPayment")}</p>
      {plan && !order && !promo && store.providers.includes("rial") && cartButton}
    </> : <>
      {plan && !order && plan.fulfillment!=="account" ? <>
        {plan.compare_at_price_irr && method!=="crypto" && plan.compare_at_price_irr > plan.price_irr &&
          <del>{money(plan.compare_at_price_irr)}</del>}
        <strong aria-live="polite">{money(amount,method==="crypto")}</strong>
        <p>{plan.course_id ? (english ? "Online course" : "دورهٔ آموزشی") : t(plan.fulfillment)}</p>
        {cartButton}
      </> : <>
      {!order && enabled("promotions") && user && <>
        {welcome && <p>{t("welcome")} <bdi>{welcome}</bdi></p>}
        <Form plain label={t("apply")} submit={async () => {
          const version = ++request.current;
          const result = await api.validatePromo(code.trim(),planId);
          if (request.current === version) setPromo(result);
        }}><label>{t("promo")}<input required value={code} onChange={e => {
          request.current++; setCode(e.target.value); setPromo(undefined);
        }} /></label></Form>
      </>}
      <Form action="purchase" label={user ? order ? t("renew") : t("buy") : t("signIn")} submit={async () => {
        if (!user) {
          window.location.assign("/login?next=" + encodeURIComponent("/products/" + slug + "?plan=" + planId));
          return;
        }
        const body = { payment_method:method, expected_amount:amount, expected_duration_days:quote.duration_days };
        const result = await submit([user.id,order?.id,planId,body,promo?.code], key =>
          order ? api.renew(order.id,body,key) : api.createOrder(planId,body,key,promo?.code));
        if (promo) { try { sessionStorage.removeItem("store-promo"); } catch { /* optional */ } }
        const payment = result.payment;
        const target = payment?.status === "pending" ? safePaymentUrl(payment.payment_url) : null;
        window.location.assign(target || "/orders/" + result.order.id);
      }}>
        <label>{t("payment")}<select value={method} onChange={e => setGateway(e.target.value)}>
          {methods.map(key => <option key={key} value={key}>{t(key)}</option>)}
        </select></label>
        <div className="row"><span>{number(quote.duration_days)} {t("days")}</span><strong>{money(amount,method === "crypto")}</strong></div>
        {method === "wallet" && user && <p>{t("balance")} {money(user.wallet_balance)}</p>}
      </Form>
      {plan && !order && !promo && <AddCart key={plan.id} plan={plan} slug={slug}/>}
      </>}
    </>}
  </div>;
}

export function ReviewForm({slug}:{slug:string}) {
  return <Form label={t("send")} submit={async form => {
    await api.submitReview(slug, { rating:Number(field(form,"rating")),title:"",body:field(form,"body") });
    reload();
  }}>
    <label>{t("rating")}<select name="rating">{[5,4,3,2,1].map(n => <option key={n}>{n}</option>)}</select></label>
    <label>{t("review")}<textarea name="body" maxLength={2000} required /></label>
  </Form>;
}

export function Poll({ deadline }: {deadline?: string}) {
  const router = useRouter();
  useEffect(() => {
    if (deadline && Date.parse(deadline) <= Date.now()) return;
    const id = setInterval(() => router.refresh(), 5000);
    return () => clearInterval(id);
  },[router,deadline]);
  return null;
}

export function OrderAction({id, otp=false}:{id:string;otp?:boolean}) {
  return <Form label={otp ? t("otp") : t("cancel")} submit={async () => {
    if (otp) return (await api.otp(id)).code;
    await api.cancelOrder(id); reload();
  }} />;
}

export function TopUp({uid}:{uid:string}) {
  const submit = useCheckout();
  return <Form label={t("topup")} submit={async data => {
    const value = Number(field(data,"amount"));
    const payment = await submit([uid,"topup",value], key => api.topup(value,key));
    const target = safePaymentUrl(payment.payment_url);
    if (target) window.location.assign(target); else reload();
  }}><label>IRR<input type="number" min={10_000} max={1_000_000_000} step="1" name="amount" required /></label></Form>;
}

function FulfillmentFields({plan}:{plan:Plan|null}) {
  const choices = store.commerce.fulfillments;
  const [kind, setKind] = useState(plan?.fulfillment ?? (choices.includes("account") ? "account" : choices[0]));
  return <>
    <label>{t("delivery")}<select name="fulfillment" disabled={!!plan} value={kind}
      onChange={event=>setKind(event.target.value as Plan["fulfillment"])}>
      {choices.map(option=><option key={option} value={option}>{t(option === "account" ? "credentials" : option)}</option>)}
    </select></label>
    {(kind==="account" || kind==="download") &&
      <label>{t("days")}<input type="number" min={1} max={36500} required name="days" defaultValue={plan?.duration_days ?? 30}/></label>}
  </>;
}

export function ManageCatalog({products,canStock=false}:{products:Product[];canStock?:boolean}) {
  return <section className="stack">
    <h2>{t("catalog")}</h2>
    <details><summary>{t("create")}</summary><Form label={t("save")} submit={async form => {
      await api.adminCreateProduct({ name:field(form,"name"), slug:field(form,"slug"), brand:store.name,
        tagline:"", description:field(form,"description"), accent:store.accent, features:[],
        sort_order:products.length, is_active:false });
      reload();
    }}>
      <label>{t("name")}<input name="name" required maxLength={120}/></label>
      <label>{t("slug")}<input name="slug" minLength={2} maxLength={80} pattern="[a-z0-9-]+" required/></label>
      <label>{t("description")}<textarea name="description" required/></label>
    </Form></details>
    {products.map(product => <details key={product.id}>
      <summary>{product.name} · {t(product.is_active ? "active" : "hidden")}</summary>
      <div className="stack">
        <Form label={t(product.is_active ? "hide" : "publish")} submit={async () => {
          await api.adminUpdateProduct(product.id,{...product,is_active:!product.is_active}); reload();
        }}/>
        <details><summary>{t("description")}</summary><Form label={t("save")} submit={async form=>{
          await api.adminUpdateProduct(product.id,{...product,name:field(form,"name"),tagline:field(form,"tagline"),
            description:field(form,"description"),sort_order:Number(field(form,"position"))}); reload();
        }}>
          <label>{t("name")}<input name="name" required maxLength={120} defaultValue={product.name}/></label>
          <label>{store.direction==="rtl"?"زیرعنوان":"Tagline"}<input name="tagline" maxLength={200} defaultValue={product.tagline}/></label>
          <label>{t("description")}<textarea name="description" defaultValue={product.description}/></label>
          <label>{store.direction==="rtl"?"ترتیب":"Position"}<input type="number" name="position" defaultValue={product.sort_order}/></label>
        </Form></details>
        <PhotoEditor product={product}/>
        {[...product.plans, null].map(plan => <details key={plan?.id || "create"}>
          <summary>{plan ? plan.name + " · " + (plan.unlimited?t("download"):number(plan.stock) + " " + t("stock")) : t("addPlan")}</summary>
          <div className="stack">
            <Form label={t("save")} submit={async data => {
              const input = {
                sku:field(data,"sku").trim() || undefined,
                fulfillment:plan?.fulfillment || field(data,"fulfillment") as Plan["fulfillment"],
                name:field(data,"name"),product_id:product.id,duration_days:Number(field(data,"days")),
                price_irr:Number(field(data,"irr")),price_usdt:field(data,"usdt") || plan?.price_usdt || "0",
                sort_order:plan?.sort_order ?? product.plans.length,compare_at_price_irr:plan?.compare_at_price_irr ?? null,
                is_active:field(data,"active") === "yes",
              };
              if (plan) await api.adminUpdatePlan(plan.id,input); else await api.adminCreatePlan(input);
              reload();
            }}>
              <label>{t("name")}<input required name="name" maxLength={120} defaultValue={plan?.name}/></label>
              <label>SKU<input name="sku" dir="ltr" maxLength={80} pattern="[A-Za-z0-9._\-]+" defaultValue={plan?.sku}/></label>
              <FulfillmentFields plan={plan}/>
              <label>{t("irrPrice")}<input type="number" name="irr" min="1" max={Number.MAX_SAFE_INTEGER} required defaultValue={plan?.price_irr}/></label>
              {store.providers.includes("crypto")&&<label>{t("tokenPrice")}<input type="number" name="usdt" min={store.currency === "USDT" ? "0.01" : "0"}
                step="0.01" required={store.currency === "USDT"} defaultValue={plan?.price_usdt}/></label>}
              <label>{t("status")}<select name="active" defaultValue={plan?.is_active === false ? "no" : "yes"}>
                <option value="yes">{t("active")}</option><option value="no">{t("hidden")}</option>
              </select></label>
            </Form>
            {canStock && plan && plan.fulfillment!=="account" && <DigitalStock plan={plan}/>}
            {canStock && plan && plan.fulfillment==="account" && <Form label={t("inventory")} submit={async data => {
              await api.adminAddInventory(plan.id,[{ email:field(data,"email"), password:field(data,"password"),
                totp_secret:field(data,"totp") }]); reload();
            }}>
              <label>{t("email")}<input type="email" name="email" required/></label>
              <label>{t("password")}<input type="password" autoComplete="new-password" name="password" required/></label>
              {enabled("otp") && <label>TOTP<input name="totp"/></label>}
            </Form>}
          </div>
        </details>)}
      </div>
    </details>)}
  </section>;
}

export function DigitalStock({plan, canCatalog=true, canInventory=true}:{
  plan:Plan; canCatalog?:boolean; canInventory?:boolean;
}) {
  if (plan.fulfillment==="physical") return <Form label={t("inventory")} submit={async data=>{
    await apiFetch("/admin/inventory",{method:"POST",body:JSON.stringify({
      plan_id:plan.id,quantity:Number(field(data,"units")),
    })});
    reload();
  }}><label>{t("quantity")}<input type="number" name="units" min={1} max={50000} required/></label></Form>;
  if (plan.fulfillment==="license" && industryEnabled("digital")) {
    return <LicenseEditor planId={plan.id} inventory={canInventory} catalog={canCatalog}/>;
  }
  if (plan.fulfillment==="license") return <Form label={t("inventory")} submit={async data=>{
    await apiFetch("/admin/inventory",{method:"POST",body:JSON.stringify({
      plan_id:plan.id,items:[{license_key:field(data,"key")}],
    })});
    reload();
  }}><label>{t("license")}<input type="password" autoComplete="new-password" name="key" maxLength={1024} required/></label></Form>;
  return canCatalog && !plan.course_id ? <DigitalEditor planId={plan.id} onPublished={reload}/> : null;
}
