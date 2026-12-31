import type { Metadata } from "next";

import { redirect } from "next/navigation";
import { Hero } from "@/components/home/Hero";
import { CatalogSection } from "@/components/home/CatalogSection";
import { serverFetch } from "@/lib/api";
import type { Product, Rate } from "@/lib/types";

export const metadata: Metadata = {
  title: { absolute: "هوش کارت | خرید اکانت‌های هوش مصنوعی" },
  description: "کاتالوگ اکانت‌های هوش مصنوعی هوش کارت با تحویل آنی و گارانتی تعویض.",
  alternates: { canonical: "/" },
};

export const revalidate = 60;

type Props = { searchParams: Promise<{ q?: string }> };

export default async function HomePage({ searchParams }: Props) {
  const { q } = await searchParams;
  if (typeof q === "string" && q.trim()) redirect("/products?q=" + encodeURIComponent(q));
  const [products, rate] = await Promise.all([serverFetch<{items:Product[]}>("/catalog/search?facets=false&page_size=8"), serverFetch<Rate>("/rates")]);
  const items = products?.items ?? [];
  const featured = items.filter(item => item.stock > 0);
  return (
    <div className={featured.length ? "pb-12" : "pb-12 pt-28"}>
      {featured.length > 0 && <Hero products={featured} rate={rate} />}
      <CatalogSection products={items.slice(0, 8)} rate={rate} />
    </div>
  );
}
