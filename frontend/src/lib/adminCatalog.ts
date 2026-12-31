import { serverFetch } from "./api";
import type { Product } from "./types";

export async function adminCatalog(search:Record<string,string|string[]|undefined>,token:string|null) {
  const page = Math.max(1,Math.min(100000, Math.floor(Number(search.catalogPage))||1));
  const query = typeof search.catalog === "string" ? search.catalog.slice(0,120) : "";
  const state = typeof search.state==="string"&&["draft","published","scheduled","archived"].includes(search.state)?search.state:"";
  const size = 20;
  const path = "/admin/products?state="+state+"&q="+encodeURIComponent(query)+"&offset="+(page-1)*size+"&limit="+(size+1);
  const items = await serverFetch<Product[]>(path,{token});
  if (!items) throw new Error("Admin catalog unavailable");
  return { products: items.slice(0,size), page, query, state, more: items.length>size };
}
