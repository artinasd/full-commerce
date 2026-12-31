"use client";

import { Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import { compareHref, productHref } from "@/lib/catalog";
import { t } from "@/lib/messages";
import { english } from "@/lib/store";

type Suggestion = { slug:string; name:string };

export function ProductSearchAdd({selected}:{selected:string[]}) {
  const router = useRouter();
  return <ProductSearch exclude={selected} choose={slug => router.push(compareHref([...selected,slug]))}/>;
}

export function ProductSearch({ query = "", onSearch, choose, exclude = [] }: {
  query?:string; onSearch?:(value:string)=>void; choose?:(slug:string)=>void; exclude?:string[];
}) {
  const [text, setText] = useState(query);
  const [open, show] = useState(false);
  const [options, setOptions] = useState<Suggestion[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const submitted = useRef(query);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  function change(next:string) {
    setText(next);
    show(true);
    setOptions([]);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      submitted.current = next.trim();
      onSearch?.(submitted.current);
    }, 350);
  }
  useEffect(() => {
    if (input.current && input.current.value !== query) change(input.current.value);
    return () => { if (timer.current) clearTimeout(timer.current); };
  }, []);
  useEffect(() => {
    if (query !== submitted.current && document.activeElement !== input.current) {
      submitted.current = query;
      setText(query);
    }
  }, [query]);
  useEffect(() => {
    const term = text.trim();
    if (!term || !open) return;
    const controller = new AbortController();
    const timeout = setTimeout(() => {
      apiFetch<Suggestion[]>("/catalog/suggest?q=" + encodeURIComponent(term), { signal:controller.signal })
        .then(items => { if (!controller.signal.aborted) setOptions(items.filter(item => !exclude.includes(item.slug))); })
        .catch(() => { if (!controller.signal.aborted) setOptions([]); });
    }, 180);
    return () => { clearTimeout(timeout); controller.abort(); };
  }, [open, text, exclude.join(",")]);
  return <div className="catalog-search"
    onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) show(false); }}
    onKeyDown={event => {
      if (event.key === "Escape" && open) { event.preventDefault(); show(false); input.current?.focus(); }
      if (["ArrowDown","ArrowUp"].includes(event.key)) {
        const targets = [...event.currentTarget.querySelectorAll<HTMLElement>("input,a,button")];
        if (targets.length > 1) {
          event.preventDefault();
          const i = targets.indexOf(document.activeElement as HTMLElement);
          targets[(i + (event.key === "ArrowDown" ? 1 : -1) + targets.length) % targets.length].focus();
        }
      }
    }}>
    <Search aria-hidden size={20}/>
    <input type="search" ref={input} id="search" aria-label={t("shopSearch")} placeholder={t("shopSearch")}
      maxLength={120} value={text} autoComplete="off" onChange={event => change(event.currentTarget.value)}
      onFocus={() => show(true)} onKeyDown={event => {
        if (event.key === "Enter" && onSearch) {
          if (timer.current) clearTimeout(timer.current);
          show(false);
          submitted.current = text.trim();
          onSearch(submitted.current);
        }
      }}/>
    {open && text.trim() && options.length > 0 &&
      <div className="catalog-suggest" aria-label={english ? "Suggestions" : "پیشنهادها"}>
        {options.map(item => choose
          ? <button type="button" key={item.slug} onClick={() => { show(false); setText(""); choose(item.slug); }}>{item.name}</button>
          : <a key={item.slug} href={productHref(item.slug)}>{item.name}</a>)}
      </div>}
  </div>;
}
