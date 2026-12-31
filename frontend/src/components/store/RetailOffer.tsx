"use client";

import { useState, type ReactNode } from "react";
import type { Product, User } from "@/lib/types";
import type { PublicDetails } from "@/lib/industry";
import { ProductIndustryDetails } from "@/components/products/IndustryDetails";
import { setPlanUrl } from "@/components/products/VariantPicker";
import { Gallery } from "./Collection";
import { Purchase } from "./StoreForms";

export function RetailOffer({ product, user, selected, children, extra, details }: {
  product:Product; user:User|null; selected:string; children:ReactNode; extra:ReactNode; details?: PublicDetails|null;
}) {
  const [id, setId] = useState(selected);
  const plan = product.plans.find(p => p.id === id) || product.plans.find(p => p.stock > 0) || product.plans[0];
  return <div className="split product-detail">
    <Gallery key={plan?.id} product={product} plan={plan}/>
    <article className="stack">
      {children}
      <Purchase key={plan?.id} slug={product.slug} user={user} plans={product.plans} selected={plan?.id} onSelect={setId} details={details}/>
      {details && plan && <ProductIndustryDetails details={details} plans={product.plans} plan={plan} signedIn={!!user} onSelect={next=>{
        setId(next);setPlanUrl(next);
      }}/>}
      {extra}
    </article>
  </div>;
}
