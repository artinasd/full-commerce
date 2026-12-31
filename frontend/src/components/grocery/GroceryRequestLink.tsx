export function GroceryRequestLink({planId}:{planId:string}) {
  const next = "/dashboard/grocery?plan="+encodeURIComponent(planId);
  return <a className="cart-add" href={"/login?next="+encodeURIComponent(next)}>
    درخواست مقدار خواربار
  </a>;
}
