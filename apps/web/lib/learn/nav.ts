/** App navigation for the learner screens (Sidebar on desktop, TabBar on mobile). */
import type { NavItem } from "@tamka/ui";

/**
 * Routes that exist today. Later milestones flip these on: /review (M4), /lexicon (M5),
 * /progress and /settings (M8). Talk is v2 and isn't listed at all (docs/08: hidden until v2).
 */
export const LIVE_ROUTES = { review: false, lexicon: false, progress: false, profile: false } as const;

type Section = "learn" | "review" | "lexicon" | "progress" | "profile";

export function appNav(active: Section, reviewsDue: number): { sidebar: NavItem[]; tabs: NavItem[] } {
  const item = (section: Section, href: string, label: string, icon: NavItem["icon"]): NavItem => ({
    href,
    label,
    icon,
    active: section === active,
    soon: section !== "learn" && !LIVE_ROUTES[section],
    count: section === "review" && LIVE_ROUTES.review && reviewsDue > 0 ? reviewsDue : undefined,
  });
  const learn = item("learn", "/learn", "Learn", "home");
  const review = item("review", "/review", "Review", "clock");
  const lexicon = item("lexicon", "/lexicon", "Lexicon", "book");
  const progress = item("progress", "/progress", "Progress", "chart");
  const profile = item("profile", "/settings", "Profile", "user");
  return { sidebar: [learn, review, lexicon, progress, profile], tabs: [learn, review, lexicon, profile] };
}
