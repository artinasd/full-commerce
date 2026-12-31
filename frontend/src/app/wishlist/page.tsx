import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { ExperienceLists } from "@/components/products/ExperienceActions";
import { serverFetch } from "@/lib/api";
import { getToken } from "@/lib/auth";
import { EXPERIENCE, experiencePath } from "@/lib/experience";
import { enabled, english } from "@/lib/store";
import type { Product } from "@/lib/types";

export const metadata: Metadata = {
  title: english ? "Wishlist" : "علاقه‌مندی‌ها",
  robots: { index: false, follow: false },
};

export default async function WishlistPage() {
  if (!enabled(EXPERIENCE)) notFound();
  const token = await getToken();
  const products = token ? await serverFetch<Product[]>(experiencePath + "/wishlist", { token }) : null;
  return <section className="mx-auto max-w-[1240px] px-4 py-8 sm:px-7">
    <div className="mb-6 flex items-baseline justify-between gap-4">
      <h1 className="text-2xl font-extrabold">{english ? "Saved products" : "محصولات ذخیره‌شده"}</h1>
      <Link href="/products" className="text-ice underline underline-offset-4">{english ? "Shop products" : "مشاهده محصولات"}</Link>
    </div>
    <ExperienceLists initial={products ?? []} signedIn={products !== null} />
  </section>;
}
