export type Quiz = {
  passing_percent: number;
  questions: { prompt: string; options: string[] }[];
};

export type EditorQuiz = Omit<Quiz, "questions"> & {
  questions: { prompt: string; options: string[]; correct: number }[];
};

export type CourseSummary = {
  id: string;
  plan_id: string;
  title: string;
  instructor: string;
  instructor_bio: string;
  access_days: number;
};

export type CourseLibraryEntry = CourseSummary & {
  expires_at: string | null;
  expired: boolean;
};

type OutlineLesson = {
  id: string;
  title: string;
  preview: boolean;
  duration_seconds: number;
  body?: string;
  video_id?: string | null;
  caption_id?: string | null;
};

export type PublicCourse = CourseSummary & {
  chapters: { title: string; lessons: OutlineLesson[] }[];
  reviews: { rating: number; body: string }[];
};

export type StudentLesson = Required<OutlineLesson> & {
  quiz: Quiz | null;
  resources: { id: string; filename: string }[];
  playback_seconds: number;
  completed: boolean;
};

export type CourseQuestion = {
  id: string;
  body: string;
  answer: string;
  status: string;
};

export type ClassroomCourse = CourseSummary & {
  revision: number;
  expires_at: string | null;
  assessment: Quiz | null;
  chapters: { title: string; lessons: StudentLesson[] }[];
  questions: CourseQuestion[];
};

export type Certificate = {
  number: string;
  course_title: string;
  instructor: string;
  student_name: string;
  issued_at: string;
};

export type EditorLesson = Required<OutlineLesson> & {
  resources: string[];
  quiz: EditorQuiz | null;
};

export type CourseDraft = {
  expected_revision: number;
  title: string;
  instructor: string;
  instructor_bio: string;
  access_days: number;
  is_published: boolean;
  chapters: { title: string; lessons: EditorLesson[] }[];
  assessment: EditorQuiz | null;
};

export const courseMediaUrl = (courseId: string, lessonId: string, fileId: string) =>
  "/api/courses/" + [courseId, "lessons", lessonId, "media", fileId].map(encodeURIComponent).join("/");
