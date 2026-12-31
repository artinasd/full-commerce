import { NextResponse, type NextRequest } from "next/server";
import { serverFetch } from "@/lib/api";
import { saveGuest } from "@/lib/session";
import type { Order } from "@/lib/types";

export async function POST(request: NextRequest) {
  const data = await request.json().catch(() => null);
  const denied = () => NextResponse.json({}, { status: 401 });
  if (typeof data?.id !== "string" || !/^[a-f0-9-]{36}$/.test(data.id) ||
      typeof data.token !== "string" || !/^[a-f0-9]{64}$/.test(data.token)) return denied();
  const order = await serverFetch<Order>("/orders/" + data.id, { guest: data.token });
  if (!order?.shipment?.guest) return denied();
  const response = NextResponse.json({ ok: true }, { headers: { "cache-control": "private, no-store" } });
  saveGuest(response, data.token, order);
  return response;
}
