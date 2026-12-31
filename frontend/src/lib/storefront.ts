import { store } from "./store";

export const documentLabels = {
  home: "صفحهٔ اصلی", about: "دربارهٔ ما", contact: "تماس با ما", terms: "شرایط استفاده",
  privacy: "حریم خصوصی", shipping: "روش‌های ارسال", returns: "رویهٔ بازگشت", appearance: "ظاهر و منوها",
} as const;
export type DocumentKey = keyof typeof documentLabels;
export const documentKeys = Object.keys(documentLabels) as DocumentKey[];
export const documentPath = (key: DocumentKey) => key === "home" ? "/" : "/" + key;
export const mediaPath = (id: string, small = false) => "/api/storefront/media/" + id + ".webp" + (small ? "?small=true" : "");

export const sectionLabels = {
  hero: "بنر اصلی", promotion: "بنر تبلیغاتی", slider: "اسلایدر تصویر", categories: "دسته‌بندی‌ها",
  featured: "محصولات منتخب", collection: "مجموعهٔ محصولات", new: "تازه‌ها", best_sellers: "پرفروش‌ها",
  discounted: "محصولات تخفیف‌دار", brands: "برندها", rich_text: "متن غنی", image_text: "تصویر و متن",
  services: "خدمات فروشگاه", testimonials: "تجربهٔ مشتریان", faq: "پرسش‌های متداول", blog: "مطالب مجله",
} as const;
export type SectionKind = keyof typeof sectionLabels;
export type MenuLink = { label: string; href: string };
export type ContentItem = { title: string; text: string; media: string | null; link: MenuLink | null };
export type ContentSection = ContentItem & {
  kind: SectionKind; id: string; visible: boolean; items: ContentItem[]; slugs: string[]; limit: number;
};
export type PageSeo = { title: string; description: string; image: string | null; index: boolean };
export type Appearance = {
  theme: string | null; color_mode: "light" | "dark" | "system"; header: MenuLink[]; footer: MenuLink[];
  announcement: string; footer_text: string; analytics: boolean;
};
export type Content = { title: string; body: string; sections: ContentSection[]; seo: PageSeo; appearance: Appearance };
export type DocumentState = {
  version: number; content: Content; published?: number | null; scheduled?: number | null; publish_at?: string | null;
  history: { version: number; action: string; created_at: string }[];
};
export type Media = { id: string; alt: string };

export const emptyItem = (): ContentItem => ({ title: "", text: "", media: null, link: null });
export const defaultAppearance: Appearance = {
  theme: null, color_mode: "light", header: [], footer: [], announcement: "", footer_text: "", analytics: false,
};
export const emptyContent = (): Content => ({
  title: "", body: "", sections: [], seo: { title: "", description: "", image: null, index: true },
  appearance: defaultAppearance,
});
export const activeTheme = (appearance: Appearance) => appearance.theme || store.theme;
