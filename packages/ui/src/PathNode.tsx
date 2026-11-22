import type { ReactElement } from "react";
import { Icon } from "./Icon";

export type PathNodeStatus = "done" | "current" | "locked";

export interface PathNodeProps {
  /** Lesson or unit title. */
  title: string;
  status: PathNodeStatus;
  onOpen?: () => void;
}

const SUFFIX: Record<PathNodeStatus, string> = { done: "completed", current: "start lesson", locked: "locked" };
const ICON = { done: "check", current: "star", locked: "lock" } as const;

/** One lesson on the learning path. Only one node is ever `current`. */
export function PathNode({ title, status, onOpen }: PathNodeProps): ReactElement {
  return (
    <div className="tk-node-wrap">
      <button
        type="button"
        className={`tk-node is-${status}`}
        aria-label={`${title}, ${SUFFIX[status]}`}
        aria-disabled={status === "locked" ? true : undefined}
        onClick={status === "locked" ? undefined : onOpen}
      >
        <Icon name={ICON[status]} />
      </button>
      <span className="tk-node-label" aria-hidden="true">
        {title}
      </span>
    </div>
  );
}
