import { NextResponse, type NextRequest } from "next/server";
import { classic, enabled, store, english } from "./lib/store";
import sections from "./lib/store-sections.json";
import { API_INTERNAL } from "./lib/api";
import { clientHeaders, cookieOptions, referralCookie, REFRESH_COOKIE, type Session, setSession, TOKEN_COOKIE } from "./lib/session";

const pending = new Map<string, Promise<Session | null>>();

async function rotate(token: string, req: NextRequest): Promise<Session | null> {
  const headers = clientHeaders(req);
  headers.set("content-type", "application/json");
  const result = await fetch(API_INTERNAL + "/api/auth/refresh", {
    method: "POST", headers,
    body: JSON.stringify({ refresh_token: token }), cache: "no-store", signal: AbortSignal.timeout(10000),
  });
  if ([401, 403, 422].includes(result.status)) return null;
  if (!result.ok) throw new Error("Session service unavailable");
  return result.json();
}

export async function proxy(req: NextRequest) {
  const { pathname, searchParams } = req.nextUrl;
  if (!pathname.startsWith("/api/") && /\.(?:png|svg|jpg|webp|woff2)$/i.test(pathname)) {
    return NextResponse.next();
  }
  if (pathname.startsWith("/api/") && !["GET", "HEAD", "OPTIONS"].includes(req.method)) {
    const origin = req.headers.get("origin");
    const site = req.headers.get("sec-fetch-site");
    const expectedOrigin = process.env.FRONTEND_URL
      ? new URL(process.env.FRONTEND_URL).origin
      : (process.env.NODE_ENV === "production" ? store.url : req.nextUrl.protocol + "//" + req.headers.get("host"));
    const isWebhook = pathname.startsWith("/api/payments/webhook/");
    if (!isWebhook && ((site && !["same-origin", "none"].includes(site)) || (origin && origin !== expectedOrigin))) {
      return NextResponse.json({ detail: english ? "Forbidden" : "درخواست غیرمجاز" }, { status: 403 });
    }
  }

  if (!classic && !pathname.startsWith("/api/")) {
    const section = pathname.split("/")[1];
    const allowed = ["", "staff", "cart", "guest", "track", "manifest.webmanifest", "opengraph-image",
      "categories", "brands", "collections", "compare-products", "storefront-preview", "sitemaps", "wishlist", ...sections];
    if (!allowed.includes(section) || (section === "blog" && !enabled("blog")) ||
        (section === "pay" && !store.providers.includes("crypto")) ||
        (pathname.startsWith("/dashboard/referral") && !enabled("referrals")) ||
        (pathname.startsWith("/dashboard/support") && !enabled("ai"))) {
      return new NextResponse(english ? "Page not found" : "صفحه پیدا نشد", { status: 404 });
    }
  }

  const refresh = req.cookies.get(REFRESH_COOKIE)?.value;
  let session: Session | null = null;
  let clearExpiredRefresh = false;
  if (refresh && !req.cookies.has(TOKEN_COOKIE) &&
      !/^\/api\/auth\/(login|logout|register|mobile|migrate-mobile|telegram|google|reset-password|verify-email|forgot-password)/.test(pathname)) {
    let promise = pending.get(refresh);
    if (!promise) {
      // Requests sent before the first Set-Cookie arrives can reach us after
      // the API has consumed the token. Share that result for one second.
      promise = rotate(refresh, req).finally(() => {
        setTimeout(() => pending.delete(refresh), 1000).unref();
      });
      pending.set(refresh, promise);
    }
    try {
      session = await promise;
    } catch {
      return NextResponse.json({ detail: english ? "Service unavailable" : "ارتباط با سرور برقرار نشد" }, { status: 503 });
    }
    if (session) {
      req.cookies.set(TOKEN_COOKIE, session.access_token);
      req.cookies.set(REFRESH_COOKIE, session.refresh_token);
    } else {
      clearExpiredRefresh = true;
    }
  }
  const ref = searchParams.get("ref");
  const saveRef = enabled("referrals") && ref && /^[a-zA-Z0-9_-]{1,16}$/.test(ref) && !req.cookies.has(TOKEN_COOKIE);
  if (saveRef) req.cookies.set(referralCookie, ref);
  const init = { request: { headers: req.headers } };
  const out = NextResponse.next(init);
  if (/^\/(admin|dashboard|orders|pay|guest|cart|wishlist|login|staff|reset-password|verify-email|storefront-preview)(\/|$)/.test(pathname)) {
    out.headers.set("X-Robots-Tag", "noindex, nofollow");
  }
  if (pathname === "/cart" && !req.cookies.has("guest_nonce")) {
    out.cookies.set("guest_nonce", crypto.randomUUID() + crypto.randomUUID(), { ...cookieOptions, maxAge: 86400 * 30 });
  }
  if (saveRef) out.cookies.set(referralCookie, ref, { ...cookieOptions, maxAge: 86400 * 7 });
  if (session) setSession(out, session);
  else if (clearExpiredRefresh) {
    out.cookies.set(TOKEN_COOKIE, "", { ...cookieOptions, maxAge: 0 });
    out.cookies.set(REFRESH_COOKIE, "", { ...cookieOptions, maxAge: 0 });
  }
  if (["/guest", "/reset-password", "/verify-email"].includes(pathname) || pathname.startsWith("/storefront-preview/")) {
    out.headers.set("Referrer-Policy", "no-referrer");
    out.headers.set("Cache-Control", "private, no-store");
  }
  return out;
}

export const config = {
  matcher: ["/((?!_next/|favicon.ico|robots.txt|sitemap.xml).*)"],
};
