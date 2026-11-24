/** App navigation for the learner screens (Sidebar on desktop, TabBar on mobile). */
import type { NavItem } from "@tamka/ui";

/**
 * Routes that exist today. Later milestones flip these on: /progress (M8-02); /settings (Profile)
 * is live since M8-03. Talk is v2 and isn't listed at all (docs/08: hidden until v2).
 */
export const LIVE_ROUTES = { review: true, lexicon: true, progress: false, profile: true } as const;

type Section = "learn" | "review" | "lexicon" | "progress" | "profile";

/**
 * `reviewsDue` is the badge on Review (path `reviews_due` or summary `due_now`, per language).
 * `lang` keeps Learn and Review on the language the learner is looking at.
 */
export function appNav(active: Section, reviewsDue: number, lang?: string): { sidebar: NavItem[]; tabs: NavItem[] } {
  const q = lang ? `?lang=${encodeURIComponent(lang)}` : "";
  const item = (section: Section, href: string, label: string, icon: NavItem["icon"]): NavItem => {
    const count = section === "review" && LIVE_ROUTES.review && reviewsDue > 0 ? reviewsDue : undefined;
    return {
      href,
      label,
      icon,
      active: section === active,
      soon: section !== "learn" && !LIVE_ROUTES[section],
      count,
      countLabel: count ? `${count} due` : undefined,
    };
  };
  const learn = item("learn", `/learn${q}`, "Learn", "home");
  const review = item("review", `/review${q}`, "Review", "clock");
  const lexicon = item("lexicon", "/lexicon", "Lexicon", "book");
  const progress = item("progress", "/progress", "Progress", "chart");
  const profile = item("profile", "/settings", "Profile", "user");
  return { sidebar: [learn, review, lexicon, progress, profile], tabs: [learn, review, lexicon, profile] };
}
