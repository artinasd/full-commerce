"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { ArrowDown, ArrowUp, Trash2 } from "lucide-react";
import { apiFetch, ApiError } from "@/lib/api";
import { t } from "@/lib/messages";
import { number, photoUrl } from "@/lib/store";
import type { Product, ProductPhoto } from "@/lib/types";

type Draft = { key: string; id?: string; alt: string; src: string; file?: File };

function existing(photo: ProductPhoto): Draft {
  return { ...photo, key: photo.id, src: photoUrl(photo.id, true) };
}

function preview(file: File): Promise<Draft> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = reject;
    reader.onload = () => resolve({
      file, alt: "", key: crypto.randomUUID(), src: String(reader.result),
    });
    reader.readAsDataURL(file);
  });
}

export function PhotoEditor({ product }: { product: Product }) {
  const router = useRouter();
  const [photos, setPhotos] = useState(() => product.photos.map(existing));
  const [revision, setRevision] = useState(product.photo_revision);
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);

  function change(next: Draft[]) {
    setPhotos(next);
    setDirty(true);
    setSaved(false);
    setError("");
  }

  function move(from: number, to: number) {
    const next = [...photos];
    next.splice(to, 0, ...next.splice(from, 1));
    change(next);
  }

  async function add(files: File[]) {
    if (!files.length) return;
    setSaved(false);
    const total = [...photos.map(p => p.file), ...files].reduce((size, f) => size + (f?.size || 0), 0);
    if (files.length + photos.length > 10 || total > 9 * 1024 ** 2 ||
        files.some(f => !f.size || f.size > 8 * 1024 ** 2 || !["image/jpeg","image/png","image/webp","image/avif"].includes(f.type))) {
      setError(t("photoLimits"));
      return;
    }
    setBusy(true);
    try {
      change([...photos, ...await Promise.all(files.map(preview))]);
    } catch {
      setError(t("photoInvalid"));
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    setBusy(true);
    setError("");
    const body = new FormData();
    body.set("gallery", JSON.stringify({ revision, photos: photos.map(({ id, alt }) => ({ id, alt })) }));
    for (const photo of photos) {
      if (photo.file) body.append("files", photo.file);
    }
    try {
      const result = await apiFetch<ProductPhoto[]>("/admin/products/" + product.id + "/photos", { method: "PUT", body });
      setPhotos(result.map(existing));
      setRevision(revision + 1);
      setDirty(false);
      setSaved(true);
      router.refresh();
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      setError(status === 409 ? t("photoConflict") : status === 422 ? t("photoInvalid") :
        status === 413 ? t("photoLimits") : t("error"));
    } finally {
      setBusy(false);
    }
  }

  return <fieldset className="photo-editor stack" disabled={busy}>
    <legend>{t("photos")} · {number(photos.length)}</legend>
    {photos.map((photo, i) => <div className="photo-entry" key={photo.key}
      draggable={!busy} onDragStart={e=>e.dataTransfer.setData("application/x-catalog-photo",photo.key)}
      onDragOver={e=>e.preventDefault()} onDrop={e=>{
        e.preventDefault();
        const key=e.dataTransfer.getData("application/x-catalog-photo");
        const from=photos.findIndex(v=>v.key===key);
        if(!busy&&from>=0&&from!==i)move(from,i);
      }}>
      <img loading="lazy" src={photo.src} alt={photo.alt || product.name}/>
      <div>
        {i === 0 ? <strong>{t("cover")}</strong> :
          <button type="button" className="plain" onClick={() => move(i, 0)}>{t("setCover")}</button>}
        <div className="photo-controls">
          <button type="button" disabled={!i} aria-label={t("moveUp")} onClick={() => move(i, i-1)}><ArrowUp size={18}/></button>
          <button type="button" disabled={i === photos.length-1} aria-label={t("moveDown")} onClick={() => move(i, i+1)}><ArrowDown size={18}/></button>
          <button type="button" aria-label={t("remove")} onClick={() => change(photos.filter(p => p !== photo))}><Trash2 size={18}/></button>
        </div>
      </div>
      <label>{t("altText")}
        <input value={photo.alt} maxLength={180} onChange={event => change(photos.map(p =>
          p === photo ? { ...p, alt: event.target.value } : p))}/>
      </label>
    </div>)}
    <label>{t("addPhotos")}
      <input type="file" multiple accept="image/jpeg,image/png,image/webp,image/avif" disabled={photos.length >= 10}
        onChange={event => {
          void add(Array.from(event.target.files || []));
          event.target.value = "";
        }}/>
    </label>
    <small>{t("photoLimits")}</small>
    <button type="button" disabled={!dirty} onClick={save}>{busy ? "…" : t("savePhotos")}</button>
    {error && <p role="alert">{error}</p>}
    {saved && <p role="status">{t("photosSaved")}</p>}
  </fieldset>;
}
