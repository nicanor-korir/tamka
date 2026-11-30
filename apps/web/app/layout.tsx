import "@tamka/ui/tamka.css";
import "./globals.css";

import type { Metadata, Viewport } from "next";
import { Bricolage_Grotesque, JetBrains_Mono, Source_Sans_3 } from "next/font/google";
import type { ReactNode } from "react";
import { themeBootScript } from "@/components/theme";
import { BRAND, BRAND_DARK_SURFACE } from "@/lib/brand";
import { DEFAULT_DESCRIPTION, DEFAULT_TITLE, OPEN_GRAPH_BASE, SITE_NAME, indexingAllowed, siteUrl } from "@/lib/seo";
import { errorBeaconScript } from "@/lib/observability/errorBeacon";
import { SW_ENABLED, swBootScript } from "@/lib/offline/flags";

const display = Bricolage_Grotesque({ subsets: ["latin", "latin-ext"], axes: ["opsz"], variable: "--font-bricolage", display: "swap" });
// latin-ext covers ĩ and ũ.
const sans = Source_Sans_3({ subsets: ["latin", "latin-ext"], weight: ["400", "600", "700"], variable: "--font-source-sans", display: "swap" });
const mono = JetBrains_Mono({ subsets: ["latin"], weight: ["500"], variable: "--font-jetbrains", display: "swap" });

/**
 * L-02 (docs/brand.md → SEO): defaults every page inherits. Pages set a short `title` (the
 * template adds "· Tamka"); public pages use publicMetadata (canonical link), the rest
 * privateMetadata (noindex). Icons, og:image and twitter:image come from the app/ file
 * conventions (icon.svg, favicon.ico, apple-icon.tsx, opengraph-image.tsx, twitter-image.tsx).
 * A function, so SITE_URL and SITE_INDEXING are read when a page renders.
 */
export function generateMetadata(): Metadata {
  const indexable = indexingAllowed();
  return {
    metadataBase: new URL(siteUrl()),
    title: { default: DEFAULT_TITLE, template: "%s · Tamka" },
    description: DEFAULT_DESCRIPTION,
    applicationName: SITE_NAME,
    authors: [{ name: SITE_NAME }],
    creator: SITE_NAME,
    publisher: SITE_NAME,
    keywords: ["learn Kiswahili", "learn Swahili", "learn Nandi", "Kalenjin", "Kenyan languages", "language learning", "pronunciation", "native speakers", "spaced repetition"],
    category: "education",
    // No title or description here: Next fills og:/twitter: title and description from each page's
    // own, and the images come from the nearest opengraph-image/twitter-image file. (A page that set
    // `openGraph` itself would replace this whole object and lose the inherited image.)
    openGraph: { ...OPEN_GRAPH_BASE },
    twitter: { card: "summary_large_image" },
    robots: indexable ? { index: true, follow: true } : { index: false, follow: false },
    formatDetection: { telephone: false },
  };
}

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: BRAND.surface },
    { media: "(prefers-color-scheme: dark)", color: BRAND_DARK_SURFACE },
  ],
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    // data-theme is set before paint by themeBootScript, so the server markup can't know it.
    <html lang="en" className={`${display.variable} ${sans.variable} ${mono.variable}`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeBootScript }} />
        <script dangerouslySetInnerHTML={{ __html: swBootScript(SW_ENABLED) }} />
        {/* M7-03: browser error reports (message, route, release only); inline, so no route JS. */}
        <script dangerouslySetInnerHTML={{ __html: errorBeaconScript(process.env.NEXT_PUBLIC_RELEASE ?? "dev") }} />
      </head>
      <body className="tk-root">
        {/* First focusable element on every page (M7-01): jumps past the navigation. */}
        <a className="skip-link" href="#main">
          Skip to main content
        </a>
        {children}
      </body>
    </html>
  );
}
