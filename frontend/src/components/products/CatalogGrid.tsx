"use client";

import { SlidersHorizontal, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useOptimistic, useState, useTransition } from "react";
import { compareHref, compareLabel, type Landing, type Results } from "@/lib/catalog";
import type { Navigation } from "@/lib/commerce";
import { t } from "@/lib/messages";
import { classic, enabled, english, number, store } from "@/lib/store";
import type { Rate } from "@/lib/types";
import { ProductTile } from "@/components/store/ProductMedia";
import { CatalogFilters, chipLabel, filterLabel } from "./CatalogFilters";
import { Drawer } from "./CatalogNav";
import { ProductCard } from "./ProductCard";
import { ProductSearch } from "./ProductSearch";

type Props = {
  nav:Navigation; results:Results; params:string; rate:Rate|null; path:string; landing?:Landing;
};

export function CatalogGrid({ nav, results, rate, path, landing, params }: Props) {
  const router = useRouter();
  const [pending, transition] = useTransition();
  const [compare, setCompare] = useState<string[]>([]);
  const [optimistic, showQuery] = useOptimistic(params);
  const current = new URLSearchParams(optimistic);
  const chips = [...current].filter(([key]) => !["sort","page"].includes(key));
  const pages = Math.ceil(results.total / results.page_size);
  const pageHref = (page: number) => {
    const target = new URLSearchParams(params);
    if (page > 1) target.set("page", String(page));
    else target.delete("page");
    return target.size ? path + "?" + target : path;
  };
  function change(values:Record<string,string>, multi=false) {
    const next = new URLSearchParams(optimistic);
    next.delete("page");
    for (const [key,value] of Object.entries(values)) {
      if (multi) {
        if (next.getAll(key).includes(value)) next.delete(key,value);
        else next.append(key,value);
      } else if (value) next.set(key,value);
      else next.delete(key);
    }
    const query = next.toString();
    if (query === optimistic) return;
    const target = path + (query ? "?" + query : "");
    transition(() => {
      showQuery(query);
      if ("q" in values) router.replace(target,{scroll:false});
      else router.push(target,{scroll:"page" in values});
    });
  }
  const filters = <CatalogFilters nav={nav} facets={results.facets} params={current} change={change} landing={landing}/>;
  const count = number(results.total) + " " + (english ? "results" : "نتیجه");
  const compareEnabled = store.commerce.comparison;
  const targeted = ["option","min_price","max_price","discount","q"].some(key => current.has(key));
  return <div className="catalog-layout">
    <aside className="desktop-filters">
      <strong><SlidersHorizontal size={18} aria-hidden/>{filterLabel}</strong>
      {filters}
    </aside>
    <div className="catalog-results">
      <div className="catalog-tools-row">
        <ProductSearch query={current.get("q") || ""} onSearch={q=>change({q})}/>
        <Drawer className="mobile-filters" title={filterLabel} trigger={<><SlidersHorizontal size={18} aria-hidden/>{filterLabel}</>}>
          {filters}
          <form method="dialog" className="catalog-panel-apply">
            <button type="submit">{pending ? "…" : (english ? "View " : "مشاهدهٔ ") + count}</button>
          </form>
        </Drawer>
        <select value={current.get("sort") || "relevance"} aria-label={t("sortItems")}
          onChange={event => change({sort:event.target.value})}>
          <option value="relevance">{current.has("q") ? (english ? "Relevance" : "مرتبط‌ترین") : t("featuredOrder")}</option>
          <option value="price_asc">{t("lowPrice")}</option><option value="price_desc">{t("highPrice")}</option>
          <option value="popularity">{english ? "Best sellers" : "پرفروش‌ترین"}</option>
          {enabled("reviews") && <option value="rating">{english ? "Top rated" : "بیشترین امتیاز"}</option>}
          <option value="date">{english ? "Newest" : "جدیدترین"}</option>
          <option value="stock">{english ? "Most in stock" : "بیشترین موجودی"}</option>
        </select>
      </div>
      {chips.length > 0 && <div className="catalog-chips">
        {chips.map(([key,value]) => <button key={key+":"+value} type="button" className="catalog-button"
          onClick={() => change({[key]:key === "attr" || key === "option" ? value : ""},key === "attr" || key === "option")}>
          {chipLabel(key,value,nav)} <X size={15} aria-label={t("remove")}/>
        </button>)}
        <a href={path}>{t("resetFilters")}</a>
      </div>}
      <div className="catalog-overview">
        <span role="status">{pending ? (english ? "Updating…" : "در حال به‌روزرسانی…") : count}</span>
        {compareEnabled && compare.length > 0 && <a className="catalog-button" href={compareHref(compare)}>
          {compareLabel} ({number(compare.length)})</a>}
      </div>
      {results.items.length === 0 && <p>{t("empty")}</p>}
      <div className={"product-grid" + (classic ? " classic-cards" : "")} aria-busy={pending}>
        {results.items.map((product,i) => {
          const picked = compare.includes(product.slug);
          const plan = targeted ? product.plans.find(p => p.stock > 0) || product.plans[0] : undefined;
          return <div key={product.id} className="catalog-result">
            {classic ? <ProductCard product={product} rate={rate} planId={plan?.id}/> :
              <ProductTile product={product} eager={i===0} plan={plan} heading="h2"/>}
            {compareEnabled && <label className="compare-pick">
              <input type="checkbox" checked={picked} disabled={!picked && compare.length >= 4}
                onChange={() => setCompare(picked ? compare.filter(item => item !== product.slug) : [...compare,product.slug])}/>
              {compareLabel}<span className="sr-only"> {product.name}</span>
            </label>}
          </div>;
        })}
      </div>
      {(pages > 1 || results.page > 1) && <nav className="catalog-pages" aria-label={english ? "Pages" : "صفحه‌ها"}>
        {results.page > 1 && <a className="catalog-button" href={pageHref(Math.min(results.page-1, Math.max(pages,1)))}
          rel="prev">{t("previous")}</a>}
        <span dir="ltr">{number(results.page)} / {number(pages)}</span>
        {results.page < pages && <a className="catalog-button" href={pageHref(results.page+1)}
          rel="next">{t("next")}</a>}
      </nav>}
    </div>
  </div>;
}
