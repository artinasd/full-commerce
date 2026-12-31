"use client";

import { useRouter } from "next/navigation";
import { Bell, CreditCard, RefreshCw, Wallet, XCircle } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/Button";
import { useToast } from "@/components/ui/Toast";
import { api, ApiError } from "@/lib/api";
import { formatToman } from "@/lib/format";
import { useCheckout } from "@/lib/useCheckout";
import { safePaymentUrl } from "@/lib/safe-url";
import type { Order, User } from "@/lib/types";

export function OrderActions({ order, user }: { order: Order; user: User }) {
  const router = useRouter();
  const submit = useCheckout();
  const quote = order.renewal_quote;
  const { toast } = useToast();
  const [busy, setBusy] = useState<string | null>(null);

  const [automatic, setAutomatic] = useState(order.auto_renew);
  const [expired, setExpired] = useState(false);
  useEffect(() => {
    if (!order.payment_deadline || order.status !== "pending_payment") return;
    const remaining = Date.parse(order.payment_deadline) - Date.now();
    const timeout = setTimeout(() => setExpired(true), Math.max(0, remaining));
    return () => clearTimeout(timeout);
  }, [order.payment_deadline, order.status]);

  const pendingPayment = order.payments.find((p) => p.status === "pending" && p.payment_url);

  useEffect(() => {
    if (order.status !== "pending_payment" || expired) return;
    const timer = setInterval(async () => {
      try {
        const fresh = await api.order(order.id);
        if (fresh.status !== order.status) router.refresh();
      } catch {
        /* ignore polling errors */
      }
    }, 4000);
    return () => clearInterval(timer);
  }, [order.id, order.status, router]);

  async function cancel() {
    setBusy("cancel");
    try {
      await api.cancelOrder(order.id);
      toast("سفارش لغو شد", "success");
      router.refresh();
    } catch (error) {
      toast(error instanceof ApiError ? error.message : "لغو سفارش ناموفق بود", "error");
    } finally {
      setBusy(null);
    }
  }

  async function toggleRenewal() {
    const previous = automatic;
    setAutomatic(!previous);
    setBusy("auto");
    try {
      const updated = await api.autoRenew(order.id, !previous);
      setAutomatic(updated.auto_renew);
      router.refresh();
    } catch (error) {
      setAutomatic(previous);
      toast(error instanceof ApiError ? error.message : "تغییر وضعیت ناموفق بود", "error");
    } finally {
      setBusy(null);
    }
  }

  async function renew(method: "wallet" | "rial" | "crypto") {
    const amount = quote?.amounts[method];
    if (busy || !amount || !quote) return;
    const purchase = { expected_amount: amount, expected_duration_days: quote.duration_days, payment_method: method };
    setBusy(method);
    try {
      const result = await submit(["renew", order.id, purchase], (key) => api.renew(order.id, purchase, key));
      const target = result.payment?.status === "pending" ? safePaymentUrl(result.payment.payment_url) : null;
      if (target) {
        window.location.href = target;
        return;
      }
      router.push(`/orders/${result.order.id}`);
      router.refresh();
    } catch (error) {
      toast(error instanceof ApiError ? error.message : "تمدید ناموفق بود", "error");
    } finally {
      setBusy(null);
    }
  }

  if (order.status === "pending_payment") {
    return (
      <div className="surface rounded-[28px] p-5 sm:p-6">
        <h2 className="text-base font-bold text-ink">تکمیل پرداخت</h2>
        <p className="mt-2 text-sm leading-7 text-ink-muted">
          پرداخت را پیش از پایان مهلت رزرو تکمیل کنید. پس از پرداخت، اکانت بلافاصله تحویل داده می‌شود.
        </p>
        <div className="mt-5 flex flex-col gap-2.5 sm:flex-row">
          {!expired && safePaymentUrl(pendingPayment?.payment_url) ? (
            <Button href={safePaymentUrl(pendingPayment?.payment_url)!} size="lg" className="flex-1">
              <CreditCard className="size-4" aria-hidden />
              پرداخت {order.currency === "USDT" ? `${order.amount_usdt} USDT` : `${formatToman(order.amount_irr)} تومان`}
            </Button>
          ) : null}
          <Button variant="danger" size="lg" onClick={cancel} loading={busy === "cancel"} className="sm:w-auto">
            <XCircle className="size-4" aria-hidden />
            لغو سفارش
          </Button>
        </div>
        <p className="mt-4 flex items-center gap-1.5 text-xs text-ink-faint">
          <RefreshCw className="size-3.5" aria-hidden />
          این صفحه وضعیت پرداخت را به‌صورت خودکار بررسی می‌کند.
        </p>
      </div>
    );
  }

  if (order.status === "payment_review") {
    return <p role="status" className="surface rounded-[28px] p-6 text-amber">پرداخت دریافت شد اما تحویل انجام نشد. دوباره پرداخت نکنید و با پشتیبانی تماس بگیرید.</p>;
  }

  if (order.status === "delivered" && !quote?.amounts.wallet && automatic) {
    return <Button onClick={toggleRenewal} disabled={!!busy}>لغو تمدید خودکار</Button>;
  }

  if (order.status === "delivered" && quote?.amounts.wallet) {
    const walletOk = user.wallet_balance >= quote.amounts.wallet;
    return (
      <div className="surface rounded-[28px] p-5 sm:p-6">
        <h2 className="text-base font-bold text-ink">تمدید اشتراک</h2>
        {!order.renewal_of_order_id && <label className="mt-4 flex items-center gap-2 text-sm">
          <input type="checkbox" checked={automatic} disabled={!!busy} onChange={toggleRenewal} />
          تمدید خودکار از کیف پول با قیمت روز در ۲۴ ساعت پایانی
        </label>}
        <p className="mt-2 text-sm leading-7 text-ink-muted">
          تمدید برای {quote.duration_days} روز با قیمت فعلی {formatToman(quote.amounts.wallet)} تومان
        </p>
        <div className="mt-5 grid gap-2.5 sm:grid-cols-3">
          <Button onClick={() => renew("wallet")} loading={busy === "wallet"} disabled={!!busy || !walletOk} variant="secondary">
            <Wallet className="size-4" aria-hidden /> کیف پول
          </Button>
          {quote.amounts.rial ? (
            <Button onClick={() => renew("rial")} disabled={!!busy} loading={busy === "rial"} variant="secondary">
              <CreditCard className="size-4" aria-hidden /> درگاه ریالی
            </Button>
          ) : null}
          {quote.amounts.crypto ? (
            <Button onClick={() => renew("crypto")} disabled={!!busy} loading={busy === "crypto"} variant="secondary">
              <bdi dir="ltr">{(quote.amounts.crypto / 100).toFixed(2)} USDT</bdi>
            </Button>
          ) : null}
        </div>
        {!walletOk ? (
          <p className="mt-3 text-xs text-amber">موجودی کیف پول برای تمدید کافی نیست.</p>
        ) : null}
        <p className="mt-4 flex items-start gap-2 border-t border-[var(--separator)] pt-4 text-xs leading-6 text-ink-faint">
          <Bell className="mt-0.5 size-3.5 shrink-0 text-ice" aria-hidden />
          یادآوری تمدید پیش از انقضا در بخش اعلان‌های حساب شما نمایش داده می‌شود.
        </p>
      </div>
    );
  }

  return null;
}
