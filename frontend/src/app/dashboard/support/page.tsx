import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { SupportChat } from "@/components/support/SupportChat";
import { enabled, store } from "@/lib/store";

export const metadata: Metadata = { title: "پشتیبانی هوشمند" };

export default function SupportPage() {
  if (!enabled("ai")) notFound();
  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-extrabold text-ink sm:text-3xl">پشتیبانی هوشمند</h1>
        <p className="mt-2 text-sm leading-7 text-ink-muted">
          دستیار هوشمند {store.name} ۲۴ ساعته پاسخ‌گوی شماست؛ وضعیت سفارش، کد ورود، تعویض اکانت و سوالات رایج.
        </p>
      </div>
      <SupportChat />
    </div>
  );
}
