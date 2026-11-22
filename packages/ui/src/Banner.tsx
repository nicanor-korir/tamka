import type { ReactElement, ReactNode } from "react";
import { Icon } from "./Icon";

export type BannerTone = "info" | "warn" | "error" | "success";

const ICON = { info: "info", warn: "warning", error: "error", success: "success" } as const;

export interface BannerProps {
  tone: BannerTone;
  children: ReactNode;
}

/** Persistent inline state message. Errors that block the task use role="alert"; the rest role="status". */
export function Banner({ tone, children }: BannerProps): ReactElement {
  return (
    <div className={`tk-banner is-${tone}`} role={tone === "error" ? "alert" : "status"}>
      <Icon name={ICON[tone]} />
      <span>{children}</span>
    </div>
  );
}
