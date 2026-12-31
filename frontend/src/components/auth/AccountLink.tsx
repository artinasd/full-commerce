"use client";

import { useState, type FormEvent } from "react";
import { Input } from "@/components/ui/Input";
import { Button } from "@/components/ui/Button";
import { api, ApiError } from "@/lib/api";

export function AccountLink({ token, reset }: { token: string; reset: boolean }) {
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState(token ? "" : "لینک ناقص است. لینک جدیدی درخواست کنید.");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const data = new FormData(event.currentTarget);
    if (reset && data.get("password") !== data.get("confirm")) {
      setError("رمز عبور و تکرار آن یکسان نیستند");
      return;
    }
    setBusy(true);
    setError("");
    try {
      if (reset) {
        await api.resetPassword(token, String(data.get("password")));
        await fetch("/api/auth/logout", { method: "POST" }).catch(() => undefined);
      } else {
        await api.verifyEmail(token);
      }
      window.history.replaceState(null, "", window.location.pathname);
      setDone(true);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "اتصال به سرور برقرار نشد. دوباره تلاش کنید.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto flex min-h-dvh max-w-lg items-center px-5 py-28">
      <section className="glass-strong rim w-full space-y-6 rounded-[30px] p-7">
        <h1 className="text-2xl font-bold">{reset ? "بازیابی رمز عبور" : "تأیید ایمیل"}</h1>
        {done ? (
          <p role="status" className="text-mint">{reset ? "رمز عبور تغییر کرد. دوباره وارد شوید." : "ایمیل شما تأیید شد."}</p>
        ) : token && (
          <form onSubmit={submit} className="space-y-4">
            {reset ? <>
              <Input type="password" autoComplete="new-password" name="password" required minLength={8}
                maxLength={128} label="رمز عبور جدید" hint="حداقل ۸ کاراکتر" dir="ltr" />
              <Input type="password" autoComplete="new-password" name="confirm" required
                maxLength={128} label="تکرار رمز عبور" dir="ltr" />
            </> : <p>برای تأیید نشانی ایمیل حساب خود، دکمه زیر را بزنید.</p>}
            <Button type="submit" disabled={busy}>{reset ? "تغییر رمز عبور" : "تأیید ایمیل"}</Button>
          </form>
        )}
        {error && <p role="alert" className="text-rose">{error}</p>}
        <Button href={reset ? "/login" : "/dashboard"} variant="secondary">{reset ? "ورود به حساب" : "حساب کاربری"}</Button>
      </section>
    </div>
  );
}

export function ResendVerification() {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  async function send() {
    setBusy(true);
    try {
      const result = await api.sendVerification();
      setMessage(result.already_verified ? "ایمیل تأیید شده است." : "صندوق ایمیل خود را بررسی کنید.");
    } catch (e) {
      setMessage(e instanceof ApiError ? e.message : "ارسال ناموفق بود. دوباره تلاش کنید.");
    } finally {
      setBusy(false);
    }
  }
  return <div className="glass flex flex-wrap items-center gap-3 rounded-2xl p-4">
    <Button variant="secondary" disabled={busy} onClick={send}>ارسال لینک تأیید ایمیل</Button>
    <p role="status">{message}</p>
  </div>;
}
