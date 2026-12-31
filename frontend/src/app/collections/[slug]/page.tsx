import { CatalogPage, landingFor, landingMetadata, type LandingProps } from "@/components/products/CatalogPage";

export async function generateMetadata({ params, searchParams }: LandingProps) {
  return landingMetadata("collections", (await params).slug, await searchParams);
}

export default async function Landing({ params, searchParams }: LandingProps) {
  const search = await searchParams;
  return <CatalogPage landing={await landingFor("collections", (await params).slug, search)} search={search}/>;
}
