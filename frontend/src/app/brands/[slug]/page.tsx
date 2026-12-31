import { CatalogPage, landingFor, landingMetadata, type LandingProps } from "@/components/products/CatalogPage";

export async function generateMetadata({ params, searchParams }: LandingProps) {
  return landingMetadata("brands", (await params).slug, await searchParams);
}

export default async function Landing({ params, searchParams }: LandingProps) {
  const search = await searchParams;
  return <CatalogPage landing={await landingFor("brands", (await params).slug, search)} search={search}/>;
}
