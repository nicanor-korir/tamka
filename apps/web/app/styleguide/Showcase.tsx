import {
  Banner,
  Button,
  ExerciseOption,
  FeedbackSheet,
  IconButton,
  LanguageChip,
  PathNode,
  ProgressBar,
  PronunciationMeter,
  Sidebar,
  SpeakerButton,
  Stat,
  Switch,
  TabBar,
  Tag,
  TrustBadge,
  VoiceOrb,
  WordCard,
  type NavItem,
} from "@tamka/ui";
import type { ReactNode } from "react";
import styles from "./styleguide.module.css";

/*
 * Every Kenyan-language string below is copied from content/ (lexicon and unit files) with the
 * trust status recorded there. Do not add new target-language text here; add it to content/ first.
 */

function Section({ title, cls, children }: { title: string; cls: string; children: ReactNode }) {
  return (
    <section className={styles.section}>
      <h3>
        {title} <code>{cls}</code>
      </h3>
      {children}
    </section>
  );
}

const TYPE_TOKENS = ["display-l", "heading", "title", "target", "body-l", "body", "label", "caption", "data"] as const;

export function Showcase({ theme }: { theme: "light" | "dark" }) {
  const nav: NavItem[] = [
    { href: "#learn", label: "Learn", icon: "home", active: true },
    { href: "#review", label: "Review", icon: "clock", count: 18 },
    { href: "#speak", label: "Speak", icon: "mic" },
    { href: "#lexicon", label: "Lexicon", icon: "book" },
    { href: "#progress", label: "Progress", icon: "chart" },
    { href: "#profile", label: "Profile", icon: "user" },
  ];
  const tabs: NavItem[] = [
    { href: "#learn", label: "Learn", icon: "home", active: true },
    { href: "#review", label: "Review", icon: "clock", count: 18 },
    { href: "#lexicon", label: "Lexicon", icon: "book" },
    { href: "#profile", label: "Profile", icon: "user" },
  ];

  return (
    <>
      <Section title="Type" cls="--text-*">
        <div className={styles.col}>
          {TYPE_TOKENS.map((t) => (
            <span key={t} style={{ font: `var(--text-${t})` }}>
              {t === "target" ? <span lang="ki">Wĩ mwega?</span> : `text-${t}`}
            </span>
          ))}
        </div>
      </Section>

      <Section title="Button" cls="tk-btn">
        <div className={styles.row}>
          <Button variant="primary">Check</Button>
          <Button>Skip</Button>
          <Button variant="correct">Continue</Button>
          <Button variant="incorrect">Got it</Button>
          <Button variant="almost">Continue</Button>
          <Button variant="ghost">Can&apos;t listen now</Button>
          <Button variant="primary" disabled>
            Check
          </Button>
        </div>
        <div className={styles.col} style={{ marginTop: "var(--space-3)" }}>
          <Button variant="primary" block>
            Start lesson
          </Button>
        </div>
      </Section>

      <Section title="IconButton" cls="tk-icon-btn">
        <div className={styles.row}>
          <SpeakerButton text="Habari yako?" />
          <IconButton icon="mic" label="Record" voice />
        </div>
      </Section>

      <Section title="LanguageChip" cls="tk-lang">
        <div className={styles.row}>
          <LanguageChip lang="en-KE" name="Kenyan English" />
          <LanguageChip lang="sw" name="Kiswahili" pressed />
          <LanguageChip lang="sheng" name="Sheng" />
          <LanguageChip lang="ki" name="Gĩkũyũ" />
          <LanguageChip lang="kln-nandi" name="Nandi" family="Kalenjin" />
        </div>
      </Section>

      <Section title="ExerciseOption" cls="tk-option">
        <div className={styles.col}>
          <ExerciseOption keyHint={1}>Good night</ExerciseOption>
          <ExerciseOption keyHint={2} status="selected">
            Are you well?
          </ExerciseOption>
          <ExerciseOption keyHint={3} status="correct">
            Thank you
          </ExerciseOption>
          <ExerciseOption keyHint={4} status="incorrect">
            Goodbye
          </ExerciseOption>
          <ExerciseOption keyHint={1} lang="ki" style={{ font: "var(--text-target)" }}>
            Nĩ wega
          </ExerciseOption>
        </div>
      </Section>

      <Section title="FeedbackSheet" cls="tk-feedback">
        <div className={styles.col} style={{ maxWidth: "none" }}>
          <FeedbackSheet result="correct" title={<span lang="sw">Nzuri!</span>} actionLabel="Continue">
            Good. <b lang="ki">Wĩ mwega?</b> means &ldquo;Are you well?&rdquo;
          </FeedbackSheet>
          <FeedbackSheet result="almost" title="Almost: mind the tilde" actionLabel="Continue">
            Accepted. Next time write <b lang="ki">Nĩ wega</b>.
          </FeedbackSheet>
          <FeedbackSheet result="incorrect" title="Not this one" actionLabel="Got it">
            Correct answer: <b lang="ki">Nĩ wega</b> (thank you)
          </FeedbackSheet>
        </div>
      </Section>

      <Section title="ProgressBar and Stat" cls="tk-progress, tk-stat">
        <div className={styles.row}>
          <div style={{ flex: "1 1 200px", display: "flex" }}>
            <ProgressBar value={3} max={5} />
          </div>
          <Stat kind="streak" value={12} />
          <Stat kind="xp" value={340} />
        </div>
      </Section>

      <Section title="PathNode" cls="tk-node">
        <div className={styles.path}>
          <PathNode title="Saying hello" status="done" />
          <PathNode title="Names, yes and no" status="current" />
          <PathNode title="Numbers 1–5" status="locked" />
        </div>
      </Section>

      <Section title="TrustBadge" cls="tk-trust">
        <div className={styles.row}>
          <TrustBadge status="verified" />
          <TrustBadge status="pending_review" />
          <TrustBadge status="ai_generated" />
        </div>
      </Section>

      <Section title="WordCard and Tag" cls="tk-word, tk-tag">
        <div className={styles.row} style={{ alignItems: "flex-start" }}>
          <WordCard term="Habari yako?" lang="sw" gloss="How are you? (lit. your news?)" tags={["Kiswahili", "standard"]} trust="verified" />
          <WordCard term="Chamgei" lang="kln" gloss="hello" tags={["Nandi", "Kalenjin"]} trust="verified" />
          <WordCard term="Wĩ mwega?" lang="ki" gloss="Are you well? (everyday greeting)" tags={["Gĩkũyũ", "standard"]} trust="pending_review" />
        </div>
        <div className={styles.row} style={{ marginTop: "var(--space-3)" }}>
          <Tag>Dialect: nandi</Tag>
          <Tag>In use · Nov 2026</Tag>
        </div>
      </Section>

      <Section title="PronunciationMeter (v2)" cls="tk-pron, tk-syl">
        <div className={styles.row} style={{ gap: "var(--space-6)" }}>
          <IconButton icon="mic" label="Record" voice />
          <PronunciationMeter
            text="Chamgei"
            lang="kln"
            syllables={[
              { text: "Cham", score: "good" },
              { text: "gei", score: "close" },
            ]}
          />
          <PronunciationMeter text="Chamgei" lang="kln" syllables={[{ text: "Chamgei", score: "miss" }]} />
        </div>
      </Section>

      <Section title="VoiceOrb (v2)" cls="tk-orb">
        <div className={styles.row} style={{ gap: "var(--space-12)", padding: "var(--space-8) var(--space-4)" }}>
          <VoiceOrb state="ready" />
          <VoiceOrb state="listening" />
          <VoiceOrb state="thinking" />
          <VoiceOrb state="speaking" />
        </div>
      </Section>

      <Section title="Switch" cls="tk-switch">
        <div className={styles.col}>
          <Switch label="Show translations by default" description="In conversations and listening" defaultChecked />
          <Switch label="Donate my recordings" description="Off by default" />
        </div>
      </Section>

      <Section title="TabBar" cls="tk-tabbar, tk-tab">
        <div className={styles.mobile}>
          <TabBar inline items={tabs} label={`Tab bar sample, ${theme}`} />
        </div>
        <div className={styles.mobile}>
          <TabBar inline items={tabs} talk={{ href: "#talk" }} label={`Tab bar with Talk (v2), ${theme}`} />
        </div>
      </Section>

      <Section title="Banner" cls="tk-banner">
        <div className={styles.col}>
          <Banner tone="warn">
            <b>Offline.</b> 3 lessons are downloaded. Speaking needs a connection.
          </Banner>
          <Banner tone="info">Gĩkũyũ voice chat opens when enough recordings are verified.</Banner>
          <Banner tone="error">
            <b>Microphone is blocked.</b> Allow it in your browser settings, then try again.
          </Banner>
          <Banner tone="success">Report sent. Reviewers will check it this week.</Banner>
        </div>
      </Section>

      <Section title="Sidebar" cls="tk-nav">
        <div style={{ maxWidth: 260 }}>
          <Sidebar items={nav} label={`Sidebar sample, ${theme}`} />
        </div>
      </Section>
    </>
  );
}
