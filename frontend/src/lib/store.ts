export type Industry = "digital" | "fashion" | "cosmetics" | "craft" | "books" | "electronics" | "furniture" | "grocery" | "courses";

export type Store = {
  commerce: {
    categories: boolean; brands: boolean; collections: boolean; attributes: boolean;
    variants: boolean; comparison: boolean; retention: boolean; max_cart_units: number;
    fulfillments: import("./types").Fulfillment[];
    industries: Industry[];
  };
  id: string;
  theme: string;
  name: string;
  url: string;
  logo: string;
  contact: string;
  locale: "fa-IR" | "en-US";
  direction: "rtl" | "ltr";
  timezone: string;
  currency: "IRR" | "TOMAN" | "USDT";
  accent: string;
  background: string;
  headline: string;
  description: string;
  privacy: string;
  terms: string;
  features: string[];
  providers: string[];
};

export const store: Store = JSON.parse(process.env.NEXT_PUBLIC_STORE_DATA!);
export const industryEnabled = (key: Industry) => store.commerce.industries.includes(key);
export function photoUrl(id: string, small = false) {
  return "/api/photos/" + id + (small ? "?small=true" : "");
}
// The original deployment has extra AI routes. Theme selection is independent.
export const classic = store.features.includes("ai");
export const enabled = (key: string) => store.features.includes(key) &&
  (!["otp","renewals"].includes(key) || store.commerce.fulfillments.includes("account"));
export const wallet = store.providers.includes("wallet");
export const english = store.locale === "en-US";
export const number = (n: number) => new Intl.NumberFormat(store.locale).format(n);
export const date = (value: string) => new Intl.DateTimeFormat(store.locale, {
  dateStyle: "medium", timeStyle: "short", timeZone: store.timezone,
}).format(new Date(value));

// Keep the final rial digit even for aggregates exceeding Number.MAX_SAFE_INTEGER.
export function tomanDigits(irr: number | string, locale: string) {
  if (typeof irr === "number" && !Number.isSafeInteger(irr)) return "—";
  const amount = BigInt(irr);
  const fraction = amount % 10n;
  const formatter = new Intl.NumberFormat(locale);
  const whole = formatter.format(amount < 0n && amount > -10n ? -0 : amount / 10n);
  if (!fraction) return whole;
  const separator = formatter.formatToParts(0.1).find(p => p.type === "decimal")!.value;
  return whole + separator + formatter.format(fraction < 0n ? -fraction : fraction);
}

// Gateway amounts use whole rials or hundredths of a USDT.
export function money(amount: number, crypto = false) {
  if (crypto) return new Intl.NumberFormat(store.locale, {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
  }).format(amount / 100) + " USDT";
  return store.currency === "TOMAN" ? tomanDigits(amount, store.locale) + (english ? " toman" : " تومان") : number(amount) + " IRR";
}
