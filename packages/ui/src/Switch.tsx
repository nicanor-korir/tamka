import type { InputHTMLAttributes, ReactElement, ReactNode } from "react";
import { cx } from "./cx";

export interface SwitchProps extends Omit<InputHTMLAttributes<HTMLInputElement>, "type" | "role"> {
  label: ReactNode;
  /** One-line explanation under the label. */
  description?: ReactNode;
}

/** Instant on/off setting: a real checkbox with role="switch". Privacy switches default to off. */
export function Switch({ label, description, className, ...rest }: SwitchProps): ReactElement {
  return (
    <label style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "var(--space-4)", minHeight: 44 }}>
      <span>
        <b>{label}</b>
        {description ? (
          <>
            <br />
            <span style={{ color: "var(--ink-muted)", fontSize: 14 }}>{description}</span>
          </>
        ) : null}
      </span>
      <input type="checkbox" role="switch" className={cx("tk-switch", className)} {...rest} />
    </label>
  );
}
