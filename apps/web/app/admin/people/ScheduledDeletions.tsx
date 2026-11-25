"use client";

import { Banner, Button, type BannerTone } from "@tamka/ui";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ApiError } from "@/lib/api/client";
import { ROLE_LABEL, day, restoreDeletedAccount, type DeletionsPage } from "@/lib/admin/api";
import styles from "../admin.module.css";

/**
 * Accounts scheduled for deletion (M8-03; owner 2026-11-24: a 30-day grace period, and no user is
 * ever permanently deleted). Each is closed now; the nightly job finalises it on its date. An admin
 * can restore one before then (as the person can by signing in), for example after an email.
 */
export function ScheduledDeletions({ page }: { page: DeletionsPage }) {
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ tone: BannerTone; text: string } | null>(null);
  const after =
    page.final_action === "anonymise"
      ? "the email is removed and voice recordings deleted; learning data and review work stay, without a name"
      : "the account stays closed and everything is kept, the email too";

  const restore = async (userId: string, who: string) => {
    setBusy(userId);
    setNotice(null);
    try {
      const out = await restoreDeletedAccount(userId);
      setNotice({ tone: out.restored ? "success" : "info", text: out.restored ? `Restored ${who}. They can sign in again.` : `${who} wasn't scheduled for deletion any more.` });
      router.refresh();
    } catch (e) {
      setNotice({ tone: "error", text: e instanceof ApiError && e.status < 500 ? e.message : "We couldn't reach Tamka. Check your connection and try again." });
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className={`tk-card ${styles.panel}`} aria-labelledby="deletions-title" data-scheduled-deletions="">
      <h2 id="deletions-title" className={styles.h2}>
        Scheduled deletions
      </h2>
      <p className={styles.caption}>
        Closed accounts, deleted {page.grace_days} days after the person asked. On the date, {after}.
      </p>
      <div aria-live="polite">{notice ? <Banner tone={notice.tone}>{notice.text}</Banner> : null}</div>
      {page.scheduled.length === 0 ? (
        <p className={styles.muted}>No account is scheduled for deletion.</p>
      ) : (
        <div className={styles.scroll} role="region" aria-labelledby="deletions-caption" tabIndex={0}>
          <table className={styles.table}>
            <caption id="deletions-caption">Accounts scheduled for deletion ({page.scheduled.length})</caption>
            <thead>
              <tr>
                <th scope="col">Account</th>
                <th scope="col">Roles</th>
                <th scope="col">Asked</th>
                <th scope="col">Deleted on</th>
                <th scope="col">Restore</th>
              </tr>
            </thead>
            <tbody>
              {page.scheduled.map((d) => {
                const who = d.email ?? "this account";
                return (
                  <tr key={d.user_id} data-scheduled={d.email ?? d.user_id}>
                    <th scope="row" className={styles.wrap}>
                      {d.email ?? <span className={styles.muted}>No email</span>}
                    </th>
                    <td>{d.roles.length ? d.roles.map((r) => ROLE_LABEL[r]).join(", ") : <span className={styles.muted}>Learner</span>}</td>
                    <td>{day(d.requested_at)}</td>
                    <td>{day(d.due_at)}</td>
                    <td>
                      <Button disabled={busy !== null} aria-busy={busy === d.user_id || undefined} aria-label={`Restore ${who}`} onClick={() => void restore(d.user_id, who)}>
                        Restore
                      </Button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
