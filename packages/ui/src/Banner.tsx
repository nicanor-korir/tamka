import type { ReactElement, ReactNode } from "react";
import { Icon } from "./Icon";

export type BannerTone = "info" | "warn" | "error" | "success";

const ICON = { info: "info", warn: "warning", error: "error", success: "success" } as const;

export interface BannerProps {
  tone: BannerTone;
  children: ReactNode;
  /** A control at the end of the banner, e.g. a Dismiss button. */
  action?: ReactNode;
}

/** Persistent inline state message. Errors that block the task use role="alert"; the rest role="status". */
export function Banner({ tone, children, action }: BannerProps): ReactElement {
  return (
    <div className={`tk-banner is-${tone}`} role={tone === "error" ? "alert" : "status"}>
      <Icon name={ICON[tone]} />
      <span>{children}</span>
      {action ? <span className="tk-banner-action">{action}</span> : null}
    </div>
  );
}
