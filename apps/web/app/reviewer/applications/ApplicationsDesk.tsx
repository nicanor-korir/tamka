"use client";

import { Banner, Button, Tag, type BannerTone } from "@tamka/ui";
import Link from "next/link";
import { useRef, useState } from "react";
import { Logo } from "@/components/Logo";
import { ApiError } from "@/lib/api/client";
import {
  PROFICIENCY_LABEL,
  agreementLine,
  declineApplicant,
  declineMessage,
  getApplications,
  inviteApplicant,
  inviteMessage,
  signedUp,
  type Application,
  type ApplicationsPage,
  type InviteRole,
} from "@/lib/trust/applications";
import desk from "../reviewer.module.css";
import styles from "./applications.module.css";

export interface ApplicationsDeskProps {
  initial: ApplicationsPage;
  /** "" = every language you manage. */
  lang: string;
}

type Notice = { tone: BannerTone; text: string } | null;

const failure = (e: unknown): string =>
  e instanceof ApiError && e.status < 500 ? e.message : "We couldn't reach Tamka. Check your connection and try again.";

/**
 * /reviewer/applications (P7): people who offered to review a language you lead (admins: any).
 * Invite makes them a reviewer and emails a sign-in link; Decline optionally emails them politely.
 * Either way the sign-up is deleted (docs/09 → Reviewer interest). Below: each reviewer's approvals
 * that someone else later rejected or corrected.
 */
export function ApplicationsDesk({ initial, lang: initialLang }: ApplicationsDeskProps) {
  const [page, setPage] = useState(initial);
  const [lang, setLang] = useState(initialLang);
  const [busy, setBusy] = useState<number | "all" | null>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const [roles, setRoles] = useState<Record<number, InviteRole>>({});
  const [declining, setDeclining] = useState<number | null>(null);
  const [sendEmail, setSendEmail] = useState(true);
  const listHeading = useRef<HTMLHeadingElement>(null);
  const names = Object.fromEntries(page.languages.map((l) => [l.code, l.name]));
  const nameOf = (code: string) => names[code] ?? code;
  const apps = page.applications;
  const shownLangs = lang ? [lang] : page.languages.map((l) => l.code);
  const reviewers = page.reviewers;

  /** After a card goes: focus the next card's heading, or the list heading when none is left. */
  const focusAfter = (index: number, remaining: Application[]) => {
    const next = remaining[Math.min(index, remaining.length - 1)];
    requestAnimationFrame(() => {
      const el = next ? document.getElementById(`application-${next.id}-title`) : listHeading.current;
      el?.focus();
    });
  };

  const reload = async (forLang: string): Promise<ApplicationsPage | null> => {
    try {
      const fresh = await getApplications(forLang || undefined);
      setPage(fresh);
      return fresh;
    } catch (e) {
      setNotice({ tone: "error", text: failure(e) });
      return null;
    }
  };

  const act = async (a: Application, index: number, run: () => Promise<string>) => {
    setBusy(a.id);
    setNotice(null);
    try {
      const text = await run();
      const fresh = await reload(lang);
      const gone = !fresh?.applications.some((x) => x.id === a.id);
      setNotice({ tone: gone ? "success" : "warn", text });
      setDeclining(null);
      if (fresh && gone) focusAfter(index, fresh.applications);
    } catch (e) {
      setNotice({ tone: "error", text: failure(e) });
      if (e instanceof ApiError && e.code === "application_not_found") await reload(lang);
    } finally {
      setBusy(null);
    }
  };

  const invite = (a: Application, index: number) =>
    act(a, index, async () => inviteMessage(await inviteApplicant(a.id, roles[a.id] ?? "reviewer"), a.email, nameOf(a.lang)));

  const decline = (a: Application, index: number) =>
    act(a, index, async () => declineMessage(await declineApplicant(a.id, sendEmail), a.email, sendEmail));

  const switchLanguage = async (next: string) => {
    setLang(next);
    setBusy("all");
    setNotice(null);
    setDeclining(null);
    await reload(next);
    setBusy(null);
  };

  const pending = page.languages.reduce((n, l) => n + (lang && l.code !== lang ? 0 : l.pending), 0);
  const scope = shownLangs.length === 1 ? nameOf(shownLangs[0]!) : "your languages";

  return (
    <div className={desk.page}>
      <header className={desk.top}>
        <div className={`${desk.container} ${desk.topInner}`}>
          <Logo size="sm" href="/learn" />
          <span className={desk.role}>{page.can_invite_lead ? "Admin" : "Lead reviewer"}</span>
          {page.languages.length > 1 ? (
            <div className={desk.langPick}>
              <label htmlFor="applications-lang" className="visually-hidden">
                Language
              </label>
              <select
                id="applications-lang"
                className={`tk-input ${desk.select}`}
                value={lang}
                disabled={busy !== null}
                onChange={(e) => void switchLanguage(e.target.value)}
              >
                <option value="">All languages</option>
                {page.languages.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.pending > 0 ? `${l.name} (${l.pending})` : l.name}
                  </option>
                ))}
              </select>
            </div>
          ) : null}
          <Link className="tk-link" href={lang ? `/reviewer?lang=${encodeURIComponent(lang)}` : "/reviewer"}>
            Back to the review queue
          </Link>
          {page.can_invite_lead ? (
            <Link className="tk-link" href="/admin">
              Admin console
            </Link>
          ) : null}
        </div>
      </header>

      <main id="main" className={`${desk.container} ${styles.main}`}>
        <div className={styles.head}>
          <h1 className={styles.title}>Reviewer applications</h1>
          <p className={styles.lead}>
            People who offered to review {scope}. Invite native or fluent speakers you trust: Tamka makes them a reviewer and emails them a sign-in link. Decline
            the rest. Either way, their sign-up is deleted afterwards.
          </p>
        </div>

        <div aria-live="polite">{notice ? <Banner tone={notice.tone}>{notice.text}</Banner> : null}</div>

        <section className={styles.section} aria-labelledby="applications-title">
          <h2 id="applications-title" ref={listHeading} tabIndex={-1} className={styles.h2}>
            Waiting <span className="tk-mono">({pending})</span>
          </h2>
          {apps.length === 0 ? (
            <p className={styles.empty}>No sign-ups are waiting for {scope}. New ones appear here, and the owner gets an email if that&apos;s set up.</p>
          ) : (
            <ul className={styles.list}>
              {apps.map((a, index) => {
                const titleId = `application-${a.id}-title`;
                const confirmId = `application-${a.id}-confirm`;
                const working = busy === a.id || busy === "all";
                return (
                  <li key={a.id}>
                    <article className={`tk-card ${styles.card}`} aria-labelledby={titleId} data-application-id={a.id} data-lang={a.lang}>
                      <h3 id={titleId} tabIndex={-1} className={styles.cardTitle}>
                        {a.email}
                      </h3>
                      <div className={styles.tags}>
                        <Tag>{nameOf(a.lang)}</Tag>
                        <Tag>{a.proficiency ? PROFICIENCY_LABEL[a.proficiency] : "Level not given"}</Tag>
                        {a.can_record ? <Tag>Can record audio</Tag> : null}
                        {a.already_reviewer ? <Tag>Already reviews {nameOf(a.lang)}</Tag> : null}
                        {a.contacted_at ? <Tag>Contacted</Tag> : null}
                      </div>
                      <dl className={styles.facts}>
                        <div>
                          <dt>Dialect or area</dt>
                          <dd>{a.dialect ?? "Not given"}</dd>
                        </div>
                        <div>
                          <dt>Date</dt>
                          <dd>{signedUp(a.created_at)}</dd>
                        </div>
                        <div className={styles.wide}>
                          <dt>Note</dt>
                          <dd>{a.note ?? "None"}</dd>
                        </div>
                      </dl>

                      {declining === a.id ? (
                        <div className={styles.confirm} role="group" aria-labelledby={confirmId}>
                          <p id={confirmId} className={styles.confirmTitle}>
                            Decline {a.email}?
                          </p>
                          <label className={styles.check} htmlFor={`decline-email-${a.id}`}>
                            <input
                              id={`decline-email-${a.id}`}
                              type="checkbox"
                              checked={sendEmail}
                              disabled={working}
                              onChange={(e) => setSendEmail(e.target.checked)}
                            />
                            <span>Send them a polite email</span>
                          </label>
                          <div className={styles.actions}>
                            <Button disabled={working} aria-busy={working || undefined} onClick={() => void decline(a, index)}>
                              {working ? "Declining…" : "Decline and delete"}
                            </Button>
                            <Button
                              disabled={working}
                              onClick={() => {
                                setDeclining(null);
                                requestAnimationFrame(() => document.getElementById(`decline-${a.id}`)?.focus());
                              }}
                            >
                              Cancel
                            </Button>
                          </div>
                        </div>
                      ) : (
                        <div className={styles.actions}>
                          {page.can_invite_lead ? (
                            <div className={styles.roleField}>
                              <label htmlFor={`role-${a.id}`}>Invite as</label>
                              <select
                                id={`role-${a.id}`}
                                className={`tk-input ${styles.select}`}
                                value={roles[a.id] ?? "reviewer"}
                                disabled={working}
                                onChange={(e) => setRoles((r) => ({ ...r, [a.id]: e.target.value as InviteRole }))}
                              >
                                <option value="reviewer">Reviewer</option>
                                <option value="lead">Lead reviewer</option>
                              </select>
                            </div>
                          ) : null}
                          <Button disabled={working} aria-busy={working || undefined} aria-describedby={titleId} onClick={() => void invite(a, index)}>
                            {busy === a.id ? "Inviting…" : "Invite"}
                          </Button>
                          <Button
                            id={`decline-${a.id}`}
                            disabled={working}
                            aria-describedby={titleId}
                            onClick={() => {
                              setSendEmail(true);
                              setDeclining(a.id);
                              requestAnimationFrame(() => document.getElementById(`decline-email-${a.id}`)?.focus());
                            }}
                          >
                            Decline…
                          </Button>
                        </div>
                      )}
                    </article>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <section className={styles.section} aria-labelledby="reviewers-title">
          <h2 id="reviewers-title" className={styles.h2}>
            Reviewers
          </h2>
          <p className={styles.caption}>
            How often each reviewer&apos;s approvals were later rejected or corrected by someone else. A light signal for leads, not a rule: two approvals still
            verify an item, and a lead&apos;s approval counts as two.
          </p>
          {reviewers.length === 0 ? (
            <p className={styles.empty}>No reviewers for {scope} yet.</p>
          ) : (
            <ul className={styles.list}>
              {reviewers.map((r, i) => (
                // Masked addresses can repeat (two "wa•••@example.com"), so the position is part of the key.
                <li key={`${r.lang}:${i}:${r.reviewer}`} className={styles.reviewer} data-reviewer-lang={r.lang}>
                  <span className={styles.reviewerName}>
                    {r.reviewer}
                    {r.you ? <Tag>You</Tag> : null}
                    {r.is_lead ? <Tag>Lead</Tag> : null}
                    {shownLangs.length > 1 ? <Tag>{nameOf(r.lang)}</Tag> : null}
                  </span>
                  <span className={styles.agreement}>{agreementLine(r)}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </main>
    </div>
  );
}
