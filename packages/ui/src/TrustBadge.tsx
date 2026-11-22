import type { ReactElement } from "react";
import type { TrustStatus } from "./domain";
import { Icon } from "./Icon";

/** Learners never see rejected items, so there is no badge for them. */
export type BadgeTrustStatus = Exclude<TrustStatus, "rejected">;

const BADGE = {
  verified: { className: "verified", icon: "shield-check", label: "Native-verified" },
  pending_review: { className: "review", icon: "clock", label: "Pending review" },
  ai_generated: { className: "ai", icon: "sparkle", label: "AI-generated" },
} as const;

export interface TrustBadgeProps {
  status: BadgeTrustStatus;
  /** Shorter label in tight spaces (e.g. "Verified" on a word card). */
  label?: string;
}

/** Provenance of a piece of content. Every item shows one. */
export function TrustBadge({ status, label }: TrustBadgeProps): ReactElement {
  const badge = BADGE[status];
  return (
    <span className={`tk-trust ${badge.className}`} data-trust={status}>
      <Icon name={badge.icon} />
      {label ?? badge.label}
    </span>
  );
}
