import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

import { API_INTERNAL } from "@/lib/api";
import { clientHeaders, cookieOptions, REFRESH_COOKIE, TOKEN_COOKIE } from "@/lib/session";

export async function POST(req: NextRequest) {
  const token = req.cookies.get(TOKEN_COOKIE)?.value;
  const refresh = req.cookies.get(REFRESH_COOKIE)?.value;
  if (token || refresh) {
    try {
      const headers = clientHeaders(req);
      headers.set("content-type", "application/json");
      if (token) headers.set("authorization", `Bearer ${token}`);
      const response = await fetch(`${API_INTERNAL}/api/auth/logout`, {
        method: "POST",
        headers,
        body: JSON.stringify({ refresh_token: refresh ?? null }),
        cache: "no-store",
        signal: AbortSignal.timeout(10000),
      });
      if (!response.ok) throw new Error("Session revocation failed");
    } catch {
      const out = NextResponse.json({ detail: "خروج محلی انجام شد. قطع نشست در سرور تأیید نشد." }, { status: 503 });
      out.cookies.set(TOKEN_COOKIE, "", { ...cookieOptions, maxAge: 0 });
      out.cookies.set(REFRESH_COOKIE, "", { ...cookieOptions, maxAge: 0 });
      return out;
    }
  }
  const out = NextResponse.json({ ok: true });
  out.cookies.set(TOKEN_COOKIE, "", { ...cookieOptions, maxAge: 0 });
  out.cookies.set(REFRESH_COOKIE, "", { ...cookieOptions, maxAge: 0 });
  return out;
}
