"use client";

import { ArrowDown, ArrowUp, GripVertical, ImagePlus } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { apiFetch } from "@/lib/api";
import { date, enabled, number, store } from "@/lib/store";
import {
  documentKeys, documentLabels, emptyContent, emptyItem, mediaPath, sectionLabels,
  type Appearance, type Content, type ContentItem, type ContentSection, type DocumentKey,
  type DocumentState, type Media, type MenuLink, type SectionKind,
} from "@/lib/storefront";
import { Dialog, Field, Loading, Pager } from "./MerchantUI";
import "./storefront-manager.css";

const pageUrl = (key: DocumentKey) => "/admin/storefront/pages/" + key;
const sectionCapabilities: Partial<Record<SectionKind, boolean>> = {
  blog: enabled("blog"), categories: store.commerce.categories, brands: store.commerce.brands,
  collection: store.commerce.collections,
};
const kinds = (Object.keys(sectionLabels) as SectionKind[]).filter(kind => sectionCapabilities[kind] !== false);
const groupKinds: SectionKind[] = ["slider", "services", "testimonials", "faq"];
const slugKinds: SectionKind[] = ["featured", "collection", "categories", "brands"];
const feedKinds: SectionKind[] = [...slugKinds, "new", "discounted", "best_sellers", "blog"];
const actionLabels: Record<string, string> = {
  draft: "پیش‌نویس", publish: "انتشار", schedule: "زمان‌بندی", restore: "بازگردانی", cancel: "لغو زمان‌بندی",
};
type SaveAction = keyof typeof actionLabels;
type ChooseMedia = (set: (value: string | null) => void) => void;

function MediaInput({ label, value, onChange, choose }: {
  label: string; value: string | null; onChange: (value: string | null) => void; choose: ChooseMedia;
}) {
  return <div className="sf-editor-media">
    {value && <img src={mediaPath(value, true)} alt="" width={100} height={72}/>}
    <button type="button" onClick={() => choose(onChange)}><ImagePlus size={16} aria-hidden/> {label}</button>
    {value && <button type="button" onClick={() => onChange(null)}>حذف تصویر</button>}
  </div>;
}

function MediaLibrary({ onSelect, onClose }: { onSelect: (id: string) => void; onClose: () => void }) {
  const [images, setImages] = useState<Media[]>([]);
  const [page, setPage] = useState(1);
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const request = new AbortController();
    apiFetch<Media[]>("/admin/storefront/media?offset=" + (page - 1) * 60, { signal: request.signal })
      .then(setImages).catch(error => { if (!request.signal.aborted) setError(error.message); });
    return () => request.abort();
  }, [page, refresh]);
  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setBusy(true);
    setError("");
    try {
      await apiFetch<Media>("/admin/storefront/media", { method: "POST", body: new FormData(form) });
      form.reset();
      setPage(1);
      setRefresh(value => value + 1);
    } catch (error) {
      setError((error as Error).message);
    } finally { setBusy(false); }
  }
  return <Dialog title="کتابخانهٔ تصاویر" onClose={onClose}>
    <form className="m-stack" onSubmit={upload}>
      <Field label="تصویر"><input name="file" type="file" accept="image/jpeg,image/png,image/webp,image/avif" required/></Field>
      <Field label="متن جایگزین"><input name="alt" maxLength={200} placeholder="خالی برای تصاویر تزئینی"/></Field>
      <button type="submit" disabled={busy}>بارگذاری تصویر</button>
    </form>
    {error && <p role="alert">{error}</p>}
    <div className="sf-editor-assets">
      {images.map(image => <button key={image.id} type="button" onClick={() => onSelect(image.id)}>
        <img src={mediaPath(image.id, true)} alt="" width={114} height={80} loading="lazy"/>
        {image.alt || "انتخاب تصویر"}
      </button>)}
    </div>
    <Pager page={page} more={images.length === 60} onChange={setPage}/>
  </Dialog>;
}

function LinkFields({ value, change }: { value: MenuLink; change: (value: MenuLink) => void }) {
  return <div className="m-grid">
    <Field label="عنوان پیوند"><input value={value.label} maxLength={80}
      onChange={event => change({ ...value, label: event.target.value })}/></Field>
    <Field label="مسیر پیوند"><input dir="ltr" value={value.href} maxLength={300} placeholder="/products"
      onChange={event => change({ ...value, href: event.target.value })}/></Field>
  </div>;
}

function MenuFields({ title, links, capacity, change }: {
  title: string; links: MenuLink[]; capacity: number; change: (links: MenuLink[]) => void;
}) {
  return <fieldset className="m-stack sf-editor-fields">
    <legend>{title}</legend>
    {links.map((link, index) => <div key={index} className="m-stack">
      <LinkFields value={link} change={item => change(links.map((row, i) => i === index ? item : row))}/>
      <button type="button" onClick={() => change(links.filter((_, i) => i !== index))}>حذف پیوند</button>
    </div>)}
    <button type="button" disabled={links.length >= capacity} onClick={() => change([...links, { label: "", href: "" }])}>
      افزودن پیوند
    </button>
  </fieldset>;
}

function AppearanceFields({ value, change }: { value: Appearance; change: (value: Appearance) => void }) {
  return <div className="m-stack">
    <div className="m-grid">
      <Field label="پوسته"><select value={value.theme ?? ""} onChange={event => change({ ...value, theme: event.target.value || null })}>
        <option value="">پوستهٔ پیش‌فرض فروشگاه</option>
        {store.theme !== "mehr" && <option value="mehr">مِهر</option>}
      </select></Field>
      <Field label="حالت رنگ"><select value={value.color_mode}
        onChange={event => change({ ...value, color_mode: event.target.value as Appearance["color_mode"] })}>
        <option value="light">روشن</option><option value="dark">تیره</option><option value="system">تنظیم دستگاه</option>
      </select></Field>
    </div>
    <Field label="اعلان بالای فروشگاه"><input maxLength={150} value={value.announcement}
      onChange={event => change({ ...value, announcement: event.target.value })}/></Field>
    <Field label="متن پایین صفحه"><textarea maxLength={500} value={value.footer_text}
      onChange={event => change({ ...value, footer_text: event.target.value })}/></Field>
    <MenuFields title="منوی بالای صفحه" links={value.header} capacity={12} change={header => change({ ...value, header })}/>
    <MenuFields title="پیوندهای پایین صفحه" links={value.footer} capacity={16} change={footer => change({ ...value, footer })}/>
    <label className="m-row"><input type="checkbox" checked={value.analytics}
      onChange={event => change({ ...value, analytics: event.target.checked })}/> آمار بازدید با رضایت مشتری</label>
  </div>;
}

function ItemFields({ item, change, choose, text = true, media = true, link = true }: {
  item: ContentItem; change: (item: ContentItem) => void; choose: ChooseMedia;
  text?: boolean; media?: boolean; link?: boolean;
}) {
  return <div className="m-stack">
    <Field label="عنوان بخش"><input value={item.title} maxLength={150}
      onChange={event => change({ ...item, title: event.target.value })}/></Field>
    {text && <Field label="متن بخش"><textarea value={item.text} maxLength={8000} rows={3}
      onChange={event => change({ ...item, text: event.target.value })}/></Field>}
    {media && <MediaInput label="انتخاب تصویر" value={item.media} onChange={media => change({ ...item, media })} choose={choose}/>}
    {link && <label className="m-row"><input type="checkbox" checked={!!item.link} onChange={event =>
      change({ ...item, link: event.target.checked ? { label: "", href: "" } : null })
    }/> افزودن دکمهٔ پیوند</label>}
    {link && item.link && <LinkFields value={item.link} change={link => change({ ...item, link })}/>}
  </div>;
}

function SectionFields({ section, change, choose }: {
  section: ContentSection; change: (section: ContentSection) => void; choose: ChooseMedia;
}) {
  const { kind } = section;
  const grouped = groupKinds.includes(kind);
  const feed = feedKinds.includes(kind);
  return <div className="m-stack">
    <ItemFields item={section} change={item => change({ ...section, ...item })} choose={choose}
      text={!feed && kind !== "slider"} media={!feed && !grouped && kind !== "rich_text"}
      link={!grouped && !["categories", "brands", "blog"].includes(kind)}/>
    {slugKinds.includes(kind) && <Field label={kind === "collection" ? "شناسهٔ مجموعه" : "شناسه‌ها با ویرگول"}>
      <input dir="ltr" defaultValue={section.slugs.join(", ")} maxLength={900}
        onChange={event => change({ ...section, slugs: [...new Set(event.target.value
          .split(/[,،]/).map(value => value.trim()).filter(Boolean))] })}/>
    </Field>}
    {feed && <Field label="تعداد موارد"><input type="number" min={1} max={12} value={section.limit}
      onChange={event => change({ ...section, limit: event.target.valueAsNumber || 1 })}/></Field>}
    {grouped && <>
      {section.items.map((item, index) => <fieldset className="m-stack sf-editor-fields" key={index}>
        <legend>مورد {number(index + 1)}</legend>
        <ItemFields item={item} choose={choose} media={["services", "slider"].includes(kind)}
          link={["services", "slider"].includes(kind)} change={updated =>
            change({ ...section, items: section.items.map((row, i) => index === i ? updated : row) })
          }/>
        <button type="button" onClick={() => change({ ...section, items: section.items.filter((_, i) => i !== index) })}>حذف مورد</button>
      </fieldset>)}
      <button type="button" disabled={section.items.length >= 12}
        onClick={() => change({ ...section, items: [...section.items, emptyItem()] })}>افزودن مورد</button>
    </>}
  </div>;
}

function AddressEditor() {
  const [kind, setKind] = useState("products");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    try {
      const body = Object.fromEntries(new FormData(event.currentTarget));
      const result = await apiFetch<{ slug: string }>("/admin/storefront/urls/" + kind, {
        method: "PUT", body: JSON.stringify(body),
      });
      setStatus("نشانی ثبت شد: /" + kind + "/" + result.slug);
    } catch (error) { setStatus((error as Error).message); }
    finally { setBusy(false); }
  }
  return <details className="m-card">
    <summary>تغییر نشانی صفحات کاتالوگ</summary>
    <form onSubmit={save} className="m-stack">
      <p>پس از تغییر، بازدیدکنندگان از نشانی قبلی به نشانی جدید هدایت می‌شوند.</p>
      <Field label="نوع صفحه"><select value={kind} onChange={event => setKind(event.target.value)}>
        <option value="products">محصول</option>
        {store.commerce.categories && <option value="categories">دسته‌بندی</option>}
        {store.commerce.brands && <option value="brands">برند</option>}
        {store.commerce.collections && <option value="collections">مجموعه</option>}
      </select></Field>
      <div className="m-grid">
        <Field label="شناسهٔ فعلی"><input name="current" required maxLength={80} dir="ltr"/></Field>
        <Field label="شناسهٔ جدید"><input name="slug" required maxLength={80} dir="ltr"/></Field>
      </div>
      <button type="submit" disabled={busy}>ثبت نشانی</button><p role="status">{status}</p>
    </form>
  </details>;
}

type Traffic = { day: string; area: string; views: number };
const areas: Record<string, string> = { home: "صفحهٔ اصلی", catalog: "کاتالوگ", product: "محصول", cart: "سبد خرید", content: "محتوا" };
function TrafficReport() {
  const [rows, setRows] = useState<Traffic[]>();
  const [error, setError] = useState("");
  return <details className="m-card" onToggle={event => {
    if (event.currentTarget.open) apiFetch<Traffic[]>("/admin/storefront/metrics").then(setRows)
      .catch(error => setError(error.message));
  }}>
    <summary>آمار بازدید ۳۰ روز گذشته</summary>
    {error && <p role="alert">{error}</p>}
    {rows?.length ? <table className="m-table">
      <thead><tr><th>روز</th><th>بخش</th><th>بازدید</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.day + row.area}><td>{new Intl.DateTimeFormat(store.locale, {
        dateStyle: "medium", timeZone: "UTC",
      }).format(new Date(row.day))}</td><td>{areas[row.area]}</td><td>{number(row.views)}</td></tr>)}</tbody>
    </table> : rows && <p>آماری ثبت نشده است.</p>}
  </details>;
}

export function StorefrontManager({ canEditUrls, canReport }: { canEditUrls: boolean; canReport: boolean }) {
  const [key, setKey] = useState<DocumentKey>("home");
  const [state, setState] = useState<DocumentState>();
  const [content, setContent] = useState<Content>(emptyContent);
  const [kind, setKind] = useState<SectionKind>("hero");
  const [media, setMedia] = useState<((id: string | null) => void)>();
  const [width, setWidth] = useState("100%");
  const [preview, setPreview] = useState(0);
  const [when, setWhen] = useState("");
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const drag = useRef("");

  useEffect(() => {
    const request = new AbortController();
    apiFetch<DocumentState>(pageUrl(key), { signal: request.signal }).then(result => {
      setState(result);
      setContent(result.content);
    }).catch(error => { if (!request.signal.aborted) setError(error.message); });
    return () => request.abort();
  }, [key]);

  const choose: ChooseMedia = setter => setMedia(() => setter);

  function switchPage(next: DocumentKey) {
    if (next === key || busy) return;
    if (state && JSON.stringify(content) !== JSON.stringify(state.content) &&
      !window.confirm("تغییرهای ذخیره‌نشده کنار گذاشته شوند؟")) return;
    setState(undefined);
    setError("");
    setStatus("");
    setPreview(0);
    setKey(next);
  }

  async function save(action: SaveAction, revision?: number, openPreview = false) {
    if (!state || busy) return;
    if (action === "schedule" && !when) {
      setError("زمان انتشار را انتخاب کنید.");
      return;
    }
    setError("");
    setStatus("");
    setBusy(true);
    try {
      const updated = await apiFetch<DocumentState>(pageUrl(key), {
        method: "PUT", body: JSON.stringify({
          action, version: state.version, content: action === "restore" || action === "cancel" ? null : content, revision,
          publish_at: action === "schedule" ? new Date(when).toISOString() : undefined,
        }),
      });
      setState(updated);
      setContent(updated.content);
      setStatus(action === "restore" ? "نسخهٔ انتخاب‌شده به پیش‌نویس جدید بازگردانده شد." : "نسخه ذخیره شد.");
      if (openPreview || preview) setPreview(updated.version);
    } catch (error) { setError((error as Error).message); }
    finally { setBusy(false); }
  }

  function reorder(from: number, to: number) {
    if (from === to || from < 0 || to < 0 || to >= content.sections.length) return;
    const sections = [...content.sections];
    sections.splice(to, 0, sections.splice(from, 1)[0]);
    setContent({ ...content, sections });
    setStatus("ترتیب بخش‌ها تغییر کرد.");
  }

  const changeSection = (section: ContentSection) => setContent(current =>
    ({ ...current, sections: current.sections.map(item => item.id === section.id ? section : item) }));

  return <div className="m-stack">
    <div className="m-card m-stack">
      <Field label="سند فروشگاه"><select value={key} disabled={busy} onChange={event => switchPage(event.target.value as DocumentKey)}>
        {documentKeys.map(value => <option key={value} value={value}>{documentLabels[value]}</option>)}
      </select></Field>
      {error && <p role="alert">{error}</p>}
      {!state ? !error && <Loading/> : <>
        <div className="m-row">
          <span>نسخهٔ ویرایش {number(state.version)}</span>
          <span>{state.published ? "نسخهٔ منتشرشده " + number(state.published) : "بدون انتشار"}</span>
          {state.publish_at && <span>انتشار بعدی {date(state.publish_at)}</span>}
        </div>
        {key === "appearance" ? <AppearanceFields value={content.appearance}
          change={appearance => setContent({ ...content, appearance })}/> : <>
          <Field label="عنوان صفحه"><input value={content.title} maxLength={150}
            onChange={event => setContent({ ...content, title: event.target.value })}/></Field>
          <Field label="متن صفحه به قالب Markdown"><textarea value={content.body} maxLength={8000} rows={4}
            onChange={event => setContent({ ...content, body: event.target.value })}/></Field>
          <details className="sf-editor-fields">
            <summary>عنوان و تصویر نتیجهٔ جستجو</summary>
            <div className="m-stack">
              <Field label="عنوان سئو"><input value={content.seo.title} maxLength={150}
                onChange={event => setContent({ ...content, seo: { ...content.seo, title: event.target.value } })}/></Field>
              <Field label="توضیحات سئو"><textarea value={content.seo.description} maxLength={320} rows={2}
                onChange={event => setContent({ ...content, seo: { ...content.seo, description: event.target.value } })}/></Field>
              <MediaInput label="تصویر اشتراک‌گذاری" value={content.seo.image} choose={choose}
                onChange={image => setContent(current => ({ ...current, seo: { ...current.seo, image } }))}/>
              <label className="m-row"><input type="checkbox" checked={content.seo.index}
                onChange={event => setContent({ ...content, seo: { ...content.seo, index: event.target.checked } })}/>
                نمایش در موتورهای جستجو</label>
            </div>
          </details>
          <ol className="m-stack sf-editor-sections" aria-label="بخش‌های صفحه">
            {content.sections.map((section, index) => <li className="sf-editor-fields" key={section.id}
              onDragOver={event => event.preventDefault()} onDrop={event => {
                event.preventDefault();
                reorder(content.sections.findIndex(item => item.id === drag.current), index);
                drag.current = "";
              }}>
              <div className="m-between sf-editor-order">
                <span draggable onDragStart={event => {
                  drag.current = section.id;
                  event.dataTransfer.setData("text/plain", section.id);
                }} onDragEnd={() => { drag.current = ""; }} title="کشیدن برای جابه‌جایی">
                  <GripVertical size={18} aria-hidden/>
                </span>
                <strong>{section.title || sectionLabels[section.kind]}</strong>
                <div className="m-row">
                  <button type="button" className="m-icon" aria-label="جابه‌جایی به بالا" disabled={index === 0}
                    onClick={() => reorder(index, index - 1)}><ArrowUp size={17} aria-hidden/></button>
                  <button type="button" className="m-icon" aria-label="جابه‌جایی به پایین" disabled={index === content.sections.length - 1}
                    onClick={() => reorder(index, index + 1)}><ArrowDown size={17} aria-hidden/></button>
                  <label className="m-row"><input type="checkbox" checked={section.visible}
                    onChange={event => changeSection({ ...section, visible: event.target.checked })}/> نمایش</label>
                </div>
              </div>
              <details>
                <summary>تنظیمات بخش</summary>
                <SectionFields key={state.version} section={section} change={changeSection} choose={choose}/>
                <button type="button" onClick={() => setContent({ ...content, sections: content.sections.filter(item => item.id !== section.id) })}>
                  حذف بخش
                </button>
              </details>
            </li>)}
          </ol>
          <div className="m-row">
            <Field label="نوع بخش"><select value={kind} onChange={event => setKind(event.target.value as SectionKind)}>
              {kinds.map(item => <option key={item} value={item}>{sectionLabels[item]}</option>)}
            </select></Field>
            <button type="button" disabled={content.sections.length >= 24} onClick={() => setContent({
              ...content, sections: [...content.sections, {
                ...emptyItem(), kind, id: crypto.randomUUID(), visible: true, slugs: [], limit: 4,
                items: groupKinds.includes(kind) ? [emptyItem()] : [],
              }],
            })}>افزودن بخش</button>
          </div>
        </>}
        <div className="m-row">
          <button type="button" disabled={busy} onClick={() => void save("draft")}>ذخیرهٔ پیش‌نویس</button>
          <button type="button" disabled={busy} onClick={() => void save("draft", undefined, true)}>ذخیره و پیش‌نمایش</button>
          <button type="button" className="m-primary" disabled={busy} onClick={() => void save("publish")}>انتشار اکنون</button>
        </div>
        <div className="m-row">
          <Field label="زمان انتشار به وقت دستگاه"><input type="datetime-local" value={when} dir="ltr"
            onChange={event => setWhen(event.target.value)}/></Field>
          <button type="button" disabled={busy} onClick={() => void save("schedule")}>زمان‌بندی انتشار</button>
          {state.scheduled && <button type="button" disabled={busy} onClick={() => void save("cancel")}>لغو زمان‌بندی</button>}
        </div>
        <p role="status">{status}</p>
      </>}
    </div>
    {!!preview && <section className="m-card m-stack" aria-label="پیش‌نمایش">
      <div className="m-row">
        <Field label="اندازهٔ پیش‌نمایش"><select value={width} onChange={event => setWidth(event.target.value)}>
          <option value="100%">عرض فعلی</option><option value="1280px">رایانه</option><option value="768px">تبلت</option>
          <option value="375px">موبایل</option>
        </select></Field>
        <button type="button" onClick={() => setPreview(0)}>بستن پیش‌نمایش</button>
      </div>
      <div className="sf-editor-preview">
        <iframe title="پیش‌نمایش پیش‌نویس" src={"/storefront-preview/" + key + "?revision=" + preview}
          sandbox="allow-same-origin allow-scripts" style={{ width }} referrerPolicy="no-referrer"/>
      </div>
    </section>}
    {!!state?.history.length && <details className="m-card">
      <summary>تاریخچهٔ نسخه‌ها</summary>
      <div className="m-stack">
        {state.history.map(row => <div className="m-between" key={row.version}>
          <span>{number(row.version)} · {actionLabels[row.action]} · {date(row.created_at)}</span>
          <button type="button" disabled={busy} onClick={() => void save("restore", row.version)}>بازگردانی به پیش‌نویس</button>
        </div>)}
      </div>
    </details>}
    {canEditUrls && <AddressEditor/>}
    {canReport && <TrafficReport/>}
    {media && <MediaLibrary onSelect={id => { media(id); setMedia(undefined); }} onClose={() => setMedia(undefined)}/>}
  </div>;
}
