import { serverFetch } from "./api";
import { landingHref } from "./catalog";
import type { Navigation } from "./commerce";
import { siteUrl } from "./seo";
import { classic, enabled } from "./store";
import { documentPath, type DocumentKey } from "./storefront";
import type { CompareSummary, PostCategory, PostList } from "./types";

const xmlStart = '<?xml version="1.0" encoding="UTF-8"?>';
const xmlNamespace = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"';
const productSize = 1000;
const postSize = 50;
type ProductSlugs = { items: string[]; total: number };
type SitemapEntry = { path: string; updated?: string | null };
const encode = encodeURIComponent;

function escapeXml(value: string) {
  return value.replace(/[&<>"']/g, match => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&apos;" })[match]!);
}

function xml(content: string) {
  return new Response(xmlStart + content, {
    headers: { "content-type": "application/xml; charset=utf-8", "cache-control": "public, max-age=60" },
  });
}

function location(path: string) {
  return "<loc>" + escapeXml(siteUrl() + path) + "</loc>";
}

export async function sitemapIndex() {
  const [products, posts] = await Promise.all([
    serverFetch<ProductSlugs>("/catalog/slugs?page_size=1", { revalidate: 60 }).catch(() => null),
    enabled("blog") ? serverFetch<PostList>("/blog/posts?limit=1", { revalidate: 60 }).catch(() => null) : null,
  ]);
  const pages = (kind: string, total: number, size: number) => Array.from(
    { length: Math.ceil(total / size) }, (_, index) => "/sitemaps/" + kind + "-" + (index + 1) + ".xml",
  );
  const paths = ["/sitemaps/core.xml", ...pages("products", products?.total ?? 0, productSize),
    ...pages("posts", posts?.total ?? 0, postSize)];
  return xml("<sitemapindex " + xmlNamespace + ">" +
    paths.map(path => "<sitemap>" + location(path) + "</sitemap>").join("") + "</sitemapindex>");
}

async function core(): Promise<SitemapEntry[]> {
  const [nav, cms, categories, compares] = await Promise.all([
    serverFetch<Navigation>("/catalog/navigation", { revalidate: 60 }),
    enabled("storefront") ? serverFetch<{ key: DocumentKey; index: boolean }[]>("/storefront/pages", { revalidate: 30 }) : null,
    classic ? serverFetch<PostCategory[]>("/blog/categories", { revalidate: 60 }) : null,
    classic ? serverFetch<CompareSummary[]>("/compare", { revalidate: 60 }) : null,
  ]);
  const defaultPaths = ["/", "/products", "/contact", "/terms", "/privacy"];
  if (enabled("blog")) defaultPaths.push("/blog");
  if (classic) defaultPaths.push("/finder", "/deals", "/compare", "/prompts", "/guides", "/faq", "/teams", "/status", "/about", "/warranty");
  const paths = new Set(defaultPaths);
  for (const page of cms ?? []) {
    if (page.key === "appearance") continue;
    if (page.index) paths.add(documentPath(page.key));
    else paths.delete(documentPath(page.key));
  }
  for (const section of ["categories", "brands", "collections"] as const) {
    for (const item of nav?.[section] ?? []) paths.add(landingHref(section, item));
  }
  for (const item of categories ?? []) paths.add("/blog/category/" + encode(item.slug));
  for (const item of compares ?? []) paths.add("/compare/" + encode(item.slug));
  return [...paths].map(path => ({ path }));
}

export async function sitemapPage(file: string) {
  let entries: SitemapEntry[] = [];
  const batch = /^(products|posts)-([1-9]\d{0,5})\.xml$/.exec(file);
  if (file === "core.xml") entries = await core();
  else if (batch?.[1] === "products") {
    const data = await serverFetch<ProductSlugs>("/catalog/slugs?page=" + batch[2] + "&page_size=" + productSize, { revalidate: 60 });
    entries = (data?.items ?? []).flatMap(slug => [
      { path: "/products/" + encode(slug) },
      ...(classic ? [{ path: "/buy/" + encode(slug) }] : []),
    ]);
  } else if (batch?.[1] === "posts" && enabled("blog")) {
    const data = await serverFetch<PostList>(
      "/blog/posts?limit=" + postSize + "&offset=" + (Number(batch[2]) - 1) * postSize, { revalidate: 60 },
    );
    entries = (data?.items ?? []).map(post => ({ path: "/blog/" + encode(post.slug), updated: post.published_at }));
  }
  if (!entries.length) return new Response(null, { status: 404 });
  return xml("<urlset " + xmlNamespace + ">" + entries.map(({ path, updated }) => {
    const lastMod = updated ? "<lastmod>" + escapeXml(updated) + "</lastmod>" : "";
    return "<url>" + location(path) + lastMod + "</url>";
  }).join("") + "</urlset>");
}
