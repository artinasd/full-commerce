import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { StoreFrame } from "@/components/store/StoreFrame";
import { StorefrontContent } from "@/components/store/StorefrontContent";
import { ThemeHome } from "@/components/store/ThemeHome";
import { serverFetch } from "@/lib/api";
import { getCurrentUser, getToken } from "@/lib/auth";
import { enabled } from "@/lib/store";
import { activeTheme, documentKeys, type DocumentKey, type DocumentState } from "@/lib/storefront";
import { publishedAppearance, publishedDocument } from "@/lib/storefront-server";
import type { Product } from "@/lib/types";

export const metadata: Metadata = { title: "پیش‌نمایش فروشگاه", robots: { index: false, follow: false } };

export default async function Preview({ params }: { params: Promise<{ key: string }> }) {
  const [{ key }, user, token] = await Promise.all([params, getCurrentUser(), getToken()]);
  if (!enabled("storefront") || !documentKeys.includes(key as DocumentKey) || !token || !user?.permissions.includes("marketing")) notFound();
  const draft = await serverFetch<DocumentState>("/admin/storefront/pages/" + key, { token });
  if (!draft?.version) notFound();
  const appearance = key === "appearance" ? draft.content.appearance : await publishedAppearance();
  const content = key === "appearance" ? await publishedDocument("home") : draft.content;
  const products = content ? null : await serverFetch<{ items: Product[] }>("/catalog/search?facets=false&page_size=8");
  return <StoreFrame user={user} preview={appearance}>
    {content ? <StorefrontContent content={content}/> : <ThemeHome theme={activeTheme(appearance)} products={products?.items ?? []}/>}
  </StoreFrame>;
}
