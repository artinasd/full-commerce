import type { NextConfig } from "next";
import { readFileSync, existsSync } from "node:fs";

import sections from "./src/lib/store-sections.json";
import themeIds from "./stores/themes.json";

const id = process.env.STORE_PROFILE || "hooshcard";
if (!/^[a-z0-9][a-z0-9-]{0,47}$/.test(id)) throw new Error("Invalid STORE_PROFILE");
const store = JSON.parse(readFileSync("stores/" + id + "/store.json", "utf8"));
store.theme ??= "hooshcard";
if (!/^[a-z0-9][a-z0-9-]{0,47}$/.test(store.theme) || !themeIds.includes(store.theme)) throw new Error("Unknown storefront theme");
const defaults = { categories:true, brands:true, collections:true, attributes:true, variants:true,
  comparison:true, retention:false, max_cart_units:20, fulfillments:["physical","account","license","download"], industries:[] };
const commerce = { ...defaults, ...store.commerce };
const industries = ["digital", "fashion", "cosmetics", "craft", "books", "electronics", "furniture", "grocery", "courses"];
if ((store.commerce !== undefined && (!store.commerce || typeof store.commerce !== "object" || Array.isArray(store.commerce))) ||
    Object.keys(commerce).some(k => !Object.hasOwn(defaults,k) ||
      typeof commerce[k] !== typeof defaults[k as keyof typeof defaults]) ||
    !Number.isInteger(commerce.max_cart_units) || commerce.max_cart_units < 1 || commerce.max_cart_units > 1000 ||
    !Array.isArray(commerce.fulfillments) || !commerce.fulfillments.length ||
    commerce.fulfillments.some((v:string)=>!defaults.fulfillments.includes(v)) ||
    !Array.isArray(commerce.industries) || commerce.industries.some((v:string)=>!industries.includes(v)) ||
    new Set(commerce.industries).size !== commerce.industries.length) {
  throw new Error("Invalid commerce settings");
}
store.commerce = commerce;
const allowed = ["theme","name","locale","direction","timezone","currency","url","logo","accent","background",
  "contact","headline","description","terms","privacy","providers","features","commerce"];
if (Object.keys(store).some(k => !allowed.includes(k)) || allowed.some(k => !store[k]) ||
    allowed.some(k => !["providers", "features", "commerce"].includes(k) && typeof store[k] !== "string") ||
    !["en-US","fa-IR"].includes(store.locale) || store.direction !== (store.locale === "en-US" ? "ltr" : "rtl") ||
    !["IRR","TOMAN","USDT"].includes(store.currency) || !Array.isArray(store.features) ||
    !Array.isArray(store.providers) || !store.providers.length ||
    !/^\/[a-zA-Z0-9_-][a-zA-Z0-9_/-]*\.(svg|png|webp)$/.test(store.logo) || !existsSync("public" + store.logo) ||
    ![store.accent, store.background].every(c => /^#[0-9a-f]{6}$/i.test(c)) ||
    new URL(store.url).origin !== store.url || !store.url.startsWith("https://")) {
  throw new Error("Invalid public store profile " + id);
}
new Intl.DateTimeFormat(store.locale, { timeZone: store.timezone });
if (new Set(commerce.fulfillments).size !== commerce.fulfillments.length ||
    new Set(store.providers).size !== store.providers.length || new Set(store.features).size !== store.features.length)
  throw new Error("Duplicate capabilities in " + id);
const methods = id === "hooshcard" ? ["rial", "wallet", "crypto", "bnpl"] : ["rial", "wallet", "crypto", "cod"];
const features = ["blog", "referrals", "promotions", "renewals", "otp", "reviews", "stockAlerts", "sms"];
if (id === "hooshcard") features.push("ai", "telegram");
else features.push("storefront", "customer_experience");
if (id === "hooshcard" && (store.theme !== "hooshcard" || store.locale !== "fa-IR" ||
    store.currency !== "TOMAN" || store.name !== "هوش کارت" ||
    store.features.length !== features.length || store.providers.length !== methods.length)) {
  throw new Error("The original storefront requires its complete feature set");
}
if (store.features.some((key: string) => !features.includes(key)) ||
    store.providers.some((key: string) => !methods.includes(key)) ||
    (store.features.includes("referrals") && !store.providers.includes("wallet")) ||
    (store.providers.includes("cod") && (store.currency === "USDT" || !commerce.fulfillments.includes("physical"))) ||
    (store.currency === "USDT" ? store.providers.join() !== "crypto" :
      !store.providers.some((key: string) => key === "wallet" || key === "rial"))) {
  throw new Error("Unsupported store features or providers for " + id);
}
if ((commerce.industries.length && (store.currency === "USDT" || !store.providers.includes("rial"))) ||
    (commerce.industries.some((key:string)=> !["courses","digital"].includes(key)) && !commerce.fulfillments.includes("physical")) ||
    (commerce.industries.includes("courses") && !commerce.fulfillments.includes("download")) ||
    (commerce.industries.includes("digital") && !commerce.fulfillments.some((key:string)=>key!=="physical"))) {
  throw new Error("Unsupported industry fulfillments for " + id);
}

const nextConfig: NextConfig = {
  distDir: process.env.STORE_BUILD_DIR || ".next",
  output: "standalone",
  env: { NEXT_PUBLIC_STORE_DATA: JSON.stringify({ ...store, id }) },
  async headers() {
    return [{
      source: "/(.*)",
      headers: [
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "X-Frame-Options", value: "SAMEORIGIN" },
        { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
        { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
      ],
    }];
  },
  async rewrites() {
    if (store.features.includes("ai")) return [];
    // Resolve these routes internally, even when the public host differs from the Next server.
    return { beforeFiles: [
      { source: "/", destination: "/shop" },
      ...sections.filter(section => !["admin", "dashboard"].includes(section)).map(section => ({
        source: section === "blog"
          ? "/blog/:parts((?!rss\\.xml$).*)"
          : section === "products"
            ? "/products/:parts((?!.*/opengraph-image$).*)"
            : "/" + section + "/:parts*",
        destination: "/shop/" + section + "/:parts*",
      })),
      ...["/dashboard", "/dashboard/orders", "/dashboard/wallet", "/dashboard/experience"].map(source => ({
        source, destination: "/shop" + source,
      })),
    ], afterFiles: [], fallback: [] };
  },
  poweredByHeader: false,
  reactStrictMode: true,
  allowedDevOrigins: ["127.0.0.1", "localhost"],
  images: {
    formats: ["image/avif", "image/webp"],
    minimumCacheTTL: 60,
  },
};

export default nextConfig;
