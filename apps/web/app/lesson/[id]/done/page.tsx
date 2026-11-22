import type { Metadata } from "next";
import { LessonDone } from "./LessonDone";

export const metadata: Metadata = { title: "Lesson complete · Tamka" };

/** /lesson/[id]/done: the M2-06 summary. The player hands over the API's numbers. */
export default async function LessonDonePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <LessonDone lessonId={id} />;
}
