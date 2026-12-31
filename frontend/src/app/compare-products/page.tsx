import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ProductSearchAdd } from "@/components/products/ProductSearch";
import { Specs } from "@/components/products/Specifications";
import { ProductImage } from "@/components/store/ProductMedia";
import { serverFetch } from "@/lib/api";
import { compareHref, list, productHref, type Query } from "@/lib/catalog";
import { t } from "@/lib/messages";
import { productPrice } from "@/lib/productPrice";
import { classic, english, store } from "@/lib/store";
import { oldSlugTarget } from "@/lib/storefront-server";
import type { Product } from "@/lib/types";

const title = english ? "Compare products" : "مقایسه محصولات";
export const metadata:Metadata = { title, robots:{index:false,follow:true} };

export default async function CompareProducts({searchParams}:{searchParams:Promise<Query>}) {
  if (!store.commerce.comparison) notFound();
  const items = [...new Set(list((await searchParams).item))].slice(0,4);
  const loaded = await Promise.all(items.map(async slug => {
    if (!slug || /[/?#\\]/.test(slug) || slug === "." || slug === "..") return null;
    const product = await serverFetch<Product>(productHref(slug));
    if (product) return product;
    const target = await oldSlugTarget("products", slug);
    return target ? serverFetch<Product>(productHref(target.slug)) : null;
  }));
  const products = [...new Map(loaded.flatMap(product => product ? [[product.id, product] as const] : [])).values()];
  const selected = products.map(item => item.slug);
  return <section className={classic ? "catalog-compare mx-auto max-w-[1240px] px-5 pb-28 pt-28 sm:px-8 sm:pt-36" : "catalog-compare"}>
    <a className="catalog-back" href="/products">{t("browse")}</a>
    <h1>{title}</h1>
    {selected.length < 4 && <>
      <p>{english ? "Search to compare up to four products." : "برای مقایسه، تا چهار محصول جستجو و انتخاب کنید."}</p>
      <ProductSearchAdd selected={selected}/>
    </>}
    {items.length > products.length && <p role="status">{t("unavailable")}</p>}
    {products.length > 0 && <>
      <div className="comparison-items">
        {products.map(item => <article key={item.id}>
          <a href={productHref(item.slug)}>
            <div className="tile-photo"><ProductImage product={item} small/></div>
            <strong>{item.name}</strong>
          </a>
          <div>{productPrice(item)}</div>
          <a className="catalog-back" href={compareHref(selected.filter(slug => slug !== item.slug))}>
            {t("remove")}<span className="sr-only"> {item.name}</span>
          </a>
        </article>)}
      </div>
      <Specs products={products} comparison/>
    </>}
  </section>;
}
