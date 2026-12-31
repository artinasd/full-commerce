import { Heart, Search } from "lucide-react";
import { CartLink } from "@/components/cart/Cart";
import { SignOut } from "./StoreForms";
import { StorefrontAnalytics } from "./StorefrontAnalytics";
import { enabled, english, type Store } from "@/lib/store";
import type { Appearance, MenuLink } from "@/lib/storefront";
import { t } from "@/lib/messages";
import type { User } from "@/lib/types";

export type StoreIdentity = Pick<Store, "name" | "logo" | "accent" | "contact"> & { phone?: string; social?: string[] };

function Menu({ links, label }: { links: MenuLink[]; label: string }) {
  return <nav aria-label={label}>{links.map((link, index) =>
    <a key={index} href={link.href}>{link.label}</a>
  )}</nav>;
}

export function StoreHeader({ brand, user, appearance, glass }: {
  brand: StoreIdentity; user: User | null; appearance: Appearance; glass: boolean;
}) {
  const links = appearance.header.length ? appearance.header : [
    { href: "/products", label: t("catalog") },
    ...(enabled("blog") ? [{ href: "/blog", label: t("journal") }] : []),
  ];
  return <>
    {appearance.announcement && <div className="sf-announcement" role="region"
      aria-label={english ? "Store announcement" : "اعلان فروشگاه"}>{appearance.announcement}</div>}
    <header className={glass ? "glass-strong rim" : undefined}>
      <a href="/" className="merchant-logo"><img src={brand.logo} alt="" width={40} height={40}/>{brand.name}</a>
      <Menu links={links} label={english ? "Store menu" : "منوی فروشگاه"}/>
      <nav className="sf-account-nav" aria-label={english ? "Shopping and account" : "خرید و حساب کاربری"}>
        <a href="/products#search" aria-label={t("shopSearch")}><Search size={20} aria-hidden/></a>
        <CartLink/>
        {enabled("customer_experience") && <a href="/wishlist" aria-label={english ? "Wishlist" : "علاقه‌مندی‌ها"}><Heart size={20} aria-hidden/></a>}
        {user?.is_admin && <a href="/admin">{t("admin")}</a>}
        <a href={user ? "/dashboard" : "/login"}>{user ? t("account") : t("signIn")}</a>
        {user && <SignOut/>}
      </nav>
    </header>
  </>;
}

export function StoreFooter({ brand, appearance, pages }: {
  brand: StoreIdentity; appearance: Appearance; pages: string[];
}) {
  return <footer>
    <div><strong>{brand.name}</strong>{appearance.footer_text && <p>{appearance.footer_text}</p>}</div>
    <nav aria-label={english ? "Contact and store information" : "اطلاعات و راه‌های ارتباطی"}>
      {brand.phone && <a href={"tel:" + brand.phone} dir="ltr">{brand.phone}</a>}
      {brand.social?.map(link => <a key={link} href={link} rel="noreferrer" target="_blank">{link.split("/")[2]}</a>)}
      <a href={"mailto:" + brand.contact}>{brand.contact}</a>
      {pages.includes("about") && <a href="/about">{english ? "About us" : "دربارهٔ ما"}</a>}
      <a href="/contact">{t("contact")}</a>
      <a href="/terms">{t("terms")}</a>
      <a href="/privacy">{t("privacy")}</a>
      {pages.includes("shipping") && <a href="/shipping">{english ? "Shipping" : "روش‌های ارسال"}</a>}
      {pages.includes("returns") && <a href="/returns">{english ? "Returns" : "رویهٔ بازگشت"}</a>}
    </nav>
    {!!appearance.footer.length && <Menu links={appearance.footer} label={english ? "Footer links" : "پیوندهای پایین صفحه"}/>}
    {appearance.analytics && <StorefrontAnalytics/>}
  </footer>;
}
