"use client";

import { DigitalStock } from "@/components/store/StoreForms";
import { useRouter } from "next/navigation";
import { Boxes, Pencil, Plus, Save } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/Button";
import { Input, Textarea } from "@/components/ui/Input";
import { StatusPill } from "@/components/ui/StatusPill";
import { useToast } from "@/components/ui/Toast";
import { api, ApiError } from "@/lib/api";
import { faDigits, formatToman } from "@/lib/format";
import { date, industryEnabled, photoUrl, store } from "@/lib/store";
import { DescriptionEditor, ProductWorkflow } from "./ProductWorkflow";
import { Dialog } from "./MerchantUI";
import { PriceEditor } from "./PriceEditor";
import type { Plan, Product, ProductInput, PlanInput } from "@/lib/types";

type ProductForm = {
  seo_title:string;
  seo_description:string;
  slug: string;
  name: string;
  brand: string;
  tagline: string;
  description: string;
  features: string;
  accent: string;
  sort_order: string;
  is_active: boolean;
};

type PlanForm = {
  sku:string;
  fulfillment:Plan["fulfillment"];
  product_id: string;
  name: string;
  duration_days: string;
  price_irr: string;
  price_usdt: string;
  compare_at_price_irr: string;
  is_active: boolean;
  sort_order: string;
};

const emptyProduct: ProductForm = {
  seo_title:"",
  seo_description:"",
  slug: "",
  name: "",
  brand: "",
  tagline: "",
  description: "",
  features: "",
  accent: "#7DD3FC",
  sort_order: "0",
  is_active: false,
};

const emptyPlan: PlanForm = {
  sku:"", fulfillment:store.commerce.fulfillments.includes("account") ? "account" : store.commerce.fulfillments[0],
  product_id: "",
  name: "",
  duration_days: "30",
  price_irr: "",
  price_usdt: "",
  compare_at_price_irr: "",
  is_active: true,
  sort_order: "0",
};

export function ProductsManager({ products, permissions=[] }: { products: Product[]; permissions?: string[] }) {
  const router = useRouter();
  const { toast } = useToast();
  const [issue,setIssue]=useState("");
  const [busy, setBusy] = useState<string | null>(null);

  const [productOpen, setProductOpen] = useState(false);
  const [productEditingId, setProductEditingId] = useState<string | null>(null);
  const [productForm, setProductForm] = useState<ProductForm>(emptyProduct);

  const [planOpen, setPlanOpen] = useState(false);
  const [planEditingId, setPlanEditingId] = useState<string | null>(null);
  const [planForm, setPlanForm] = useState<PlanForm>(emptyPlan);

  function setP<K extends keyof ProductForm>(key: K, value: ProductForm[K]) {
    setProductForm((prev) => ({ ...prev, [key]: value }));
  }

  function setPl<K extends keyof PlanForm>(key: K, value: PlanForm[K]) {
    setPlanForm((prev) => ({ ...prev, [key]: value }));
  }

  function openCreateProduct() {
    setIssue("");
    setProductEditingId(null);
    setProductForm(emptyProduct);
    setProductOpen(true);
    setPlanOpen(false);
  }

  function openEditProduct(product: Product) {
    setIssue("");
    setProductEditingId(product.id);
    setProductForm({
      seo_title:product.seo_title||"",seo_description:product.seo_description||"",
      slug: product.slug,
      name: product.name,
      brand: product.brand,
      tagline: product.tagline,
      description: product.description,
      features: product.features.join("\n"),
      accent: product.accent || "#7DD3FC",
      sort_order: String(product.sort_order),
      is_active: product.is_active,
    });
    setProductOpen(true);
    setPlanOpen(false);
  }

  function openCreatePlan(productId: string) {
    setIssue("");
    setPlanEditingId(null);
    setPlanForm({ ...emptyPlan, product_id: productId });
    setPlanOpen(true);
    setProductOpen(false);
  }

  function openEditPlan(plan: Plan) {
    setIssue("");
    setPlanEditingId(plan.id);
    setPlanForm({
      sku:plan.sku || "", fulfillment:plan.fulfillment,
      product_id: plan.id ? (products.find((p) => p.plans.some((pl) => pl.id === plan.id))?.id ?? "") : "",
      name: plan.name,
      duration_days: String(plan.duration_days),
      price_irr: String(plan.price_irr),
      price_usdt: String(plan.price_usdt),
      compare_at_price_irr: plan.compare_at_price_irr ? String(plan.compare_at_price_irr) : "",
      is_active: plan.is_active,
      sort_order: String(plan.sort_order),
    });
    setPlanOpen(true);
    setProductOpen(false);
  }

  async function saveProduct() {
    setIssue("");
    if (productForm.name.trim().length < 2 || productForm.slug.trim().length < 2) {
      setIssue("نام و اسلاگ محصول را کامل وارد کنید");
      return;
    }
    const payload: ProductInput = {
      seo_title:productForm.seo_title.trim(),seo_description:productForm.seo_description.trim(),
      slug: productEditingId?productForm.slug:productForm.slug.trim().toLowerCase(),
      name: productForm.name.trim(),
      brand: productForm.brand.trim(),
      tagline: productForm.tagline.trim(),
      description: productForm.description.trim(),
      features: productForm.features
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean),
      accent: productForm.accent.trim() || "#7DD3FC",
      sort_order: Number(productForm.sort_order) || 0,
      is_active: productForm.is_active,
    };
    setBusy("product");
    try {
      if (productEditingId) {
        await api.adminUpdateProduct(productEditingId, payload);
        toast("محصول ویرایش شد", "success");
      } else {
        const draft=await api.adminCreateProduct(payload);
        router.push("/admin?section=catalog&catalog="+encodeURIComponent(draft.slug));
        toast("محصول جدید ایجاد شد", "success");
      }
      setProductOpen(false);
      setProductEditingId(null);
      router.refresh();
    } catch (error) {
      setIssue(error instanceof ApiError ? error.message : "ذخیره محصول ناموفق بود");
    } finally {
      setBusy(null);
    }
  }

  async function savePlan() {
    setIssue("");
    if (!planForm.product_id) {
      setIssue("محصول را انتخاب کنید");
      return;
    }
    if (planForm.name.trim().length < 2 || !Number(planForm.price_irr)) {
      setIssue("نام پلن و قیمت ریالی را وارد کنید");
      return;
    }
    const payload: PlanInput = {
      sku:planForm.sku.trim() || undefined, fulfillment:planForm.fulfillment,
      product_id: planForm.product_id,
      name: planForm.name.trim(),
      duration_days: Number(planForm.duration_days) || 30,
      price_irr: Number(planForm.price_irr) || 0,
      price_usdt: planForm.price_usdt.trim() || "0",
      compare_at_price_irr: planForm.compare_at_price_irr ? Number(planForm.compare_at_price_irr) : null,
      is_active: planForm.is_active,
      sort_order: Number(planForm.sort_order) || 0,
    };
    setBusy("plan");
    try {
      if (planEditingId) {
        await api.adminUpdatePlan(planEditingId, payload);
        toast("پلن ویرایش شد", "success");
      } else {
        await api.adminCreatePlan(payload);
        toast("پلن جدید ایجاد شد", "success");
      }
      setPlanOpen(false);
      setPlanEditingId(null);
      router.refresh();
    } catch (error) {
      setIssue(error instanceof ApiError ? error.message : "ذخیره پلن ناموفق بود");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-4 product-management">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-base font-bold text-ink">
            <Boxes className="size-4 text-ice" aria-hidden />
            محصولات و تنوع‌ها
          </h2>
          <p className="mt-1.5 text-[13px] text-ink-muted">
            {faDigits(products.length)} محصول و {faDigits(products.reduce((sum, p) => sum + p.plans.length, 0))} پلن
          </p>
        </div>
        <div className="m-row">
        {products.some(p=>p.plans.length>0)&&<PriceEditor products={products}/>}
        <Button size="sm" onClick={openCreateProduct}>
          <Plus className="size-3.5" aria-hidden />
          محصول جدید
        </Button></div>
      </div>

      {productOpen ? (
        <Dialog title={productEditingId?"ویرایش محصول":"محصول جدید"} onClose={()=>setProductOpen(false)}>
          <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Input label="نام محصول" name="p-name" value={productForm.name} onChange={(e) => setP("name", e.target.value)} maxLength={120} />
            <Input label="اسلاگ" name="p-slug" maxLength={80} readOnly={!!productEditingId} value={productForm.slug} onChange={(e) => setP("slug", e.target.value)} dir="ltr" placeholder="gemini-advanced" />
            {store.commerce.brands&&<Input label="برند" name="p-brand" value={productForm.brand} onChange={(e) => setP("brand", e.target.value)} maxLength={60} />}
            <Input label="رنگ شاخص" name="p-accent" value={productForm.accent} onChange={(e) => setP("accent", e.target.value)} dir="ltr" placeholder="#7DD3FC" />
          </div>
          <div className="mt-4 grid gap-4 sm:grid-cols-2">
            <Input label="شعار" name="p-tagline" value={productForm.tagline} onChange={(e) => setP("tagline", e.target.value)} placeholder="یک خط معرفی کوتاه" />
            <Input label="ترتیب نمایش" name="p-sort" type="number" value={productForm.sort_order} onChange={(e) => setP("sort_order", e.target.value)} dir="ltr" />
          </div>
          <div className="mt-4">
            <DescriptionEditor value={productForm.description} onChange={v=>setP("description",v)}/>
            <div className="m-grid mt-4">
              <Input label="عنوان سئو" name="p-seo-title" maxLength={160} value={productForm.seo_title} onChange={e=>setP("seo_title",e.target.value)}/>
              <Textarea label="توضیح سئو" name="p-seo-description" maxLength={320} value={productForm.seo_description} onChange={e=>setP("seo_description",e.target.value)}/>
            </div>
          </div>
          <div className="mt-4">
            <Textarea
              label="ویژگی‌ها (هر خط یک ویژگی)"
              name="p-features"
              value={productForm.features}
              onChange={(e) => setP("features", e.target.value)}
              rows={4}
              
            />
          </div>
          {!productEditingId && <p>کالای جدید ابتدا به صورت پیش‌نویس ثبت می‌شود.</p>}
          {products.some(p => p.id === productEditingId && !p.archived && !p.publish_at) && (
            <label className="m-row mt-4">
              <input type="checkbox" checked={productForm.is_active}
                onChange={event => setP("is_active", event.target.checked)} />
              محصول فعال باشد
            </label>
          )}
          <div className="mt-5 flex flex-wrap gap-2">
            {issue&&<p role="alert" className="w-full">{issue}</p>}
            <Button onClick={saveProduct} loading={busy === "product"}>
              <Save className="size-3.5" aria-hidden />
              {productEditingId ? "ذخیره تغییرات" : "ایجاد محصول"}
            </Button>
            <Button variant="ghost" onClick={() => setProductOpen(false)}>
              انصراف
            </Button>
          </div>
        </Dialog>
      ) : null}

      {planOpen ? (
        <Dialog title={planEditingId?"ویرایش پلن":"پلن جدید"} onClose={()=>setPlanOpen(false)}>
          <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <label htmlFor="plan-product" className="mb-1.5 block text-sm font-medium text-ink-muted">
                محصول
              </label>
              <select
                id="plan-product"
                disabled={!!planEditingId}
                value={planForm.product_id}
                onChange={(e) => setPl("product_id", e.target.value)}
                className="field cursor-pointer"
              >
                <option value="">انتخاب محصول</option>
                {products.map((product) => (
                  <option key={product.id} value={product.id}>
                    {product.name}
                  </option>
                ))}
              </select>
            </div>
            <Input label="SKU" name="sku" dir="ltr" value={planForm.sku} onChange={e=>setPl("sku",e.target.value)}/>
            <label>روش تحویل<select className="field" disabled={!!planEditingId} value={planForm.fulfillment}
              onChange={e=>setPl("fulfillment",e.target.value as Plan["fulfillment"])}>
              {store.commerce.fulfillments.map(kind=><option key={kind} value={kind}>
                {{account:"اکانت", license:"کلید مجوز", physical:"کالای فیزیکی", download:"دانلود"}[kind]}
              </option>)}
            </select></label>
            <Input label="نام پلن" name="pl-name" value={planForm.name} onChange={(e) => setPl("name", e.target.value)} placeholder="یک ماهه" />
            {["account","download"].includes(planForm.fulfillment) &&
              <Input label="مدت (روز)" name="pl-days" type="number" min={1} max={36500} value={planForm.duration_days} onChange={(e) => setPl("duration_days", e.target.value)} dir="ltr" />}
            <Input label="ترتیب" name="pl-sort" type="number" value={planForm.sort_order} onChange={(e) => setPl("sort_order", e.target.value)} dir="ltr" />
          </div>
          <div className="mt-4 grid gap-4 sm:grid-cols-3">
            <Input label="قیمت (ریال)" name="pl-price" type="number" value={planForm.price_irr} onChange={(e) => setPl("price_irr", e.target.value)} dir="ltr" hint={planForm.price_irr ? `${formatToman(Number(planForm.price_irr) || 0)} تومان` : undefined} />
            {store.providers.includes("crypto")&&<Input label="قیمت USDT" name="pl-usdt" value={planForm.price_usdt} onChange={(e) => setPl("price_usdt", e.target.value)} dir="ltr" placeholder="12.90" />}
            <Input label="قیمت قبل از تخفیف (ریال)" name="pl-compare" type="number" value={planForm.compare_at_price_irr} onChange={(e) => setPl("compare_at_price_irr", e.target.value)} dir="ltr" />
          </div>
          <label className="mt-4 flex w-fit cursor-pointer items-center gap-2 text-sm text-ink-muted">
            <input
              type="checkbox"
              checked={planForm.is_active}
              onChange={(e) => setPl("is_active", e.target.checked)}
              className="size-4 cursor-pointer accent-[var(--ice)]"
            />
            پلن فعال باشد
          </label>
          <div className="mt-5 flex flex-wrap gap-2">
            {issue&&<p role="alert" className="w-full">{issue}</p>}
            <Button onClick={savePlan} loading={busy === "plan"}>
              <Save className="size-3.5" aria-hidden />
              {planEditingId ? "ذخیره تغییرات" : "ایجاد پلن"}
            </Button>
            <Button variant="ghost" onClick={() => setPlanOpen(false)}>
              انصراف
            </Button>
          </div>
        </Dialog>
      ) : null}

      <div className="space-y-3">
        {products.map((product) => {
          const cover=product.photos[0];
          return (
            <div key={product.id} className="m-card">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="flex items-start gap-3">
                  <span
                    className="relative grid size-11 shrink-0 place-items-center rounded-[18px] border border-line bg-surface-2 text-base font-semibold text-ink"
                    aria-hidden
                  >
                    {cover?<img className="size-11 rounded-xl object-cover" alt="" src={photoUrl(cover.id,true)}/>:(product.brand || product.name).slice(0, 1).toUpperCase()}
                  </span>
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-base font-semibold text-ink">{product.name}</h3>
                      <StatusPill tone={product.is_active ? "mint" : "muted"}>{product.is_active?"منتشر شده":product.archived?"بایگانی":product.publish_at?"انتشار در "+date(product.publish_at):"پیش‌نویس"}</StatusPill>
                      <span className="ltr-isolate font-mono text-xs text-ink-faint" dir="ltr">
                        /{product.slug}
                      </span>
                    </div>
                    <p className="mt-1 text-[13px] text-ink-muted">
                      {product.brand&&product.brand+" · "}{product.plans.length?"از "+formatToman(product.min_price_irr)+" تومان · "+faDigits(product.stock)+" موجود":"بدون تنوع"}
                    </p>
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  {(store.commerce.categories||store.commerce.attributes||store.commerce.variants||store.commerce.brands||store.commerce.collections)&&
                    <button onClick={()=>window.dispatchEvent(new CustomEvent("merchant-edit-variant",{detail:product.id}))}>مشخصات و تنوع</button>}
                  <Button size="sm" variant="secondary" onClick={() => openCreatePlan(product.id)}>
                    <Plus className="size-3.5" aria-hidden />
                    افزودن پلن
                  </Button>
                  <Button size="sm" variant="secondary" onClick={() => openEditProduct(product)}>
                    <Pencil className="size-3.5" aria-hidden />
                    ویرایش محصول
                  </Button>
                </div>
              </div>

              <ProductWorkflow product={product}/>
              {!!product.plans.length&&<details className="mt-3"><summary>تنوع‌ها و قیمت · {faDigits(product.plans.length)}</summary>
              <div className="m-table">
                <table className="w-full min-w-[560px] text-right text-[13px]">
                  <thead className="border-b border-line bg-surface-soft text-xs text-ink-faint">
                    <tr>
                      <th className="px-4 py-2.5 font-medium">پلن</th>
                      <th className="px-4 py-2.5 font-medium">مدت</th>
                      <th className="px-4 py-2.5 font-medium">قیمت</th>
                      {store.providers.includes("crypto")&&<th className="px-4 py-2.5 font-medium">USDT</th>}
                      <th className="px-4 py-2.5 font-medium">موجودی</th>
                      <th className="px-4 py-2.5 font-medium">وضعیت</th>
                      <th className="px-4 py-2.5 font-medium">عملیات</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-line">
                    {product.plans.map((plan) => (
                      <tr key={plan.id} className="transition-colors hover:bg-surface-soft">
                        <td className="px-4 py-2.5 text-ink">{plan.name}<small className="block">{plan.sku}</small>
                          {(plan.fulfillment==="download"
                            ? permissions.includes("catalog") && !plan.course_id
                            : plan.fulfillment!=="account" && (permissions.includes("inventory")
                              || (permissions.includes("catalog") && plan.fulfillment==="license" && industryEnabled("digital"))))
                            && <details className="refund-list">
                              <summary>{plan.fulfillment==="download" ? "فایل‌های محصول" : "افزودن موجودی"}</summary>
                              <DigitalStock plan={plan} canCatalog={permissions.includes("catalog")}
                                canInventory={permissions.includes("inventory")}/>
                            </details>}</td>
                        <td className="tabular px-4 py-2.5 text-ink-muted">{["physical","license"].includes(plan.fulfillment)?"—":faDigits(plan.duration_days)+" روز"}</td>
                        <td className="tabular px-4 py-2.5 text-ink">{formatToman(plan.price_irr)} تومان</td>
                        {store.providers.includes("crypto")&&<td className="tabular px-4 py-2.5 text-ink-muted">{plan.price_usdt}</td>}
                        <td className="tabular px-4 py-2.5 text-ink-muted">{faDigits(plan.stock)}</td>
                        <td className="px-4 py-2.5">
                          <StatusPill tone={plan.is_active ? "mint" : "muted"}>{plan.is_active ? "فعال" : "غیرفعال"}</StatusPill>
                        </td>
                        <td className="px-4 py-2.5">
                          <button
                            type="button"
                            onClick={() => openEditPlan(plan)}
                            className="grid size-11 cursor-pointer place-items-center rounded-[18px] text-ink-muted transition-colors hover:bg-surface-2 hover:text-ink sm:size-8"
                            aria-label={`ویرایش پلن ${plan.name}`}
                            title="ویرایش پلن"
                          >
                            <Pencil className="size-3.5" aria-hidden />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div></details>}
            </div>
          );
        })}
        {products.length === 0 ? (
          <div className="glass rounded-[18px] p-8 text-center text-sm text-ink-muted">محصولی ثبت نشده است.</div>
        ) : null}
      </div>
    </div>
  );
}
