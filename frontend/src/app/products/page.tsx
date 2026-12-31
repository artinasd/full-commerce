import type { Metadata } from "next";
import { CatalogPage } from "@/components/products/CatalogPage";
import type { Query } from "@/lib/catalog";
import { catalogIndexing, pageMetadata } from "@/lib/seo";

export async function generateMetadata({ searchParams }: { searchParams: Promise<Query> }): Promise<Metadata> {
  return pageMetadata({
    title: "محصولات",
    description: "کاتالوگ اکانت‌های هوش مصنوعی هوش کارت با تحویل آنی و گارانتی تعویض.",
    ...catalogIndexing("/products", await searchParams),
  });
}

export default async function ProductsPage({ searchParams }: {searchParams:Promise<Query>}) {
  return <CatalogPage search={await searchParams}/>;
}
