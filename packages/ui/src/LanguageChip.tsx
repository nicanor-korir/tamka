import type { ButtonHTMLAttributes, CSSProperties, ReactElement } from "react";
import { cx } from "./cx";
import { LANGUAGE_COLOR_TOKEN, type LanguageCode } from "./domain";

export interface LanguageChipProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> {
  lang: LanguageCode;
  /** The language's own name and spelling, e.g. "Gĩkũyũ". */
  name: string;
  /** Optional family, e.g. "Kalenjin" for Nandi. */
  family?: string;
  /** Active language in a switcher or filter. */
  pressed?: boolean;
}

export function LanguageChip({ lang, name, family, pressed = false, className, style, type = "button", ...rest }: LanguageChipProps): ReactElement {
  const chipStyle = { "--c": `var(${LANGUAGE_COLOR_TOKEN[lang]})`, ...style } as CSSProperties;
  return (
    <button type={type} className={cx("tk-lang", className)} aria-pressed={pressed} style={chipStyle} {...rest}>
      <i aria-hidden="true" />
      {name}
      {family ? <small>{family}</small> : null}
    </button>
  );
}
