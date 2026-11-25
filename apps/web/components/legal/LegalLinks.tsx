import Link from "next/link";
import styles from "./legal.module.css";

/**
 * "Privacy" and "Terms" (C-01), for the landing page footer, /settings and the legal pages
 * themselves. A server component: plain links, no client JS.
 */
export function LegalLinks({ className }: { className?: string }) {
  return (
    <nav aria-label="Privacy and terms" className={`${styles.legalLinks} ${className ?? ""}`}>
      <ul>
        <li>
          <Link className="tk-link" href="/privacy">
            Privacy
          </Link>
        </li>
        <li>
          <Link className="tk-link" href="/terms">
            Terms
          </Link>
        </li>
      </ul>
    </nav>
  );
}
