"use client";

import { useCheckout } from "@/lib/useCheckout";
import { safePaymentUrl } from "@/lib/safe-url";
import { useState } from "react";

import { Button } from "@/components/ui/Button";
import { useToast } from "@/components/ui/Toast";
import { api, ApiError } from "@/lib/api";
import { faDigits, formatToman } from "@/lib/format";

const presets = [100_000, 300_000, 500_000, 1_000_000];

function toEnglishDigits(value: string) {
  return value
    .replace(/[۰-۹]/g, (d) => String("۰۱۲۳۴۵۶۷۸۹".indexOf(d)))
    .replace(/[٠-٩]/g, (d) => String("٠١٢٣٤٥٦٧٨٩".indexOf(d)))
    .replace(/[^\d]/g, "");
}

export function TopupForm() {
  const checkout = useCheckout();
  const { toast } = useToast();
  const [amountToman, setAmountToman] = useState<number>(300_000);
  const [custom, setCustom] = useState("");
  const [loading, setLoading] = useState(false);

  const amount = custom ? Number(toEnglishDigits(custom)) || 0 : amountToman;

  async function submit() {
    if (loading) return;
    if (amount > 100_000_000) {
      toast("حداکثر مبلغ شارژ ۱۰۰ میلیون تومان است", "error");
      return;
    }
    if (amount < 1_000) {
      toast("حداقل مبلغ شارژ ۱٬۰۰۰ تومان است", "error");
      return;
    }
    setLoading(true);
    try {
      const payment = await checkout(["topup", amount], (key) => api.topup(amount * 10, key));
      const target = payment.status === "pending" ? safePaymentUrl(payment.payment_url) : null;
      if (target) {
        window.location.href = target;
        return;
      }
      toast("درخواست شارژ ثبت شد", "success");
    } catch (error) {
      toast(error instanceof ApiError ? error.message : "شارژ کیف پول ناموفق بود", "error");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="surface rounded-[28px] p-5 sm:p-6">
      <h2 className="text-base font-bold text-ink">شارژ کیف پول</h2>
      <p className="mt-1.5 text-[13px] text-ink-muted">موجودی کیف پول برای خرید و تمدید آنی استفاده می‌شود.</p>

      <div className="mt-5 grid grid-cols-2 gap-2 sm:grid-cols-4">
        {presets.map((preset) => {
          const active = !custom && amountToman === preset;
          return (
            <button
              key={preset}
              type="button"
              aria-pressed={active}
              onClick={() => {
                setAmountToman(preset);
                setCustom("");
              }}
              className={`press h-11 rounded-full px-3 text-sm transition-all duration-200 ${
                active
                  ? "bg-[var(--accent)] font-bold text-white shadow-[0_8px_20px_-8px_color-mix(in_srgb,var(--accent)_70%,transparent)]"
                  : "bg-[var(--surface-2)] font-medium text-ink-muted hover:text-ink"
              }`}
            >
              <span className="tabular">{formatToman(preset * 10)}</span>
              <span className="ms-1 text-xs opacity-75">تومان</span>
            </button>
          );
        })}
      </div>

      <div className="mt-4">
        <label htmlFor="custom-amount" className="mb-1.5 block text-sm font-medium text-ink-muted">
          مبلغ دلخواه (تومان)
        </label>
        <input
          id="custom-amount"
          inputMode="numeric"
          value={custom}
          onChange={(e) => setCustom(e.target.value.replace(/[^\d۰-۹٠-٩]/g, ""))}
          placeholder="مثلاً ۲۵۰۰۰۰"
          className="field tabular"
        />
      </div>

      <p className="mt-4 text-sm text-ink-muted">پرداخت ریالی از طریق زرین‌پال</p>
      <Button onClick={submit} loading={loading} size="lg" className="mt-5 w-full">
        پرداخت {faDigits(formatToman(amount * 10))} تومان
      </Button>
    </div>
  );
}
