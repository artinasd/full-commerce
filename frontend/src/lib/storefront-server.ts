import { cache } from "react";
import { permanentRedirect } from "next/navigation";
import { list, type Query } from "./catalog";
import { enabled } from "./store";
import { serverFetch } from "./api";
import { defaultAppearance, type Content, type DocumentKey } from "./storefront";

export const publishedDocument = cache((key: DocumentKey) =>
  enabled("storefront") ? serverFetch<Content>("/storefront/pages/" + key) : null,
);

export const publishedAppearance = cache(async () =>
  (await publishedDocument("appearance"))?.appearance ?? defaultAppearance,
);

export const oldSlugTarget = cache((kind: string, slug: string) =>
  serverFetch<{ slug: string }>("/storefront/urls/" + kind + "/" + encodeURIComponent(slug)),
);

export async function resolveOldSlug(kind: string, slug: string, query?: Query) {
  const target = await oldSlugTarget(kind, slug);
  if (!target || target.slug === slug) return;
  const params = new URLSearchParams(Object.entries(query ?? {}).flatMap(([key, value]) =>
    list(value).map(item => [key, item]),
  ));
  permanentRedirect("/" + kind + "/" + encodeURIComponent(target.slug) + (params.size ? "?" + params : ""));
}
