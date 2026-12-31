import type { CSSProperties, ReactNode } from "react";
import type { User } from "@/lib/types";
import { enabled, english, store, type Store } from "@/lib/store";
import { serverFetch } from "@/lib/api";
import { AmbientBackground } from "@/components/layout/AmbientBackground";
import { StoreFooter, StoreHeader, type StoreIdentity } from "./StoreChrome";
import { activeTheme, type Appearance } from "@/lib/storefront";
import { publishedAppearance } from "@/lib/storefront-server";
import { jsonLd, organizationLd } from "@/lib/seo";
import "./store.css";
import "./themes.css";
import "./storefront.css";

export async function StoreFrame({ user, children, preview }: {
  user: User | null; children: ReactNode; preview?: Appearance;
}) {
  const [api, identity, appearance, pages] = await Promise.all([
    serverFetch<Store>("/store"), serverFetch<StoreIdentity>("/store/identity"),
    preview ?? publishedAppearance(),
    enabled("storefront") ? serverFetch<{ key: string }[]>("/storefront/pages") : null,
  ]);
  const brand=identity||store;
  const same = (expected:unknown, actual:unknown):boolean => {
    if (Array.isArray(expected)) return Array.isArray(actual) && expected.length === actual.length && expected.every(item => actual.includes(item));
    if (expected && typeof expected === "object") {
      return !!actual && typeof actual === "object" && Object.entries(expected).every(([key,value]) =>
        same(value, (actual as Record<string, unknown>)[key]));
    }
    return expected === actual;
  };
  const matches = (key: keyof Store) => {
    const expected = store[key], actual = api?.[key];
    return same(expected, actual);
  };
  if (!(Object.keys(store) as (keyof Store)[]).every(matches)) throw new Error("Store profile mismatch");
  const theme = activeTheme(appearance);
  const glass = theme === "hooshcard";
  return <div className="merchant" data-store-theme={theme} data-color-mode={appearance.color_mode}
    style={{ "--brand": brand.accent, "--paper": store.background, "--accent": brand.accent } as CSSProperties}>
    {glass && <AmbientBackground />}
    {!preview && <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: jsonLd(organizationLd(brand)) }}/>}
    <a href="#main" className="sf-skip-link">{english ? "Skip to main content" : "رفتن به محتوای اصلی"}</a>
    <StoreHeader brand={brand} user={user} appearance={appearance} glass={glass}/>
    <main id="main" tabIndex={-1}>{children}</main>
    <StoreFooter brand={brand} appearance={preview ? { ...appearance, analytics: false } : appearance} pages={pages?.map(page => page.key) ?? []}/>
  </div>;
}
