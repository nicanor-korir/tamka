import { Icon, PronunciationMeter, Tag, TrustBadge } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { Logo } from "@/components/Logo";
import { ThemeToggle } from "@/components/ThemeToggle";
import { apiGet } from "@/lib/api-server";
import { BLURB, FALLBACK_LANGUAGES, GREETING, STATUS_LABEL, isAvailable, langColorStyle, langTagFor, orderLanguages, type Language } from "@/lib/languages";
import { REVIEWERS_WANTED, helpWantedCopy, reviewerJoinHref } from "@/lib/reviewers";
import styles from "./landing.module.css";

export const metadata: Metadata = {
  title: "Tamka: speak Kenya's languages",
  description: "Voice-first lessons in Kiswahili, Gĩkũyũ and Nandi, checked by native speakers before you see them.",
};

/** The hero card's exercise: kln-nandi.u01.l01.i02 in content/ (verified). */
const HERO_OPTIONS = [
  { text: "Hello", correct: false },
  { text: "How are you doing?", correct: true },
  { text: "Bye bye", correct: false },
];

const PIPELINE = [
  { step: "Draft", text: "A model drafts the exercise from a verified dictionary, not from memory.", tone: "ai" },
  { step: "Auto-check", text: "Back-translation, dictionary lookup and a confidence score filter out invented words.", tone: "ai" },
  { step: "Native review", text: "A speaker approves, fixes or rejects it, tagged by dialect.", tone: "review" },
  { step: "Your lesson", text: "Only now does it appear in your lesson, with its badge.", tone: "verified" },
] as const;

/**
 * M3-01 landing (design/SCREENS.md → Landing page `Main`). A Server Component with no client
 * JavaScript of its own except the theme toggle; everything else is links and static markup.
 */
export default async function LandingPage() {
  const res = await apiGet<Language[]>("/v1/languages", { revalidate: 3600 });
  const languages = orderLanguages(res.ok && res.data.length > 0 ? res.data : FALLBACK_LANGUAGES);
  const nandi = langTagFor("kln-nandi");

  return (
    <div className={styles.page}>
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
            <p className={styles.lead}>
              Five-minute, voice-first lessons in Kiswahili, Gĩkũyũ and Nandi, with Sheng and Kenyan English on the way. Hear it, say it, and remember it with
              reviews timed to your memory.
            </p>
            <div className={styles.ctas}>
              <Link className={`tk-btn tk-btn-primary ${styles.bigBtn}`} href="/start">
                Start learning, it&apos;s free
              </Link>
              <a className={`tk-btn ${styles.bigBtn}`} href="#trust">
                See how the AI is checked
              </a>
            </div>
            <ul className={styles.chips} aria-label="Languages">
              {languages.map((lang) => (
                <li key={lang.code} className={`tk-lang ${styles.staticChip}`} style={langColorStyle(lang.code, lang.color_token)}>
                  <i aria-hidden="true" />
                  {lang.name}
                </li>
              ))}
            </ul>
          </div>

          <div className={styles.heroArt}>
            <div className={styles.heroBackdrop} aria-hidden="true" />
            <section className={`tk-card ${styles.lessonCard}`} aria-label="Sample lesson">
              <div className={styles.cardTop} aria-hidden="true">
                <span className="tk-progress">
                  <span style={{ width: "45%" }} />
                </span>
              </div>
              <p className={styles.kicker}>Nandi · Greetings · example</p>
              <h2 id="sample-title" className={styles.cardTitle}>
                What does this mean?
              </h2>
              <p className={styles.sampleTarget} lang={nandi}>
                Iamunee?
              </p>
              <ol className={styles.sampleOptions} aria-label="Answers">
                {HERO_OPTIONS.map((option, i) => (
                  <li key={option.text} className={`tk-option ${styles.staticOption} ${option.correct ? "is-correct" : ""}`}>
                    <kbd aria-hidden="true">{i + 1}</kbd>
                    {option.text}
                    {option.correct ? (
                      <span className="tk-state">
                        <Icon name="check" />
                        Correct
                      </span>
                    ) : null}
                  </li>
                ))}
              </ol>
              <div className={styles.cardFoot}>
                <TrustBadge status="verified" />
                <span>Approved by a native speaker</span>
              </div>
            </section>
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
            Five languages to start
          </h2>
          <ul className={styles.langGrid}>
            {languages.map((lang) => {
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
            </div>
            <Link className="tk-btn" href={reviewerJoinHref()}>
              Become a reviewer
            </Link>
          </div>
        </section>

        <section className={styles.dark} aria-labelledby="cta-title">
          <div className={`${styles.container} ${styles.ctaBand}`}>
            <h2 id="cta-title" className={styles.h2}>
              Five minutes a day. Start with “<span lang={nandi}>Chamgei</span>”.
            </h2>
            <Link className={`tk-btn tk-btn-primary ${styles.bigBtn}`} href="/start?lang=kln-nandi">
              Start learning
            </Link>
          </div>
        </section>
      </main>

      <footer className={styles.footer}>
        <p>
          <b lang={nandi}>Saisere!</b> See you tomorrow. · © Tamka, a portfolio project in low-resource language AI
        </p>
      </footer>
    </div>
  );
}
