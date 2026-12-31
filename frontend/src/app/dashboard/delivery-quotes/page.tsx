import { notFound, redirect } from "next/navigation";
import { DeliveryQuotes } from "@/components/products/DeliveryQuotes";
import { serverFetch } from "@/lib/api";
import { getToken } from "@/lib/auth";
import { industryEnabled } from "@/lib/store";
import type { DeliveryQuote } from "@/lib/industry";

export const dynamic = "force-dynamic";

export default async function Page({searchParams}:{searchParams:Promise<{plan?:string}>}) {
  if (!industryEnabled("furniture")) notFound();
  const {plan} = await searchParams;
  const path = "/dashboard/delivery-quotes"+(plan ? "?plan="+encodeURIComponent(plan) : "");
  const token = await getToken();
  if (!token) redirect("/login?next="+encodeURIComponent(path));
  const data = await serverFetch<{quotes:DeliveryQuote[];zones:{id:string;label:string}[];product:string|null}>(
    "/account/industry/delivery-quotes"+(plan ? "?plan="+encodeURIComponent(plan) : ""),{token},
  );
  if (!data) notFound();
  return <DeliveryQuotes initial={data} plan={plan}/>;
}
