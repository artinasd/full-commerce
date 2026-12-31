import type { MetadataRoute } from "next";

import { classic, store } from "@/lib/store";

export default function manifest(): MetadataRoute.Manifest {
  if (!classic) return {
    name: store.name, short_name: store.name, description: store.description,
    start_url: "/", display: "standalone", background_color: store.background,
    theme_color: store.accent, lang: store.locale, dir: store.direction,
    icons: [{ src: store.logo, sizes: "any" }],
  };
  return {
    name: "هوش کارت | اکانت هوش مصنوعی با تحویل آنی",
    short_name: "هوش کارت",
    description: "خرید آنی اکانت ChatGPT Plus، Claude Pro و Cursor Pro با تحویل لحظه‌ای و گارانتی تعویض.",
    start_url: "/",
    display: "standalone",
    background_color: "#f2f2f7",
    theme_color: "#0284c7",
    lang: "fa",
    dir: "rtl",
    icons: [
      {
        src: "/icon.svg",
        sizes: "any",
        type: "image/svg+xml",
        purpose: "maskable",
      },
    ],
  };
}
