"use client";

import { Banner, Button, Tag, type BannerTone } from "@tamka/ui";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";
import { ApiError } from "@/lib/api/client";
import {
  ROLE_LABEL,
  areaLabel,
  day,
  grantMessage,
  grantRole,
  languageLabel,
  query,
  revokeMessage,
  revokeRole,
  type ConsoleRole,
  type PeoplePage,
  type Person,
  type RoleChange,
} from "@/lib/admin/api";
import styles from "../admin.module.css";

export interface PeopleDeskProps {
  page: PeoplePage;
  languages: Array<{ code: string; name: string }>;
  /** The listing's filters, kept by the pager. */
  role: string;
  lang: string;
}

type Notice = { tone: BannerTone; text: string } | null;

/** One change to a person's roles, confirmed inline before it's sent. */
interface Change {
  person: Person;
  kind: "grant" | "revoke";
  role: ConsoleRole;
  lang?: string;
  dialect?: string;
  /** "the lead flag for Kiswahili", "admin" … */
  what: string;
}

const failure = (e: unknown): string =>
  e instanceof ApiError && e.status < 500 ? e.message : "We couldn't reach Tamka. Check your connection and try again.";

/**
 * People and roles (A-01): grant a role by email, and change anyone's roles from their row. The
 * API applies the CLI's rules (never the last admin, never your own admin role) and logs every
 * change in the role audit log. After a change the server-rendered list reloads.
 *
 * C-01: a grant emails the person a 72-hour sign-in link unless "Email them a sign-in link" is
 * unticked (A6; the same choice applies to the row's "Make lead" and "Make admin"); the
 * dialect or area someone gave at sign-up shows under their language (A4); removing a
 * reviewer's last language removes the reviewer role too, and the confirm says so (A7).
 */
export function PeopleDesk({ page, languages, role: roleFilter, lang: langFilter }: PeopleDeskProps) {
  const router = useRouter();
  const [notice, setNotice] = useState<Notice>(null);
  const [busy, setBusy] = useState(false);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<ConsoleRole>("reviewer");
  const [lang, setLang] = useState(languages[0]?.code ?? "");
  const [dialect, setDialect] = useState("standard");
  const [sendEmail, setSendEmail] = useState(true);
  const [pending, setPending] = useState<{ id: string; change: Change } | null>(null);
  const listHeading = useRef<HTMLHeadingElement>(null);
  const names = Object.fromEntries(languages.map((l) => [l.code, l.name]));
  const nameOf = (code: string) => names[code] ?? code;

  const run = async (send: () => Promise<RoleChange>, words: (out: RoleChange) => string) => {
    setBusy(true);
    setNotice(null);
    try {
      const out = await send();
      setNotice({ tone: out.changed ? "success" : "info", text: words(out) });
      setPending(null);
      router.refresh();
      return true;
    } catch (e) {
      setNotice({ tone: "error", text: failure(e) });
      return false;
    } finally {
      setBusy(false);
    }
  };

  const onGrant = async (e: FormEvent) => {
    e.preventDefault();
    const target = role === "admin" ? null : lang;
    const ok = await run(
      () => grantRole({ email, role, ...(target ? { lang: target, dialect } : {}), send_email: sendEmail }),
      (out) => grantMessage(out, role, target ? nameOf(target) : null),
    );
    if (ok) setEmail("");
  };

  const apply = async (c: Change) => {
    const ok = await run(
      () =>
        c.kind === "grant"
          ? grantRole({ email: c.person.email ?? "", role: c.role, ...(c.lang ? { lang: c.lang, dialect: c.dialect } : {}), send_email: sendEmail })
          : revokeRole({ user_id: c.person.id, role: c.role, ...(c.lang ? { lang: c.lang } : {}) }),
      (out) => (c.kind === "grant" ? grantMessage(out, c.role, c.lang ? nameOf(c.lang) : null) : revokeMessage(out, c.what)),
    );
    if (ok) requestAnimationFrame(() => listHeading.current?.focus());
  };

  const changesFor = (p: Person): Change[] => {
    const out: Change[] = [];
    for (const l of p.languages) {
      const name = nameOf(l.lang);
      out.push(
        l.is_lead
          ? { person: p, kind: "revoke", role: "lead", lang: l.lang, what: `the lead role for ${name}` }
          : { person: p, kind: "grant", role: "lead", lang: l.lang, dialect: l.dialect, what: `lead for ${name}` },
      );
      out.push({ person: p, kind: "revoke", role: "reviewer", lang: l.lang, what: name });
    }
    if (p.roles.includes("reviewer")) out.push({ person: p, kind: "revoke", role: "reviewer", what: "the reviewer role and every language" });
    if (!p.roles.includes("admin")) out.push({ person: p, kind: "grant", role: "admin", what: "admin" });
    else if (!p.you) out.push({ person: p, kind: "revoke", role: "admin", what: "the admin role" });
    return out;
  };

  const actionLabel = (c: Change): string => {
    if (c.kind === "grant") return c.role === "admin" ? "Make admin" : `Make lead for ${nameOf(c.lang ?? "")}`;
    if (c.role === "lead") return `Remove lead for ${nameOf(c.lang ?? "")}`;
    if (c.role === "reviewer") return c.lang ? `Remove ${nameOf(c.lang)}` : "Remove reviewer role";
    return "Remove admin";
  };

  const confirmText = (c: Change): string => {
    const who = c.person.email ?? "this account";
    if (c.kind === "grant") {
      const mail = sendEmail ? " We'll email them a sign-in link." : "";
      return c.role === "admin" ? `Make ${who} an admin? Admins can change everyone's roles.${mail}` : `Make ${who} a lead for ${nameOf(c.lang ?? "")}?${mail}`;
    }
    const last = c.role === "reviewer" && c.lang && c.person.languages.every((l) => l.lang === c.lang) ? " It's their last language, so the reviewer role goes too." : "";
    return `Remove ${c.what} from ${who}?${last}`;
  };

  const { people, total, limit, offset, q } = page;
  const caption = q ? `Accounts whose email contains “${q}” (${total})` : `People with a role (${total})`;
  const shownFrom = total === 0 ? 0 : offset + 1;
  const shownTo = offset + people.length;
  const pageHref = (o: number) => `/admin/people${query({ q, role: roleFilter, lang: langFilter, offset: o || null })}`;

  return (
    <>
      <section className={`tk-card ${styles.panel}`} aria-labelledby="grant-title">
        <h2 id="grant-title" className={styles.h2}>
          Grant a role
        </h2>
        <p className={styles.caption}>
          By email. If nobody has an account with it yet, Tamka creates one. With the box ticked they get an email with a sign-in link that works for 72
          hours; otherwise they sign in with that email at /save. To invite someone who signed up, use the applications page.
        </p>
        <form className={styles.form} onSubmit={(e) => void onGrant(e)}>
          <div className={`${styles.field} ${styles.fieldWide}`}>
            <label htmlFor="grant-email">Email</label>
            <input
              id="grant-email"
              className="tk-input"
              type="email"
              autoComplete="off"
              required
              maxLength={254}
              value={email}
              disabled={busy}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>
          <div className={styles.field}>
            <label htmlFor="grant-role">Role</label>
            <select id="grant-role" className={`tk-input ${styles.select}`} value={role} disabled={busy} onChange={(e) => setRole(e.target.value as ConsoleRole)}>
              {(["reviewer", "lead", "admin"] as const).map((r) => (
                <option key={r} value={r}>
                  {ROLE_LABEL[r]}
                </option>
              ))}
            </select>
          </div>
          <div className={styles.field}>
            <label htmlFor="grant-lang">Language</label>
            <select id="grant-lang" className={`tk-input ${styles.select}`} value={lang} disabled={busy || role === "admin"} onChange={(e) => setLang(e.target.value)}>
              {languages.map((l) => (
                <option key={l.code} value={l.code}>
                  {l.name}
                </option>
              ))}
            </select>
          </div>
          <div className={styles.field}>
            <label htmlFor="grant-dialect">Dialect</label>
            <input
              id="grant-dialect"
              className="tk-input"
              maxLength={32}
              value={dialect}
              disabled={busy || role === "admin"}
              aria-describedby="grant-dialect-hint"
              onChange={(e) => setDialect(e.target.value)}
            />
            <span id="grant-dialect-hint" className={styles.hint}>
              Usually “standard”
            </span>
          </div>
          <label className={styles.check} htmlFor="grant-send-email">
            <input id="grant-send-email" type="checkbox" checked={sendEmail} disabled={busy} onChange={(e) => setSendEmail(e.target.checked)} />
            Email them a sign-in link
          </label>
          <Button type="submit" variant="primary" disabled={busy} aria-busy={busy || undefined}>
            {busy ? "Saving…" : "Grant role"}
          </Button>
        </form>
      </section>

      <div aria-live="polite">{notice ? <Banner tone={notice.tone}>{notice.text}</Banner> : null}</div>

      <section className={`tk-card ${styles.panel}`} aria-labelledby="people-title">
        <h2 id="people-title" ref={listHeading} tabIndex={-1} className={styles.h2}>
          People
        </h2>
        {people.length === 0 ? (
          <p className={styles.muted}>{q ? `No account's email contains “${q}”.` : "Nobody holds a role with these filters."}</p>
        ) : (
          <div className={styles.scroll} role="region" aria-labelledby="people-caption" tabIndex={0}>
            <table className={styles.table}>
              <caption id="people-caption">{caption}</caption>
              <thead>
                <tr>
                  <th scope="col">Email</th>
                  <th scope="col">Roles</th>
                  <th scope="col">Languages</th>
                  <th scope="col">Last decision</th>
                  <th scope="col">Joined</th>
                  <th scope="col">Change</th>
                </tr>
              </thead>
              <tbody>
                {people.map((p) => {
                  const changes = changesFor(p);
                  const open = pending?.id === p.id ? pending.change : null;
                  const who = p.email ?? "an account without an email";
                  return (
                    <tr key={p.id} data-person={p.email ?? p.id}>
                      <th scope="row" className={styles.wrap}>
                        {p.email ?? <span className={styles.muted}>No email</span>}
                        {p.you || p.deletion_due_at ? (
                          <span className={styles.tags}>
                            {p.you ? <Tag>You</Tag> : null}
                            {p.deletion_due_at ? <Tag>Deletion on {day(p.deletion_due_at)}</Tag> : null}
                          </span>
                        ) : null}
                      </th>
                      <td>{p.roles.length ? p.roles.map((r) => ROLE_LABEL[r]).join(", ") : <span className={styles.muted}>Learner</span>}</td>
                      <td>
                        {p.languages.length ? (
                          <ul className={styles.list}>
                            {p.languages.map((l) => (
                              <li key={`${l.lang}/${l.dialect}`}>
                                {languageLabel(l, nameOf)}
                                {l.area ? <span className={`${styles.hint} ${styles.area}`}>{areaLabel(l)}</span> : null}
                              </li>
                            ))}
                          </ul>
                        ) : (
                          <span className={styles.muted}>None</span>
                        )}
                      </td>
                      <td>{day(p.last_decision_at)}</td>
                      <td>{day(p.created_at)}</td>
                      <td>
                        <details className={styles.change}>
                          <summary>
                            Change roles<span className="visually-hidden"> of {who}</span>
                          </summary>
                          <div className={styles.changeBody}>
                            {open ? (
                              <div className={styles.confirm} role="group" aria-labelledby={`confirm-${p.id}`}>
                                <p id={`confirm-${p.id}`} className={styles.confirmTitle}>
                                  {confirmText(open)}
                                </p>
                                <div className={styles.actions}>
                                  <Button variant="primary" disabled={busy} aria-busy={busy || undefined} onClick={() => void apply(open)}>
                                    {busy ? "Saving…" : open.kind === "grant" ? "Yes, grant" : "Yes, remove"}
                                  </Button>
                                  <Button disabled={busy} onClick={() => setPending(null)}>
                                    Cancel
                                  </Button>
                                </div>
                              </div>
                            ) : (
                              <div className={styles.actions}>
                                {changes.map((c, i) => (
                                  <Button key={`${i}:${c.kind}:${c.role}:${c.lang ?? ""}`} disabled={busy} onClick={() => setPending({ id: p.id, change: c })}>
                                    {actionLabel(c)}
                                  </Button>
                                ))}
                              </div>
                            )}
                            {p.you && p.roles.includes("admin") ? <p className={styles.hint}>You can&apos;t remove your own admin role: another admin can.</p> : null}
                          </div>
                        </details>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {total > limit ? (
          <nav className={styles.pager} aria-label="People pages">
            <span>
              {shownFrom}–{shownTo} of {total}
            </span>
            {offset > 0 ? (
              <Link className="tk-btn" href={pageHref(Math.max(0, offset - limit))}>
                Previous
              </Link>
            ) : null}
            {offset + limit < total ? (
              <Link className="tk-btn" href={pageHref(offset + limit)}>
                Next
              </Link>
            ) : null}
          </nav>
        ) : null}
      </section>
    </>
  );
}
