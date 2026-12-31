"use client";

import { ArrowLeft, ArrowRight, ChevronLeft, ChevronRight } from "lucide-react";
import { useState } from "react";
import { Hero } from "@/components/home/Hero";
import { t } from "@/lib/messages";
import { productPrice } from "@/lib/productPrice";
import { english, number, photoUrl, store } from "@/lib/store";
import type { Plan, Product } from "@/lib/types";
import { ProductImage, ProductTile } from "./ProductMedia";

const Arrow = english ? ArrowRight : ArrowLeft;
const Next = english ? ChevronRight : ChevronLeft;
const Previous = english ? ChevronLeft : ChevronRight;

export function Gallery({ product:source, plan }: { product: Product; plan?:Plan }) {
  const photos = plan?.photo_ids.flatMap(id => source.photos.filter(photo=>photo.id === id)) ?? [];
  const product = photos.length ? {...source, photos} : source;
  const [index, select] = useState(0);
  return <div className="product-gallery">
    <div className="detail-photo"><ProductImage product={product} eager index={index}/></div>
    {product.photos.length > 1 && <div className="photo-strip">
      {product.photos.map((photo, i) => <button key={photo.id} type="button"
        aria-pressed={i === index} aria-label={(photo.alt || product.name) + " " + number(i+1)}
        onClick={() => select(i)}>
        <img src={photoUrl(photo.id, true)} alt=""/>
      </button>)}
    </div>}
  </div>;
}

function Campaign({ products }: { products: Product[] }) {
  const [index, setIndex] = useState(0);
  const product = products[index] || products[0];
  const fashion = store.theme === "clothing";
  if (!product) return <h1>{store.headline}</h1>;
  if (store.theme === "hooshcard") return <Hero products={products}/>;
  const href = "/products/" + product.slug;
  return <section className="campaign" aria-label={t("featured")}>
    <div className="campaign-copy">
      <h1>{store.headline}</h1>
      <p>{store.description}</p>
      <div className="campaign-links">
        <a className="action" href={fashion ? "/products" : href}>
          {t(fashion ? "collection" : "viewItem")} <Arrow aria-hidden size={19}/>
        </a>
        {products.length > 1 && <div className="slide-controls">
          <button aria-label={t("previousItem")} onClick={()=>setIndex((index + products.length - 1) % products.length)}>
            <Previous aria-hidden size={20}/>
          </button>
          <span dir="ltr">{number(index + 1)} / {number(products.length)}</span>
          <button aria-label={t("nextItem")} onClick={()=>setIndex((index + 1) % products.length)}>
            <Next aria-hidden size={20}/>
          </button>
        </div>}
      </div>
    </div>
    <a className="campaign-photo" href={href} aria-live="polite">
      <ProductImage product={product} eager/>
      <span className="photo-caption"><strong>{product.name}</strong><span>{productPrice(product)}</span>
        <Arrow size={18} aria-hidden/>
      </span>
    </a>
  </section>;
}

export function Collection({ products }: { products: Product[] }) {
  return <>
    <Campaign products={products.filter(item=>item.stock > 0).slice(0,4)}/>
    <section className="collection">
      <div className="collection-title">
        <h2>{t("featured")}</h2><a href="/products">{t("allItems")} <Arrow aria-hidden size={18}/></a>
      </div>
      {!products.length && <p role="status">{t("empty")}</p>}
      <div className="product-grid">
        {products.map(product=><ProductTile key={product.id} product={product}/>)}
      </div>
    </section>
  </>;
}
