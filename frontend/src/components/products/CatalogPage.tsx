import { cache } from "react";
import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ApiError, serverFetch } from "@/lib/api";
import { ancestors, dimensions, landingHref, searchParams, type Landing, type Query, type Results, type Section } from "@/lib/catalog";
import type { Navigation } from "@/lib/commerce";
import { t } from "@/lib/messages";
import { breadcrumbLd, catalogIndexing, jsonLd, pageMetadata } from "@/lib/seo";
import { resolveOldSlug } from "@/lib/storefront-server";
import { classic, english, number, store } from "@/lib/store";
import type { Rate } from "@/lib/types";
import { RateNote } from "@/components/ui/RateNote";
import { CatalogGrid } from "./CatalogGrid";
import { CatalogNav } from "./CatalogNav";
import "./catalog.css";

export const navigation = cache(async () => {
  const data = await serverFetch<Navigation>("/catalog/navigation");
  if (!data) throw new Error("Missing catalog navigation");
  return data;
});

export type LandingProps = {
  params: Promise<{ slug: string }>;
  searchParams: Promise<Query>;
};

export async function landingFor(section: Section, slug: string, query?: Query): Promise<Landing> {
  if (!store.commerce[section]) notFound();
  const entry = (await navigation())[section].find(item => item.slug === slug);
  if (!entry) {
    await resolveOldSlug(section, slug, query);
    notFound();
  }
  return { section, entry };
}

export async function landingMetadata(section: Section, slug: string, query: Query): Promise<Metadata> {
  const { entry } = await landingFor(section, slug, query);
  const title = entry.seo_title || entry.name;
  const description = entry.seo_description || entry.description || store.description;
  const url = landingHref(section, entry);
  return pageMetadata({ title, description, ...catalogIndexing(url, query, { entry, section }), image: entry.image });
}

export function Trail({ nav, category, name, path }: {
  nav:Navigation; category?:string; name:string; path:string;
}) {
  const crumbs = [
    { name:english ? "Home" : "خانه", path:"/" },
    { name:t("catalog"), path:"/products" },
    ...ancestors(nav.categories, category ?? null).map(c => ({ name:c.name, path:landingHref("categories", c) })),
    { name, path },
  ];
  return <>
    <script type="application/ld+json" dangerouslySetInnerHTML={{ __html:jsonLd(breadcrumbLd(crumbs)) }} />
    <nav className="catalog-trail" aria-label={english ? "Breadcrumb" : "مسیر صفحه"}>
      {crumbs.map((crumb,i) => i === crumbs.length-1
        ? <span key={crumb.path} aria-current="page">{crumb.name}</span>
        : <a href={crumb.path} key={crumb.path}>{crumb.name}</a>)}
    </nav>
  </>;
}

export async function CatalogPage({ search, landing }: { search:Query; landing?:Landing }) {
  const params = searchParams(search, landing);
  const query = new URLSearchParams(params);
  if (landing) query.set(dimensions[landing.section], landing.entry.slug);
  const [nav, results, rate] = await Promise.all([
    navigation(),
    serverFetch<Results>("/catalog/search?" + query).catch(error => {
      if (error instanceof ApiError && [400, 422].includes(error.status)) return null;
      throw error;
    }),
    classic ? serverFetch<Rate>("/rates") : null,
  ]);
  const path = landing ? landingHref(landing.section, landing.entry) : "/products";
  if (results && results.page > 1 && !results.items.length) notFound();
  const parent = landing?.section === "categories" ? nav.categories.find(c => c.id === landing.entry.id)?.parent_id : null;
  return <section className={classic ? "catalog mx-auto max-w-[1240px] px-5 pb-28 pt-28 sm:px-8 sm:pt-36" : "catalog"}>
    {landing && <Trail nav={nav} category={parent ?? undefined} name={landing.entry.name} path={path}/>}
    <div className="catalog-heading">
      <div>
        <h1>{landing?.entry.name || (classic ? "کاتالوگ اکانت‌ها" : t("catalog"))}</h1>
        {landing?.entry.description && <p>{landing.entry.description}</p>}
        {classic && results && <div className="mt-4 flex flex-wrap items-center gap-3 text-sm text-ink-muted">
          <span>{number(results.total_stock)} موجودی آماده تحویل</span><RateNote rate={rate}/>
        </div>}
      </div>
      {landing?.entry.image && <img alt="" src={landing.entry.image} width={176} height={108}/>}
    </div>
    <CatalogNav nav={nav} landing={landing}/>
    {results ? <CatalogGrid nav={nav} results={results} rate={rate} params={params.toString()} path={path} landing={landing}/> :
      <p role="alert">{t("invalid")} <a href={path}>{t("resetFilters")}</a></p>}
  </section>;
}
