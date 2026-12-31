import { AccountLink } from "@/components/auth/AccountLink";

export const metadata = { title: "تأیید ایمیل", robots: { index: false, follow: false } };

export default async function Page({ searchParams }: { searchParams: Promise<{ token?: string }> }) {
  const { token } = await searchParams;
  return <AccountLink token={typeof token === "string" ? token : ""} reset={false} />;
}
