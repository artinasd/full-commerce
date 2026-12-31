import type { Navigation } from "@/lib/commerce";
import type { Product } from "@/lib/types";
import { attributeText, compareHref, compareLabel, landingHref } from "@/lib/catalog";
import { english, store } from "@/lib/store";
import "./catalog.css";

export function DetailLinks({ product, nav }: { product:Product; nav:Navigation }) {
  const brand = nav.brands.find(entry => entry.id === product.brand_id);
  const categories = nav.categories.filter(entry => product.category_ids.includes(entry.id));
  if (!brand && !categories.length && !store.commerce.comparison) return null;
  return <div className="catalog-related">
    {brand && <a href={landingHref("brands",brand)}>{brand.name}</a>}
    {categories.map(entry => <a key={entry.id} href={landingHref("categories",entry)}>{entry.name}</a>)}
    {store.commerce.comparison && <a href={compareHref([product.slug])}>{compareLabel}</a>}
  </div>;
}

export function Specs({products, comparison=false}:{products:Product[]; comparison?:boolean}) {
  const attributes = new Map(products.flatMap(product => product.specifications
    .filter(spec => !comparison || spec.attribute.comparable)
    .map(spec => [spec.attribute.id,spec.attribute] as const)));
  const ordered = [...attributes.values()].sort((a,b) => a.sort_order - b.sort_order);
  const groups = [...new Set(ordered.map(attr => attr.group))];
  if (!groups.length) return null;
  return <section className="catalog-specs">
    <h2>{english ? "Specifications" : "مشخصات محصول"}</h2>
    {groups.map(group => <table key={group}>
      {group && <caption>{group}</caption>}
      {comparison && <thead><tr><th scope="col">{english ? "Attribute" : "ویژگی"}</th>
        {products.map(item => <th scope="col" key={item.id}>{item.name}</th>)}</tr></thead>}
      <tbody>
        {ordered.filter(attr => attr.group === group).map(attr =>
          <tr key={attr.id}><th scope="row">{attr.name}</th>
            {products.map(item => {
              const values = item.specifications.find(spec => spec.attribute.id === attr.id)?.values;
              return <td key={item.id} data-name={item.name}><bdi>{values?.map(value => attributeText(attr,value)).join(english ? ", " : "، ") || "—"}</bdi></td>;
            })}
          </tr>)}
      </tbody>
    </table>)}
  </section>;
}
