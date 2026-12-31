import { NextResponse, type NextRequest } from "next/server";
import { store } from "./store";
import { API_INTERNAL } from "./api";

export const TOKEN_COOKIE = "hoosh_token";
export const REFRESH_COOKIE = "hoosh_refresh";
export const referralCookie = "hoosh_ref";
export const cookieOptions = {
  httpOnly: true, sameSite: "lax", secure: process.env.NODE_ENV === "production", path: "/",
} as const;

export type Session = {
  access_token: string;
  refresh_token: string;
  expires_in: number;
  refresh_expires_in: number;
};

export function saveGuest(response: NextResponse, secret: string, order: { id: string; payments: { id: string; status: string }[] }) {
  const active = order.payments.find(p => p.status === "pending");
  for (const id of [order.id, active?.id]) {
    if (id) response.cookies.set("guest_" + id, secret, { ...cookieOptions, maxAge: 180 * 86400 });
  }
}

export function setSession(response: NextResponse, session: Session) {
  response.cookies.set(TOKEN_COOKIE, session.access_token, {
    ...cookieOptions, maxAge: Math.max(1, session.expires_in - 15),
  });
  response.cookies.set(REFRESH_COOKIE, session.refresh_token, {
    ...cookieOptions, maxAge: session.refresh_expires_in,
  });
}

export function clientHeaders(req: NextRequest) {
  const headers = new Headers({ "x-store-profile": store.id });
  // Only enable when the app is private and the edge overwrites this header.
  headers.delete("x-forwarded-for");
  const ip = req.headers.get("x-real-ip");
  if (process.env.TRUST_EDGE_IP === "true" && ip) headers.set("x-forwarded-for", ip);
  return headers;
}

export function signIn(path: string) {
  return async (req: NextRequest) => {
    const headers = clientHeaders(req);
    headers.set("content-type", "application/json");
    try {
      const res = await fetch(API_INTERNAL + "/api/auth/" + path, {
        method: "POST", headers, body: await req.text(), cache: "no-store",
        signal: AbortSignal.timeout(15000),
      });
      const data = await res.json();
      if (!res.ok) {
        const detail = typeof data.detail === "string" ? data.detail : "اطلاعات واردشده معتبر نیست";
        return NextResponse.json({ detail }, { status: res.status });
      }
      const out = NextResponse.json({ user: data.user, welcome_promo_code: data.welcome_promo_code });
      setSession(out, data);
      out.cookies.delete(referralCookie);
      return out;
    } catch {
      return NextResponse.json({ detail: "سرویس در دسترس نیست" }, { status: 502 });
    }
  };
}
