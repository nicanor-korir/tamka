import { Banner, Icon, Sidebar, TabBar, TrustBadge } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Logo } from "@/components/Logo";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { GuidebookMarkdown } from "@/lib/guidebook/markdown";
import { langTagFor } from "@/lib/languages";
import { appNav } from "@/lib/learn/nav";
import type { CoursePath, Guidebook } from "@/lib/learn/types";
import { languageName } from "@/lib/lesson/language";
import styles from "./guide.module.css";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Unit guidebook");

/**
 * Unit guidebook (design/SCREENS.md → Unit guidebook). The text is the unit's `guidebook_md` from
 * content/ and the phrases are the unit's servable lexemes (GET /v1/units/{id}/guidebook); nothing
 * here is written by the app. With a session, the path adds the unit's current lesson to start.
 * Not built yet from the artboard: per-phrase audio and "Report a problem".
 */
export default async function GuidebookPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const guide = await apiGet<Guidebook>(`/v1/units/${encodeURIComponent(id)}/guidebook`);
  if (!guide.ok && guide.status === 404) notFound();
  if (!guide.ok) return <LoadError />;
  const { unit, markdown, phrases } = guide.data;

  const path = (await hasSessionCookie()) ? await apiGet<CoursePath>(`/v1/courses/${encodeURIComponent(unit.lang)}/path`, { session: true }) : null;
  const course = path?.ok ? path.data : null;
  const next = course?.units.find((u) => u.id === unit.id)?.lessons.find((l) => l.state === "current") ?? null;
  const nav = appNav("learn", course?.stats.reviews_due ?? 0, unit.lang);
  const name = languageName(unit.lang);
  const tag = langTagFor(unit.lang);
  const back = `/learn?lang=${encodeURIComponent(unit.lang)}`;

  return (
    <div className={styles.layout}>
      <header className={styles.sidebar}>
        <Logo size="sm" />
        <Sidebar items={nav.sidebar} label="App" />
      </header>

      <main id="main" className={styles.main}>
        <article className={styles.article}>
          <Link className={`tk-link ${styles.back}`} href={back}>
            <Icon name="chevron-left" />
            Back to your path
          </Link>

          <header className={styles.head}>
            <p className={styles.kicker}>
              {name} · Unit {unit.position} guidebook
            </p>
            <h1 className={styles.title}>{unit.title}</h1>
            {unit.subtitle ? <p className={styles.sub}>{unit.subtitle}</p> : null}
          </header>

          <div className={styles.prose}>
            <GuidebookMarkdown markdown={markdown} omitTitle={unit.title} tableClassName={styles.tableWrap} lang={tag} languageName={name} />
          </div>

          {phrases.length > 0 ? (
            <section className={styles.phrases} aria-labelledby="phrases-title">
              <h2 id="phrases-title" className={styles.sectionTitle}>
                Phrases in this unit
              </h2>
              <ul className={`tk-card ${styles.phraseList}`}>
                {phrases.map((p) => (
                  <li key={p.id} className={styles.phrase}>
                    <span className={styles.phraseText} lang={tag}>
                      {p.text}
                    </span>
                    <span className={styles.phraseGloss}>{p.gloss_en}</span>
                    <TrustBadge status={p.trust} />
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          {next ? (
            <div className={styles.actions}>
              <Link className="tk-btn tk-btn-primary" href={`/lesson/${encodeURIComponent(next.id)}`}>
                Start lesson: {next.title}
              </Link>
            </div>
          ) : null}
        </article>
      </main>

      <div className={styles.tabbar}>
        <TabBar items={nav.tabs} label="Tabs" />
      </div>
    </div>
  );
}

function LoadError() {
  return (
    <main id="main" className={styles.error}>
      <h1 className={styles.title}>We couldn&apos;t load this guidebook</h1>
      <Banner tone="error">The lesson service isn&apos;t answering right now.</Banner>
      <Link className="tk-btn tk-btn-primary" href="/learn">
        Back to your path
      </Link>
    </main>
  );
}
