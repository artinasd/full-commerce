import type { ReactNode } from "react";

import { ProductCard } from "@/components/products/ProductCard";
import { ProductTile } from "@/components/store/ProductMedia";
import { classic } from "@/lib/store";
import type { Product } from "@/lib/types";

export function ExperienceGrid({ products, footer }: {
  products: Product[];
  footer?: (product: Product) => ReactNode;
}) {
  return <ul className="m-0 grid list-none gap-4 p-0 sm:grid-cols-2 lg:grid-cols-3">
    {products.map(product => <li key={product.id} className="min-w-0">
      {classic ? <ProductCard product={product} rate={null} /> : <ProductTile product={product} />}
      {footer?.(product)}
    </li>)}
  </ul>;
}
