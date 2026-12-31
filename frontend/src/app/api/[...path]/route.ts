import { createHmac } from "node:crypto";
import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";

import { API_INTERNAL } from "@/lib/api";
import { TOKEN_COOKIE, clientHeaders, saveGuest } from "@/lib/session";

const MAX_UPLOAD_CHUNK = 5 * 1024 ** 2;

async function uploadBody(req: NextRequest) {
  const reader = req.body?.getReader();
  if (!reader) return new Uint8Array();
  const parts: Uint8Array[] = [];
  let length = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      length += value.byteLength;
      if (length > MAX_UPLOAD_CHUNK) {
        await reader.cancel();
        return null;
      }
      parts.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const body = new Uint8Array(length);
  let offset = 0;
  for (const part of parts) {
    body.set(part, offset);
    offset += part.length;
  }
  return body;
}

async function proxy(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  if (path.some(part => part === ".." || /[?#/\\]/.test(part))) {
    return NextResponse.json({}, { status: 400 });
  }
  const route = path.join("/");
  const target = `${API_INTERNAL}/api/${route}${req.nextUrl.search}`;
  const streaming = req.method === "GET" && (
    route === "account/digital/download" ||
    /^orders\/[a-f0-9-]+\/lines\/[a-f0-9-]+\/access$/.test(route) ||
    /^courses\/[a-f0-9-]+\/lessons\/[a-zA-Z0-9_-]+\/media\/[a-f0-9-]+$/.test(route)
  );
  const uploading = req.method === "PATCH" && /^admin\/digital\/uploads\/[a-f0-9-]+$/.test(route);
  const finishing = req.method === "POST" && /^admin\/digital\/uploads\/[a-f0-9-]+\/finish$/.test(route);
  const token = req.cookies.get(TOKEN_COOKIE)?.value;
  const headers = clientHeaders(req);
  const contentType = req.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);
  if (streaming) {
    headers.set("accept-encoding", "identity");
    const range = req.headers.get("range");
    if (range) headers.set("range", range);
  }
  const key = req.headers.get("idempotency-key");
  if (key) headers.set("idempotency-key", key);
  if (path.join("/") === "storefront/metrics") {
    for (const name of ["x-storefront-consent", "sec-gpc", "dnt"]) {
      const value = req.headers.get(name);
      if (value) headers.set(name, value);
    }
  }
  const createGuest = req.method === "POST" && path.join("/") === "cart/guest";
  let guest: string | undefined;
  if (createGuest) {
    const nonce = req.cookies.get("guest_nonce")?.value;
    if (!nonce || !key) return NextResponse.json({ detail: "Reload the cart" }, { status: 400 });
    guest = createHmac("sha256", nonce).update(key).digest("hex");
  } else if (["orders", "payments"].includes(path[0]) && path[1]) {
    guest = req.cookies.get("guest_" + path[1])?.value;
  }
  if (guest) headers.set("x-guest-token", guest);
  if (token) headers.set("authorization", `Bearer ${token}`);

  const init: RequestInit = {
    method: req.method, headers, cache: "no-store", redirect: "manual",
    signal: streaming || finishing ? req.signal : AbortSignal.timeout(30000),
  };
  if (!["GET", "HEAD"].includes(req.method)) {
    if (uploading) {
      const body = await uploadBody(req);
      if (!body) return NextResponse.json({detail:"حجم قطعه بیش از حد مجاز است"}, {status:413});
      init.body = body;
    } else if (contentType?.startsWith("multipart/form-data")) {
      if (Number(req.headers.get("content-length")) > 10 * 1024 * 1024) {
        return NextResponse.json({}, {status: 413});
      }
      init.body = await req.arrayBuffer();
    } else {
      init.body = await req.text();
    }
  }

  try {
    const res = await fetch(target, init);
    if (streaming) {
      const forwarded = new Headers({ "cache-control": "private, no-store", "referrer-policy": "no-referrer" });
      for (const name of ["content-type", "content-length", "content-disposition", "content-range", "accept-ranges",
        "content-security-policy", "x-content-type-options", "x-request-id"]) {
        const value = res.headers.get(name);
        if (value) forwarded.set(name, value);
      }
      return new NextResponse(res.body, { status:res.status, headers:forwarded });
    }
    const body = await res.arrayBuffer();
    const location = res.headers.get("location");
    const disposition = res.headers.get("content-disposition");
    const publicImage = res.ok && req.method === "GET" && res.headers.get("content-type") === "image/webp" &&
      (/^photos\/[a-f0-9-]+$/.test(path.join("/")) || /^storefront\/media\/[a-f0-9-]+\.webp$/.test(path.join("/")));
    const out = new NextResponse(res.status === 204 ? null : body, {
      status: res.status,
      headers: {
        ...(disposition ? { "content-disposition": disposition, "x-content-type-options": "nosniff" } : {}),
        ...(location ? { location } : {}),
        "cache-control": publicImage ? res.headers.get("cache-control") ?? "private, no-store" : "private, no-store",
        "content-type": res.headers.get("content-type") ?? "application/json",
      },
    });
    const correlation = res.headers.get("x-request-id");
    if (correlation) out.headers.set("x-request-id",correlation);
    if (res.ok && guest && (createGuest || (path[0] === "orders" && path[2] === "retry"))) {
      const { order } = JSON.parse(new TextDecoder().decode(body));
      if (order.shipment?.guest) saveGuest(out, guest, order);
    }
    return out;
  } catch {
    return NextResponse.json({ detail: "سرویس در دسترس نیست" }, { status: 502 });
  }
}

export { proxy as DELETE, proxy as GET, proxy as PATCH, proxy as POST, proxy as PUT };
