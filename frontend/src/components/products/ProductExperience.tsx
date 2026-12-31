import { serverFetch } from "@/lib/api";
import { productExperiencePath, type Question, type RecommendationKind, type Recommendations } from "@/lib/experience";
import { english } from "@/lib/store";
import { ExperienceGrid } from "./ExperienceGrid";
import { ProductQuestions } from "./ProductQuestions";

const groups: { key: RecommendationKind; fa: string; en: string }[] = [
  { key: "complementary", fa: "محصولات مکمل", en: "Complementary products" },
  { key: "together", fa: "محصولاتی که با هم خریداری شده‌اند", en: "Bought together" },
  { key: "related", fa: "محصولات مرتبط", en: "Related products" },
];

export async function ProductExperience({ slug, signedIn }: { slug: string; signedIn: boolean }) {
  const path = productExperiencePath(slug);
  const [recommendations, questions] = await Promise.all([
    serverFetch<Recommendations>(path + "/recommendations").catch(() => null),
    serverFetch<Question[]>(path + "/questions").catch(() => null),
  ]);
  return <div className="mt-12 space-y-12">
    {questions && <ProductQuestions slug={slug} initial={questions} signedIn={signedIn} />}
    {recommendations && groups.map(group => recommendations[group.key].length > 0 &&
      <section key={group.key} aria-labelledby={"experience-" + group.key} className="space-y-4">
        <h2 id={"experience-" + group.key} className="text-xl font-bold">{english ? group.en : group.fa}</h2>
        <ExperienceGrid products={recommendations[group.key]} />
      </section>,
    )}
  </div>;
}
