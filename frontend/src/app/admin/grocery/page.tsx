import { notFound } from "next/navigation";
import { GroceryAdmin } from "@/components/grocery/GroceryAdmin";
import { getCurrentUser } from "@/lib/auth";
import { industryEnabled } from "@/lib/store";

export const metadata = { title:"مدیریت خواربار", robots:{index:false,follow:false} };

export default async function GroceryAdminPage() {
  if (!industryEnabled("grocery")) notFound();
  const user = await getCurrentUser();
  const permissions = user?.permissions || [];
  const catalog = permissions.includes("catalog");
  const inventory = permissions.includes("inventory");
  const orders = permissions.includes("orders");
  if (!(catalog || inventory || orders)) notFound();
  return <GroceryAdmin catalog={catalog} inventory={inventory} orders={orders}/>;
}
