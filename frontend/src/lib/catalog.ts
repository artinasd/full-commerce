import type { Category, Navigation, Named } from "./commerce";
import type { Product } from "./types";
import { english, store } from "./store";

export type Query = Record<string, string | string[] | undefined>;
export type Results = {
  items: Product[];
  total: number;
  total_stock: number;
  page: number;
  page_size: number;
  facets: {
    categories: Record<string, number>;
    brands: Record<string, number>;
    attributes: Record<string, Record<string, number>>;
    options: Record<string, Record<string, number>>;
    available: number;
    discount: number;
  };
};
export const dimensions = { categories: "category", brands: "brand", collections: "collection" } as const;
export type Section = keyof typeof dimensions;
export type Landing = { section: Section; entry: Named };
export const sectionNames = {
  categories: english ? "Categories" : "دسته‌بندی‌ها",
  brands: english ? "Brands" : "برندها",
  collections: english ? "Collections" : "مجموعه‌ها",
};
export const compareLabel = english ? "Compare" : "مقایسه";
export const compareHref = (items: string[]) =>
  "/compare-products?" + new URLSearchParams(items.map(slug => ["item", slug]));
export const landingHref = (section: Section, item: Named) => "/" + section + "/" + encodeURIComponent(item.slug);
export const productHref = (slug: string) => "/products/" + encodeURIComponent(slug);
export const list = (value: Query[string]) => Array.isArray(value) ? value : value ? [value] : [];
export const asPage = (value: Query[string]) => Math.max(1, Math.min(1_000_000, Math.floor(Number(value)) || 1));

export function ancestors(categories: Category[], id: string | null) {
  const index = new Map(categories.map(item => [item.id, item]));
  const path: Category[] = [];
  let item = id ? index.get(id) : undefined;
  while (item && !path.includes(item)) {
    path.unshift(item);
    item = item.parent_id ? index.get(item.parent_id) : undefined;
  }
  return path;
}

export function searchParams(input: Query, landing?: Landing) {
  const params = new URLSearchParams();
  const allowed: Record<string, boolean> = {
    q:true, sort:true, min_price:true, max_price:true, available:true, discount:true,
    category:store.commerce.categories, brand:store.commerce.brands, collection:store.commerce.collections,
    attr:store.commerce.attributes, option:store.commerce.variants,
  };
  for (const [key, active] of Object.entries(allowed)) {
    if (!active || (landing && dimensions[landing.section] === key)) continue;
    const multi = key === "attr" || key === "option";
    for (const value of list(input[key]).slice(0, multi ? 24 : 1)) {
      if (value) params.append(key, value);
    }
  }
  if (asPage(input.page) > 1) params.set("page", String(asPage(input.page)));
  return params;
}

export function attributeText(attribute: Navigation["attributes"][number], value: string) {
  if (attribute.kind === "boolean") return value === "true" ? (english ? "Yes" : "بله") : (english ? "No" : "خیر");
  return value + (attribute.unit ? " " + attribute.unit : "");
}
