"use client";

import { useRef } from "react";
import { ApiError } from "./api";

// Retain the same key across ambiguous network failures, including a page reload in this tab.
export function useCheckout() {
  const keys = useRef(new Map<string, string>());
  return async function submit<T>(intent: unknown[], send: (key: string) => Promise<T>): Promise<T> {
    const name = "checkout:" + JSON.stringify(intent);
    let key = keys.current.get(name);
    try {
      key ??= sessionStorage.getItem(name) ?? undefined;
    } catch { /* storage disabled */ }
    key ??= crypto.randomUUID();
    keys.current.set(name, key);
    try { sessionStorage.setItem(name, key); } catch { /* storage disabled */ }
    function clear() {
      keys.current.delete(name);
      try { sessionStorage.removeItem(name); } catch { /* storage disabled */ }
    }
    try {
      const result = await send(key);
      clear();
      return result;
    } catch (error) {
      if (error instanceof ApiError && error.status < 500 && error.status !== 408) clear();
      throw error;
    }
  };
}
