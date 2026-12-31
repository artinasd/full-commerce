import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

import { store } from "@/lib/store";
import { API_INTERNAL } from "@/lib/api";
import { TOKEN_COOKIE } from "@/lib/auth";

export async function POST(req: NextRequest) {
  const token = req.cookies.get(TOKEN_COOKIE)?.value;
  const refresh = req.cookies.get("hoosh_refresh")?.value;
  if (token || refresh) {
    try {
      const response = await fetch(`${API_INTERNAL}/api/auth/logout`, {
        method: "POST",
        headers: {
          "x-store-profile": store.id,
          "content-type": "application/json",
          ...(token ? { authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ refresh_token: refresh ?? null }),
        cache: "no-store",
        signal: AbortSignal.timeout(10000),
      });
      if (!response.ok) throw new Error("Session revocation failed");
    } catch {
      const out = NextResponse.json({ detail: "خروج محلی انجام شد. قطع نشست در سرور تأیید نشد." }, { status: 503 });
      out.cookies.delete(TOKEN_COOKIE);
      out.cookies.delete("hoosh_refresh");
      return out;
    }
  }
  const out = NextResponse.json({ ok: true });
  out.cookies.set(TOKEN_COOKIE, "", { httpOnly: true, path: "/", maxAge: 0 });
  out.cookies.set("hoosh_refresh", "", { httpOnly: true, path: "/", maxAge: 0 });
  return out;
}
