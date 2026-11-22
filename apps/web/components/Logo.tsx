import Link from "next/link";
import styles from "./logo.module.css";

/** The waveform mark and "tamka" wordmark, linking home. */
export function Logo({ href = "/", size = "md" }: { href?: string; size?: "md" | "sm" }) {
  return (
    <Link href={href} className={`${styles.logo} ${size === "sm" ? styles.sm : ""}`}>
      <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
        <rect x="3" y="9" width="4" height="8" rx="2" />
        <rect x="10" y="5" width="4" height="14" rx="2" />
        <rect x="17" y="2" width="4" height="20" rx="2" />
      </svg>
      <span>tamka</span>
    </Link>
  );
}
