import { Banner, Icon, Sidebar, TabBar } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { LegalLinks } from "@/components/legal/LegalLinks";
import { Logo } from "@/components/Logo";
import { apiGet, hasSessionCookie } from "@/lib/api-server";
import { appNav } from "@/lib/learn/nav";
import type { CoursePath, Me } from "@/lib/learn/types";
import { languageName } from "@/lib/lesson/language";
import { phoneOption, type SignInMethods } from "@/lib/phone";
import { DEFAULT_SETTINGS, deletionDate, type Settings } from "@/lib/settings/api";
import { courseSummary, learningSince, type CourseRow } from "@/lib/settings/view";
import type { ConsentStatus } from "@/lib/trust/types";
import { SettingsPanel, type AccountView } from "./SettingsPanel";
import styles from "./settings.module.css";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Profile and settings");

const SECTIONS = [
  ["account", "Account"],
  ["languages", "Languages"],
  ["learning", "Learning"],
  ["audio", "Audio and voice"],
  ["privacy", "Privacy and data"],
  ["notifications", "Notifications"],
  ["appearance", "Appearance"],
] as const;

/**
 * /settings (M8-03; design/SCREENS.md → Profile & settings). Everyone gets it: a signed-in learner
 * (every section), a guest (their settings, kept on the guest and merged on sign-in, plus "Save
 * progress"), and a visitor with no session yet (appearance on this device, and a way in).
 */
export default async function SettingsPage({ searchParams }: { searchParams: Promise<{ deleted?: string | string[] }> }) {
  const { deleted } = await searchParams;
  let me: Me | null = null;
  let settings: Settings = DEFAULT_SETTINGS;
  if (await hasSessionCookie()) {
    const [meRes, settingsRes] = await Promise.all([apiGet<Me>("/v1/me", { session: true }), apiGet<{ settings: Settings }>("/v1/me/settings", { session: true })]);
    if (!meRes.ok && meRes.status !== 401) return <LoadError />;
    if (meRes.ok) me = meRes.data;
    if (settingsRes.ok) settings = settingsRes.data.settings;
  }

  const enrolments = me?.enrolments ?? [];
  const [paths, consent, methods] = await Promise.all([
    Promise.all(enrolments.map((e) => apiGet<CoursePath>(`/v1/courses/${encodeURIComponent(e.lang)}/path`, { session: true }))),
    me?.roles.includes("reviewer") ? apiGet<ConsentStatus>("/v1/reviewer/voice-consent", { session: true }) : Promise.resolve(null),
    // M8-05: can an account add a phone number (is phone sign-in on)?
    me?.kind === "user" ? apiGet<SignInMethods>("/v1/auth/methods") : Promise.resolve(null),
  ]);
  const courses: CourseRow[] = enrolments.map((e, i) => {
    const path = paths[i];
    return { lang: e.lang, name: languageName(e.lang), summary: path?.ok ? courseSummary(path.data) : null, dailyMin: e.daily_min, goal: e.goal };
  });

  const account: AccountView | null = me
    ? {
        kind: me.kind,
        email: me.email ?? null,
        reviewer: me.roles.includes("reviewer"),
        consent: consent?.ok ? consent.data : null,
        deletion: me.deletion_policy ?? null,
        phone: me.phone_masked ?? null,
        phoneSignIn: !!phoneOption(methods?.ok ? methods.data : null),
      }
    : null;
  // After "Delete account" (M8-03): `?deleted=<when it becomes final>`.
  const scheduledFor = typeof deleted === "string" && /^\d{4}-\d{2}-\d{2}T/.test(deleted) ? deletionDate(deleted) : "";
  const nav = appNav("profile", 0, settings.main_lang ?? undefined);
  const initial = me?.kind === "user" && me.email ? me.email.slice(0, 1).toUpperCase() : null;
  const since = me?.created_at ? learningSince(me.created_at) : null;
  const langs = courses.map((c) => c.name).join(", ");

  return (
    <div className={styles.layout}>
      <header className={styles.sidebar}>
        <Logo size="sm" />
        <Sidebar items={nav.sidebar} label="App" />
      </header>

      <main id="main" className={styles.main}>
        {scheduledFor ? (
          <Banner tone="success">
            Your account is closed and will be deleted on {scheduledFor}. Changed your mind? Sign in before then to restore it. Thank you for learning with Tamka.
          </Banner>
        ) : null}
        <div className={styles.head}>
          <span className={styles.avatar} aria-hidden="true">
            {initial ?? <Icon name="user" />}
          </span>
          <div className={styles.headText}>
            <h1 className={styles.title}>Profile and settings</h1>
            <p className={styles.sub}>
              {me?.kind === "user" ? <span className={styles.email}>{me.email ?? me.phone_masked ?? "Your account"}</span> : me ? "Learning as a guest" : "Not learning yet"}
              {since ? ` · Learning since ${since}` : ""}
              {langs ? ` · ${langs}` : ""}
            </p>
          </div>
          {me?.reviewer_languages?.length ? (
            <ul className={styles.badges} aria-label="Reviewer roles">
              {me.reviewer_languages.map((r) => (
                <li key={r.lang} className={styles.badge}>
                  <Icon name="shield-check" />
                  {languageName(r.lang)} {r.is_lead ? "lead reviewer" : "reviewer"}
                </li>
              ))}
            </ul>
          ) : null}
        </div>

        <div className={styles.columns}>
          <nav className={styles.sections} aria-label="Settings sections">
            <ul>
              {SECTIONS.map(([id, label]) => (
                <li key={id}>
                  <a href={`#${id}`}>{label}</a>
                </li>
              ))}
            </ul>
          </nav>
          <SettingsPanel account={account} initial={settings} courses={courses} />
        </div>
        <footer className={styles.legal}>
          <LegalLinks />
        </footer>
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
      <h1 className={styles.title}>We couldn&apos;t load your settings</h1>
      <Banner tone="error">Tamka isn&apos;t answering right now. Nothing has changed.</Banner>
      <Link className="tk-btn tk-btn-primary" href="/settings">
        Try again
      </Link>
    </main>
  );
}
