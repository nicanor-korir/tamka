import { ProgressBar, Tag } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { Logo } from "@/components/Logo";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { languageName } from "@/lib/lesson/language";
import { privateMetadata } from "@/lib/seo";
import { lessonsHref, pendingUnits, signedLabel, type SignoffList } from "@/lib/trust/signoff";
import desk from "../reviewer.module.css";
import { SignoffGate } from "./SignoffGate";
import styles from "./lessons.module.css";

export const metadata: Metadata = privateMetadata("Lesson sign-off");

const LOGIN = "/save?intent=login";

type Params = Record<string, string | string[] | undefined>;

/**
 * /reviewer/lessons (R-14): the lessons of a language you lead, unit by unit, with how many items
 * wait, and a "Review lesson" link to sign each one off (docs/07 → Signing off a lesson). Leads
 * only: anyone else gets the gate. `?lang=` (default: the first language you lead), `?show=pending`
 * (only lessons with items waiting). Server-rendered; no client JavaScript of its own.
 */
export default async function LessonsRoute({ searchParams }: { searchParams: Promise<Params> }) {
  const params = await searchParams;
  if (!(await hasSessionCookie())) redirect(LOGIN);
  const lang = typeof params.lang === "string" ? params.lang : "";
  const pendingOnly = params.show === "pending";
  const res = await apiGet<SignoffList>(`/v1/reviewer/lessons${lang ? `?lang=${encodeURIComponent(lang)}` : ""}`, { session: true });
  if (!res.ok) return <SignoffGate status={res.status} code={res.code} />;
  const list = res.data;
  const name = languageName(list.lang);
  const units = pendingOnly ? pendingUnits(list.units) : list.units;
  const waiting = list.lessons - list.signed;

  return (
    <div className={desk.page}>
      <header className={desk.top}>
        <div className={`${desk.container} ${desk.topInner}`}>
          <Logo size="sm" href="/learn" />
          <h1 className={styles.title}>Lesson sign-off</h1>
          <span className={desk.role}>{name} lead</span>
          <Link className="tk-btn" href={`/reviewer?lang=${encodeURIComponent(list.lang)}`}>
            Back to the desk
          </Link>
          <div className={desk.left}>
            <p>{signedLabel(list.signed, list.lessons)}</p>
            <ProgressBar className={desk.sessionBar} value={list.signed} max={Math.max(list.lessons, 1)} label={signedLabel(list.signed, list.lessons)} />
          </div>
        </div>
      </header>

      <main id="main" className={`${desk.container} ${styles.main}`}>
        <p className={styles.lede}>
          Open a lesson to see every item on one screen, drop any that are wrong, then approve the rest in one step. Each item is still recorded as
          your own decision.
        </p>
        <nav className={styles.filters} aria-label="Lesson filters">
          {list.leads.length > 1 ? (
            <ul className={styles.filterList} aria-label="Language">
              {list.leads.map((code) => (
                <li key={code}>
                  <Link className="tk-btn" href={lessonsHref(code, pendingOnly)} aria-current={code === list.lang ? "page" : undefined}>
                    {languageName(code)}
                  </Link>
                </li>
              ))}
            </ul>
          ) : null}
          <ul className={styles.filterList} aria-label="Show">
            <li>
              <Link className="tk-btn" href={lessonsHref(list.lang, true)} aria-current={pendingOnly ? "page" : undefined}>
                Waiting ({waiting})
              </Link>
            </li>
            <li>
              <Link className="tk-btn" href={lessonsHref(list.lang, false)} aria-current={pendingOnly ? undefined : "page"}>
                All lessons ({list.lessons})
              </Link>
            </li>
          </ul>
        </nav>

        {units.length === 0 ? (
          <p className={styles.empty}>{pendingOnly ? `Every ${name} lesson is signed. Thank you!` : `No ${name} lessons yet.`}</p>
        ) : (
          units.map((unit) => (
            <section key={unit.id} className={styles.unit} aria-labelledby={`unit-${unit.id}`}>
              <h2 id={`unit-${unit.id}`} className={styles.unitTitle}>
                Unit {unit.position}: {unit.title}
              </h2>
              <ol className={styles.lessonList}>
                {unit.lessons.map((lesson) => (
                  <li key={lesson.id} className={styles.lessonRow} data-lesson-id={lesson.id}>
                    <div className={styles.lessonText}>
                      <span className={styles.lessonName}>
                        Lesson {lesson.position}: {lesson.title}
                      </span>
                      <span className={desk.tags}>
                        {lesson.signed ? <Tag>Signed</Tag> : <Tag>{lesson.pending} pending</Tag>}
                        <Tag>{lesson.verified} verified</Tag>
                        {lesson.rejected > 0 ? <Tag>{lesson.rejected} rejected</Tag> : null}
                      </span>
                    </div>
                    <Link
                      className={lesson.signed ? "tk-btn" : "tk-btn tk-btn-primary"}
                      href={`/reviewer/lessons/${encodeURIComponent(lesson.id)}`}
                      aria-label={`${lesson.signed ? "Open" : "Review"} lesson ${lesson.position}: ${lesson.title}`}
                    >
                      {lesson.signed ? "Open lesson" : "Review lesson"}
                    </Link>
                  </li>
                ))}
              </ol>
            </section>
          ))
        )}
      </main>
    </div>
  );
}
