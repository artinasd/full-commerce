import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";

import { AmbientBackground } from "@/components/layout/AmbientBackground";
import { BottomTabBar } from "@/components/layout/BottomTabBar";
import { HideOnAuth, ShopBoundary } from "@/components/layout/HideOnAuth";
import { SiteFooter } from "@/components/layout/SiteFooter";
import { SiteHeader } from "@/components/layout/SiteHeader";
import { SupportFab } from "@/components/layout/SupportFab";
import { ThemeScript } from "@/components/theme/ThemeScript";
import { ToastProvider } from "@/components/ui/Toast";
import { getCurrentUser } from "@/lib/auth";
import { siteUrl } from "@/lib/seo";

import { classic, store } from "@/lib/store";
import { StoreFrame } from "@/components/store/StoreFrame";
import "./fonts.css";
import "./globals.css";

export const metadata: Metadata = !classic ? {
  metadataBase: new URL(siteUrl()),
  title: { default: store.name, template: "%s | " + store.name },
  description: store.description,
  applicationName: store.name,
  icons: { icon: store.logo, apple: store.logo },
  openGraph: { type: "website", siteName: store.name, title: store.name, description: store.description,
    url: siteUrl(), locale: store.locale.replace("-", "_") },
} : {
  metadataBase: new URL(siteUrl()),
  title: {
    default: "هوش کارت | اکانت هوش مصنوعی با تحویل آنی",
    template: "%s | هوش کارت",
  },
  description:
    "خرید آنی اکانت ChatGPT Plus، Claude Pro، Cursor Pro و سایر ابزارهای هوش مصنوعی با تحویل لحظه‌ای، دریافت خودکار کد ورود و گارانتی تعویض.",
  keywords: ["اکانت هوش مصنوعی", "چت جی پی تی پلاس", "کلود پرو", "کرسر پرو", "هوش کارت"],
  applicationName: "هوش کارت",
  icons: {
    icon: "/icon.svg",
    apple: "/icon.svg",
  },
  openGraph: {
    title: "هوش کارت | اکانت هوش مصنوعی با تحویل آنی",
    description: "اکانت هوش مصنوعی را در چند ثانیه تحویل بگیرید؛ بدون انتظار، با گارانتی تعویض.",
    type: "website",
    locale: "fa_IR",
    siteName: "هوش کارت",
    url: "/",
  },
  twitter: {
    card: "summary_large_image",
    title: "هوش کارت | اکانت هوش مصنوعی با تحویل آنی",
    description: "اکانت هوش مصنوعی را در چند ثانیه تحویل بگیرید؛ بدون انتظار، با گارانتی تعویض.",
  },
};

export const viewport: Viewport = {
  themeColor: !classic ? store.background : [
    { media: "(prefers-color-scheme: light)", color: "#f2f2f7" },
    { media: "(prefers-color-scheme: dark)", color: "#000000" },
  ],
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  const user = await getCurrentUser();
  if (!classic) return (
    <html lang={store.locale} dir={store.direction} data-theme="light">
      <body style={{ backgroundColor: store.background }}>
        <link rel="preload" href={"/fonts/vazirmatn-" + (store.direction === "rtl" ? "arabic" : "latin") + ".woff2"}
          as="font" type="font/woff2" crossOrigin="anonymous"/>
        <ShopBoundary frame={<StoreFrame user={user}>{children}</StoreFrame>}>
          <ToastProvider>{children}</ToastProvider>
        </ShopBoundary>
      </body>
    </html>
  );
  return (
    <html
      lang="fa"
      dir="rtl"
      data-scroll-behavior="smooth"
      data-theme="light"
      suppressHydrationWarning
    >
      <body className="min-h-dvh bg-canvas font-sans text-ink antialiased">
        <link rel="preload" href="/fonts/vazirmatn-arabic.woff2" as="font" type="font/woff2" crossOrigin="anonymous"/>
        <ThemeScript />
        <AmbientBackground />
        <script
          dangerouslySetInnerHTML={{
            __html: "document.documentElement.classList.add('js')",
          }}
        />
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:fixed focus:top-4 focus:start-4 focus:z-[600] focus:rounded-full focus:bg-[var(--accent)] focus:px-5 focus:py-3 focus:text-sm focus:font-semibold focus:text-white"
        >
          رفتن به محتوای اصلی
        </a>
        <ToastProvider>
          <HideOnAuth>
            <SiteHeader user={user} />
          </HideOnAuth>
          <main id="main" tabIndex={-1} className="relative outline-none">
            {children}
          </main>
          <HideOnAuth>
            <SiteFooter />
          </HideOnAuth>
          <BottomTabBar user={user} />
          <SupportFab />
        </ToastProvider>
      </body>
    </html>
  );
}
