"use client";

import { Suspense, lazy, type ComponentType, type ReactElement } from "react";

/**
 * A component whose code loads the first time it renders: React.lazy in its own Suspense boundary
 * (nothing shows while it loads). For parts that only appear after a tap or at the end (dialogs,
 * sheets, done screens). Used instead of next/dynamic on the lesson route, whose loader machinery
 * costs ~2.5 KB gzipped of the route's 150 KB first-load budget (M7-02, M7-06).
 */
export function lazyComponent<P extends object>(load: () => Promise<ComponentType<P>>): (props: P) => ReactElement {
  const Lazy = lazy(() => load().then((component) => ({ default: component })));
  function LazyComponent(props: P) {
    return (
      <Suspense fallback={null}>
        <Lazy {...props} />
      </Suspense>
    );
  }
  return LazyComponent;
}
