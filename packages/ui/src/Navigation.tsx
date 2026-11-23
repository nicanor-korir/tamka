import type { CSSProperties, ReactElement } from "react";
import { cx } from "./cx";
import { Icon, type IconName } from "./Icon";

export interface NavItem {
  href: string;
  label: string;
  icon: IconName;
  active?: boolean;
  /** Badge count, e.g. reviews due. */
  count?: number;
  /** What the count means, for screen readers ("3 due"). The link is then named "Review, 3 due". */
  countLabel?: string;
  /** The route isn't built yet: shown as plain text with a "Soon" tag, not a link. */
  soon?: boolean;
}

export interface TabBarProps {
  items: NavItem[];
  /** The raised Talk tab (v2). Hidden until Talk ships. */
  talk?: { href: string; active?: boolean };
  label?: string;
  /**
   * Show at every width (styleguide specimens). By default the tab bar is phone navigation and
   * hides from 768 px, where the sidebar takes over (tamka.css → App shell).
   */
  inline?: boolean;
}

/**
 * A link with a count is named "Review, 3 due" by aria-label (exact in every browser; naming from
 * content puts browser-specific spaces between flex children). The badge's number is drawn by CSS
 * (`.tk-count-text::before`, from data-count), so the visible text left is "Review" and the name
 * contains it (WCAG 2.5.3 Label in Name; axe label-content-name-mismatch counts aria-hidden text too).
 */
const countName = (item: NavItem): string | undefined => (item.count ? `${item.label}, ${item.countLabel ?? item.count}` : undefined);

function Count({ item, className, style }: { item: NavItem; className?: string; style?: CSSProperties }): ReactElement | null {
  if (!item.count) return null;
  return <span className={cx(className, "tk-count-text")} style={style} data-count={item.count} aria-hidden="true" />;
}

/** Mobile primary navigation. Labels are always visible. */
export function TabBar({ items, talk, label = "Main", inline = false }: TabBarProps): ReactElement {
  const tabs = items.map((item) =>
    item.soon ? (
      <span key={item.href} className="tk-tab is-soon">
        <Icon name={item.icon} />
        {item.label}
        <small>Soon</small>
      </span>
    ) : (
      <a
        key={item.href}
        className={cx("tk-tab", item.active && "is-active")}
        href={item.href}
        aria-current={item.active ? "page" : undefined}
        aria-label={countName(item)}
      >
        <Icon name={item.icon} />
        {item.label}
        <Count item={item} className="tk-count" />
      </a>
    ),
  );
  if (talk) {
    const mid = Math.ceil(tabs.length / 2);
    tabs.splice(
      mid,
      0,
      <a
        key="talk"
        className={cx("tk-tab", talk.active && "is-active")}
        href={talk.href}
        aria-current={talk.active ? "page" : undefined}
      >
        <span className="tk-talk">
          <Icon name="mic" />
        </span>
        Talk
      </a>,
    );
  }
  return (
    <nav className={cx("tk-tabbar", inline && "is-inline")} aria-label={label}>
      {tabs}
    </nav>
  );
}

export interface SidebarProps {
  items: NavItem[];
  label?: string;
}

/** Desktop navigation (`tk-nav`). */
export function Sidebar({ items, label = "Main" }: SidebarProps): ReactElement {
  return (
    <nav className="tk-nav" aria-label={label}>
      {items.map((item) =>
        item.soon ? (
          <span key={item.href} className="is-soon">
            <Icon name={item.icon} />
            {item.label}
            <span className="tk-tag">Soon</span>
          </span>
        ) : (
          <a
            key={item.href}
            href={item.href}
            className={item.active ? "is-active" : undefined}
            aria-current={item.active ? "page" : undefined}
            aria-label={countName(item)}
          >
            <Icon name={item.icon} />
            {item.label}
            <Count item={item} className="tk-mono" style={{ marginLeft: "auto", fontSize: 13 }} />
          </a>
        ),
      )}
    </nav>
  );
}
