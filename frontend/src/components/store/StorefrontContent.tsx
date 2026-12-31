import Image from "next/image";

import { Markdown } from "@/components/blog/Markdown";
import { ProductTile } from "./ProductMedia";
import { ContentSlider } from "./ContentSlider";
import { serverFetch } from "@/lib/api";
import { landingHref } from "@/lib/catalog";
import { store } from "@/lib/store";
import { mediaPath, sectionLabels, type Content, type ContentItem, type ContentSection } from "@/lib/storefront";
import type { Named, Navigation } from "@/lib/commerce";
import type { PostList, Product } from "@/lib/types";

type Props = { content: Content };
type MediaText = Record<string, string>;

const feeds = { featured: "", collection: "", new: "sort=date", discounted: "discount=true" } as const;
type FeedKind = keyof typeof feeds;

async function productsFor(section: ContentSection): Promise<Product[]> {
  if (section.kind === "best_sellers") {
    return await serverFetch<Product[]>("/storefront/best-sellers?limit=" + section.limit) ?? [];
  }
  if (section.kind === "featured" && section.slugs.length) {
    const items = await Promise.all(section.slugs.slice(0, section.limit)
      .map(slug => serverFetch<Product>("/products/" + encodeURIComponent(slug))));
    return items.filter((product): product is Product => !!product);
  }
  const params = new URLSearchParams(feeds[section.kind as FeedKind]);
  params.set("facets", "false");
  params.set("page_size", String(section.limit));
  if (section.kind === "collection") params.set("collection", section.slugs[0]);
  return (await serverFetch<{ items: Product[] }>("/catalog/search?" + params))?.items ?? [];
}

function Media({ id, alt, hero = false }: { id: string; alt: string; hero?: boolean }) {
  return <div className="sf-media">
    <Image fill src={mediaPath(id)} alt={alt} fetchPriority={hero ? "high" : "auto"}
      loading={hero ? "eager" : "lazy"} sizes="(max-width: 720px) 92vw, 600px"/>
  </div>;
}

function Banner({ item, kind, alt, anchor, eager }: {
  item: ContentItem; kind: string; alt: MediaText; anchor: string; eager?: boolean;
}) {
  return <div className={"sf-banner sf-" + kind} data-image={!!item.media}>
    <div className="sf-banner-copy">
      {item.title && <h2>{item.title}</h2>}
      {item.text && <Markdown content={item.text} anchorPrefix={anchor}/>}
      {item.link && <a className="action" href={item.link.href}>{item.link.label}</a>}
    </div>
    {item.media && <Media id={item.media} alt={alt[item.media] ?? ""} hero={eager}/>}
  </div>;
}

function LandingCards({ section, nav }: { section: ContentSection; nav: Navigation | null }) {
  const kind = section.kind === "categories" ? "categories" : "brands";
  const available: Named[] = nav?.[kind] ?? [];
  const items = section.slugs.length ? section.slugs.flatMap(slug => available.filter(item => item.slug === slug)) : available;
  if (!items.length) return null;
  return <section className="sf-section" aria-labelledby={section.id}>
    <h2 id={section.id}>{section.title || sectionLabels[kind]}</h2>
    <ul className="sf-links">
      {items.slice(0, section.limit).map(item => <li key={item.id}>
        <a href={landingHref(kind, item)}>
          {item.image && <img src={item.image} alt="" width={320} height={180} loading="lazy"/>}
          <strong>{item.name}</strong>
        </a>
      </li>)}
    </ul>
  </section>;
}

async function Section({ section, nav, alt, first }: {
  section: ContentSection; nav: Navigation | null; alt: MediaText; first: boolean;
}) {
  const { kind, id, text, items } = section;
  const title = section.title || sectionLabels[kind];
  if (["hero", "promotion", "image_text", "rich_text"].includes(kind)) {
    return <section className="sf-section" aria-label={title}>
      <Banner item={section} kind={kind} alt={alt} anchor={id} eager={first}/>
    </section>;
  }
  if (kind === "slider") return <section className="sf-section">
    {section.title && <h2>{section.title}</h2>}
    <ContentSlider label={title} slides={items.map((item, index) =>
      <Banner item={item} kind="slide" alt={alt} anchor={id + "-" + index} eager={first && index === 0} key={index}/>
    )}/>
  </section>;
  if (kind === "brands" || kind === "categories") return <LandingCards section={section} nav={nav}/>;
  if (kind === "best_sellers" || Object.hasOwn(feeds, kind)) {
    const products = await productsFor(section);
    if (!products.length) return null;
    return <section className="sf-section collection" aria-labelledby={id}>
      <div className="collection-title">
        <h2 id={id}>{title}</h2>
        {section.link && <a href={section.link.href}>{section.link.label}</a>}
      </div>
      <div className="product-grid">{products.map(product => <ProductTile key={product.id} product={product}/>)}</div>
    </section>;
  }
  if (kind === "blog") {
    const posts = (await serverFetch<PostList>("/blog/posts?limit=" + section.limit))?.items ?? [];
    if (!posts.length) return null;
    return <section className="sf-section" aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      <ul className="sf-links">
        {posts.map(post => <li key={post.id}><a href={"/blog/" + encodeURIComponent(post.slug)}>{post.title}</a></li>)}
      </ul>
    </section>;
  }
  return <section className="sf-section" aria-labelledby={id}>
    <h2 id={id}>{title}</h2>
    {text && <Markdown content={text} anchorPrefix={id + "-intro"}/>}
    {kind === "faq" ? items.map((item, index) => <details key={index}>
      <summary>{item.title}</summary>
      <Markdown content={item.text} anchorPrefix={id + "-" + index}/>
    </details>) : <div className="sf-info-grid">
      {items.map((item, index) => <article key={index} className="box">
        {item.media && <Media id={item.media} alt={alt[item.media] ?? ""}/>}
        {item.title && <h3>{item.title}</h3>}
        {kind === "testimonials" ? <blockquote>{item.text}</blockquote> :
          <Markdown content={item.text} anchorPrefix={id + "-" + index}/>}
        {item.link && <a href={item.link.href}>{item.link.label}</a>}
      </article>)}
    </div>}
  </section>;
}

export async function StorefrontContent({ content }: Props) {
  const shown = content.sections.filter(section => section.visible);
  const media = [...new Set(shown.flatMap(section => [section, ...section.items].flatMap(item => item.media ?? [])))];
  const needNav = shown.some(section => section.kind === "categories" || section.kind === "brands");
  const [mediaGroups, nav] = await Promise.all([
    Promise.all(Array.from({ length: Math.ceil(media.length / 120) }, (_, index) =>
      serverFetch<MediaText>("/storefront/media-text?ids=" + media.slice(index * 120, (index + 1) * 120).join(",")))),
    needNav ? serverFetch<Navigation>("/catalog/navigation") : null,
  ]);
  const alt = Object.assign({}, ...mediaGroups) as MediaText;
  return <div className="sf-document">
    <h1 className={!content.title && !content.body ? "sr-only" : undefined}>{content.title || store.headline}</h1>
    {content.body && <div className="sf-page-copy"><Markdown content={content.body} anchorPrefix="page-copy"/></div>}
    {shown.map((section, index) => <Section key={section.id} section={{ ...section, id: "sf-" + section.id }}
      nav={nav} alt={alt} first={index === 0}/>)}
  </div>;
}
