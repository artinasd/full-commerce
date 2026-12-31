import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import { serverFetch } from "@/lib/api";
import { getToken } from "@/lib/auth";
import type { CourseLibraryEntry } from "@/lib/courses";
import { date } from "@/lib/store";

export const metadata: Metadata = { title: "دوره‌های من", robots: { index: false, follow: false } };

export default async function CourseLibrary() {
  const token = await getToken();
  if (!token) redirect("/login?next=/dashboard/courses");
  const courses = await serverFetch<CourseLibraryEntry[]>("/account/courses", { token });
  if (!courses) notFound();
  return <section className="space-y-4" dir="rtl">
    <h1 className="text-2xl font-bold">دوره‌های من</h1>
    {!courses.length && <p>هنوز دوره‌ای در کتابخانهٔ آموزشی شما ثبت نشده است.</p>}
    <ul className="grid gap-3 sm:grid-cols-2">
      {courses.map(course => <li className="glass space-y-3 rounded-xl p-4" key={course.id}>
        <h2 className="text-lg font-bold">{course.title}</h2>
        <p>{course.instructor}</p>
        <p>{course.expires_at ? (course.expired ? "پایان دسترسی " : "مهلت دسترسی تا ") + date(course.expires_at) : "دسترسی دائمی"}</p>
        <Link className="text-ice underline" href={"/dashboard/courses/" + course.id}>مشاهدهٔ دوره</Link>
      </li>)}
    </ul>
  </section>;
}
