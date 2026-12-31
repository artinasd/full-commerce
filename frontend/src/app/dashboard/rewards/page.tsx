import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Rewards } from "@/components/dashboard/Rewards";
import { getToken } from "@/lib/auth";
import { serverFetch } from "@/lib/api";
import { retentionPath, type RecoveryItems, type RetentionSummary } from "@/lib/retention";
import { store } from "@/lib/store";

export const metadata: Metadata = {
  title: "باشگاه مشتریان",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export default async function RewardsPage({ searchParams }: { searchParams: Promise<{ recover?: string }> }) {
  if (!store.commerce.retention || store.currency === "USDT") notFound();
  const [token, query] = await Promise.all([getToken(), searchParams]);
  if (!token) notFound();
  const recover = typeof query.recover === "string" && /^[a-f0-9-]{36}$/i.test(query.recover) ? query.recover : null;
  const [data, recovery] = await Promise.all([
    serverFetch<RetentionSummary>(retentionPath, { token }),
    recover ? serverFetch<RecoveryItems>(`${retentionPath}/recovery/${recover}`, { token }) : null,
  ]);
  if (!data) notFound();
  return <Rewards initial={data} recovery={recovery} recoveryRequested={!!recover} />;
}
