/**
 * The privacy notice and terms (C-01; /privacy, /terms). The text lives in the pages and is
 * written only from docs/09-DATA-ETHICS-PRIVACY.md and what the app does; the server supplies the
 * contact address and the deletion policy (GET /v1/legal). Both pages are drafts until a qualified
 * person has reviewed them (docs/13 → Go-live checklist).
 */

/** When the text last changed. Update it with every change to either page. */
export const LEGAL_UPDATED = "2026-11-25";

/** GET /v1/legal. */
export interface Legal {
  /** CONTACT_EMAIL, else the address in EMAIL_FROM; null when the server has neither. */
  contact_email: string | null;
  deletion_grace_days: number;
  deletion_final_action: "retain" | "anonymise";
}

/** What the pages say when the API didn't answer: the defaults as built (docs/09 → User rights). */
export const LEGAL_DEFAULTS: Legal = { contact_email: null, deletion_grace_days: 30, deletion_final_action: "retain" };

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** "2026-11-25" → "25 November 2026". */
export function legalDate(iso: string = LEGAL_UPDATED): string {
  const [y, m, d] = iso.split("-").map(Number);
  return `${d} ${MONTHS[(m ?? 1) - 1]} ${y}`;
}

/** The visible draft line both pages carry. */
export const draftLine = (iso: string = LEGAL_UPDATED): string => `Draft: last updated ${legalDate(iso)}`;
