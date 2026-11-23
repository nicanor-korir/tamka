import "@tamka/ui/tamka.css";
import "./globals.css";

import type { Metadata } from "next";
import { Bricolage_Grotesque, JetBrains_Mono, Source_Sans_3 } from "next/font/google";
import type { ReactNode } from "react";
import { OfflineSupport } from "@/components/OfflineSupport";
import { themeBootScript } from "@/components/theme";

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
      </head>
      <body className="tk-root">
        {/* First focusable element on every page (M7-01): jumps past the navigation. */}
        <a className="skip-link" href="#main">
          Skip to main content
        </a>
        {children}
        <OfflineSupport />
      </body>
    </html>
  );
}
