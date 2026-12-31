"use client";

import { useRouter } from "next/navigation";
import { Clock } from "lucide-react";
import { useEffect, useState } from "react";

import { faDigits } from "@/lib/format";

export function ReservationTimer({ deadlineAt }: { deadlineAt: string }) {
  const router = useRouter();
  const deadline = new Date(deadlineAt).getTime();
  const [left, setLeft] = useState<number | null>(null);

  useEffect(() => {
    const tick = () => setLeft(Math.max(0, deadline - Date.now()));
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [deadline]);

  useEffect(() => {
    if (left === 0) router.refresh();
  }, [left, router]);

  if (left === null) return null;

  if (left <= 0) {
    return (
      <p className="inline-flex items-center gap-2 rounded-full bg-rose/10 px-3.5 py-2 text-xs font-semibold text-rose">
        <Clock className="size-4" aria-hidden />
        مهلت رزرو اکانت به پایان رسیده است.
      </p>
    );
  }

  const mins = Math.floor(left / 60000);
  const secs = Math.floor((left % 60000) / 1000);

  return (
    <p className="glass inline-flex items-center gap-2 rounded-full px-3.5 py-2 text-xs font-semibold text-ink">
      <Clock className="size-4 text-amber" aria-hidden />
      زمان باقی‌مانده برای پرداخت:
      <span className="tabular text-amber">
        {faDigits(String(mins).padStart(2, "0"))}:{faDigits(String(secs).padStart(2, "0"))}
      </span>
    </p>
  );
}
