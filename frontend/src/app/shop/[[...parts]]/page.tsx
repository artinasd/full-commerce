import type { Metadata } from "next";
import { cookies } from "next/headers";
import { notFound, redirect } from "next/navigation";
import { Suspense } from "react";

import { CatalogPage, navigation, Trail } from "@/components/products/CatalogPage";
import { DetailLinks, Specs } from "@/components/products/Specifications";
import { RetailOffer } from "@/components/store/RetailOffer";
import { CourseOffer } from "@/components/courses/CourseOffer";
import { ThemeHome } from "@/components/store/ThemeHome";
import { StorefrontContent } from "@/components/store/StorefrontContent";
import { CartReceipt, VariantDetails } from "@/components/cart/Cart";
import { Markdown } from "@/components/blog/Markdown";
import { LinkAction, Login, OrderAction, Poll, Purchase, ReviewForm, TopUp, Verify } from "@/components/store/StoreForms";
import { AccountCenter } from "@/components/dashboard/AccountCenter";
import { ExperienceAccount, experienceAccountTitle } from "@/components/dashboard/ExperienceAccount";
import { SaveProduct } from "@/components/products/ExperienceActions";
import { ProductExperience } from "@/components/products/ProductExperience";
import { ReviewsSection } from "@/components/products/ReviewsSection";
import { getCurrentUser, getToken } from "@/lib/auth";
import { serverFetch } from "@/lib/api";
import { EXPERIENCE } from "@/lib/experience";
import { physicalModules, type PublicDetails, type ReceiptDetails } from "@/lib/industry";
import { statusText, t } from "@/lib/messages";
import { catalogIndexing, jsonLd, pageMetadata, productLd } from "@/lib/seo";
import { activeTheme, documentKeys, documentLabels, type DocumentKey } from "@/lib/storefront";
import { publishedAppearance, publishedDocument, resolveOldSlug } from "@/lib/storefront-server";
import { referralCookie } from "@/lib/session";
import { classic, date, enabled, industryEnabled, money, number, store, wallet } from "@/lib/store";
import type { Credentials, Order, Payment, PostDetail, PostList, Product, ProductReviews, Referral, User } from "@/lib/types";

export const dynamic = "force-dynamic";
type Props = {
  params: Promise<{ parts?: string[] }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};
const value = (input: string | string[] | undefined) => typeof input === "string" ? input : "";

const publicKey = (parts: string[]): DocumentKey | null => {
  const key = parts.length === 0 ? "home" : parts.length === 1 ? parts[0] : "";
  return key !== "appearance" && documentKeys.includes(key as DocumentKey) ? key as DocumentKey : null;
};

export async function generateMetadata({params, searchParams}: Props): Promise<Metadata> {
  const {parts = []} = await params;
  const path = "/" + parts.map(encodeURIComponent).join("/");
  const titles: Record<string,string> = {
    "/":store.headline, "/products":t("catalog"), "/terms":t("terms"), "/privacy":t("privacy"),
    "/contact":t("contact"), "/blog":t("journal"), "/login":t("signIn"),
  };
  const product = parts.length === 2 && parts[0] === "products"
    ? await serverFetch<Product>("/products/" + encodeURIComponent(parts[1])) : null;
  const article = enabled("blog") && parts.length === 2 && parts[0] === "blog"
    ? await serverFetch<PostDetail>("/blog/posts/" + encodeURIComponent(parts[1])) : null;
  const key = publicKey(parts);
  const document = key ? await publishedDocument(key) : null;
  const title = product?.seo_title || product?.name || article?.title || document?.title || titles[path] ||
    (document && key ? documentLabels[key] : "");
  if (!title || path === "/login") return {title,robots:{index:false,follow:false}};
  const description = product?.seo_description || product?.tagline || store.description;
  const listing = path === "/products" ? catalogIndexing(path, await searchParams) : { path, index: true };
  const image = product?.photos[0] ? "/api/photos/" + product.photos[0].id : undefined;
  return pageMetadata({ title, description, ...listing, image, seo: document?.seo });
}

async function Detail({slug, user, plan, query}:{slug:string;user:User|null;plan:string;query:Awaited<Props["searchParams"]>}) {
  const path = "/products/" + encodeURIComponent(slug);
  const product = await serverFetch<Product>(path);
  if (!product) {
    await resolveOldSlug("products", slug, query);
    notFound();
  }
  const [reviews,nav,details] = await Promise.all([
    enabled("reviews") ? serverFetch<ProductReviews>(path+"/reviews",{token:await getToken()}) : null,
    navigation(),
    physicalModules.length ? serverFetch<PublicDetails>("/industry/products/"+product.id) : null,
  ]);
  return <>
    <Trail nav={nav} category={product.category_ids[0]} name={product.name} path={path}/>
    <RetailOffer product={product} user={user} selected={plan} details={details} key={product.id+":"+plan} extra={<>
      <Specs products={[product]}/>
      {product.features.map((feature,i) => <p key={i}>✓ {feature}</p>)}
      {enabled(EXPERIENCE) && <SaveProduct key={product.id} id={product.id} signedIn={!!user} />}
      {reviews && !enabled(EXPERIENCE) && <details><summary>{t("reviews")} ({number(reviews.summary.count)})</summary>
        {reviews.items.map(item => <article key={item.id}><strong>{item.user_name} · {item.rating}/5</strong>
          <p>{item.title} {item.body}</p></article>)}
        {user && <ReviewForm slug={product.slug}/>}
      </details>}
    </>}>
      <script type="application/ld+json" dangerouslySetInnerHTML={{__html:jsonLd(productLd(product, reviews, path))}} />
      <DetailLinks product={product} nav={nav}/>
      <h1>{product.name}</h1><Markdown content={product.description || product.tagline}/>
    </RetailOffer>
    {industryEnabled("courses") && <CourseOffer productId={product.id}/>}
    {reviews && enabled(EXPERIENCE) && <ReviewsSection slug={product.slug} user={user} initial={reviews} />}
    {enabled(EXPERIENCE) && <Suspense fallback={null}><ProductExperience slug={product.slug} signedIn={!!user} /></Suspense>}
  </>;
}

function total(order:Order) {
  return order.currency === "USDT" ? money(Number(order.amount_usdt)*100,true) : money(order.amount_irr);
}

async function History({page,token}:{page:number;token:string}) {
  const path = "/orders" + "?limit=21&offset="+(page-1)*20;
  const orders = await serverFetch<Order[]>(path,{token});
  if (!orders) notFound();
  const target = "?page=";
  return <section className="stack"><h2>{t("orders")}</h2>
    {!orders.length && <p>{t("empty")}</p>}
    {orders.slice(0,20).map(order => <div key={order.id} className="box"><a className="stack"
      href={"/orders/"+order.id}>
      <strong>{order.product_name} · {order.plan_name}</strong>
      <p>{statusText(order.status)} · {total(order)} · {date(order.created_at)}</p><small>{order.id}</small>
    </a></div>)}
    <nav>{page>1 && <a href={target+(page-1)}>{t("previous")}</a>}
      {orders.length>20 && <a href={target+(page+1)}>{t("next")}</a>}</nav>
  </section>;
}

async function Receipt({id,user,token}:{id:string;user:User|null;token:string|null}) {
  const path = "/orders/"+encodeURIComponent(id);
  const guest = (await cookies()).get("guest_"+id)?.value;
  const order = await serverFetch<Order>(path,{token,guest});
  if (!order) notFound();
  if (order.is_cart) {
    const details = order.lines.some(line=>line.fulfillment==="physical")
      ? await serverFetch<Record<string,ReceiptDetails>>(path+"/industry-details",{token,guest}) : null;
    return <CartReceipt order={order} industryDetails={details || undefined}/>;
  }
  const delivered = order.status === "delivered";
  const credentials = delivered ? await serverFetch<Credentials>(path+"/credentials",{token}) : null;
  const pending = order.status === "pending_payment";
  const expired = pending && !!order.payment_deadline && Date.parse(order.payment_deadline) <= Date.now();
  const payment = order.payments.find(p => p.status === "pending" && p.payment_url);
  return <div className="split">
    <div className="stack">
      <p className="eyebrow">{statusText(expired ? "expired" : order.status)}</p><h1>{order.product_name}</h1>
      <p>{order.plan_name} · {number(order.duration_days)} {t("days")} · {total(order)}</p>
      {order.lines[0] && <VariantDetails line={order.lines[0]}/>}
      <p>{t("number")} <bdi>{order.id}</bdi></p>
      {order.expires_at && <p>{t("expires")} {date(order.expires_at)}</p>}
      {delivered && <a href={"/api"+path+"/invoice"}>{t("invoice")}</a>}
      {pending && !expired && <>
        <Poll deadline={order.payment_deadline ?? undefined}/>
        {order.payment_deadline && <p>{t("paymentDue")} {date(order.payment_deadline)}</p>}
        {payment && <a className="action" href={payment.payment_url!}>{t("pay")}</a>}
        <OrderAction id={order.id}/>
      </>}
      <a href="/dashboard">{t("orders")}</a>
    </div>
    <div className="stack">
      {credentials && <div className="box stack"><h2>{t("access")}</h2>
        <p>{t("email")} <bdi>{credentials.email}</bdi></p>
        <p>{t("password")} <bdi>{credentials.password}</bdi></p>
        {credentials.notes && <p>{credentials.notes}</p>}
        {enabled("otp") && <OrderAction id={order.id} otp />}
      </div>}
      {delivered && enabled("renewals") && order.renewal_quote && !order.renewal_of_order_id &&
        <Purchase order={order} user={user} slug={order.product_slug}/>}
    </div>
  </div>;
}

async function Transfer({id,token}:{id:string;token:string|null}) {
  const payment = await serverFetch<Payment & { order_id?:string;payment_deadline?:string;
    payload:{network?:string;address?:string;memo?:string} }>("/payments/"+encodeURIComponent(id),{token,guest:(await cookies()).get("guest_"+id)?.value});
  if (!payment || payment.gateway !== "crypto") notFound();
  if (payment.status === "paid" && payment.order_id) redirect("/orders/"+payment.order_id);
  if (payment.status !== "pending" || !payment.payment_deadline || Date.parse(payment.payment_deadline)<=Date.now() ||
    !payment.payload.address || payment.payload.network!=="TRC20") return <p>{t("unavailable")} · <a href="/dashboard">{t("orders")}</a></p>;
  return <section className="narrow box stack"><h1>{t("crypto")}</h1>
    <Poll deadline={payment.payment_deadline}/><strong>{money(payment.amount,true)}</strong>
    <p>{t("address")} <bdi>{payment.payload.address}</bdi></p><p>{t("memo")} <bdi>{payment.payload.memo}</bdi></p>
    <p>{t("paymentDue")} {date(payment.payment_deadline)}</p></section>;
}

export default async function Shop({params,searchParams}:Props) {
  if (classic) notFound();
  const {parts = []} = await params;
  const search = await searchParams;
  const [section,id,extra] = parts;
  const path = "/" + parts.join("/");
  const user = await getCurrentUser();
  const token = await getToken();
  if (path === "/" || path === "/products") {
    if (path === "/products") return <CatalogPage search={search}/>;
    const query = value(search.q);
    if (path === "/" && query) redirect("/products?q=" + encodeURIComponent(query));
    const home = await publishedDocument("home");
    if (home) return <StorefrontContent content={home}/>;
    const [products, appearance] = await Promise.all([
      serverFetch<{items:Product[]}>("/catalog/search?facets=false&page_size=8"),
      publishedAppearance(),
    ]);
    return <ThemeHome theme={activeTheme(appearance)} products={products?.items || []}/>;
  }
  if (section==="products" && parts.length===2) return <Detail slug={id} user={user} plan={value(search.plan)} query={search}/>;
  const key = publicKey(parts);
  const content = key ? await publishedDocument(key) : null;
  if (content) return <StorefrontContent content={content}/>;
  if (path==="/contact") {
    const identity=await serverFetch<{contact:string;phone:string}>("/store/identity");
    const email=identity?.contact||store.contact;
    return <><h1>{t("contact")}</h1><a href={"mailto:"+email}>{email}</a>
      {identity?.phone&&<a href={"tel:"+identity.phone} dir="ltr">{identity.phone}</a>}</>;
  }
  if (path==="/terms" || path==="/privacy") {
    const key = path==="/terms" ? "terms" : "privacy";
    return <><h1>{t(key)}</h1><p>{store[key]}</p></>;
  }
  if (section==="blog" && enabled("blog")) {
    if (parts.length===1) {
      const posts = await serverFetch<PostList>("/blog/posts");
      return <div className="stack"><h1>{t("journal")}</h1>
        {posts?.items.map(p => <a key={p.id} href={"/blog/"+encodeURIComponent(p.slug)}>{p.title}</a>)}</div>;
    }
    const post = parts.length===2 && await serverFetch<PostDetail>("/blog/posts/"+encodeURIComponent(id));
    if (!post) notFound();
    return <article><h1>{post.title}</h1><Markdown content={post.content_md}/></article>;
  }
  if (path==="/reset-password" || path==="/verify-email") return <LinkAction token={value(search.token)} reset={path==="/reset-password"}/>;
  if (path==="/login") {
    const raw = value(search.next);
    const next = /^\/(?:products|dashboard|orders|pay|cart)(?:[/?#]|$)/.test(raw) && !/[\\\s]/.test(raw) ? raw : "/dashboard";
    if (user) redirect(next);
    const methods = await serverFetch<{
      mobile?: boolean; email?: boolean; login_mode?: "combined"|"mobile_only"|"email_only";
      recovery: boolean; recovery_sms?: boolean; resend_cooldown_seconds?: number;
    }>("/auth/methods");
    const ref = (await cookies()).get(referralCookie)?.value;
    return <Login
      register={search.mode==="register"}
      next={next}
      recovery={!!methods?.recovery}
      recoverySms={!!methods?.recovery_sms}
      mobile={!!methods?.mobile}
      emailEnabled={methods?.email !== false}
      loginMode={methods?.login_mode || "combined"}
      cooldownSeconds={methods?.resend_cooldown_seconds || 60}
      referral={ref}
    />;
  }
  const page = Math.max(1,Math.min(100000,Math.floor(Number(value(search.page))) || 1));
  const experienceAccount = enabled(EXPERIENCE) && path === "/dashboard/experience";
  const account = experienceAccount || (wallet && path==="/dashboard/wallet") || path==="/dashboard" || path==="/dashboard/orders";
  const receipt = section==="orders" && parts.length===2;
  const transfer = section==="pay" && id==="crypto" && parts.length===3 && store.providers.includes("crypto");
  if (!account && !receipt && !transfer) notFound();
  const guest = (receipt || transfer) && (await cookies()).has("guest_"+(receipt?id:extra));
  if ((!user || !token) && !guest) redirect("/login?next="+encodeURIComponent(path));
  if (receipt) return <Receipt id={id} token={token} user={user}/>;
  if (transfer) return <Transfer id={extra} token={token}/>;
  if (experienceAccount && token) return <ExperienceAccount token={token} />;
  if (!user || !token) notFound();
  const [methods, invitation, topup, inbox] = await Promise.all([
    serverFetch<{recovery:boolean;recovery_sms?:boolean}>("/auth/methods"),
    enabled("referrals") ? serverFetch<Referral>("/referral", {token}) : null,
    wallet ? serverFetch<string[]>("/wallet/methods") : null,
    path === "/dashboard" && enabled(EXPERIENCE)
      ? serverFetch<{id:string;text:string;created_at:string}[]>("/auth/inbox", {token}).catch(() => null)
      : null,
  ]);
  return <>
    <div className="split">
      <div className="stack"><h1>{t("account")}</h1><p>{user.email || user.phone}</p>
        {user.email && !user.email_verified && methods?.recovery && <Verify/>}
        {wallet && <p>{t("balance")} {money(user.wallet_balance)}</p>}
        {topup && topup.includes("rial") && <TopUp uid={user.id}/>}
        {invitation && <p>{t("referrals")} <bdi>{invitation.link}</bdi></p>}
        <a href="/track">{store.direction==="rtl"?"پیگیری مرسوله":"Track shipment"}</a>
        {enabled(EXPERIENCE) && <a href="/dashboard/experience">{experienceAccountTitle()}</a>}
        {store.commerce.retention && <a href="/dashboard/rewards">{store.direction==="rtl"?"امتیاز و پاداش":"Rewards"}</a>}
        {industryEnabled("digital") && store.commerce.fulfillments.some(kind=>kind==="download" || kind==="license") &&
          <a href="/dashboard/downloads">خریدهای دیجیتال</a>}
        {industryEnabled("courses") && <a href="/dashboard/courses">دوره‌های من</a>}
        {industryEnabled("grocery") && <a href="/dashboard/grocery">درخواست‌های خواربار</a>}
        {industryEnabled("furniture") && <a href="/dashboard/delivery-quotes">استعلام‌های ارسال</a>}
      </div>
      <History page={page} token={token}/>
    </div>
    {!!inbox?.length && <details className="my-8">
      <summary>{store.direction === "rtl" ? "اعلان‌های حساب" : "Account notifications"}</summary>
      <ul className="space-y-3">
        {inbox.map(item => <li key={item.id}>
          <time dateTime={item.created_at} className="text-sm text-ink-muted">{date(item.created_at)}</time>
          <p>{item.text}</p>
        </li>)}
      </ul>
    </details>}
    {store.locale !== "en-US" && <AccountCenter user={user} smsEnabled={!!methods?.recovery_sms} />}
  </>;
}
