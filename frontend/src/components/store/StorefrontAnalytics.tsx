"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";

const preferenceKey = "storefront-analytics";

function privacySignal() {
  return navigator.doNotTrack === "1" || (navigator as Navigator & { globalPrivacyControl?: boolean }).globalPrivacyControl;
}

export function StorefrontAnalytics() {
  const path = usePathname();
  const [allowed, setAllowed] = useState(false);
  const [browserBlocked, setBrowserBlocked] = useState(false);
  const previous = useRef("");
  useEffect(() => {
    const sync = () => {
      const blocked = !!privacySignal();
      setBrowserBlocked(blocked);
      setAllowed(!blocked && localStorage.getItem(preferenceKey) === "yes");
    };
    sync();
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, []);
  useEffect(() => {
    if (!allowed) {
      previous.current = "";
      return;
    }
    if (path === previous.current || privacySignal()) return;
    previous.current = path;
    const area = path === "/" ? "home" : path === "/cart" ? "cart" : path.startsWith("/products/") ? "product" :
      /^\/(products|categories|brands|collections)(\/|$)/.test(path) ? "catalog" :
      /^\/(about|contact|terms|privacy|shipping|returns|blog)(\/|$)/.test(path) ? "content" : null;
    if (area) void fetch("/api/storefront/metrics", {
      method: "POST", cache: "no-store", credentials: "omit", keepalive: true,
      headers: { "content-type": "application/json", "x-storefront-consent": "yes" },
      body: JSON.stringify({ area }),
    }).catch(() => undefined);
  }, [allowed, path]);
  return <details className="sf-privacy">
    <summary>تنظیمات آمار بازدید</summary>
    <p>با اجازهٔ شما، فقط تعداد بازدید بر اساس بخش سایت ثبت می‌شود.</p>
    {browserBlocked ? <p>مرورگر شما ثبت بازدید را غیرفعال کرده است.</p> :
      <label><input type="checkbox" checked={allowed} onChange={event => {
        const checked = event.target.checked;
        localStorage.setItem(preferenceKey, checked ? "yes" : "no");
        setAllowed(checked);
      }}/> اجازهٔ ثبت آمار بازدید</label>}
  </details>;
}
