import Image from "next/image";
import { productHref } from "@/lib/catalog";
import { productPrice } from "@/lib/productPrice";
import { photoUrl, store } from "@/lib/store";
import type { Plan, Product } from "@/lib/types";

export function ProductImage({ product, eager = false, index = 0, small = false }: {
  product: Product; eager?: boolean; index?: number; small?: boolean;
}) {
  const photo = product.photos[index];
  if (!photo) return <div className="missing-photo" aria-hidden="true">
    <img alt="" src={store.logo} width={84} height={84}/>
  </div>;
  return <Image fill className="shop-photo" src={photoUrl(photo.id)} alt={photo.alt || product.name}
    sizes={small ? "(max-width: 950px) 46vw, 290px" : "(max-width: 720px) 92vw, 620px"}
    fetchPriority={eager ? "high" : "auto"} loading={eager ? "eager" : "lazy"}/>;
}

export function ProductTile({ product, eager = false, plan, heading = "h3" }: {
  product: Product; eager?: boolean; plan?: Plan; heading?: "h2" | "h3";
}) {
  const photo = product.photos.findIndex(item => item.id === plan?.photo_ids[0]);
  const Heading = heading;
  return <a className="product-tile" href={productHref(product.slug) + (plan ? "?plan=" + encodeURIComponent(plan.id) : "")}>
    <div className="tile-photo"><ProductImage product={product} small eager={eager} index={Math.max(0, photo)}/></div>
    <div className="tile-info">
      <Heading className="tile-name">{product.name}</Heading>
      <p className="tile-tagline">{product.tagline}</p>
      <strong>{productPrice(product)}</strong>
    </div>
  </a>;
}
