import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import { Classroom } from "@/components/courses/Classroom";
import { ApiError, serverFetch } from "@/lib/api";
import { getToken } from "@/lib/auth";
import type { ClassroomCourse } from "@/lib/courses";

export const metadata: Metadata = { title: "کلاس آموزش", robots: { index: false, follow: false } };

export default async function CoursePage({ params }: { params: Promise<{ courseId: string }> }) {
  const courseId = encodeURIComponent((await params).courseId);
  const token = await getToken();
  if (!token) redirect("/login?next=/dashboard/courses/" + courseId);
  try {
    const course = await serverFetch<ClassroomCourse>("/account/courses/" + courseId, { token });
    if (!course) notFound();
    return <Classroom course={course}/>;
  } catch (error) {
    if (!(error instanceof ApiError) || ![403, 410].includes(error.status)) throw error;
    return <section className="space-y-3" dir="rtl">
      <h1 className="text-2xl font-bold">{error.status === 410 ? "مهلت دسترسی پایان یافته است" : "دسترسی متوقف شده است"}</h1>
      {error.status === 410 && <Link className="block text-ice underline"
        href={"/dashboard/courses/" + courseId + "/certificate"}>نمایش گواهینامهٔ صادرشده</Link>}
      <Link className="text-ice underline" href="/dashboard/courses">بازگشت به دوره‌های من</Link>
    </section>;
  }
}
