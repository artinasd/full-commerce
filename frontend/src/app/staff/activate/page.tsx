"use client";

import { useState } from "react";
import { ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import { apiFetch } from "@/lib/api";
import { store } from "@/lib/store";

export default function ActivateStaff() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  return <section dir="rtl" lang="fa" className="surface mx-auto my-16 w-[min(90%,420px)] space-y-5 rounded-3xl p-6 text-ink">
    <ShieldCheck aria-hidden className="size-9 text-ice"/>
    <h1 className="text-xl font-bold">همکاری با <bdi>{store.name}</bdi></h1>
    {done ? <>
      <p role="status">حساب کاری شما فعال شد. با ایمیل دعوت و رمز تازه وارد شوید.</p>
      <Button href="/login?next=/admin">ورود به پنل</Button>
    </> : <form className="space-y-5" onSubmit={async event => {
      event.preventDefault();
      if (busy) return;
      const data = Object.fromEntries(new FormData(event.currentTarget));
      const token = window.location.hash.slice(1);
      if (!token) return setError("پیوند دعوت را کامل باز کنید.");
      if (data.password !== data.repeat) return setError("رمز عبور و تکرار آن یکسان نیستند.");
      setBusy(true);
      setError("");
      try {
        await apiFetch("/staff/activate", {method:"POST",body:JSON.stringify({token, first_name:data.first_name, password:data.password})});
        history.replaceState(null,"",location.pathname);
        setDone(true);
      } catch (e) {
        setError(e instanceof Error ? e.message : "فعال‌سازی انجام نشد.");
      } finally { setBusy(false); }
    }}>
      <Input label="نام و نام خانوادگی" name="first_name" autoComplete="name" required maxLength={120} />
      <Input label="رمز عبور" type="password" dir="ltr" name="password" autoComplete="new-password" hint="حداقل ۱۲ نویسه" minLength={12} maxLength={128} required/>
      <Input label="تکرار رمز عبور" type="password" dir="ltr" name="repeat" autoComplete="new-password" required/>
      {error && <p role="alert">{error}</p>}
      <Button loading={busy} type="submit">فعال‌سازی حساب</Button>
    </form>}
  </section>;
}
