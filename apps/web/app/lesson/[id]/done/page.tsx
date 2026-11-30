import type { Metadata } from "next";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import type { Me } from "@/lib/learn/types";
import { LessonDone } from "./LessonDone";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Lesson complete");

/** /lesson/[id]/done: the M2-06 summary. The player hands over the API's numbers. */
export default async function LessonDonePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  // Guests get the "Save your progress" prompt; a failed lookup just leaves it out.
  const me = (await hasSessionCookie()) ? await apiGet<Me>("/v1/me", { session: true }) : null;
  return <LessonDone lessonId={id} isGuest={me?.ok === true && me.data.kind === "guest"} />;
}
