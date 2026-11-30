import type { Metadata } from "next";
import { privateMetadata } from "@/lib/seo";
import { Logo } from "@/components/Logo";
import styles from "../listen.module.css";
import { ListenTest } from "./ListenTest";

// The token in the URL is the listener's key: never index the page, never send it as a referrer.
export const metadata: Metadata = privateMetadata("Listening test", { referrer: "no-referrer" });

/** /listen/[token] (R-13, owner decision 14): an invited listener's blind A/B test. No account. */
export default async function ListenRoute({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params;
  return (
    <main id="main" className={styles.page}>
      <Logo size="sm" />
      <ListenTest token={token} />
    </main>
  );
}
