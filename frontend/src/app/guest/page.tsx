"use client";

import { useEffect, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import { t } from "@/lib/messages";

export default function GuestOrder() {
  const [failed, setFailed] = useState(false);
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const [id, token] = window.location.hash.slice(1).split(".");
    window.history.replaceState(null, "", "/guest");
    apiFetch("/guest", { method: "POST", body: JSON.stringify({ id, token }) })
      .then(() => window.location.replace("/orders/" + id))
      .catch(() => setFailed(true));
  }, []);
  return <p role="status">{failed ? t("linkExpired") : "…"}</p>;
}
