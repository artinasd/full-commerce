import { store, type Industry } from "./store";

export const physicalIndustries = {
  fashion: "پوشاک", cosmetics: "آرایشی و مراقبت پوست", craft: "زیورآلات و دست‌ساز",
  books: "کتاب و نوشت‌افزار", electronics: "الکترونیک و لوازم جانبی", furniture: "مبلمان",
} as const satisfies Partial<Record<Industry,string>>;

export type PhysicalIndustry = keyof typeof physicalIndustries;
export const physicalModules = store.commerce.industries.filter((key): key is PhysicalIndustry => Object.hasOwn(physicalIndustries,key));

export type Choice = {value:string; label:string; surcharge_irr:number};
export type CustomField = {key:string; label:string; instructions:string; kind:"choice"|"text"; required:boolean;
  text_surcharge_irr:number; choices:Choice[]};
export type Warranty = { provider:string; days:number; terms:string; ends_at?:string };
export type Relationship = {plan_id:string | null; target_plan_id:string; kind:"coordinates"|"routine"|"compatible"|"series"|"complementary"};
export type ProductDetails = {
  industry:PhysicalIndustry; sizes:{size:string; measurements_cm:Record<string,number>}[]; size_axis:string; color_axis:string;
  fit_guide:string; ingredients:string; usage:string; warnings:string[]; customization:CustomField[]; lead_days:number|null;
  warranty:Record<string,Warranty>; relationships:Relationship[];
  delivery_quote:boolean;
};
export type PublicDetails = Omit<ProductDetails,"relationships"> & {relationships:(Relationship & {slug:string; product:string; plan:string; available:boolean})[]};
export type ReceiptDetails = {
  customization?:{label:string; value:string; surcharge_irr:number}[]; lead_days?:number|null; production_status?:"queued"|"producing"|"ready"|null;
  warranty?:Warranty|null; batch_code?:string|null; expires_on?:string|null; serial_number?:string|null;
};
export type DeliveryQuote = { id:string; plan_id:string; quantity:number; zone:string; location:{province:string;city:string;postal:string};
  notes:string|null; fee_irr:number|null; method_id:string|null; order_id:string|null; expires_at:string|null; created_at:string;
  product?:string; variant?:string };
