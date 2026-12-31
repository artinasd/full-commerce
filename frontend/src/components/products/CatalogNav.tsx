"use client";

import { LayoutGrid, X } from "lucide-react";
import { useRef, type ReactNode } from "react";
import { landingHref, sectionNames, type Landing, type Section } from "@/lib/catalog";
import type { Category, Navigation, Named } from "@/lib/commerce";
import { english } from "@/lib/store";

export function Drawer({ title, trigger, children, className }: {
  title:string; trigger:ReactNode; children:ReactNode; className?:string;
}) {
  const panel = useRef<HTMLDialogElement>(null);
  return <>
    <button className={"catalog-button " + (className ?? "")} type="button" aria-haspopup="dialog"
      onClick={() => panel.current?.showModal()}>{trigger}</button>
    <dialog className="catalog-panel" aria-label={title} ref={panel}
      onClick={event => {
        if (event.target === panel.current || (event.target as Element).closest("a")) panel.current?.close();
      }}>
      <div>
        <div className="catalog-panel-title">
          <strong>{title}</strong>
          <button type="button" className="catalog-button" aria-label={english ? "Close" : "بستن"}
            onClick={() => panel.current?.close()}><X size={20} aria-hidden/></button>
        </div>
        {children}
      </div>
    </dialog>
  </>;
}

function Entry({ item, section }: { item:Named; section:Section }) {
  return <a href={landingHref(section, item)}>
    {item.icon && <img src={item.icon} alt="" width={24} height={24} loading="lazy"/>}
    {item.name}
  </a>;
}

function Branch({ categories, parent }: { categories:Category[]; parent:string|null }) {
  const children = categories.filter(c => c.parent_id === parent);
  if (!children.length) return null;
  return <ul>
    {children.map(item => <li key={item.id}>
      <Entry item={item} section="categories"/>
      <Branch categories={categories} parent={item.id}/>
    </li>)}
  </ul>;
}

export function CatalogNav({ nav, landing }: { nav:Navigation; landing?:Landing }) {
  if (!nav.categories.length && !nav.brands.length && !nav.collections.length) return null;
  const parent = landing?.section === "categories" ? landing.entry.id : null;
  const shortcuts = nav.categories.filter(c => c.parent_id === parent).slice(0,6);
  const title = english ? "Browse catalog" : "مرور محصولات";
  return <nav className="catalog-menu" aria-label={title}>
    <Drawer title={title} trigger={<><LayoutGrid aria-hidden size={18}/>{english ? "Browse" : "فهرست محصولات"}</>}>
      <div className="catalog-tree">
        {nav.categories.length > 0 && <><strong>{sectionNames.categories}</strong>
          <Branch categories={nav.categories} parent={null}/></>}
        {(["collections","brands"] as const).map(section => nav[section].length > 0 && <div key={section}>
          <strong>{sectionNames[section]}</strong>
          {nav[section].map(item => <Entry key={item.id} item={item} section={section}/>)}
        </div>)}
      </div>
    </Drawer>
    {shortcuts.map(item => <Entry key={item.id} item={item} section="categories"/>)}
    {nav.collections.slice(0,3).map(item => <Entry key={item.id} item={item} section="collections"/>)}
  </nav>;
}
