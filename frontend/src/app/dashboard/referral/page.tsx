import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ReferralCard } from "@/components/referral/ReferralCard";
import { serverFetch } from "@/lib/api";
import { getToken } from "@/lib/auth";
import { enabled, store } from "@/lib/store";
import type { Referral } from "@/lib/types";

export const metadata: Metadata = { title: "دعوت دوستان" };
export const dynamic = "force-dynamic";

export default async function ReferralPage() {
  if (!enabled("referrals")) notFound();
  const token = await getToken();
  const referral = await serverFetch<Referral>("/referral", { token });
  if (!referral) return null;
  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-extrabold text-ink sm:text-3xl">دعوت دوستان</h1>
        <p className="mt-2 text-sm text-ink-muted">با معرفی {store.name} به دوستانتان، اعتبار کیف پول بگیرید.</p>
      </div>
      <ReferralCard referral={referral} />
    </div>
  );
}
