"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

export function ShopBoundary({children,frame}:{children:ReactNode;frame:ReactNode}) {
  const path = usePathname();
  return path === "/admin" || path.startsWith("/storefront-preview/") ? children : frame;
}

export function HideOnAuth({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  if (["/admin", "/login", "/reset-password", "/verify-email"].includes(pathname)) return null;
  return <>{children}</>;
}
