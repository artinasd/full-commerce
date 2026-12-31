import { notFound } from "next/navigation";
import { GroceryBuyer } from "@/components/grocery/GroceryBuyer";
import { industryEnabled } from "@/lib/store";

export const metadata = { title:"درخواست‌های خواربار", robots:{index:false,follow:false} };

export default async function GroceryPage({searchParams}:{searchParams:Promise<{plan?:string}>}) {
  if (!industryEnabled("grocery")) notFound();
  const {plan} = await searchParams;
  return <GroceryBuyer initialPlan={typeof plan==="string" ? plan.slice(0,36) : undefined}/>;
}
