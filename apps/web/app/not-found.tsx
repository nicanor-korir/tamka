import type { Metadata } from "next";
import Link from "next/link";
import { Logo } from "@/components/Logo";
import styles from "./not-found.module.css";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Page not found");

/** 404 (M7-01): a real heading, a way back, tokens only. */
export default function NotFound() {
  return (
    <main id="main" className={styles.page}>
      <Logo size="sm" />
      <h1 className={styles.title}>We can&apos;t find that page</h1>
      <p className={styles.text}>The link may be old, or the page may have moved.</p>
      <div className={styles.actions}>
        <Link className="tk-btn tk-btn-primary" href="/learn">
          Go to your lessons
        </Link>
        <Link className="tk-btn tk-btn-ghost" href="/">
          Tamka home
        </Link>
      </div>
    </main>
  );
}
