import "@tamka/ui/tamka.css";
import "./globals.css";

import type { Metadata } from "next";
import { Bricolage_Grotesque, JetBrains_Mono, Source_Sans_3 } from "next/font/google";
import type { ReactNode } from "react";
import { themeBootScript } from "@/components/theme";
import { errorBeaconScript } from "@/lib/observability/errorBeacon";
import { SW_ENABLED, swBootScript } from "@/lib/offline/flags";

const display = Bricolage_Grotesque({ subsets: ["latin", "latin-ext"], axes: ["opsz"], variable: "--font-bricolage", display: "swap" });
// latin-ext covers ĩ and ũ.
const sans = Source_Sans_3({ subsets: ["latin", "latin-ext"], weight: ["400", "600", "700"], variable: "--font-source-sans", display: "swap" });
const mono = JetBrains_Mono({ subsets: ["latin"], weight: ["500"], variable: "--font-jetbrains", display: "swap" });

export const metadata: Metadata = {
  title: "Tamka",
  description: "Speak Kenya's languages, checked by the people who speak them.",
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
