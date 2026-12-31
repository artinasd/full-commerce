import { apiFetch } from "./api";
import { store } from "./store";
import type { Product } from "./types";

export type Question = {
  id: string;
  question: string;
  answer: string;
  status: "pending" | "published" | "hidden";
  created_at: string;
};

export type StaffQuestion = Question & { product_name: string; product_slug: string };
export type RecommendationKind = "related" | "complementary" | "together";
export type Recommendations = Record<RecommendationKind, Product[]>;
export type StockAlert = {
  id: string;
  product_name: string;
  product_slug: string;
  plan_id: string | null;
  plan_name: string | null;
  status: "pending" | "notified" | "cancelled";
  created_at: string;
  notified_at: string | null;
};

export const EXPERIENCE = "customer_experience";
export const experiencePath = "/experience";
export const productExperiencePath = (slug: string) => experiencePath + "/products/" + encodeURIComponent(slug);
export const reviewPhotoPath = (slug: string, id: string) =>
  "/api/products/" + encodeURIComponent(slug) + "/reviews/photos/" + encodeURIComponent(id);

export const keys = {
  wishlist: store.id + ":wishlist:v1",
  recent: store.id + ":recent:v1",
  recentPaused: store.id + ":recent-paused:v1",
};

export const wishlistLimit = 100;
export const recentLimit = 12;
const recentAge = 30 * 24 * 60 * 60 * 1000;

function fromJSON(value: string): unknown[] {
  try {
    const data: unknown = JSON.parse(value);
    return Array.isArray(data) ? data : [];
  } catch {
    return [];
  }
}

export function readWishlist(value: string): string[] {
  return fromJSON(value).filter((entry): entry is string =>
    typeof entry === "string" && entry.length > 0 && entry.length <= 36,
  ).slice(0, wishlistLimit);
}

export function readRecent(value: string) {
  return fromJSON(value).filter((entry): entry is { id: string; at: number } =>
    !!entry && typeof entry === "object" && "id" in entry && "at" in entry &&
    typeof entry.id === "string" && entry.id.length > 0 && entry.id.length <= 36 &&
    typeof entry.at === "number" && entry.at <= Date.now() && entry.at >= Date.now() - recentAge,
  ).slice(0, recentLimit);
}

export function hydrateProducts(ids: string[]) {
  if (!ids.length) return Promise.resolve<Product[]>([]);
  return apiFetch<Product[]>(experiencePath + "/products", {
    method: "POST",
    body: JSON.stringify({ product_ids: ids }),
  });
}

export function saveWishlist(ids: string[]) {
  return apiFetch<Product[]>(experiencePath + "/wishlist", {
    method: "POST",
    body: JSON.stringify({ product_ids: ids }),
  });
}

export function deleteWishlist(id: string) {
  return apiFetch<void>(experiencePath + "/wishlist/" + encodeURIComponent(id), { method: "DELETE" });
}
