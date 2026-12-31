import { Markdown } from "@/components/blog/Markdown";
import { serverFetch } from "@/lib/api";
import { courseMediaUrl, type PublicCourse } from "@/lib/courses";
import { industryEnabled, number } from "@/lib/store";

export async function CourseOffer({ productId }: { productId: string }) {
  if (!industryEnabled("courses")) return null;
  const courses = await serverFetch<PublicCourse[]>("/courses/products/" + encodeURIComponent(productId));
  if (!courses?.length) return null;
  return <section className="stack" dir="rtl" aria-label="برنامهٔ دوره‌های آموزشی">
    {courses.map(course => <article key={course.id} className="box stack">
      <header className="stack">
        <h2>{course.title}</h2>
        <p>مدرس {course.instructor} · {course.access_days ? number(course.access_days) + " روز دسترسی" : "دسترسی دائمی"}</p>
        {course.instructor_bio && <Markdown content={course.instructor_bio}/>}
        <a href={"?plan=" + encodeURIComponent(course.plan_id)}>انتخاب این دوره در گزینه‌های خرید</a>
      </header>
      {course.chapters.map((chapter, index) => <details key={index} className="rounded-lg border border-current/15 p-3">
        <summary className="cursor-pointer font-semibold">{chapter.title} · {number(chapter.lessons.length)} درس</summary>
        <ul className="mt-3 space-y-3">
          {chapter.lessons.map(lesson => <li key={lesson.id}>
            {lesson.preview ? <details className="rounded-lg bg-[var(--surface-2)] p-3">
              <summary className="cursor-pointer">{lesson.title} · پیش‌نمایش رایگان</summary>
              {lesson.body && <div className="mt-3"><Markdown content={lesson.body}/></div>}
              {lesson.video_id && <video className="mt-3 w-full rounded-lg bg-black" controls preload="none"
                aria-label={lesson.title} src={courseMediaUrl(course.id, lesson.id, lesson.video_id)}>
                {lesson.caption_id && <track kind="captions" label="فارسی" srcLang="fa"
                  src={courseMediaUrl(course.id, lesson.id, lesson.caption_id)}/>}
              </video>}
            </details> : <span>{lesson.title}</span>}
          </li>)}
        </ul>
      </details>)}
      {course.reviews.length > 0 && <section className="stack">
        <h3>دیدگاه دانشجویان</h3>
        {course.reviews.map((review, index) => <p key={index}><strong>{number(review.rating)} از ۵</strong> · {review.body}</p>)}
      </section>}
    </article>)}
  </section>;
}
