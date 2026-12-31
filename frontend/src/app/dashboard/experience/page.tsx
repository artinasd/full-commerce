import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";

import { ExperienceAccount, experienceAccountTitle } from "@/components/dashboard/ExperienceAccount";
import { getToken } from "@/lib/auth";
import { EXPERIENCE } from "@/lib/experience";
import { enabled } from "@/lib/store";

export const metadata: Metadata = {
  title: experienceAccountTitle(),
  robots: { index: false, follow: false },
};

export default async function ExperiencePage() {
  if (!enabled(EXPERIENCE)) notFound();
  const token = await getToken();
  if (!token) redirect("/login?next=/dashboard/experience");
  return <ExperienceAccount token={token} />;
}
