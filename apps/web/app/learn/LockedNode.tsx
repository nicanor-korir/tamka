"use client";

import { PathNode } from "@tamka/ui";
import { useEffect, useId, useState } from "react";

/**
 * A locked lesson that explains why on tap (M3-04 AC). The button toggles a `role="status"`
 * explanation; Escape or a tap elsewhere closes it, and focus stays on the node.
 */
export function LockedNode({ title, reason, offset }: { title: string; reason: string; offset?: number }) {
  const [open, setOpen] = useState(false);
  const id = useId();

  useEffect(() => {
    if (!open) return;
    const wrap = document.getElementById(id)?.parentElement ?? null;
    const onPointer = (e: PointerEvent) => {
      if (!wrap?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open, id]);

  return (
    <PathNode
      as="li"
      title={title}
      status="locked"
      offset={offset}
      onOpen={() => setOpen((o) => !o)}
      expanded={open}
      explanationId={id}
      explanation={reason}
    />
  );
}
