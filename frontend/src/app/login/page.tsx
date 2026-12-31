import type { Metadata } from "next";
import { cookies } from "next/headers";
import { serverFetch } from "@/lib/api";
import { referralCookie } from "@/lib/session";
import Link from "next/link";
import { redirect } from "next/navigation";
import { ArrowRight } from "lucide-react";

import { AuthForm } from "@/components/auth/AuthForm";
import { Logo } from "@/components/ui/Logo";
import { getCurrentUser } from "@/lib/auth";

export const metadata: Metadata = {
  title: "ورود و ثبت‌نام",
  robots: { index: false, follow: true },
};

type Props = { searchParams: Promise<{ next?: string; ref?: string; mode?: string }> };

export default async function LoginPage({ searchParams }: Props) {
  const { next, ref, mode } = await searchParams;
  const user = await getCurrentUser();
  const safeNext = typeof next === "string" && /^\/(?!\/|login(?:[/?#]|$)|api\/)/.test(next) && !/[\\\s]/.test(next) ? next : "/dashboard";
  const initialMode = mode === "register" ? "register" : "login";
  if (user) redirect(safeNext);
  const methods = await serverFetch<{ mobile: boolean; recovery: boolean }>("/auth/methods");
  const code = typeof ref === "string" && /^[a-zA-Z0-9_-]{1,16}$/.test(ref)
    ? ref : (await cookies()).get(referralCookie)?.value;

  return (
    <div className="relative flex min-h-dvh flex-col items-center justify-center px-5 py-12 sm:px-8">
      <div
        className="pointer-events-none absolute top-1/2 left-1/2 -z-10 size-[540px] -translate-x-1/2 -translate-y-1/2 rounded-full opacity-35 blur-3xl"
        style={{ background: "radial-gradient(circle, var(--accent) 0%, transparent 70%)" }}
        aria-hidden
      />

      <div className="mb-6 flex w-full max-w-[460px] items-center justify-between px-1">
        <Logo />
        <Link
          href="/"
          className="inline-flex h-10 items-center gap-1.5 rounded-full px-3 text-sm font-medium text-ink-muted transition-colors hover:bg-[var(--surface-2)] hover:text-ink"
        >
          <ArrowRight className="size-4" aria-hidden />
          بازگشت
        </Link>
      </div>

      <AuthForm next={safeNext} referral={code} mobile={!!methods?.mobile} recovery={!!methods?.recovery} initialMode={initialMode} />
    </div>
  );
}
