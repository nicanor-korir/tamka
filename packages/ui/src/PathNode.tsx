import type { CSSProperties, ReactElement, ReactNode } from "react";
import { Icon } from "./Icon";

export type PathNodeStatus = "done" | "current" | "locked";

export interface PathNodeProps {
  /** Lesson or unit title. */
  title: string;
  status: PathNodeStatus;
  /** Done and current nodes: render as a link to the lesson (works without JavaScript). */
  href?: string;
  /** Called on tap. On a locked node it should explain why it's locked (see `explanationId`). */
  onOpen?: () => void;
  /** Visible note above the node, e.g. "Lesson 3 · 6 min" on the current one. */
  bubble?: ReactNode;
  /**
   * Locked nodes that explain themselves: the explanation, its id and whether it is showing. The
   * explanation lives in an always-present `role="status"` region so screen readers announce it.
   */
  explanation?: ReactNode;
  explanationId?: string;
  expanded?: boolean;
  /** `li` inside a lesson list (`<ol>`), `div` elsewhere. */
  as?: "div" | "li";
  /** Horizontal offset in px for the zig-zag path (scaled by `--tk-path-scale`). */
  offset?: number;
  /** A line to the next node on the path: that node's offset (design pass). Omit on the last. */
  nextOffset?: number;
  /** Shown under the title, e.g. the lesson's key phrase (with its own `lang`). */
  detail?: ReactNode;
}

const SUFFIX: Record<PathNodeStatus, string> = { done: "completed", current: "start lesson", locked: "locked" };
const ICON = { done: "check", current: "star", locked: "lock" } as const;

/** One lesson on the learning path. Only one node is ever `current`. */
export function PathNode({ title, status, href, onOpen, bubble, explanation, explanationId, expanded, as: Wrap = "div", offset, nextOffset, detail }: PathNodeProps): ReactElement {
  const label = `${title}, ${SUFFIX[status]}`;
  const className = `tk-node is-${status}`;
  const icon = <Icon name={ICON[status]} />;
  // A locked node with a handler explains itself, so it is a working (not disabled) button.
  const explains = status === "locked" && onOpen !== undefined;

  let node: ReactElement;
  if (href && status !== "locked") {
    node = (
      <a className={className} href={href} aria-label={label}>
        {icon}
      </a>
    );
  } else if (explains) {
    node = (
      <button
        type="button"
        className={className}
        aria-label={label}
        aria-expanded={expanded ?? false}
        aria-controls={explanationId}
        aria-describedby={expanded ? explanationId : undefined}
        onClick={onOpen}
      >
        {icon}
      </button>
    );
  } else {
    node = (
      <button
        type="button"
        className={className}
        aria-label={label}
        aria-disabled={status === "locked" ? true : undefined}
        onClick={status === "locked" ? undefined : onOpen}
      >
        {icon}
      </button>
    );
  }

  return (
    <Wrap
      className="tk-node-wrap"
      data-link={nextOffset === undefined ? undefined : ""}
      style={offset || nextOffset !== undefined ? ({ "--x": offset ?? 0, "--nx": nextOffset ?? 0 } as CSSProperties) : undefined}
    >
      {bubble ? <span className="tk-node-bubble">{bubble}</span> : null}
      {node}
      <span className="tk-node-label" aria-hidden="true">
        {title}
      </span>
      {detail ? <span className="tk-node-detail">{detail}</span> : null}
      {explains && explanationId ? (
        <span id={explanationId} className="tk-node-explain" role="status">
          {expanded ? explanation : null}
        </span>
      ) : null}
    </Wrap>
  );
}
