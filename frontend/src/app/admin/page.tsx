import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { AdminPanel, Replacements } from "@/components/admin/AdminPanel";
import { SupportManager } from "@/components/admin/SupportManager";
import { ProductsManager } from "@/components/admin/ProductsManager";
import { CatalogTools } from "@/components/admin/CatalogTools";
import { ManageCatalog } from "@/components/store/StoreForms";
import { NotificationsManager } from "@/components/admin/NotificationsManager";
import { ReviewsManager } from "@/components/admin/ReviewsManager";
import { BlogManager } from "@/components/admin/BlogManager";
import { Customers } from "@/components/admin/Customers";
import { Staff } from "@/components/admin/Staff";
import { Orders } from "@/components/admin/Orders";
import { Inventory } from "@/components/admin/Inventory";
import { ImportManager } from "@/components/admin/ImportManager";
import { Reports } from "@/components/admin/Reports";
import { MerchantSettings } from "@/components/admin/MerchantSettings";
import { ExperienceManager } from "@/components/admin/ExperienceManager";
import { PromotionCampaigns } from "@/components/admin/PromotionCampaigns";
import { RetentionManager } from "@/components/admin/RetentionManager";
import { StorefrontManager } from "@/components/admin/StorefrontManager";
import { IndustryManager } from "@/components/admin/IndustryManager";
import CourseManager from "@/components/courses/CourseManager";
import { DownloadReport } from "@/components/digital/DownloadReport";
import { adminCatalog } from "@/lib/adminCatalog";
import { getCurrentUser, getToken } from "@/lib/auth";
import { serverFetch } from "@/lib/api";
import { permitted, type MerchantData } from "@/lib/merchant";
import { classic, english } from "@/lib/store";
import "./merchant.css";

export const metadata: Metadata = { title:"مدیریت فروشگاه",robots:{index:false,follow:false} };
export const dynamic = "force-dynamic";

export default async function AdminPage({searchParams}:{searchParams:Promise<Record<string,string|string[]|undefined>>}) {
  const [user,token,search]=await Promise.all([getCurrentUser(),getToken(),searchParams]);
  if (!user || !token || !(user.is_admin || (classic&&user.is_support))) notFound();
  const permissions=user.permissions;
  const data=user.is_admin ? await serverFetch<MerchantData>("/admin/merchant",{token}) : null;
  if (user.is_admin&&!data) notFound();
  const allowed=data?permitted(permissions,data.modules):["support"];
  const query=typeof search.q==="string"?search.q.slice(0,120):"";
  const section=typeof search.section==="string"?search.section:
    query?"orders":search.catalog!==undefined||search.catalogPage!==undefined?"catalog":
    english&&allowed.includes("catalog")?"catalog":allowed[0];
  if (!allowed.includes(section)) notFound();
  const props={permissions,query,queue:typeof search.queue==="string"?search.queue:"",imports:!!data?.modules.imports};
  async function screen(){
    switch(section){
      case "catalog": {
        const catalog=await adminCatalog(search,token);
        return <><CatalogTools {...catalog}/>
          {english&&permissions.includes("inventory")?<div className="merchant m-card" dir="ltr">
            <ManageCatalog products={catalog.products} canStock/></div>:
            <ProductsManager products={catalog.products} permissions={permissions}/>}</>;
      }
      case "orders":return <Orders {...props}/>;
      case "industry": {
        const catalog = permissions.includes("catalog") ? await adminCatalog(search,token) : null;
        const pageLink = (page:number)=>"/admin?section=industry&catalogPage="+page+"&catalog="+encodeURIComponent(catalog?.query || "");
        return <>
          {catalog && <form className="m-row" action="/admin">
            <input type="hidden" name="section" value="industry"/>
            <label>جستجوی کالا<input type="search" name="catalog" defaultValue={catalog.query}/></label>
            <button className="m-btn">جستجو</button>
            {catalog.page>1 && <a href={pageLink(catalog.page-1)}>قبلی</a>}
            {catalog.more && <a href={pageLink(catalog.page+1)}>بعدی</a>}
          </form>}
          <IndustryManager products={catalog?.products || []} permissions={permissions}/>
        </>;
      }
      case "courses":return <CourseManager canManageEnrollments={permissions.includes("orders")}/>;
      case "digital":return <DownloadReport/>;
      case "grocery":return <a href="/admin/grocery">مدیریت خواربار و ارسال محلی</a>;
      case "customers":return <Customers {...props}/>;
      case "inventory":return <Inventory {...props}/>;
      case "imports":return <ImportManager permissions={permissions}/>;
      case "staff":return <Staff {...props}/>;
      case "settings":return <MerchantSettings/>;
      case "blog":return <BlogManager/>;
      case "reviews":return <ReviewsManager/>;
      case "content":return <StorefrontManager canEditUrls={permissions.includes("catalog")} canReport={permissions.includes("analytics")}/>;
      case "experience":return <ExperienceManager/>;
      case "campaigns":return <PromotionCampaigns canReport={permissions.includes("analytics")}/>;
      case "retention":return <RetentionManager/>;
      case "notifications":return <NotificationsManager failed={props.queue==="failed"}/>;
      case "support":return <SupportManager/>;
      case "replacements":return <Replacements/>;
      default:return <Reports data={data!} permissions={permissions} full={section==="reports"}/>;
    }
  }
  return <AdminPanel data={data} allowed={allowed} section={section} account={user.first_name||user.email||user.phone||"مدیر فروشگاه"}>
    {await screen()}
  </AdminPanel>;
}

