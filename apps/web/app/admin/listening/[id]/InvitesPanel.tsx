"use client";

import { Banner, Button, type BannerTone } from "@tamka/ui";
import { useRouter } from "next/navigation";
import { useId, useState } from "react";
import { day } from "@/lib/admin/api";
import { ApiError } from "@/lib/api/client";
import {
  INVITE_STATUS,
  closeTest,
  createInvites,
  deleteTest,
  revokeInvite,
  type InviteRow,
  type ListeningTestSummary,
  type NewInvite,
} from "@/lib/listening/api";
import styles from "../../admin.module.css";

const failure = (e: unknown): string =>
  e instanceof ApiError && e.status < 500 ? e.message : "We couldn't reach Tamka. Check your connection and try again.";

/**
 * Invite links (R-13): create up to 10 at a time, each shown once (only its hash is kept), copy
 * them, revoke one, or close the test (every link stops working; the results stay).
 */
export function InvitesPanel({ test, invites }: { test: ListeningTestSummary; invites: InviteRow[] }) {
  const id = useId();
  const router = useRouter();
  const [count, setCount] = useState(5);
  const [days, setDays] = useState(14);
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState<NewInvite[]>([]);
  const [notice, setNotice] = useState<{ tone: BannerTone; text: string } | null>(null);
  const open = test.status === "open";

  const run = async (action: () => Promise<string>) => {
    if (busy) return;
    setBusy(true);
    setNotice(null);
    try {
      setNotice({ tone: "success", text: await action() });
      router.refresh();
    } catch (e) {
      setNotice({ tone: "error", text: failure(e) });
    } finally {
      setBusy(false);
    }
  };

  const create = () =>
    run(async () => {
      const out = await createInvites(test.id, count, days);
      setMade(out.invites);
      return `${out.invites.length} invite ${out.invites.length === 1 ? "link" : "links"} made. Copy them now: they aren't shown again.`;
    });

  const copy = async (invite: NewInvite) => {
    try {
      await navigator.clipboard.writeText(invite.url);
      setNotice({ tone: "success", text: `Copied the link for ${invite.label}.` });
    } catch {
      setNotice({ tone: "warn", text: "Couldn't copy. Select the link and copy it by hand." });
    }
  };

  return (
    <section className={`tk-card ${styles.panel}`} aria-labelledby={`${id}-title`}>
      <div className={styles.panelHead}>
        <h2 id={`${id}-title`} className={styles.h2}>
          Listeners
        </h2>
        <p className={styles.caption}>
          Send each listener their own link (by message, not in a group chat). No account is needed; the link is the key, so treat it like a password. Labels
          are yours; don&apos;t put names in them.
        </p>
      </div>

      {open ? (
        <div className={styles.form}>
          <div className={styles.field}>
            <label htmlFor={`${id}-count`}>How many links</label>
            <input
              id={`${id}-count`}
              type="number"
              min={1}
              max={10}
              className="tk-input"
              value={count}
              disabled={busy}
              onChange={(e) => setCount(Math.min(10, Math.max(1, Number(e.target.value) || 1)))}
            />
          </div>
          <div className={styles.field}>
            <label htmlFor={`${id}-days`}>Valid for (days)</label>
            <input
              id={`${id}-days`}
              type="number"
              min={1}
              max={30}
              className="tk-input"
              value={days}
              disabled={busy}
              onChange={(e) => setDays(Math.min(30, Math.max(1, Number(e.target.value) || 1)))}
            />
          </div>
          <Button variant="primary" disabled={busy} aria-busy={busy || undefined} onClick={() => void create()}>
            Create invite links
          </Button>
        </div>
      ) : (
        <p className={styles.muted}>This test is closed: its links don&apos;t work any more. The results stay.</p>
      )}

      <div aria-live="polite">{notice ? <Banner tone={notice.tone}>{notice.text}</Banner> : null}</div>

      {made.length ? (
        <ul className={styles.results} aria-label="New invite links (shown once)" data-new-invites>
          {made.map((m) => (
            <li key={m.id}>
              <span>{m.label}: </span>
              <code className="tk-mono" data-invite-url>
                {m.url}
              </code>{" "}
              <Button variant="ghost" onClick={() => void copy(m)} aria-label={`Copy the link for ${m.label}`}>
                Copy
              </Button>
            </li>
          ))}
        </ul>
      ) : null}

      {invites.length ? (
        <div className={styles.scroll} role="region" aria-labelledby={`${id}-caption`} tabIndex={0}>
          <table className={styles.table}>
            <caption id={`${id}-caption`}>Invites</caption>
            <thead>
              <tr>
                <th scope="col">Label</th>
                <th scope="col">Status</th>
                <th scope="col" className={styles.num}>
                  Pairs answered
                </th>
                <th scope="col">Opened</th>
                <th scope="col">Expires</th>
                <th scope="col">
                  <span className="visually-hidden">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {invites.map((i) => (
                <tr key={i.id}>
                  <th scope="row">{i.label}</th>
                  <td>{INVITE_STATUS[i.status]}</td>
                  <td className={`${styles.num} tk-mono`}>
                    {i.answered} / {test.pairs}
                  </td>
                  <td>{i.first_seen_at ? day(i.first_seen_at) : "Not yet"}</td>
                  <td>{day(i.expires_at)}</td>
                  <td>
                    {i.status === "active" ? (
                      <Button
                        variant="ghost"
                        disabled={busy}
                        aria-label={`Revoke ${i.label}`}
                        onClick={() =>
                          void run(async () => {
                            await revokeInvite(test.id, i.id);
                            return `${i.label}'s link is revoked.`;
                          })
                        }
                      >
                        Revoke
                      </Button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      <div className={styles.actions}>
        {open ? (
          <Button
            variant="ghost"
            disabled={busy}
            onClick={() =>
              void run(async () => {
                await closeTest(test.id);
                return "The test is closed. Every link has stopped working.";
              })
            }
          >
            Close the test
          </Button>
        ) : null}
        <Button
          variant="ghost"
          disabled={busy}
          onClick={() => {
            if (!window.confirm("Delete this test, its answers and its clips? This can't be undone.")) return;
            void run(async () => {
              await deleteTest(test.id);
              router.push("/admin/listening");
              return "Deleted.";
            });
          }}
        >
          Delete the test
        </Button>
      </div>
      <p className={styles.caption}>Delete a test when a speaker in it withdraws their consent: the clips and answers go with it.</p>
    </section>
  );
}
