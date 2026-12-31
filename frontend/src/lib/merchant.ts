import { classic, enabled, industryEnabled, store } from "./store";
import { physicalModules } from "./industry";

export type MerchantData = {
  identity:{name:string;logo:string;accent:string};
  modules:{imports:boolean;analytics:boolean;accounting:boolean};
  alerts:{section:string;queue?:string;label:string;count:number}[];
  recent:{id:string;product_label:string;created_at:string;status:string;currency:string;amount_irr:number}[];
};

export const titles:Record<string,string> = {
  dashboard:"پیشخوان", orders:"سفارش‌ها", catalog:"محصولات", inventory:"موجودی و انبار",
  customers:"مشتریان", imports:"ورود و خروج فایل", reports:"گزارش‌ها", replacements:"تعویض حساب",
  reviews:"دیدگاه‌ها", blog:"مجله", support:"پشتیبانی", notifications:"پیام‌های ارسالی",
  staff:"همکاران و دسترسی", settings:"تنظیمات فروشگاه",
  content:"محتوا و ظاهر", campaigns:"کمپین‌ها", retention:"وفاداری", experience:"تجربهٔ مشتری",
  industry:"امکانات تخصصی",courses:"دوره‌های آموزشی",digital:"گزارش دانلود",grocery:"خواربار و ارسال محلی",
};

export function permitted(permissions:string[],modules:MerchantData["modules"]) {
  const has=(p:string)=>permissions.includes(p);
  const allow:Record<string,boolean>={
    dashboard:has("dashboard"),orders:has("orders"),catalog:has("catalog"),inventory:has("inventory"),
    customers:has("customers"),imports:modules.imports&&(has("catalog")||has("customers")||
      (has("inventory")&&store.commerce.fulfillments.includes("physical"))),
    reports:modules.analytics&&has("analytics"),
    replacements:has("orders")&&store.commerce.fulfillments.includes("account"),
    reviews:enabled("reviews")&&has("marketing"),blog:enabled("blog")&&has("marketing"),
    content:enabled("storefront")&&has("marketing"),
    campaigns:enabled("promotions")&&store.currency!=="USDT"&&has("marketing"),
    retention:store.commerce.retention&&has("marketing"),experience:enabled("customer_experience")&&has("marketing"),
    industry:physicalModules.length>0&&(has("catalog") ||
      (has("inventory")&&(industryEnabled("cosmetics")||industryEnabled("electronics"))) ||
      (has("orders")&&(industryEnabled("craft")||industryEnabled("furniture")))),
    courses:industryEnabled("courses")&&has("catalog"),
    digital:industryEnabled("digital")&&modules.analytics&&has("analytics"),
    grocery:industryEnabled("grocery")&&(has("inventory")||has("catalog")||has("orders")),
    support:classic&&has("support"),notifications:has("settings"),staff:has("staff"),settings:has("settings")
  };
  return Object.keys(titles).filter(key=>allow[key]);
}

export function link(section:string,query="") {
  if (section==="grocery") return "/admin/grocery";
  return "/admin?section="+section+(query?"&"+(section==="catalog"?"catalog":"q")+"="+encodeURIComponent(query):"");
}

