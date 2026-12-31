/**
 * Validate payment redirect URLs against safe same-origin paths or HTTPS gateway allowlist.
 */
export function safePaymentUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  const trimmed = url.trim();
  if (!trimmed) return null;
  for (let i = 0; i < trimmed.length; i++) {
    const code = trimmed.charCodeAt(i);
    if (code <= 0x1f || code === 0x7f || code === 0x5c) return null;
  }
  if (trimmed.startsWith("/") && !trimmed.startsWith("//")) return trimmed;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === "https:" && /(^|\.)zarinpal\.com$/i.test(parsed.hostname)) {
      return trimmed;
    }
    if (typeof window !== "undefined") {
      if (parsed.origin === window.location.origin) return trimmed;
      const isLocalBrowser = ["127.0.0.1", "localhost"].includes(window.location.hostname);
      const isLocalMock =
        parsed.protocol === "http:" &&
        ["127.0.0.1", "localhost"].includes(parsed.hostname) &&
        parsed.pathname.startsWith("/api/payments/mock/");
      if (isLocalBrowser && isLocalMock) return trimmed;
    }
  } catch {
    return null;
  }
  return null;
}
