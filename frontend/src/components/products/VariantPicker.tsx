"use client";

import { t } from "@/lib/messages";
import { english, number } from "@/lib/store";
import type { Plan } from "@/lib/types";
import "./catalog.css";

export function setPlanUrl(id:string) {
  const url = new URL(window.location.href);
  url.searchParams.set("plan",id);
  window.history.replaceState(null,"",url);
}

const axesOf = (plan:Plan) => JSON.stringify(Object.keys(plan.options).sort());

export function VariantPicker({ choices, selected, choose, busy = false }: {
  choices:Plan[]; selected:Plan; choose:(id:string)=>void; busy?:boolean;
}) {
  const axes = Object.keys(selected.options);
  const families = new Map<string,Plan[]>();
  for (const plan of choices) {
    const key = Object.keys(plan.options).length ? axesOf(plan) : plan.id;
    if (!families.has(key)) families.set(key,[]);
    families.get(key)!.push(plan);
  }
  const family = families.get(axesOf(selected)) || [selected];
  const options = [...families.values()].map(group => group[0]);
  return <div className="variant-matrix">
    {options.length > 1 && <label>{t("variant")}
      <select value={axes.length ? family[0].id : selected.id} disabled={busy}
        onChange={event => choose(event.target.value)}>
        {options.map(plan => <option key={plan.id} value={plan.id}>
          {Object.keys(plan.options).join(" / ") || plan.name}
        </option>)}
      </select>
    </label>}
    {axes.map(axis => <fieldset key={axis} className="variant-list" disabled={busy}>
      <legend>{axis}</legend>
      {[...new Set(family.map(plan => plan.options[axis]))].map(value => {
        const plans = family.filter(plan => plan.options[axis] === value);
        const matches = (plan:Plan) => axes.filter(key => key !== axis && plan.options[key] === selected.options[key]).length;
        const closest = plans.sort((a,b) => matches(b) - matches(a));
        const active = selected.options[axis] === value;
        // An existing sold-out combination remains selectable for restock alerts.
        // Only switch another axis when this exact combination does not exist.
        const target = active ? selected : matches(closest[0]) === axes.length-1
          ? closest[0] : closest.find(plan => plan.stock > 0) || closest[0];
        const changed = axes.filter(key => key !== axis && target.options[key] !== selected.options[key]);
        const color = plans.find(plan => plan.swatches[axis])?.swatches[axis];
        return <button key={value} type="button" aria-pressed={active} data-available={!!target.stock}
          onClick={() => choose(target.id)}>
          {color && <span className="variant-swatch" aria-hidden style={{backgroundColor:color}}/>}
          <bdi>{value}</bdi>
          {!target.stock && <small>{t("soldOut")}</small>}
          {changed.length > 0 && <small>({changed.map(key => key + " " + target.options[key]).join("، ")})</small>}
        </button>;
      })}
    </fieldset>)}
    <p aria-live="polite">
      <bdi>{selected.name}</bdi> · {selected.unlimited ? t("download") :
        selected.stock ? number(selected.stock) + " " + t("stock") : t("soldOut")}
    </p>
    <dl>
      {selected.sku && <div><dt>{english ? "SKU" : "شناسه کالا"}</dt><dd><bdi>{selected.sku}</bdi></dd></div>}
      {selected.weight_g != null && <div><dt>{english ? "Weight" : "وزن"}</dt>
        <dd>{number(selected.weight_g)} {english ? "g" : "گرم"}</dd></div>}
      {selected.dimensions_mm.length > 0 && <div><dt>{english ? "Dimensions" : "ابعاد"}</dt>
        <dd><bdi dir="ltr">{selected.dimensions_mm.map(number).join(" × ")}</bdi> {english ? "mm" : "میلی‌متر"}</dd></div>}
    </dl>
  </div>;
}
