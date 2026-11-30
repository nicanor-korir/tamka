import { Icon, PronunciationMeter, Tag, TrustBadge } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { LegalLinks } from "@/components/legal/LegalLinks";
import { Logo } from "@/components/Logo";
import { ThemeToggle } from "@/components/ThemeToggle";
// L-02 (kept apart from the landing imports below, which L-01 edits).
import { jsonLdScript, landingJsonLd } from "@/lib/jsonld";
import { DEFAULT_TITLE, publicMetadata, siteUrl } from "@/lib/seo";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { DEMO_LANGS, type Demo } from "@/lib/landing/demo";
import { BLURB, FALLBACK_LANGUAGES, GREETING, STATUS_LABEL, availability, isAvailable, langColorStyle, langTagFor, listOf, orderLanguages, type Language } from "@/lib/languages";
import { REVIEWERS_WANTED, REVIEW_SIGNUP_LANGS, helpReviewCopy, helpWantedCopy, reviewerJoinHref } from "@/lib/reviewers";
import { HeroSlider, type HeroSlide } from "./HeroSlider";
import styles from "./landing.module.css";

/** GET /v1/languages, or the fallback list when the API is down. */
async function languages(): Promise<Language[]> {
  const res = await apiGet<Language[]>("/v1/languages", { revalidate: 3600 });
  return orderLanguages(res.ok && res.data.length > 0 ? res.data : FALLBACK_LANGUAGES);
}

export async function generateMetadata(): Promise<Metadata> {
  const { available } = availability(await languages());
  const names = listOf(available.map((l) => l.name));
  const description = names
    ? `Voice-first lessons in ${names}, checked by native speakers before you see them.`
    : "Voice-first lessons in Kenya's languages, checked by native speakers before you see them.";
  // L-02: the layout's title template doesn't apply (`absolute`); canonical link.
  const meta = publicMetadata("/", DEFAULT_TITLE, description);
  return { ...meta, title: { absolute: DEFAULT_TITLE } };
}

const PIPELINE = [
  { step: "Draft", text: "A model drafts the exercise from a verified dictionary, not from memory.", tone: "ai" },
  { step: "Auto-check", text: "Back-translation, dictionary lookup and a confidence score filter out invented words.", tone: "ai" },
  { step: "Native review", text: "A speaker approves, fixes or rejects it, tagged by dialect.", tone: "review" },
  { step: "Your lesson", text: "Only now does it appear in your lesson, with its badge.", tone: "verified" },
] as const;

/**
 * M3-01 landing (design/SCREENS.md → Landing page `Main`). A Server Component; the client parts are
 * the theme toggle and the playable hero card (design pass: a real verified item from
 * GET /v1/demo/item, graded in the browser, nothing logged; L-01: one slide per live language). What's available is derived from
 * GET /v1/languages, never hard-coded.
 */
export default async function LandingPage() {
  // The demo's clip URL is signed for 1 h, so it's cached for half that. With a session it isn't
  // cached: the learner's "Native recordings only" applies to the sample too (M8-03).
  const demoOptions = (await hasSessionCookie()) ? { session: true } : { revalidate: 1800 };
  // L-01: one sample per live language in DEMO_LANGS, fetched in parallel; a language the API
  // doesn't list as core/beta, or that has no verified sample, gets no slide.
  const [all, ...demoRes] = await Promise.all([languages(), ...DEMO_LANGS.map((code) => apiGet<Demo>(`/v1/demo/item?lang=${encodeURIComponent(code)}`, demoOptions))]);
  const { available, soon, lead, heading } = availability(all);
  const live = new Set(available.map((l) => l.code));
  const slides: HeroSlide[] = demoRes.flatMap((res, i) =>
    res.ok && res.data.lesson.lang === DEMO_LANGS[i] && live.has(res.data.lesson.lang)
      ? [{ demo: res.data, lang: langTagFor(res.data.lesson.lang), color: langColorStyle(res.data.lesson.lang) }]
      : [],
  );
  const nandi = langTagFor("kln-nandi");
  const nandiAvailable = available.some((l) => l.code === "kln-nandi");

  return (
    <div className={styles.page}>
      {/* L-02: Organization, WebSite and one Course per available language (lib/jsonld.ts). */}
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: jsonLdScript(landingJsonLd(siteUrl(), available)) }} />
      <header className={styles.header}>
        <Logo />
        <nav aria-label="Main" className={styles.nav}>
          <a href="#how">How it works</a>
          <a href="#languages">Languages</a>
          <a href="#trust">How the AI is checked</a>
          <a href="#reviewers">For reviewers</a>
        </nav>
        <div className={styles.headerActions}>
          <ThemeToggle compact />
          <Link className="tk-btn tk-btn-ghost" href="/save?intent=login">
            Log in
          </Link>
          <Link className="tk-btn" href="/start">
            Get started
          </Link>
        </div>
      </header>

      <main id="main">
        <section className={styles.hero} aria-labelledby="hero-title">
          <div className={styles.heroCopy}>
            <TrustBadge status="verified" label="Every lesson checked by native speakers" />
            <h1 id="hero-title" className={styles.heroTitle}>
              Speak Kenya&apos;s languages the way people really talk.
            </h1>
            <p className={styles.lead}>{lead} Hear it, say it, and remember it with reviews timed to your memory.</p>
            <div className={styles.ctas}>
              <Link className={`tk-btn tk-btn-primary ${styles.bigBtn}`} href="/start">
                Start learning, it&apos;s free
              </Link>
              <a className={`tk-btn ${styles.bigBtn}`} href="#trust">
                See how the AI is checked
              </a>
            </div>
            <div className={styles.chipGroups}>
              {available.length > 0 ? <ChipRow label="Learn now" languages={available} /> : null}
              {soon.length > 0 ? <ChipRow label="On the way" languages={soon} soon /> : null}
            </div>
          </div>

          <div className={styles.heroArt}>
            <div className={styles.heroBackdrop} aria-hidden="true" />
            {slides.length > 0 ? (
              <HeroSlider slides={slides} />
            ) : (
              <section className={`tk-card ${styles.lessonCard}`} aria-label="Sample lesson">
                <h2 className={styles.cardTitle}>Try a lesson</h2>
                <p className={styles.sub}>Three minutes, no sign-up. Every word in it was checked by a native speaker.</p>
                <Link className="tk-btn tk-btn-block" href="/start">
                  Pick a language
                </Link>
              </section>
            )}
          </div>
        </section>

        <section id="how" className={styles.band} aria-labelledby="how-title">
          <div className={styles.container}>
            <div className={styles.sectionHead}>
              <h2 id="how-title" className={styles.h2}>
                Hear it. Say it. Keep it.
              </h2>
              <p className={styles.sub}>Each lesson mixes listening, speaking and recall. Three models work quietly behind it.</p>
            </div>
            <div className={styles.howGrid}>
              <article className={`tk-card ${styles.howCard}`}>
                <span className={styles.howIcon} data-tone="voice">
                  <Icon name="speaker" />
                </span>
                <h3 className={styles.h3}>1 · Listen</h3>
                <p>Real recordings from native speakers. Where none exist yet, a synthetic voice fills in, and it&apos;s labelled as synthetic.</p>
              </article>
              <article className={`tk-card ${styles.howCard}`}>
                <span className={styles.howIcon} data-tone="voice">
                  <Icon name="mic" />
                </span>
                <h3 className={styles.h3}>2 · Say it</h3>
                <p>Speak and compare yourself with a native speaker. Feedback on each syllable is coming, so you&apos;ll know exactly which sound to fix.</p>
                <PronunciationMeter
                  text="Chamgei (example)"
                  lang={nandi}
                  syllables={[
                    { text: "Cham", score: "good" },
                    { text: "gei", score: "close" },
                  ]}
                />
              </article>
              <article className={`tk-card ${styles.howCard}`}>
                <span className={styles.howIcon} data-tone="leaf">
                  <Icon name="clock" />
                </span>
                <h3 className={styles.h3}>3 · Keep it</h3>
                <p>A memory model learns how fast you forget each word and brings it back just before you would. Less review, more remembering.</p>
              </article>
            </div>
          </div>
        </section>

        <section id="languages" className={styles.container} aria-labelledby="languages-title">
          <h2 id="languages-title" className={styles.h2}>
            {heading}
          </h2>
          <ul className={styles.langGrid}>
            {all.map((lang) => {
              const greeting = GREETING[lang.code];
              const inner = (
                <>
                  <span className={`tk-lang ${styles.staticChip}`} style={langColorStyle(lang.code, lang.color_token)}>
                    <i aria-hidden="true" />
                    {lang.name}
                  </span>
                  {greeting && isAvailable(lang) ? (
                    <span className={styles.greeting} lang={langTagFor(lang.code)}>
                      “{greeting}”
                    </span>
                  ) : null}
                  <span className={styles.blurb}>{BLURB[lang.code]}</span>
                  <Tag>{STATUS_LABEL[lang.status]}</Tag>
                </>
              );
              return (
                <li key={lang.code}>
                  {isAvailable(lang) ? (
                    <Link className={`tk-card ${styles.langCard}`} href={`/start?lang=${encodeURIComponent(lang.code)}`}>
                      {inner}
                    </Link>
                  ) : (
                    <div className={`tk-card ${styles.langCard} ${styles.soon}`}>
                      {inner}
                      {REVIEWERS_WANTED.has(lang.code) ? (
                        <Link className={`tk-link ${styles.help}`} href={reviewerJoinHref(lang.code)}>
                          {helpWantedCopy(lang.name)}
                        </Link>
                      ) : null}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </section>

        <section id="trust" className={styles.sunken} aria-labelledby="trust-title">
          <div className={`${styles.container} ${styles.trustGrid}`}>
            <div className={styles.trustCopy}>
              <h2 id="trust-title" className={styles.h2}>
                AI you can check.
              </h2>
              <p className={styles.sub}>
                AI is still unreliable in Gĩkũyũ, Nandi and Sheng. So nothing it writes reaches a core lesson until a native speaker has approved it, and every
                sentence tells you where it came from.
              </p>
              <dl className={styles.badges}>
                <div>
                  <dt>
                    <TrustBadge status="verified" />
                  </dt>
                  <dd>Approved by a native speaker</dd>
                </div>
                <div>
                  <dt>
                    <TrustBadge status="pending_review" />
                  </dt>
                  <dd>Passed automatic checks, waiting for a speaker</dd>
                </div>
                <div>
                  <dt>
                    <TrustBadge status="ai_generated" />
                  </dt>
                  <dd>Extra practice only, never in core lessons</dd>
                </div>
              </dl>
            </div>
            <ol className={styles.pipeline} aria-label="How a sentence reaches your lesson">
              {PIPELINE.map((p, i) => (
                <li key={p.step} className="tk-card">
                  <span className={styles.stepNum} data-tone={p.tone} aria-hidden="true">
                    {i + 1}
                  </span>
                  <div>
                    <p className={styles.stepTitle}>{p.step}</p>
                    <p className={styles.stepText}>{p.text}</p>
                  </div>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section id="reviewers" className={styles.container} aria-labelledby="reviewers-title">
          <div className={`tk-card ${styles.reviewerCard}`}>
            <div>
              <h2 id="reviewers-title" className={styles.h2small}>
                Speak Gĩkũyũ, Nandi or Sheng? Help check the course.
              </h2>
              <p className={styles.sub}>Review a few sentences a day from your phone. Your name goes on every item you approve.</p>
              <ul className={styles.joinLinks} aria-label="Offer to review a language">
                {REVIEW_SIGNUP_LANGS.map((code) => (
                  <li key={code}>
                    <Link className={`tk-link ${styles.help}`} href={reviewerJoinHref(code)}>
                      {helpReviewCopy(all.find((l) => l.code === code)?.name ?? code)}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
            <Link className="tk-btn" href={reviewerJoinHref()}>
              Become a reviewer
            </Link>
          </div>
        </section>

        <section className={styles.dark} aria-labelledby="cta-title">
          <div className={`${styles.container} ${styles.ctaBand}`}>
            <h2 id="cta-title" className={styles.h2}>
              {nandiAvailable ? (
                <>
                  Five minutes a day. Start with “<span lang={nandi}>Chamgei</span>”.
                </>
              ) : (
                "Five minutes a day. Start today."
              )}
            </h2>
            <Link className={`tk-btn tk-btn-primary ${styles.bigBtn}`} href={nandiAvailable ? "/start?lang=kln-nandi" : "/start"}>
              Start learning
            </Link>
          </div>
        </section>
      </main>

      <footer className={styles.footer}>
        <p>
          <b lang={nandi}>Saisere!</b> See you tomorrow. · © Tamka, a portfolio project in low-resource language AI
        </p>
        <LegalLinks />
      </footer>
    </div>
  );
}

/**
 * One row of hero language chips with its label (design pass item 3). Available and coming-soon
 * languages get their own rows, so no chip sits alone on a line; coming-soon chips are dashed and
 * muted, as on /lexicon. Static (not links): the cards below are the way in.
 */
function ChipRow({ label, languages, soon = false }: { label: string; languages: Language[]; soon?: boolean }) {
  return (
    <div className={styles.chipRow}>
      <p className={styles.chipLabel} aria-hidden="true">
        {label}
      </p>
      <ul className={styles.chips} aria-label={label}>
        {languages.map((lang) => (
          <li
            key={lang.code}
            className={`tk-lang ${styles.staticChip} ${soon ? "is-soon" : ""}`}
            style={langColorStyle(lang.code, lang.color_token)}
            data-status={lang.status}
          >
            <i aria-hidden="true" />
            {lang.name}
            {lang.status === "beta" ? <small>Beta</small> : null}
          </li>
        ))}
      </ul>
    </div>
  );
}
