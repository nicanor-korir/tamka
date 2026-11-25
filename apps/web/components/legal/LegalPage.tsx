import type { ReactNode } from "react";
import { Logo } from "@/components/Logo";
import { apiGet } from "@/lib/api-server";
import { LEGAL_DEFAULTS, draftLine, type Legal } from "@/lib/legal";
import styles from "./legal.module.css";
import { LegalLinks } from "./LegalLinks";

/** The server's contact and deletion policy (GET /v1/legal); the built defaults if it didn't answer. */
export async function loadLegal(): Promise<Legal> {
  const res = await apiGet<Legal>("/v1/legal");
  return res.ok ? res.data : LEGAL_DEFAULTS;
}

/** How to reach Tamka, as a sentence part: the address as a mailto link, or where to go instead. */
export function Contact({ email }: { email: string | null }) {
  if (!email) {
    return <>the address Tamka&apos;s emails come from (this server hasn&apos;t set a contact address yet)</>;
  }
  return (
    <a className="tk-link" href={`mailto:${email}`}>
      {email}
    </a>
  );
}

/** The shell both pages share: the logo, the title with its visible draft line, the text, the links. */
export function LegalPage({ title, lead, children }: { title: string; lead: ReactNode; children: ReactNode }) {
  return (
    <div className={styles.page}>
      <header className={styles.top}>
        <Logo size="sm" />
        <LegalLinks />
      </header>
      <main id="main" className={styles.main}>
        <div className={styles.head}>
          <h1 className={styles.title}>{title}</h1>
          <p className={styles.draft} data-legal-draft="">
            {draftLine()}
          </p>
          <p className={styles.lead}>{lead}</p>
        </div>
        {children}
      </main>
      <footer className={styles.foot}>
        <p>
          A draft written from how Tamka works today. It will be reviewed by a qualified person before Tamka launches publicly, and this page will say when it
          changes.
        </p>
      </footer>
    </div>
  );
}

/** One titled part of a legal page. */
export function LegalSection({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section id={id} className={styles.section} aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`}>{title}</h2>
      {children}
    </section>
  );
}

export { styles as legalStyles };
