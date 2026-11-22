"use client";

import { IconButton } from "@tamka/ui";
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import styles from "./trust.module.css";

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export interface SheetProps {
  /** Id of the sheet's heading (rendered by the caller inside `children`). */
  labelledBy: string;
  onClose: () => void;
  children: ReactNode;
  /** Label of the close (X) button. */
  closeLabel?: string;
  /** Where focus goes on close. Default: the element focused when the sheet opened. */
  returnFocus?: RefObject<HTMLElement | null>;
}

/**
 * A modal bottom sheet (role="dialog") over a dimmed page: the report sheet and the badge
 * explainer. Focus moves into it and is trapped; Escape, the X and a tap on the backdrop close it;
 * focus goes back to whatever opened it. Rendered in a portal so it never sits inside the feedback
 * sheet's live region. Keys pressed inside never reach the page (the lesson player's 1–9/Enter/Escape).
 */
export function Sheet({ labelledBy, onClose, children, closeLabel = "Close", returnFocus }: SheetProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  // The opener, captured before the sheet takes focus.
  const [opener] = useState<HTMLElement | null>(() => (typeof document === "undefined" ? null : (document.activeElement as HTMLElement | null)));

  useEffect(() => {
    const panel = panelRef.current;
    // The page behind is inert while the sheet is open (no focus, no clicks, hidden from AT).
    const host = panel?.parentElement ?? null;
    const background = [...document.body.children].filter((el) => el !== host && !el.hasAttribute("inert"));
    for (const el of background) el.setAttribute("inert", "");
    const first = panel?.querySelector<HTMLElement>("[data-autofocus]") ?? panel?.querySelector<HTMLElement>(FOCUSABLE);
    first?.focus();
    const back = returnFocus;
    return () => {
      for (const el of background) el.removeAttribute("inert");
      const target = back?.current ?? opener;
      if (target?.isConnected) target.focus();
    };
  }, [opener, returnFocus]);

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    e.stopPropagation();
    if (e.key === "Escape") {
      e.preventDefault();
      onClose();
      return;
    }
    if (e.key !== "Tab") return;
    const nodes = [...(panelRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? [])];
    const first = nodes[0];
    const last = nodes[nodes.length - 1];
    if (!first || !last) return;
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  };

  if (typeof document === "undefined") return null;
  return createPortal(
    <div className={styles.backdrop} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={panelRef} className={styles.sheet} role="dialog" aria-modal="true" aria-labelledby={labelledBy} onKeyDown={onKeyDown}>
        <span className={styles.grip} aria-hidden="true" />
        <IconButton className={styles.close} icon="x" label={closeLabel} onClick={onClose} />
        {children}
      </div>
    </div>,
    document.body,
  );
}
