"use client";

import { useRouter } from "next/navigation";
import { Check, CreditCard, KeyRound, ShieldCheck, Tag, Wallet, Zap } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { setPlanUrl, VariantPicker } from "./VariantPicker";
import { CustomCart, ProductIndustryDetails } from "./IndustryDetails";
import { Gallery } from "../store/Collection";
import { Button } from "@/components/ui/Button";
import { useToast } from "@/components/ui/Toast";
import { api, apiFetch, ApiError } from "@/lib/api";
import { faDigits, formatToman, formatUsd, usdFromIrr } from "@/lib/format";
import { AddCart } from "@/components/cart/Cart";
import { useCheckout } from "@/lib/useCheckout";
import { safePaymentUrl } from "@/lib/safe-url";
import type { CheckoutQuote, Plan, Product, Rate, User } from "@/lib/types";
import type { PublicDetails } from "@/lib/industry";

type Method = "rial" | "bnpl" | "crypto" | "wallet";

const methodOptions: { id: Method; title: string; subtitle: string; icon: typeof CreditCard }[] = [
  { id: "rial", title: "پرداخت ریالی", subtitle: "درگاه امن زرین‌پال", icon: CreditCard },
  { id: "bnpl", title: "پرداخت اقساطی آزمایشی", subtitle: "آزمایشی", icon: Tag },
  { id: "crypto", title: "پرداخت کریپتو", subtitle: "USDT (TRC20)", icon: Zap },
  { id: "wallet", title: "کیف پول فروشگاه", subtitle: "پرداخت آنی از موجودی", icon: Wallet },
];

const STORAGE_PREFIX = "hoosh-plan-";

function discountOf(plan: Plan) {
  if (!plan.compare_at_price_irr || plan.compare_at_price_irr <= plan.price_irr) return 0;
  return Math.round((1 - plan.price_irr / plan.compare_at_price_irr) * 100);
}

export function PlanPicker({
  plans,
  product,
  user,
  slug,
  rate = null,
  details = null,
}: {
  plans: Plan[];
  product?:Product;
  user: User | null;
  slug: string;
  rate?: Rate | null;
  details?: PublicDetails | null;
}) {
  const router = useRouter();
  const submit = useCheckout();
  const promoRequest = useRef(0);
  const { toast } = useToast();
  const available = useMemo(() => plans.filter((p) => p.is_active), [plans]);
  const defaultPlan = useMemo(() => available.find((p) => p.stock > 0) ?? available[0], [available]);
  const [planId, setPlanId] = useState<string>(defaultPlan?.id ?? "");
  const [method, setMethod] = useState<Method>("rial");
  const [promoInput, setPromoInput] = useState("");
  const [appliedPromo, setAppliedPromo] = useState<{ code: string; discount_irr: number; final_price_irr: number; quote: CheckoutQuote } | null>(null);
  const [promoLoading, setPromoLoading] = useState(false);
  const [loading, setLoading] = useState(false);
  const planRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const methodRefs = useRef<Record<string, HTMLButtonElement | null>>({});

  useEffect(() => {
    if (available.length === 0) return;
    const params = new URLSearchParams(window.location.search);
    const fromUrl = params.get("plan");
    let stored: string | null = null;
    try {
      stored = sessionStorage.getItem(STORAGE_PREFIX + slug);
    } catch {
      /* storage may be unavailable */
    }
    const candidate = [fromUrl, stored].find((id) => id && available.some((p) => p.id === id && (id === fromUrl || p.stock > 0)));
    if (candidate) setPlanId(candidate);
  }, [available, slug]);

  const selected = available.find((p) => p.id === planId) ?? defaultPlan;
  const effectivePriceIrr = appliedPromo ? appliedPromo.final_price_irr : (selected?.price_irr ?? 0);
  const quote = appliedPromo?.quote ?? selected?.quote;
  const methods = methodOptions.filter((option) => quote?.amounts[option.id]);
  const amount = quote?.amounts[method];
  const bestValueId = useMemo(() => {
    if (available.length < 2 || available.some(p => p.fulfillment !== "account")) return null;
    return [...available].sort((a, b) => a.price_irr / a.duration_days - b.price_irr / b.duration_days)[0]?.id ?? null;
  }, [available]);

  const walletOk = user ? user.wallet_balance >= effectivePriceIrr : false;

  useEffect(() => {
    try {
      const welcome = localStorage.getItem("hoosh-welcome-promo");
      if (welcome && !promoInput) setPromoInput(welcome);
    } catch {
      /* ignore */
    }
  }, [promoInput]);

  useEffect(() => {
    if (!amount || (method === "wallet" && !walletOk)) {
      const fallback = methodOptions.find(({ id }) => quote?.amounts[id] && (id !== "wallet" || walletOk));
      if (fallback) setMethod(fallback.id);
    }
  }, [amount, method, walletOk, quote]);

  function choosePlan(id: string) {
    promoRequest.current++;
    setPromoLoading(false);
    setPlanId(id);
    setPlanUrl(id);
    setAppliedPromo(null);
    try {
      sessionStorage.setItem(STORAGE_PREFIX + slug, id);
    } catch {
      /* storage may be unavailable */
    }
  }

  async function applyPromo() {
    if (!selected || !promoInput.trim()) return;
    const request = ++promoRequest.current;
    setPromoLoading(true);
    try {
      const res = await api.validatePromo(promoInput.trim(), selected.id);
      if (promoRequest.current !== request) return;
      setAppliedPromo({
        quote: res.quote,
        code: res.code,
        discount_irr: res.discount_irr,
        final_price_irr: res.final_price_irr,
      });
      toast(`کد تخفیف ${res.code} اعمال شد`, "success");
    } catch (error) {
      if (promoRequest.current !== request) return;
      setAppliedPromo(null);
      toast(error instanceof ApiError ? error.message : "کد تخفیف معتبر نیست", "error");
    } finally {
      if (promoRequest.current === request) setPromoLoading(false);
    }
  }

  function onPlanKeyDown(event: React.KeyboardEvent, index: number) {
    if (!["ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    const forward = event.key === "ArrowDown" || event.key === "ArrowLeft";
    let next = index;
    for (let i = 0; i < available.length; i += 1) {
      next = (next + (forward ? 1 : -1) + available.length) % available.length;
      if (available[next].stock > 0) break;
    }
    const target = available[next];
    if (target && target.stock > 0) {
      choosePlan(target.id);
      planRefs.current[target.id]?.focus();
    }
  }

  function onMethodKeyDown(event: React.KeyboardEvent, index: number) {
    if (!["ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    const forward = event.key === "ArrowDown" || event.key === "ArrowLeft";
    let next = index;
    for (let i = 0; i < methods.length; i += 1) {
      next = (next + (forward ? 1 : -1) + methods.length) % methods.length;
      if (!(methods[next].id === "wallet" && !walletOk)) break;
    }
    const target = methods[next];
    if (target && !(target.id === "wallet" && !walletOk)) {
      setMethod(target.id);
      methodRefs.current[target.id]?.focus();
    }
  }

  async function buy() {
    if (!selected || loading || promoLoading) return;
    if (!user) {
      try {
        sessionStorage.setItem(STORAGE_PREFIX + slug, selected.id);
      } catch {
        /* storage may be unavailable */
      }
      router.push(`/login?next=${encodeURIComponent(`/products/${slug}?plan=${selected.id}`)}`);
      return;
    }
    if (selected.stock <= 0) {
      toast("موجودی این پلن تمام شده است", "error");
      return;
    }
    if (method === "wallet" && !walletOk) {
      toast("موجودی کیف پول کافی نیست", "error");
      return;
    }
    if (!amount || !quote) return;
    const purchase = { payment_method: method, expected_amount: amount, expected_duration_days: quote.duration_days };
    setLoading(true);
    try {
      const result = await submit([user.id, selected.id, purchase, appliedPromo?.code],
        (key) => api.createOrder(selected.id, purchase, key, appliedPromo?.code));
      if (appliedPromo) {
        try {
          localStorage.removeItem("hoosh-welcome-promo");
        } catch {
          /* ignore */
        }
      }
      const target = result.payment?.status === "pending" ? safePaymentUrl(result.payment.payment_url) : null;
      if (target) {
        window.location.href = target;
        return;
      }
      toast("سفارش ثبت شد", "success");
      router.push(`/orders/${result.order.id}`);
    } catch (error) {
      toast(error instanceof ApiError ? error.message : "ثبت سفارش ناموفق بود", "error");
      setLoading(false);
    }
  }

  if (!selected) {
    return (
      <div className="surface rounded-[28px] p-6 text-[15px] text-ink-muted">پلن فعالی برای این محصول وجود ندارد.</div>
    );
  }

  const selectedDiscount = discountOf(selected);
  const outOfStock = selected.stock <= 0;
  const matrix = available.some(p => Object.keys(p.options).length > 0);

  return (
    <div id="buy-box" className="glass-strong rim scroll-mt-28 rounded-[28px] p-5 sm:p-6">
      {selected.fulfillment==="account" && <div className="mb-4 flex flex-wrap gap-1.5">
        <span className="inline-flex items-center gap-1 rounded-full bg-mint/12 px-2.5 py-1 text-[11px] font-bold text-mint">
          <Zap className="size-3" aria-hidden />
          تحویل آنی ۰–۶۰ ثانیه
        </span>
        <span className="inline-flex items-center gap-1 rounded-full bg-ice/12 px-2.5 py-1 text-[11px] font-bold text-ice">
          <KeyRound className="size-3" aria-hidden />
          OTP زنده در داشبورد
        </span>
        <span className="inline-flex items-center gap-1 rounded-full bg-[var(--surface-2)] px-2.5 py-1 text-[11px] font-semibold text-ink-muted">
          <ShieldCheck className="size-3 text-mint" aria-hidden />
          گارانتی کامل دوره
        </span>
      </div>}

      {product && product.photos.length > 0 && <Gallery key={selected.id} product={product} plan={selected}/>}
      {matrix ? <>
        <VariantPicker choices={available} selected={selected} choose={choosePlan} busy={loading}/>
        {selected.compare_at_price_irr && selected.compare_at_price_irr > selected.price_irr &&
          <del>{formatToman(selected.compare_at_price_irr)} تومان</del>}
        <strong aria-live="polite">{formatToman(selected.price_irr)} تومان</strong>
      </> : <>
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-lg font-bold text-ink">انتخاب پلن</h2>
        <span className="text-xs text-ink-faint">{faDigits(available.length)} پلن فعال</span>
      </div>

      <div className="mt-4 space-y-2" role="radiogroup" aria-label="انتخاب پلن">
        {available.map((plan, index) => {
          const active = plan.id === selected.id;
          const disabled = plan.stock <= 0;
          const discount = discountOf(plan);
          return (
            <button
              key={plan.id}
              ref={(el) => {
                planRefs.current[plan.id] = el;
              }}
              type="button"
              role="radio"
              aria-checked={active}
              disabled={disabled || loading}
              tabIndex={active ? 0 : -1}
              onClick={() => choosePlan(plan.id)}
              onKeyDown={(e) => onPlanKeyDown(e, index)}
              className={`press flex w-full items-center justify-between gap-3 rounded-[18px] border p-3.5 text-right transition-all duration-200 disabled:opacity-45 ${
                active
                  ? "border-[var(--accent)] bg-ice/[0.07] shadow-[0_0_0_3px_color-mix(in_srgb,var(--accent)_12%,transparent)]"
                  : "border-transparent bg-[var(--surface-2)] hover:bg-[var(--fill)]"
              }`}
            >
              <span className="flex items-center gap-3">
                <span
                  className={`grid size-6 shrink-0 place-items-center rounded-full border-2 transition-colors ${
                    active ? "border-[var(--accent)] bg-[var(--accent)] text-white" : "border-[var(--separator-strong)]"
                  }`}
                  aria-hidden
                >
                  {active ? <Check className="size-3.5" strokeWidth={3} /> : null}
                </span>
                <span>
                  <span className="block text-[15px] font-bold text-ink">{plan.name}</span>
                  <span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-faint">
                    <span>{plan.fulfillment==="physical"?"کالای فیزیکی":plan.fulfillment==="license"?"کلید مجوز":faDigits(plan.duration_days)+" روز"}</span>
                    <span aria-hidden>·</span>
                    <span>{plan.unlimited ? "دانلود" : plan.stock > 0 ? `${faDigits(plan.stock)} موجود` : "ناموجود"}</span>
                    {plan.id === bestValueId ? (
                      <span className="rounded-full bg-ice/12 px-2 py-0.5 font-bold text-ice">بهترین ارزش</span>
                    ) : null}
                  </span>
                </span>
              </span>
              <span className="shrink-0 text-left">
                <span className="tabular block text-[15px] font-bold text-ink">
                  {formatToman(plan.price_irr)} <span className="text-xs font-medium text-ink-muted">تومان</span>
                </span>
                {discount > 0 || plan.compare_at_price_irr ? (
                  <span className="mt-0.5 flex items-center justify-end gap-1.5">
                    {discount > 0 ? (
                      <span className="rounded-full bg-mint/12 px-1.5 py-0.5 text-[11px] font-bold text-mint">
                        {faDigits(discount)}٪
                      </span>
                    ) : null}
                    {plan.compare_at_price_irr ? (
                      <span className="tabular text-xs text-ink-faint line-through">
                        {formatToman(plan.compare_at_price_irr)}
                      </span>
                    ) : null}
                  </span>
                ) : null}
                {rate ? (
                  <span className="tabular mt-0.5 block text-[11px] text-ink-faint">
                    ≈ {formatUsd(usdFromIrr(plan.price_irr, rate.usd_toman))} دلار
                  </span>
                ) : null}
              </span>
            </button>
          );
        })}
      </div>

      </>}
      {selected.fulfillment === "account" ? <>
      <h2 className="mt-7 text-lg font-bold text-ink">روش پرداخت</h2>
      <div className="mt-3 space-y-2" role="radiogroup" aria-label="روش پرداخت">
        {methods.map((item, index) => {
          const active = method === item.id;
          const disabled = item.id === "wallet" && !walletOk;
          return (
            <button
              key={item.id}
              ref={(el) => {
                methodRefs.current[item.id] = el;
              }}
              type="button"
              role="radio"
              aria-checked={active}
              disabled={disabled || loading}
              tabIndex={active ? 0 : -1}
              onClick={() => setMethod(item.id)}
              onKeyDown={(e) => onMethodKeyDown(e, index)}
              className={`press flex w-full items-center justify-between gap-3 rounded-[18px] border p-3.5 text-right transition-all duration-200 disabled:opacity-55 ${
                active
                  ? "border-[var(--accent)] bg-ice/[0.07]"
                  : "border-transparent bg-[var(--surface-2)] hover:bg-[var(--fill)]"
              }`}
            >
              <span className="flex items-center gap-3">
                <span
                  className={`grid size-10 shrink-0 place-items-center rounded-[13px] ${
                    active ? "bg-ice/12 text-ice" : "bg-[var(--surface-2)] text-ink-muted"
                  }`}
                >
                  <item.icon className="size-[18px]" aria-hidden />
                </span>
                <span>
                  <span className="block text-[15px] font-semibold text-ink">{item.title}</span>
                  <span className="mt-0.5 block text-xs text-ink-faint">
                    {item.id === "wallet" && user
                      ? `موجودی: ${formatToman(user.wallet_balance)} تومان`
                      : item.id === "bnpl"
                        ? `${faDigits(quote?.installments ?? 0)} قسط`
                        : item.subtitle}
                  </span>
                </span>
              </span>
              {item.id === "wallet" && !walletOk ? (
                <span className="shrink-0 text-xs font-medium text-amber">موجودی ناکافی</span>
              ) : active ? (
                <Check className="size-4 shrink-0 text-ice" aria-hidden />
              ) : null}
            </button>
          );
        })}
      </div>

      <div className="mt-5 flex gap-2">
        <input
          type="text"
          dir="auto"
          value={promoInput}
          aria-label="کد تخفیف"
          disabled={loading || promoLoading}
          onChange={(e) => { setPromoInput(e.target.value); setAppliedPromo(null); }}
          placeholder="کد تخفیف (اختیاری)"
          className="field h-11 flex-1 text-sm placeholder:text-right"
        />
        <Button type="button" variant="secondary" disabled={loading} onClick={applyPromo} loading={promoLoading} className="h-11 px-4">
          اعمال
        </Button>
      </div>

      <div className="mt-5 flex items-center justify-between gap-3 border-t border-[var(--separator)] pt-5">
        <span className="text-sm text-ink-muted">مبلغ قابل پرداخت</span>
        <span className="text-left">
          <span aria-live="polite" className="tabular block text-2xl font-extrabold text-ink">
            {method === "crypto" && amount ? <bdi dir="ltr">{(amount / 100).toFixed(2)} USDT</bdi> :
              <>{formatToman(effectivePriceIrr)} <span className="text-sm font-medium text-ink-muted">تومان</span></>}
          </span>
          {appliedPromo ? (
            <span className="mt-0.5 block text-xs font-semibold text-mint">
              {formatToman(appliedPromo.discount_irr)} تومان تخفیف ({appliedPromo.code})
            </span>
          ) : selectedDiscount > 0 ? (
            <span className="mt-0.5 block text-xs font-semibold text-mint">
              {faDigits(selectedDiscount)}٪ تخفیف نسبت به قیمت قبل
            </span>
          ) : null}
          {rate && method !== "crypto" ? (
            <span className="tabular mt-0.5 block text-xs text-ink-faint">
              معادل {formatUsd(usdFromIrr(effectivePriceIrr, rate.usd_toman))} دلار
            </span>
          ) : null}
        </span>
      </div>

      {user && !methods.some(({ id }) => id !== "wallet" || walletOk) ? (
        <p role="status" className="mt-4 text-sm text-amber">در حال حاضر روش پرداخت قابل استفاده‌ای وجود ندارد.</p>
      ) : null}
      </> : <p className="mt-5 text-sm">{selected.fulfillment === "physical" ? "کالای فیزیکی" : selected.fulfillment === "license" ? "کلید مجوز" : "فایل قابل دانلود"} · روش پرداخت را در سبد خرید انتخاب کنید.</p>}
      {available.some(plan => !plan.stock) && (
        <details className="mt-4 rounded-2xl bg-[var(--surface-2)] p-4 text-sm">
          <summary className="cursor-pointer">اطلاع از موجود شدن پلن</summary>
          <form className="mt-3 grid gap-3" onSubmit={async event => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            try {
              await apiFetch("/products/" + slug + "/stock-alert", {
                method: "POST", body: JSON.stringify({ plan_id: data.get("plan_id"), email: data.get("email") }),
              });
              toast("درخواست اطلاع‌رسانی ثبت شد", "success");
            } catch (error) {
              toast(error instanceof ApiError ? error.message : "ثبت درخواست ناموفق بود", "error");
            }
          }}>
            <select className="field" name="plan_id" aria-label="پلن ناموجود">
              {available.filter(plan => !plan.stock).map(plan => <option key={plan.id} value={plan.id}>{plan.name}</option>)}
            </select>
            <input className="field" type="email" name="email" dir="ltr" aria-label="ایمیل اطلاع‌رسانی"
              autoComplete="email" required defaultValue={user?.email || ""} placeholder="you@example.com" />
            <Button type="submit" variant="secondary">به من خبر بده</Button>
          </form>
        </details>
      )}
      {!outOfStock && !appliedPromo && (details?.customization.length && selected.fulfillment==="physical"
        ? <CustomCart key={selected.id} details={details} plan={selected} slug={slug}/>
        : <AddCart key={selected.id} plan={selected} slug={slug}/>)}
      {details && selected.fulfillment==="physical" && <ProductIndustryDetails details={details} plans={available}
        plan={selected} onSelect={choosePlan} signedIn={!!user}/>}
      {selected.fulfillment === "account" && <Button onClick={buy} loading={loading} size="lg" className="mt-5 w-full" disabled={outOfStock || promoLoading || Boolean(user && (!amount || (method === "wallet" && !walletOk)))}>
        {outOfStock ? "این پلن ناموجود است" : user ? "پرداخت و تحویل آنی" : "ورود و خرید"}
      </Button>}

      <ul className="mt-5 space-y-2 text-[13px] text-ink-muted">
        <li className="flex items-center gap-2">
          <ShieldCheck className="size-4 shrink-0 text-mint" aria-hidden />
          {selected.fulfillment === "account" ? "گارانتی تعویض در طول دوره اشتراک" : selected.fulfillment === "physical" ? "پیگیری از صفحه سفارش" : "دسترسی از صفحه سفارش"}
        </li>
        <li className="flex items-center gap-2">
          <Zap className="size-4 shrink-0 text-ice" aria-hidden />
          {selected.fulfillment==="physical" ? "هزینه ارسال در سبد خرید محاسبه می‌شود" : "تحویل آنی بلافاصله پس از تأیید پرداخت"}
        </li>
      </ul>
    </div>
  );
}
