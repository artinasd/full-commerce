import { money, store } from "./store";
import { t } from "./messages";
import type { Product } from "./types";

export function lowestPrice(product: Product) {
  const available = product.plans.filter(plan => plan.stock > 0);
  const prices = (available.length ? available : product.plans).map(plan =>
    store.currency === "USDT" ? Math.round(Number(plan.price_usdt) * 100) : plan.price_irr
  );
  return Math.min(...prices.filter(price => price > 0));
}

export function productPrice(product: Product) {
  const price = lowestPrice(product);
  return product.stock && Number.isFinite(price) ? money(price, store.currency === "USDT") : t("soldOut");
}
