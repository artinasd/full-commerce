"use client";

import { useState } from "react";
import { attributeText, dimensions, sectionNames, type Landing, type Results } from "@/lib/catalog";
import type { Navigation } from "@/lib/commerce";
import { t } from "@/lib/messages";
import { english, money, number, store } from "@/lib/store";

export const filterLabel = english ? "Filters" : "فیلترها";
const deals = english ? "Discounted" : "تخفیف‌دار";
const from = english ? "From" : "از";
const to = english ? "To" : "تا";
const cryptoStore = store.currency === "USDT";
const scale = cryptoStore ? 2 : store.currency === "TOMAN" ? 1 : 0;
const currency = store.currency === "TOMAN" ? (english ? "toman" : "تومان") : store.currency;
type Change = (values:Record<string,string>, multi?:boolean) => void;

function major(value:string|null) {
  if (!value || scale === 0) return value ?? "";
  const digits = value.padStart(scale + 1, "0");
  return digits.slice(0, -scale) + "." + digits.slice(-scale);
}

function minor(value:string) {
  const clean = value.trim().replace(/[۰-۹٠-٩]/g, digit => String(digit.charCodeAt(0) & 15))
    .replace(/[,٬]/g,"").replace("٫",".");
  if (!clean) return "";
  const [whole, fraction = ""] = clean.split(".");
  if (!/^\d+(\.\d+)?$/.test(clean) || fraction.length > scale) return null;
  const amount = Number(whole + fraction.padEnd(scale,"0"));
  return Number.isSafeInteger(amount) ? String(amount) : null;
}

function Prices({ params, change }: {params:URLSearchParams; change:Change}) {
  const [error,setError] = useState(false);
  return <form className="catalog-prices" onSubmit={event => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const min_price = minor(String(data.get("min")));
    const max_price = minor(String(data.get("max")));
    if (min_price === null || max_price === null || (max_price && Number(min_price) > Number(max_price))) {
      setError(true);
      return;
    }
    setError(false);
    change({ min_price, max_price });
  }}>
    <fieldset>
      <legend>{t("price")} ({currency})</legend>
      <div>
        <label>{from}<input name="min" dir="ltr" inputMode="decimal" defaultValue={major(params.get("min_price"))}/></label>
        <label>{to}<input name="max" dir="ltr" inputMode="decimal" defaultValue={major(params.get("max_price"))}/></label>
      </div>
    </fieldset>
    {error && <p role="alert">{english ? "Enter a valid range." : "بازهٔ قیمت را بررسی کنید."}</p>}
    <button className="catalog-button" type="submit">{english ? "Apply price" : "اعمال قیمت"}</button>
  </form>;
}

export function chipLabel(key:string, value:string, nav:Navigation) {
  if (key === "available") return t("inStock");
  if (key === "discount") return deals;
  if (key === "min_price" || key === "max_price") return (key === "min_price" ? from : to) + " " + money(Number(value),cryptoStore);
  for (const section of ["categories","brands","collections"] as const) {
    if (dimensions[section] === key) return nav[section].find(item => item.slug === value)?.name || value;
  }
  if (key === "attr" || key === "option") {
    const index = value.indexOf(":");
    const name = value.slice(0,index), option = value.slice(index+1);
    const attribute = key === "attr" && nav.attributes.find(a => a.slug === name);
    return attribute ? attribute.name + " · " + attributeText(attribute, option) : name + " · " + option;
  }
  return value;
}

function Facet({ name, choices, selected, onChange }: {
  name:string; choices:{ label:string; value:string; count?:number }[];
  selected:string[]; onChange:(value:string)=>void;
}) {
  if (!choices.length) return null;
  return <details open={choices.some(item => selected.includes(item.value)) || choices.length < 8}>
    <summary>{name}</summary>
    <div>
      {choices.map(({ label, value, count }) => <label key={value}>
        <input type="checkbox" checked={selected.includes(value)} onChange={()=>onChange(value)}/>
        <bdi>{label}</bdi>{count !== undefined && <span>{number(count)}</span>}
      </label>)}
    </div>
  </details>;
}

export function CatalogFilters({ nav, facets, params, change, landing }: {
  nav:Navigation; facets:Results["facets"]; params:URLSearchParams; change:Change; landing?:Landing;
}) {
  return <div className="catalog-filters">
    {(["available","discount"] as const).map(key => <label key={key}>
      <input type="checkbox" checked={params.get(key) === "true"}
        onChange={event => change({[key]:event.target.checked ? "true" : ""})}/>
      {key === "available" ? t("inStock") : deals}
      <span>{number(facets[key])}</span>
    </label>)}
    <Prices params={params} key={params.get("min_price")+"-"+params.get("max_price")} change={change}/>
    {(["categories","brands","collections"] as const).map(section => {
      if (landing?.section === section) return null;
      const key = dimensions[section];
      return <Facet key={section} name={sectionNames[section]}
        choices={nav[section].map(item => ({ label:item.name, value:item.slug,
          count:section === "collections" ? undefined : facets[section][item.slug] ?? 0 }))}
        selected={params.getAll(key)} onChange={value => change({[key]:params.get(key) === value ? "" : value})}/>;
    })}
    {Object.entries(facets.options).map(([axis, values]) =>
      <Facet key={axis} name={axis}
        choices={Object.entries(values).map(([value,count]) => ({label:value,value:axis+":"+value,count}))}
        selected={params.getAll("option")} onChange={value => change({option:value},true)}/>)}
    {nav.attributes.filter(attr => attr.filterable && Object.hasOwn(facets.attributes,attr.slug)).map(attr =>
      <Facet key={attr.id} name={attr.name}
        choices={Object.entries(facets.attributes[attr.slug]).map(([value,count]) => ({
          label:attributeText(attr,value), value:attr.slug+":"+value, count,
        }))}
        selected={params.getAll("attr")} onChange={value => change({attr:value},true)}/>)}
  </div>;
}
