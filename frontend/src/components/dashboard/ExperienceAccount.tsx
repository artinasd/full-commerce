import Link from "next/link";

import { serverFetch } from "@/lib/api";
import { experiencePath, type StockAlert } from "@/lib/experience";
import { enabled, english } from "@/lib/store";
import type { Product } from "@/lib/types";
import { ExperienceLists } from "@/components/products/ExperienceActions";
import { StockAlerts } from "./StockAlerts";

export function experienceAccountTitle() {
  return english ? "Saved products and alerts" : "علاقه‌مندی‌ها و اعلان‌ها";
}

export async function ExperienceAccount({ token }: { token: string }) {
  const [products, alerts] = await Promise.all([
    serverFetch<Product[]>(experiencePath + "/wishlist", { token }),
    enabled("stockAlerts") ? serverFetch<StockAlert[]>(experiencePath + "/stock-alerts", { token }) : null,
  ]);
  return <div className="space-y-8">
    <div><Link className="text-sm text-ice underline underline-offset-4" href="/dashboard">
      {english ? "My account" : "حساب کاربری"}
    </Link><h1 className="mt-2 text-2xl font-extrabold">{experienceAccountTitle()}</h1></div>
    <ExperienceLists initial={products ?? []} signedIn />
    {alerts && <StockAlerts initial={alerts} />}
  </div>;
}
