"use client";

import { Button, Icon, Switch } from "@tamka/ui";
import Link from "next/link";
import { useId, useRef, useState, useSyncExternalStore, type ComponentType, type ReactNode } from "react";
import { SignOut } from "@/components/SignOut";
import { applyReduceMotion, applyThemeChoice, deviceReduceMotion, deviceThemeChoice, type ThemeChoice } from "@/components/theme";
import { langColorStyle } from "@/lib/languages";
import { REASONS, isGoal } from "@/lib/learn/reason";
import type { DeletionPolicy, Goal } from "@/lib/learn/types";
import {
  DAILY_MINUTES,
  PLAYBACK_RATES,
  courseSavedMessage,
  patchCourse,
  patchSettings,
  rateLabel,
  savedMessage,
  settingsErrorMessage,
  type CoursePatch,
  type Settings,
  type SettingsPatch,
} from "@/lib/settings/api";
import type { CourseRow } from "@/lib/settings/view";
import type { ConsentStatus } from "@/lib/trust/types";
import { VoiceConsentStatus } from "@/app/reviewer/voice/VoiceConsentStatus";
import { DataRights } from "./DataRights";
import { PhoneRow } from "./PhoneRow";
import styles from "./settings.module.css";

export interface AccountView {
  kind: "guest" | "user";
  email: string | null;
  reviewer: boolean;
  /** GET /reviewer/voice-consent for reviewers (M7-08), else null. */
  consent: ConsentStatus | null;
  /** What "Delete account" does (GET /me → deletion_policy); null for guests. */
  deletion?: DeletionPolicy | null;
  /** M8-05: the account's sign-in phone number, masked (GET /me → phone_masked). */
  phone?: string | null;
  /** M8-05: phone sign-in is on (GET /auth/methods), so a number can be added. */
  phoneSignIn?: boolean;
}

export interface SettingsPanelProps {
  /** null: no session yet (appearance on this device only). */
  account: AccountView | null;
  initial: Settings;
  courses: CourseRow[];
}

// Theme and motion live on the device (applied before first paint by the boot script); this keeps
// the controls in step with it.
const listeners = new Set<() => void>();
const subscribe = (fn: () => void) => {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
};
const notify = () => listeners.forEach((fn) => fn());

const THEMES: Array<[ThemeChoice, string]> = [
  ["light", "Light"],
  ["dark", "Dark"],
  ["system", "System"],
];

/**
 * The sections of /settings (M8-03; the Profile & settings artboard). Each change saves at once
 * (PATCH /v1/me/settings) and is announced in a polite live region; a failed save is undone.
 */
export function SettingsPanel({ account, initial, courses }: SettingsPanelProps) {
  const [s, setS] = useState<Settings>(initial);
  const [message, setMessage] = useState("");
  const [Mic, setMic] = useState<ComponentType | null>(null);
  const seq = useRef(0);
  const rateTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const appearance = useSyncExternalStore(
    subscribe,
    () => `${deviceThemeChoice()}|${deviceReduceMotion()}`,
    () => `${initial.theme}|${initial.reduce_motion}`,
  );
  const [theme, motion] = appearance.split("|") as [ThemeChoice, string];
  const hasCourse = courses.length > 0;
  const [goals, setGoals] = useState<Record<string, { dailyMin: number; goal: Goal | null }>>(() =>
    Object.fromEntries(courses.map((c) => [c.lang, { dailyMin: c.dailyMin, goal: c.goal }])),
  );

  /** A course's own goal or reason (M8-03b): PATCH /v1/enrolments/{lang}, undone if it fails. */
  const changeCourse = async (course: CourseRow, patch: CoursePatch) => {
    const previous = goals[course.lang]!;
    const next = { dailyMin: patch.daily_min ?? previous.dailyMin, goal: patch.goal ?? previous.goal };
    setGoals((cur) => ({ ...cur, [course.lang]: next }));
    const n = ++seq.current;
    setMessage("Saving…");
    try {
      await patchCourse(course.lang, patch);
      if (n === seq.current) setMessage(courseSavedMessage(course.name, patch));
    } catch (e) {
      setGoals((cur) => ({ ...cur, [course.lang]: previous }));
      if (n === seq.current) setMessage(settingsErrorMessage(e));
    }
  };

  /** `device`: already applied on this device (theme, motion); only the account's copy can fail. */
  const save = async (patch: SettingsPatch, previous: Settings, device = false) => {
    const n = ++seq.current;
    if (!account) {
      setMessage("Saved on this device.");
      return;
    }
    setMessage("Saving…");
    try {
      const next = await patchSettings(patch);
      if (n !== seq.current) return; // a later change is on its way
      // The server resolves these two (the main course and its goal); the rest stay as set.
      setS((cur) => ({ ...cur, main_lang: next.main_lang, daily_min: next.daily_min }));
      setMessage(savedMessage(patch));
    } catch (e) {
      if (n === seq.current) setS(previous);
      setMessage(device ? "Changed on this device, but not saved to your account. Try again later." : settingsErrorMessage(e));
    }
  };

  const change = (patch: SettingsPatch) => {
    const previous = s;
    setS({ ...s, ...patch } as Settings);
    void save(patch, previous);
  };

  const changeRate = (rate: number) => {
    const previous = s;
    setS({ ...s, playback_rate: rate });
    if (rateTimer.current) clearTimeout(rateTimer.current);
    rateTimer.current = setTimeout(() => void save({ playback_rate: rate }, previous), 400);
  };

  const changeTheme = (choice: ThemeChoice) => {
    applyThemeChoice(choice);
    notify();
    if (account) void save({ theme: choice }, s, true);
    else setMessage(savedMessage({ theme: choice }).replace("Saved.", "Saved on this device."));
  };

  const changeMotion = (reduce: boolean) => {
    applyReduceMotion(reduce);
    notify();
    if (account) void save({ reduce_motion: reduce }, s, true);
    else setMessage(savedMessage({ reduce_motion: reduce }).replace("Saved.", "Saved on this device."));
  };

  return (
    <div className={styles.panel}>
      <Section id="account" title="Account">
        <AccountRows account={account} />
      </Section>

      <Section id="languages" title="Languages">
        {hasCourse ? (
          <ul className={styles.courses} aria-label="Your courses">
            {courses.map((c) => {
              const main = c.lang === s.main_lang;
              return (
                <li key={c.lang} className={styles.course}>
                  <span className={styles.courseName}>
                    <span className="tk-lang" style={langColorStyle(c.lang)}>
                      <i aria-hidden="true" />
                      {c.name}
                    </span>
                    <span className={styles.muted}>
                      {c.summary ?? ""}
                      {main ? (c.summary ? " · main course" : "Main course") : ""}
                    </span>
                  </span>
                  <span className={styles.courseActions}>
                    {!main && account ? (
                      <Button onClick={() => change({ main_lang: c.lang })} aria-label={`Make main course: ${c.name}`}>
                        Make main
                      </Button>
                    ) : null}
                    <Link className="tk-btn" href={`/learn?lang=${encodeURIComponent(c.lang)}`} aria-label={`Continue ${c.name}`}>
                      Continue
                    </Link>
                  </span>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className={styles.muted}>No courses yet.</p>
        )}
        <Row title="App language" description="Menus and explanations are in English for now.">
          <span className={styles.value}>English</span>
        </Row>
        <Link className={`tk-link ${styles.addLink}`} href="/start">
          <Icon name="sparkle" />
          Add a language
        </Link>
      </Section>

      {account ? (
        <Section id="learning" title="Learning">
          {hasCourse ? (
            courses.map((c) => (
              <CourseGoals
                key={c.lang}
                course={c}
                dailyMin={goals[c.lang]?.dailyMin ?? c.dailyMin}
                goal={goals[c.lang]?.goal ?? null}
                onChange={(patch) => void changeCourse(c, patch)}
              />
            ))
          ) : (
            <Row title="Daily goal" description="Start a course to set a daily goal.">
              {null}
            </Row>
          )}
          <Switch
            label="Strict tildes"
            description="Count “Wi” as wrong when it should be “Wĩ”. Off: accepted with a tip."
            checked={s.strict_tildes}
            onChange={(e) => change({ strict_tildes: e.currentTarget.checked })}
          />
          <Switch
            label="Show translations"
            description="The English meaning on listening exercises. Off: it waits behind “Show the meaning”."
            checked={s.show_translations}
            onChange={(e) => change({ show_translations: e.currentTarget.checked })}
          />
          <Switch
            label="Include informal Sheng"
            description="Street words that may be rude in some company, always labelled. Sheng lessons are paused, so this does nothing yet."
            checked={s.informal_sheng}
            disabled
            onChange={() => undefined}
          />
        </Section>
      ) : null}

      <Section id="audio" title="Audio and voice">
        {account ? (
          <>
            <PlaybackSpeed value={s.playback_rate} onChange={changeRate} />
            <Switch
              label="Native recordings only"
              description="Skip clips in a synthetic voice. Listening exercises without a native recording are skipped."
              checked={s.native_audio_only}
              onChange={(e) => change({ native_audio_only: e.currentTarget.checked })}
            />
          </>
        ) : null}
        <Row title="Microphone" description="Check that Tamka can hear you. Nothing is recorded or sent.">
          {Mic ? null : (
            <Button onClick={() => void import("./MicTest").then((m) => setMic(() => m.MicTest))}>
              <Icon name="mic" />
              Test mic
            </Button>
          )}
        </Row>
        {Mic ? <Mic /> : null}
      </Section>

      <Section id="privacy" title="Privacy and data">
        {account?.reviewer && account.consent ? (
          <VoiceConsentStatus initial={account.consent} />
        ) : (
          <Row title="Donate your voice" description="Not open to learners yet. Tamka never keeps your voice: Speak recordings stay on your device.">
            {null}
          </Row>
        )}
        {account ? (
          <DataRights kind={account.kind} policy={account.deletion ?? undefined} />
        ) : (
          <p className={styles.muted}>Tamka holds nothing about you until you start a course.</p>
        )}
      </Section>

      <Section id="notifications" title="Notifications">
        <p className={styles.muted}>Not yet: Tamka sends no reminders or summaries. The only emails are sign-in links{account?.reviewer ? " and reviewer invitations" : ""}.</p>
      </Section>

      <Section id="appearance" title="Appearance">
        <Segmented
          legend="Theme"
          description="System follows your device."
          name="theme"
          value={theme}
          options={THEMES}
          onChange={(v) => changeTheme(v as ThemeChoice)}
        />
        <Switch
          label="Reduce motion"
          description="Calmer: no animations. Your device's reduced-motion setting is always respected."
          checked={motion === "true"}
          onChange={(e) => changeMotion(e.currentTarget.checked)}
        />
      </Section>

      <p className={styles.toast} role="status" data-settings-status="">
        {message}
      </p>
    </div>
  );
}

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section id={id} className={`tk-card ${styles.section}`} aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`} className={styles.sectionTitle}>
        {title}
      </h2>
      {children}
    </section>
  );
}

function Row({ title, description, children }: { title: ReactNode; description?: ReactNode; children: ReactNode }) {
  return (
    <div className={styles.row}>
      <div>
        <p className={styles.rowTitle}>{title}</p>
        {description ? <p className={styles.muted}>{description}</p> : null}
      </div>
      {children}
    </div>
  );
}

function AccountRows({ account }: { account: AccountView | null }) {
  if (account?.kind === "user") {
    return (
      <>
        {account.email ? (
          <Row title="Email" description="Used to sign in. Tamka only emails you sign-in links.">
            <span className={styles.value}>{account.email}</span>
          </Row>
        ) : null}
        <PhoneRow phone={account.phone ?? null} canAdd={account.phoneSignIn ?? false} hasEmail={!!account.email} />
        <div className={styles.row}>
          <div>
            <p className={styles.rowTitle}>Sign out</p>
            <p className={styles.muted}>On this device. Lessons saved for offline use are deleted.</p>
          </div>
          <div className={styles.signOut}>
            <SignOut />
          </div>
        </div>
      </>
    );
  }
  if (account?.kind === "guest") {
    return (
      <Row title="You're learning as a guest" description="Your progress lives in this browser. Save it with your email to keep it on any device.">
        <span className={styles.rowActions}>
          <Link className="tk-btn tk-btn-primary" href="/save">
            Save progress
          </Link>
          <Link className="tk-link" href="/save?intent=login">
            I have an account
          </Link>
        </span>
      </Row>
    );
  }
  return (
    <Row title="You haven't started yet" description="Pick a language to start, or sign in to pick up where you left off.">
      <span className={styles.rowActions}>
        <Link className="tk-btn tk-btn-primary" href="/start">
          Start learning
        </Link>
        <Link className="tk-link" href="/save?intent=login">
          Sign in
        </Link>
      </span>
    </Row>
  );
}

/**
 * One course's own daily goal and learning reason (M8-03b). The course name heads the group and
 * prefixes each control's name ("Kiswahili Daily goal"), so several courses never read the same.
 */
function CourseGoals({ course, dailyMin, goal, onChange }: { course: CourseRow; dailyMin: number; goal: Goal | null; onChange: (patch: CoursePatch) => void }) {
  const id = useId();
  return (
    <section className={styles.courseGoals} aria-labelledby={`${id}-course`} data-course-goals={course.lang}>
      <h3 id={`${id}-course`} className={styles.courseGoalsTitle}>
        <span className="tk-lang" style={langColorStyle(course.lang)}>
          <i aria-hidden="true" />
          {course.name}
        </span>
      </h3>
      <Segmented
        legend="Daily goal"
        description={`Minutes of ${course.name} lessons and reviews a day. They fill the ring on Learn.`}
        name={`daily-goal-${course.lang}`}
        prefixId={`${id}-course`}
        value={String(dailyMin)}
        options={DAILY_MINUTES.map((m) => [String(m), `${m} min`])}
        onChange={(v) => onChange({ daily_min: Number(v) as (typeof DAILY_MINUTES)[number] })}
      />
      <div className={styles.row}>
        <div>
          <label id={`${id}-why`} htmlFor={`${id}-reason`} className={styles.rowTitle}>
            Why you&apos;re learning
          </label>
          <p id={`${id}-why-desc`} className={styles.muted}>
            It changes a few words on Learn for you, not your lessons.
          </p>
        </div>
        <select
          id={`${id}-reason`}
          className={`tk-input ${styles.select}`}
          aria-labelledby={`${id}-course ${id}-why`}
          aria-describedby={`${id}-why-desc`}
          value={goal ?? ""}
          onChange={(e) => {
            const value = e.currentTarget.value;
            if (isGoal(value)) onChange({ goal: value });
          }}
        >
          {goal === null ? (
            <option value="" disabled>
              Choose a reason
            </option>
          ) : null}
          {REASONS.map((r) => (
            <option key={r.id} value={r.id}>
              {r.title}
            </option>
          ))}
        </select>
      </div>
    </section>
  );
}

interface SegmentedProps {
  legend: string;
  description: string;
  name: string;
  value: string;
  options: Array<readonly [string, string]>;
  onChange: (value: string) => void;
  /** An element whose text goes before the legend in the group's name (the course, M8-03b). */
  prefixId?: string;
}

/**
 * A row of radio buttons drawn as a segmented control: real inputs in a named radiogroup, so arrow
 * keys move between them and a screen reader hears "Daily goal, radio group, 10 min, 2 of 4".
 */
function Segmented({ legend, description, name, value, options, onChange, prefixId }: SegmentedProps) {
  const id = useId();
  return (
    <div className={styles.row}>
      <div>
        <p id={`${id}-label`} className={styles.rowTitle}>
          {legend}
        </p>
        <p id={`${id}-desc`} className={styles.muted}>
          {description}
        </p>
      </div>
      <div className={styles.segmented} role="radiogroup" aria-labelledby={prefixId ? `${prefixId} ${id}-label` : `${id}-label`} aria-describedby={`${id}-desc`}>
        {options.map(([v, label]) => (
          <label key={v}>
            <input type="radio" name={name} value={v} checked={value === v} onChange={() => onChange(v)} />
            <span>{label}</span>
          </label>
        ))}
      </div>
    </div>
  );
}

function PlaybackSpeed({ value, onChange }: { value: number; onChange: (rate: number) => void }) {
  const index = Math.max(0, PLAYBACK_RATES.indexOf(value as (typeof PLAYBACK_RATES)[number]));
  return (
    <div className={styles.row}>
      <div>
        <label htmlFor="playback-speed" className={styles.rowTitle}>
          Playback speed
        </label>
        <p id="playback-speed-desc" className={styles.muted}>
          For lesson and review clips. Slower speech keeps the same pitch.
        </p>
      </div>
      <span className={styles.rate}>
        <input
          id="playback-speed"
          type="range"
          className={styles.range}
          min={0}
          max={PLAYBACK_RATES.length - 1}
          step={1}
          value={index}
          aria-valuetext={rateLabel(PLAYBACK_RATES[index]!)}
          aria-describedby="playback-speed-desc"
          onChange={(e) => onChange(PLAYBACK_RATES[Number(e.currentTarget.value)] ?? 1)}
        />
        <output htmlFor="playback-speed" className={styles.rateValue}>
          {rateLabel(PLAYBACK_RATES[index]!)}
        </output>
      </span>
    </div>
  );
}
