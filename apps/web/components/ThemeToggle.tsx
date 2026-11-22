"use client";

import { Button, Icon, IconButton } from "@tamka/ui";
import { useSyncExternalStore } from "react";
import { THEME_STORAGE_KEY, type Theme } from "./theme";

function subscribe(onChange: () => void): () => void {
  const observer = new MutationObserver(onChange);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  return () => observer.disconnect();
}

const getTheme = (): Theme => (document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light");
const getServerTheme = (): Theme | null => null;

/** Overrides the prefers-color-scheme default by setting data-theme on <html> and remembering it. */
export function ThemeToggle({ compact = false }: { compact?: boolean }) {
  const theme = useSyncExternalStore(subscribe, getTheme, getServerTheme);
  const dark = theme === "dark";

  const toggle = () => {
    const next: Theme = dark ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try {
      localStorage.setItem(THEME_STORAGE_KEY, next);
    } catch {
      // Storage can be unavailable (private mode, blocked site data); the toggle still works for this page.
    }
  };

  if (compact) {
    return (
      <IconButton
        icon={dark ? "moon" : "sun"}
        label="Dark theme"
        onClick={toggle}
        aria-pressed={theme === null ? undefined : dark}
        data-testid="theme-toggle"
      />
    );
  }

  return (
    <Button onClick={toggle} aria-pressed={theme === null ? undefined : dark} data-testid="theme-toggle">
      <Icon name={dark ? "moon" : "sun"} />
      Dark theme
    </Button>
  );
}
