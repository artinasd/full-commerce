"use client";

import { Heart } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";

import { Button } from "@/components/ui/Button";
import { apiFetch, ApiError } from "@/lib/api";
import {
  deleteWishlist, experiencePath, hydrateProducts, keys, readRecent, readWishlist,
  recentLimit, saveWishlist, wishlistLimit,
} from "@/lib/experience";
import { english } from "@/lib/store";
import type { Product } from "@/lib/types";
import { ExperienceGrid } from "./ExperienceGrid";

const storageEvent = "store-experience-change";
const storageRead = (key: string) => {
  try { return window.localStorage.getItem(key) ?? ""; }
  catch { return ""; }
};

function storageWrite(key: string, value: string) {
  try {
    if (value) window.localStorage.setItem(key, value);
    else window.localStorage.removeItem(key);
    window.dispatchEvent(new Event(storageEvent));
    return true;
  } catch {
    return false;
  }
}

function subscribe(callback: () => void) {
  window.addEventListener("storage", callback);
  window.addEventListener(storageEvent, callback);
  return () => {
    window.removeEventListener("storage", callback);
    window.removeEventListener(storageEvent, callback);
  };
}

function useLocal(key: string) {
  return useSyncExternalStore(subscribe, () => storageRead(key), () => "");
}

const labels = english ? {
  save: "Save to wishlist", saved: "Saved to wishlist", remove: "Remove", wishlist: "Wishlist",
  clear: "Clear history", resume: "Resume history", pause: "Pause history",
  recent: "Recently viewed", empty: "No available products in this list.",
  noStorage: "This browser has blocked local storage.", failed: "Unable to update the list.",
  unavailable: "This product is no longer available.",
  limit: "The wishlist can contain up to 100 products.", import: "Save this device’s wishlist to your account",
  guest: "Your wishlist is saved on this browser. Sign in to save it to your account.",
  loading: "Loading products…", added: "Wishlist saved to your account.",
} : {
  save: "افزودن به علاقه‌مندی‌ها", saved: "ذخیره‌شده در علاقه‌مندی‌ها", remove: "حذف", wishlist: "علاقه‌مندی‌ها",
  clear: "پاک کردن تاریخچه", resume: "ادامه ثبت تاریخچه", pause: "توقف ثبت تاریخچه",
  recent: "محصولات اخیراً دیده‌شده", empty: "محصول قابل نمایشی در این فهرست نیست.",
  noStorage: "این مرورگر ذخیره‌سازی محلی را مسدود کرده است.", failed: "به‌روزرسانی فهرست ناموفق بود.",
  unavailable: "این محصول دیگر قابل نمایش نیست.",
  limit: "فهرست علاقه‌مندی‌ها حداکثر ۱۰۰ محصول دارد.", import: "انتقال علاقه‌مندی‌های این دستگاه به حساب",
  guest: "فهرست شما در این مرورگر ذخیره می‌شود. برای ذخیره در حساب وارد شوید.",
  loading: "در حال بارگیری محصولات…", added: "علاقه‌مندی‌ها در حساب شما ذخیره شدند.",
};

export function SaveProduct({ id, signedIn }: { id: string; signedIn: boolean }) {
  const guest = readWishlist(useLocal(keys.wishlist)).includes(id);
  const [remote, setRemote] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const saved = signedIn ? !!remote : guest;
  useEffect(() => {
    if (!signedIn) return;
    const request = new AbortController();
    apiFetch<{ saved: boolean }>(experiencePath + "/wishlist/" + encodeURIComponent(id), { signal: request.signal })
      .then(result => setRemote(result.saved))
      .catch(() => { if (!request.signal.aborted) setError(labels.failed); });
    return () => request.abort();
  }, [id, signedIn]);
  useEffect(() => {
    if (storageRead(keys.recentPaused)) return;
    const history = readRecent(storageRead(keys.recent)).filter(item => item.id !== id);
    storageWrite(keys.recent, JSON.stringify([{ id, at: Date.now() }, ...history].slice(0, recentLimit)));
  }, [id]);

  async function toggle() {
    setError("");
    if (!signedIn) {
      const current = readWishlist(storageRead(keys.wishlist));
      const onDevice = current.includes(id);
      if (!onDevice && current.length >= wishlistLimit) { setError(labels.limit); return; }
      const next = onDevice ? current.filter(item => item !== id) : [id, ...current];
      if (!storageWrite(keys.wishlist, JSON.stringify(next))) setError(labels.noStorage);
      return;
    }
    setBusy(true);
    try {
      if (saved) {
        await deleteWishlist(id);
        setRemote(false);
      } else {
        const products = await saveWishlist([id]);
        const didSave = products.some(product => product.id === id);
        setRemote(didSave);
        if (!didSave) setError(labels.unavailable);
      }
    } catch (problem) {
      setError(problem instanceof ApiError ? problem.message : labels.failed);
    } finally { setBusy(false); }
  }

  return <div className="space-y-2">
    <Button size="sm" variant="secondary" type="button" aria-pressed={saved}
      disabled={signedIn && remote === null} loading={busy} onClick={toggle}>
      <Heart size={17} fill={saved ? "currentColor" : "none"} aria-hidden />
      {saved ? labels.saved : labels.save}
    </Button>
    <Link href="/wishlist" className="ms-3 text-sm text-ice underline underline-offset-4">{labels.wishlist}</Link>
    {error && <p role="alert" className="text-sm text-rose">{error}</p>}
  </div>;
}

export function ExperienceLists({ initial, signedIn }: { initial: Product[]; signedIn: boolean }) {
  const rawWish = useLocal(keys.wishlist);
  const rawRecent = useLocal(keys.recent);
  const paused = !!useLocal(keys.recentPaused);
  const guestIds = useMemo(() => readWishlist(rawWish), [rawWish]);
  const recentIds = useMemo(() => readRecent(rawRecent).map(entry => entry.id), [rawRecent]);
  const [account, setAccount] = useState(initial);
  const [guest, setGuest] = useState<{ key: string; products: Product[] } | null>(null);
  const [recent, setRecent] = useState<{ key: string; products: Product[] } | null>(null);
  const [error, setError] = useState("");
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState(false);

  const loadFailure = useCallback(() => setError(labels.failed), []);
  useEffect(() => {
    if (signedIn || !guestIds.length) return;
    let active = true;
    hydrateProducts(guestIds).then(products => { if (active) setGuest({ key: rawWish, products }); })
      .catch(() => { if (active) loadFailure(); });
    return () => { active = false; };
  }, [guestIds, rawWish, signedIn, loadFailure]);

  useEffect(() => {
    if (!recentIds.length) return;
    let active = true;
    hydrateProducts(recentIds).then(products => { if (active) setRecent({ key: rawRecent, products }); })
      .catch(() => { if (active) loadFailure(); });
    return () => { active = false; };
  }, [recentIds, rawRecent, loadFailure]);

  async function accountAction(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    setFeedback("");
    try { await action(); }
    catch (problem) { setError(problem instanceof ApiError ? problem.message : labels.failed); }
    finally { setBusy(false); }
  }

  function remove(id: string) {
    if (!signedIn) {
      if (!storageWrite(keys.wishlist, JSON.stringify(guestIds.filter(key => key !== id)))) setError(labels.noStorage);
      return;
    }
    void accountAction(async () => {
      await deleteWishlist(id);
      setAccount(items => items.filter(item => item.id !== id));
    });
  }

  const localProducts = guest?.key === rawWish ? guest.products : [];
  const recentProducts = recent?.key === rawRecent ? recent.products : [];
  const wishLoading = !error && !signedIn && guestIds.length > 0 && guest?.key !== rawWish;
  const recentLoading = !error && recentIds.length > 0 && recent?.key !== rawRecent;
  const listed = signedIn ? account : localProducts;

  return <div className="space-y-8">
    <section aria-labelledby="wishlist-heading" aria-busy={busy || wishLoading}>
      <div className="mb-4 flex flex-wrap items-baseline gap-3">
        <h2 id="wishlist-heading" className="text-xl font-bold">{labels.wishlist}</h2>
        {!signedIn && <Link href="/login?next=/dashboard/experience" className="text-ice underline underline-offset-4">
          {english ? "Sign in" : "ورود"}
        </Link>}
      </div>
      {!signedIn && <p className="mb-4 text-sm text-ink-muted">{labels.guest}</p>}
      {signedIn && guestIds.length > 0 && <Button className="mb-4" size="sm" loading={busy} onClick={() => accountAction(async () => {
        setAccount(await saveWishlist(guestIds));
        if (!storageWrite(keys.wishlist, "")) setError(labels.noStorage);
        setFeedback(labels.added);
      })}>{labels.import}</Button>}
      {wishLoading ? <p role="status">{labels.loading}</p> : listed.length
        ? <ExperienceGrid products={listed} footer={product => <Button size="sm" variant="ghost"
          disabled={busy} onClick={() => remove(product.id)} aria-label={labels.remove + " " + product.name}>
          {labels.remove}
        </Button>} />
        : <p>{labels.empty}</p>}
    </section>
    <section aria-labelledby="recent-heading" aria-busy={recentLoading}>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <h2 id="recent-heading" className="text-xl font-bold">{labels.recent}</h2>
        <Button size="sm" variant="ghost" onClick={() => {
          if (!storageWrite(keys.recentPaused, paused ? "" : "1")) setError(labels.noStorage);
        }}>{paused ? labels.resume : labels.pause}</Button>
        {recentIds.length > 0 && <Button size="sm" variant="ghost" onClick={() => {
          if (!storageWrite(keys.recent, "")) setError(labels.noStorage);
        }}>{labels.clear}</Button>}
      </div>
      {recentLoading ? <p role="status">{labels.loading}</p> : recentProducts.length
        ? <ExperienceGrid products={recentProducts} />
        : <p>{labels.empty}</p>}
    </section>
    {error && <p role="alert" className="text-sm text-rose">{error}</p>}
    {feedback && <p role="status">{feedback}</p>}
  </div>;
}
