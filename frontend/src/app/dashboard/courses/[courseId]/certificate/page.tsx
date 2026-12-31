import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import { PrintCertificate } from "@/components/courses/PrintCertificate";
import { ApiError, serverFetch } from "@/lib/api";
import { getToken } from "@/lib/auth";
import type { Certificate } from "@/lib/courses";
import { date, store } from "@/lib/store";

export const metadata: Metadata = { title: "گواهینامهٔ پایان دوره", robots: { index: false, follow: false } };

export default async function CourseCertificate({ params }: { params: Promise<{ courseId: string }> }) {
  const token = await getToken();
  const courseId = encodeURIComponent((await params).courseId);
  if (!token) redirect("/login?next=/dashboard/courses/" + courseId + "/certificate");
  let certificate;
  try {
    certificate = await serverFetch<Certificate>("/account/courses/" + courseId + "/certificate", { token });
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 403) throw error;
    certificate = null;
  }
  if (!certificate) notFound();
  return <section>
    <style>{`@media print {
      body:has(.course-certificate) * { visibility: hidden }
      body:has(.course-certificate) .course-certificate,
      body:has(.course-certificate) .course-certificate * { visibility: visible }
      .course-certificate { position: absolute; inset: 20mm 10mm auto; color: black !important; background: white !important }
    }`}</style>
    <div dir="rtl" className="course-certificate space-y-5 rounded-xl border-2 border-current/30 p-6 text-center sm:p-10">
      <p className="font-bold">{store.name}</p>
      <h1 className="text-3xl font-bold">گواهینامهٔ پایان دوره</h1>
      <p>{certificate.student_name} دورهٔ «{certificate.course_title}» را به پایان رسانده است.</p>
      <p>مدرس {certificate.instructor}</p>
      <p>{date(certificate.issued_at)}</p>
      <p className="break-all font-mono text-sm"><bdi>{certificate.number}</bdi></p>
    </div>
    <div className="mt-4 flex flex-wrap items-center gap-4 print:hidden">
      <PrintCertificate/>
      <Link className="text-ice underline" href={"/dashboard/courses/" + courseId}>بازگشت به دوره</Link>
    </div>
  </section>;
}
