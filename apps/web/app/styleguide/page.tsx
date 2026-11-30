import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Showcase } from "./Showcase";
import styles from "./styleguide.module.css";
import { privateMetadata } from "@/lib/seo";

export const metadata: Metadata = privateMetadata("Styleguide");

/** Dev-only catalogue of every @tamka/ui component in light and dark. */
export default function StyleguidePage() {
  if (process.env.NODE_ENV === "production") notFound();

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <div>
          <h1 className="tk-display">Styleguide</h1>
          <p className={styles.intro}>Every component from docs/08-DESIGN-SYSTEM.md, side by side in both themes.</p>
        </div>
        <ThemeToggle />
      </header>
      <main id="main" className={styles.themes}>
        {(["light", "dark"] as const).map((theme) => (
          <section key={theme} data-theme={theme} className={`tk-root ${styles.panel}`} aria-labelledby={`theme-${theme}`}>
            <h2 id={`theme-${theme}`} className="tk-display">
              {theme === "light" ? "Light" : "Dark"}
            </h2>
            <Showcase theme={theme} />
          </section>
        ))}
      </main>
    </div>
  );
}
