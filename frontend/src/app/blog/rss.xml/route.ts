import { serverFetch } from "@/lib/api";
import { siteUrl } from "@/lib/seo";
import { store } from "@/lib/store";
import type { PostList } from "@/lib/types";

export const dynamic = "force-dynamic";

function escapeXml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

export async function GET() {
  const base = siteUrl();
  const list = await serverFetch<PostList>("/blog/posts?limit=30");
  const items = (list?.items ?? [])
    .map((post) => {
      const link = escapeXml(`${base}/blog/${encodeURIComponent(post.slug)}`);
      const parts = [
        `      <title>${escapeXml(post.title)}</title>`,
        `      <link>${link}</link>`,
        `      <guid isPermaLink="true">${link}</guid>`,
      ];
      if (post.published_at) parts.push(`      <pubDate>${new Date(post.published_at).toUTCString()}</pubDate>`);
      parts.push(`      <description>${escapeXml(post.excerpt)}</description>`);
      if (post.category) parts.push(`      <category>${escapeXml(post.category.name)}</category>`);
      return `    <item>\n${parts.join("\n")}\n    </item>`;
    })
    .join("\n");

  const blogUrl = escapeXml(`${base}/blog`);
  const rssUrl = escapeXml(`${base}/blog/rss.xml`);
  const lang = escapeXml(store.locale.split("-")[0] || "fa");
  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
  <channel>
    <title>${escapeXml(store.name)}</title>
    <link>${blogUrl}</link>
    <atom:link href="${rssUrl}" rel="self" type="application/rss+xml" />
    <description>${escapeXml(store.description)}</description>
    <language>${lang}</language>
    <lastBuildDate>${new Date().toUTCString()}</lastBuildDate>
${items}
  </channel>
</rss>`;

  return new Response(xml, {
    headers: {
      "Content-Type": "application/rss+xml; charset=utf-8",
      "Cache-Control": "public, max-age=600",
    },
  });
}
