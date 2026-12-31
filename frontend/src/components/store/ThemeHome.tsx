import Image from "next/image";
import { ArrowLeft } from "lucide-react";
import { store } from "@/lib/store";
import type { Product } from "@/lib/types";
import { Collection } from "./Collection";
import { ProductTile } from "./ProductMedia";

function MehrHome({ products }: { products: Product[] }) {
  return <div className="mehr-home">
    <section className="mehr-stage">
      <div className="mehr-stage-copy">
        <h1>{store.id === "mehr" ? store.headline : "انتخاب‌هایی برای هر روز"}</h1>
        <p>{store.description}</p>
        <a className="action" href="/products">دیدن محصولات <ArrowLeft size={18} aria-hidden/></a>
      </div>
      <figure><Image src="/stores/mehr-hero.webp" alt="پیراهن کتان روشن و شیشهٔ کهربایی کنار شاخهٔ زیتون"
        fill sizes="(max-width: 720px) 100vw, 58vw" loading="eager" fetchPriority="high"/></figure>
    </section>
    <section className="mehr-shelf" aria-labelledby="mehr-shelf-title">
      <div className="collection-title">
        <h2 id="mehr-shelf-title">منتخب فروشگاه</h2>
        <a href="/products">همهٔ محصولات <ArrowLeft size={17} aria-hidden/></a>
      </div>
      {products.length ? <div className="product-grid">
        {products.map(product => <ProductTile key={product.id} product={product}/>)}
      </div> : <p>محصولات به‌زودی در فروشگاه قرار می‌گیرند.</p>}
    </section>
  </div>;
}

const homes: Record<string, typeof MehrHome> = { mehr: MehrHome };

export function ThemeHome({ theme, products }: { theme: string; products: Product[] }) {
  const Home = Object.hasOwn(homes, theme) ? homes[theme] : Collection;
  return <Home products={products}/>;
}
