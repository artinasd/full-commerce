import type { Metadata } from "next";
import { asPage, searchParams, type Landing, type Query } from "./catalog";
import { mediaPath, type PageSeo } from "./storefront";
import { classic, store } from "./store";
import type { Product, ProductReviews } from "./types";

export function siteUrl(): string {
  return (process.env.NEXT_PUBLIC_SITE_URL || (classic ? "http://localhost:3000" : store.url)).replace(/\/$/, "");
}

export function jsonLd(data: unknown): string {
  return JSON.stringify(data).replace(/</g, "\\u003c");
}

export function pageMetadata({ title, description, path, seo, image, index = true }: {
  title: string; description: string; path: string; seo?: PageSeo; image?: string; index?: boolean;
}): Metadata {
  const pageTitle = seo?.title || title;
  const summary = seo?.description || description;
  const picture = seo?.image ? mediaPath(seo.image) : image || "/opengraph-image";
  return {
    title: pageTitle, description: summary, alternates: { canonical: path },
    robots: { index: index && seo?.index !== false, follow: true },
    openGraph: {
      type: "website", title: pageTitle, description: summary, siteName: store.name,
      locale: store.locale.replace("-", "_"), url: siteUrl() + path, images: [picture],
    },
    twitter: { card: "summary_large_image", title: pageTitle, description: summary, images: [picture] },
  };
}

export function catalogIndexing(path: string, query: Query, landing?: Landing) {
  const params = searchParams(query, landing);
  params.delete("page");
  const page = asPage(query.page);
  return { path: !params.size && page > 1 ? path + "?page=" + page : path, index: !params.size };
}

export function organizationLd(identity: { name: string; contact: string; logo: string; social?: string[] }) {
  return {
    "@context": "https://schema.org", "@type": "Organization", "@id": siteUrl() + "/#organization",
    name: identity.name, url: siteUrl(), logo: new URL(identity.logo, siteUrl()).href,
    email: identity.contact, sameAs: identity.social?.length ? identity.social : undefined,
  };
}

export function productLd(product: Product, reviews: ProductReviews | null, path: string) {
  const url = siteUrl() + path;
  const currency = store.currency === "USDT" ? "USDT" : "IRR";
  return {
    "@context": "https://schema.org", "@type": "Product",
    name: product.name, description: product.tagline || product.description, url,
    image: product.photos.map(photo => siteUrl() + "/api/photos/" + photo.id),
    brand: product.brand ? { "@type": "Brand", name: product.brand } : undefined,
    offers: currency === "IRR" ? product.plans.filter(plan => plan.price_irr > 0).map(plan => ({
      "@type": "Offer", name: plan.name, sku: plan.sku || plan.id,
      price: plan.price_irr, priceCurrency: currency,
      availability: "https://schema.org/" + (plan.stock > 0 ? "InStock" : "OutOfStock"),
      url: url + "?plan=" + encodeURIComponent(plan.id),
    })) : undefined,
    aggregateRating: reviews?.summary.count ? {
      "@type": "AggregateRating", ratingValue: reviews.summary.average, reviewCount: reviews.summary.count,
    } : undefined,
    review: reviews?.items.slice(0, 5).map(review => ({
      "@type": "Review", name: review.title, reviewBody: review.body,
      author: { "@type": "Person", name: review.user_name },
      reviewRating: { "@type": "Rating", ratingValue: review.rating, bestRating: 5, worstRating: 1 },
    })),
  };
}

export function breadcrumbLd(items: { name: string; path: string }[]) {
  return {
    "@context": "https://schema.org",
    "@type": "BreadcrumbList",
    itemListElement: items.map((item, index) => ({
      "@type": "ListItem",
      position: index + 1,
      name: item.name,
      item: `${siteUrl()}${item.path}`,
    })),
  };
}
