import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";

import { DownloadLibrary, type Library } from "@/components/digital/DownloadLibrary";
import { serverFetch } from "@/lib/api";
import { getToken } from "@/lib/auth";
import { english, industryEnabled } from "@/lib/store";

export const metadata: Metadata = {
  title: english ? "Download library" : "کتابخانهٔ دانلود",
  robots: { index:false, follow:false },
  referrer:"no-referrer",
};

export default async function DownloadsPage({searchParams}:{searchParams:Promise<{page?:string}>}) {
  if (!industryEnabled("digital")) notFound();
  const [token, query] = await Promise.all([getToken(), searchParams]);
  if (!token) redirect("/login?next=/dashboard/downloads");
  const page = typeof query.page==="string" && /^\d{1,5}$/.test(query.page)
    ? Math.max(1,Math.min(10000,Number(query.page))) : 1;
  const initial = await serverFetch<Library>("/account/digital/library?page="+page,{token});
  if (!initial) notFound();
  return <DownloadLibrary initial={initial} page={page}/>;
}
