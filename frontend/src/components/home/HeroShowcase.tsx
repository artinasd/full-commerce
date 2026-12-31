"use client";

import { AnimatePresence, motion } from "framer-motion";
import Image from "next/image";
import { ArrowLeft, Check, ShieldCheck, Zap } from "lucide-react";
import { useState } from "react";

import { classic, english, number, photoUrl } from "@/lib/store";
import { productPrice } from "@/lib/productPrice";
import { t } from "@/lib/messages";
import { BrandMark } from "@/components/ui/BrandMark";
import { Button } from "@/components/ui/Button";
import { StatusPill } from "@/components/ui/StatusPill";
import { formatToman, formatUsd, usdFromIrr } from "@/lib/format";
import type { Product, Rate } from "@/lib/types";

const LOCAL_COVERS = new Set(["chatgpt-plus", "claude-pro", "cursor-pro", "perplexity-pro"]);

export function HeroShowcase({ products, rate = null }: { products: Product[]; rate?: Rate | null }) {
  const list = products.slice(0, 4);
  const [activeIndex, setActiveIndex] = useState(0);
  const current = list[activeIndex] ?? list[0];
  if (!current) return null;
  const coverSrc = classic && LOCAL_COVERS.has(current.slug)
    ? `/products/${current.slug}.jpg` : current.photos[0] ? photoUrl(current.photos[0].id) : undefined;

  return (
    <div className="relative mx-auto w-full max-w-[520px]">
      <div className="glass-strong rim overflow-hidden rounded-[34px] p-2.5 sm:p-3">
        <AnimatePresence mode="wait">
          <motion.div
            key={current.slug}
            initial={{ opacity: 0, y: 10, scale: 0.985 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -8, scale: 0.985 }}
            transition={{ duration: 0.28, ease: [0.16, 1, 0.3, 1] }}
          >
            <div className="relative aspect-[16/10] w-full overflow-hidden rounded-[26px]">
              {coverSrc ? (
                <Image
                  src={coverSrc}
                  alt={current.photos[0]?.alt || current.name}
                  unoptimized={!classic}
                  fill
                  priority
                  sizes="(max-width: 1024px) 100vw, 520px"
                  className="object-cover"
                />
              ) : (
                <div
                  className="h-full w-full"
                  style={{
                    background: `radial-gradient(120% 100% at 80% 20%, color-mix(in srgb, ${current.accent} 55%, transparent) 0%, transparent 62%), linear-gradient(145deg, #0a1020 0%, #151c33 100%)`,
                  }}
                />
              )}
              {(classic || !coverSrc) && <>
              <div
                className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_50%_50%,rgba(0,0,0,0.16),rgba(0,0,0,0.48))]"
                aria-hidden
              />
              <div className="pointer-events-none absolute inset-0 grid place-items-center" aria-hidden>
                <span
                  className="grid size-24 place-items-center rounded-[30px] border border-white/30 bg-black/25 backdrop-blur-md"
                  style={{
                    boxShadow: `0 20px 56px -10px ${current.accent}, inset 0 1px 0 rgba(255,255,255,0.4)`,
                  }}
                >
                  <BrandMark
                    brand={current.brand}
                    accent="#ffffff"
                    className="size-12 drop-shadow-[0_4px_14px_rgba(255,255,255,0.35)]"
                  />
                </span>
              </div>
              </>}
              <div className="absolute inset-x-3.5 top-3.5 flex items-center justify-between gap-2">
                {classic && <span className="inline-flex items-center gap-1.5 rounded-full bg-black/45 px-3 py-1 text-[11px] font-semibold text-white backdrop-blur-md">
                  <Zap className="size-3 text-[#64d2ff]" aria-hidden />
                  تحویل آنی
                </span>}
                <span className={classic ? undefined : "rounded-full bg-white/95"}><StatusPill tone={current.stock > 0 ? "mint" : "muted"} dot>
                  {current.stock > 0 ? number(current.stock)+" "+t("stock") : t("soldOut")}
                </StatusPill></span>
              </div>
            </div>

            <div className="p-4 sm:p-5">
              <div className="showcase-title flex items-start justify-between gap-3">
                <div>
                  <p className="ltr-isolate text-start text-xs font-semibold text-ink-faint">{current.brand}</p>
                  <h2 className="mt-0.5 text-2xl font-extrabold text-ink">{current.name}</h2>
                </div>
                <div className="text-end">
                  <p className="tabular text-xl font-extrabold text-ink">
                    {classic ? <>{formatToman(current.min_price_irr)}
                    <span className="ms-1 text-xs font-medium text-ink-muted">تومان</span></> : productPrice(current)}
                  </p>
                  {rate ? (
                    <p className="tabular text-[11px] text-ink-faint">
                      ≈ {formatUsd(usdFromIrr(current.min_price_irr, rate.usd_toman))} USDT
                    </p>
                  ) : null}
                </div>
              </div>

              <p className="mt-2 line-clamp-2 text-sm leading-7 text-ink-muted">{current.tagline}</p>

              <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
                {classic ? <div className="flex items-center gap-3 text-xs font-medium text-ink-muted">
                  <span className="inline-flex items-center gap-1">
                    <ShieldCheck className="size-3.5 text-mint" aria-hidden />
                    گارانتی تعویض
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <Check className="size-3.5 text-ice" aria-hidden />
                    کد OTP خودکار
                  </span>
                </div> : <small>{current.features[0]}</small>}
                <Button href={`/products/${current.slug}`} size="sm">
                  {classic ? "خرید سریع" : t("viewItem")}
                  <ArrowLeft className={english ? "size-3.5 rotate-180" : "size-3.5"} aria-hidden />
                </Button>
              </div>
            </div>
          </motion.div>
        </AnimatePresence>
      </div>

      <div className="mt-3 grid grid-cols-4 gap-2" role="group" aria-label={t("featured")}>
        {list.map((item, idx) => {
          const active = idx === activeIndex;
          return (
            <button
              key={item.slug}
              type="button"
              aria-pressed={active}
              onClick={() => setActiveIndex(idx)}
              className={`showcase-choice press min-w-0 flex flex-col items-center gap-1.5 rounded-[18px] p-2.5 text-center transition-all ${
                active
                  ? "glass-strong border-[var(--accent)]/40 shadow-[0_8px_24px_-12px_rgba(0,113,227,0.45)]"
                  : "glass opacity-70 hover:opacity-100"
              }`}
            >
              <span
                className="grid size-8 place-items-center rounded-[10px]"
                style={{ background: `color-mix(in srgb, ${item.accent} 18%, transparent)` }}
              >
                {item.photos[0] ? <img alt="" src={photoUrl(item.photos[0].id, true)} className="size-8 rounded-[10px] object-cover"/> :
                  <BrandMark brand={item.brand} accent={item.accent} className="size-4" />}
              </span>
              <span className="w-full truncate text-[12px] font-bold text-ink" dir="auto">
                {classic ? item.name.replace(" Pro", "").replace(" Plus", "") : item.name}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
