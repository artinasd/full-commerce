export type GroceryUnit = "kg" | "l" | "each";

export const groceryUnit: Record<GroceryUnit, string> = {
  kg: "کیلوگرم",
  l: "لیتر",
  each: "عدد",
};

export type GroceryVariant = {
  plan_id: string;
  product_name: string;
  plan_name: string;
  slug: string;
  unit: GroceryUnit;
  unit_price: number;
  minimum: string;
  maximum: string;
  increment: string;
  available: boolean;
};

export type GroceryItem = GroceryVariant & {
  quantity: string;
  amount_irr: number;
  requested_plan_id?: string;
};

export type GroceryState = "requested"|"picked"|"approved"|"ordered"|"packed"|"shipped"|"delivered"|"expired"|"cancelled";

export type GroceryRequest = {
  id: string;
  order_id: string | null;
  order_status: string | null;
  state: GroceryState;
  revision: number;
  requested: GroceryItem[];
  proposal: GroceryItem[] | null;
  substitutes: boolean;
  courier: string | null;
  expires_at: string;
};

export const groceryState: Record<GroceryState, string> = {
  requested: "در انتظار آماده‌سازی",
  picked: "در انتظار تأیید شما",
  approved: "در انتظار ثبت سفارش",
  ordered: "ثبت‌شده",
  packed: "بسته‌بندی‌شده",
  shipped: "در مسیر تحویل",
  delivered: "تحویل‌شده",
  expired: "منقضی",
  cancelled: "لغوشده",
};
