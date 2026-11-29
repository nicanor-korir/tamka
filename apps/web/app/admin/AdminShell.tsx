import { Banner } from "@tamka/ui";
import Link from "next/link";
import type { ReactNode } from "react";
import { Logo } from "@/components/Logo";
import styles from "./admin.module.css";

export type AdminSection = "overview" | "people" | "audit" | "reviewers" | "audio" | "listening" | "usage" | "errors";

export const ADMIN_NAV: Array<{ id: AdminSection; href: string; label: string }> = [
  { id: "overview", href: "/admin", label: "Overview" },
  { id: "people", href: "/admin/people", label: "People and roles" },
  { id: "audit", href: "/admin/audit", label: "Audit log" },
  { id: "reviewers", href: "/admin/reviewers", label: "Reviewer quality" },
  { id: "audio", href: "/admin/audio", label: "Audio" },
  { id: "listening", href: "/admin/listening", label: "Listening tests" },
  { id: "usage", href: "/admin/usage", label: "Usage" },
  { id: "errors", href: "/admin/errors", label: "Errors" },
];

export const LOGIN = "/save?intent=login";

/**
 * The admin console's frame (A-01): the reviewer desk's header look, then the console's sections.
 * `current` marks the open section (aria-current). Server component.
 */
export function AdminShell({ current, children }: { current: AdminSection; children: ReactNode }) {
  return (
    <div className={styles.page}>
      <header className={styles.top}>
        <div className={`${styles.container} ${styles.topInner}`}>
          <Logo size="sm" href="/learn" />
          <span className={styles.role}>Admin</span>
          <div className={styles.topLinks}>
            <Link className="tk-btn" href="/reviewer/applications">
              Applications
            </Link>
            <Link className="tk-btn" href="/reviewer">
              Review queue
            </Link>
          </div>
        </div>
        <nav className={`${styles.container} ${styles.nav}`} aria-label="Admin console">
          <ul>
            {ADMIN_NAV.map((s) => (
              <li key={s.id}>
                <Link href={s.href} aria-current={s.id === current ? "page" : undefined}>
                  {s.label}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      </header>
      <main id="main" className={`${styles.container} ${styles.main}`}>
        {children}
      </main>
    </div>
  );
}

/** What a non-admin (or a failed request) sees instead of the console. */
export function AdminProblem({ status, code }: { status: number; code?: string }) {
  const notAdmin = status === 403 && code === "forbidden_role";
  return (
    <main id="main" className={styles.gate}>
      <Logo size="sm" />
      <h1 className={styles.title}>{notAdmin ? "The admin console is for admins" : "We couldn't open the admin console"}</h1>
      <Banner tone="error">
        {notAdmin
          ? "Your account isn't an admin. If you are one, log in with that account. Lead reviewers handle sign-ups on the applications page."
          : "The admin service isn't answering right now. Try again in a moment."}
      </Banner>
      {notAdmin ? (
        <>
          <Link className="tk-btn tk-btn-primary" href={LOGIN}>
            Log in
          </Link>
          <Link className="tk-link" href="/reviewer">
            Back to the review queue
          </Link>
        </>
      ) : (
        <Link className="tk-btn tk-btn-primary" href="/admin">
          Try again
        </Link>
      )}
    </main>
  );
}
