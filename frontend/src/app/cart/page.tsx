import { notFound, redirect } from "next/navigation";
import { Cart } from "@/components/cart/Cart";
import type { GroceryRequest } from "@/components/grocery/types";
import type { DeliveryQuote } from "@/lib/industry";
import { serverFetch } from "@/lib/api";
import { getCurrentUser, getToken } from "@/lib/auth";
import { t } from "@/lib/messages";
import { industryEnabled } from "@/lib/store";

export const metadata = { title:t("cart"), robots:{index:false,follow:false} };

export default async function CartPage({searchParams}:{searchParams:Promise<{grocery?:string;delivery_quote?:string}>}) {
  const [user, search] = await Promise.all([getCurrentUser(), searchParams]);
  let groceryRequest: GroceryRequest | undefined;
  if (typeof search.grocery === "string") {
    if (!industryEnabled("grocery") || !/^[0-9a-f-]{36}$/i.test(search.grocery)) notFound();
    if (!user) redirect("/login?next="+encodeURIComponent("/cart?grocery="+search.grocery));
    const request = await serverFetch<GroceryRequest>("/account/grocery/"+search.grocery,{token:await getToken()});
    if (request?.order_id) redirect("/orders/"+request.order_id);
    if (!request?.proposal || request.state !== "approved") redirect("/dashboard/grocery");
    groceryRequest = request;
  }
  let deliveryQuote: DeliveryQuote|undefined;
  if (typeof search.delivery_quote==="string") {
    if (groceryRequest || !industryEnabled("furniture") || !/^[0-9a-f-]{36}$/i.test(search.delivery_quote)) notFound();
    if (!user) redirect("/login?next="+encodeURIComponent("/cart?delivery_quote="+search.delivery_quote));
    const quote = await serverFetch<DeliveryQuote>("/account/industry/delivery-quotes/"+search.delivery_quote,{token:await getToken()});
    if (quote?.order_id) redirect("/orders/"+quote.order_id);
    if (!quote?.expires_at || Date.parse(quote.expires_at)<=Date.now()) redirect("/dashboard/delivery-quotes");
    deliveryQuote=quote;
  }
  return <Cart groceryRequest={groceryRequest} deliveryQuote={deliveryQuote}
    user={user && {id:user.id,email:user.email,phone:user.phone,phone_verified:user.phone_verified,wallet_balance:user.wallet_balance}}/>;
}
