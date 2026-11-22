import type { ReactElement, Ref } from "react";
import type { TrustStatus } from "./domain";
import { Icon } from "./Icon";

/** Learners never see rejected items, so there is no badge for them. */
export type BadgeTrustStatus = Exclude<TrustStatus, "rejected">;

const BADGE = {
  verified: { className: "verified", icon: "shield-check", label: "Native-verified" },
  pending_review: { className: "review", icon: "clock", label: "Pending review" },
  ai_generated: { className: "ai", icon: "sparkle", label: "AI-generated" },
} as const;

/**
 * What each badge means, in plain words (M5-01 explainer). Shared by every surface that explains a
 * badge, so the lesson, the lexicon and the reviewer desk say the same thing.
 */
export const TRUST_EXPLAINER: Record<BadgeTrustStatus, { title: string; text: string }> = {
  verified: {
    title: "Native-verified",
    text: "Native speakers checked this and approved it before it reached your lessons.",
  },
  pending_review: {
    title: "Pending review",
    text: "No native speaker has approved this yet, so it may change. Core lessons only use approved content.",
  },
  ai_generated: {
    title: "AI-generated",
    text: "A computer model wrote this and nobody has checked it yet. AI often gets Kenyan languages wrong, so treat it as a guess.",
  },
};

export const trustLabel = (status: BadgeTrustStatus): string => BADGE[status].label;

export interface TrustBadgeProps {
  status: BadgeTrustStatus;
  /** Shorter label in tight spaces (e.g. "Verified" on a word card). */
  label?: string;
  /**
   * Makes the badge a button that opens its explainer (M5-01: "Tap opens the explainer and
   * Report"). Without it the badge is plain text.
   */
  onOpen?: () => void;
  /** The explainer is showing (button form only). */
  expanded?: boolean;
  ref?: Ref<HTMLButtonElement>;
}

/** Provenance of a piece of content. Every item shows one. */
export function TrustBadge({ status, label, onOpen, expanded, ref }: TrustBadgeProps): ReactElement {
  const badge = BADGE[status];
  const text = label ?? badge.label;
  if (onOpen) {
    return (
      <button
        ref={ref}
        type="button"
        className={`tk-trust ${badge.className}`}
        data-trust={status}
        aria-haspopup="dialog"
        aria-expanded={expanded ?? false}
        aria-label={`${text}: what does this mean?`}
        onClick={onOpen}
      >
        <Icon name={badge.icon} />
        {text}
      </button>
    );
  }
  return (
    <span className={`tk-trust ${badge.className}`} data-trust={status}>
      <Icon name={badge.icon} />
      {text}
    </span>
  );
}
