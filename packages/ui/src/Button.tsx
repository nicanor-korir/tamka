import type { ButtonHTMLAttributes, ReactElement, Ref } from "react";
import { cx } from "./cx";
import type { AudioSource } from "./domain";
import { Icon, type IconName } from "./Icon";

export type ButtonVariant = "primary" | "quiet" | "correct" | "incorrect" | "almost" | "ghost";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** `primary` once per screen. `quiet` is the default secondary style. */
  variant?: ButtonVariant;
  /** Full width (lesson buttons on mobile). */
  block?: boolean;
  ref?: Ref<HTMLButtonElement>;
}

export function Button({ variant = "quiet", block = false, className, type = "button", ...rest }: ButtonProps): ReactElement {
  return (
    <button
      type={type}
      className={cx("tk-btn", variant !== "quiet" && `tk-btn-${variant}`, block && "tk-btn-block", className)}
      {...rest}
    />
  );
}

export interface IconButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "aria-label" | "children"> {
  /** Accessible name. Required: the button has no visible text. */
  label: string;
  icon: IconName;
  /** The large jacaranda record/mic button. */
  voice?: boolean;
  ref?: Ref<HTMLButtonElement>;
}

export function IconButton({ label, icon, voice = false, className, type = "button", ...rest }: IconButtonProps): ReactElement {
  return (
    <button type={type} aria-label={label} className={cx("tk-icon-btn", voice && "is-voice", className)} {...rest}>
      <Icon name={icon} />
    </button>
  );
}

export interface SpeakerButtonProps extends Omit<IconButtonProps, "label" | "icon" | "voice"> {
  /** The text the audio speaks; the accessible name becomes "Play <text>". */
  text: string;
  /** Synthetic audio says so in the accessible name too. Pair with `AudioSourceLabel`. */
  source?: AudioSource;
  /**
   * The clip is playing: CSS swaps the icon for the waveform (`.tk-icon-btn.is-playing`, no extra
   * JS) and the name says "Playing <text>". Same <button> either way, so focus stays on it.
   */
  playing?: boolean;
}

export function SpeakerButton({ text, source, playing = false, className, ...rest }: SpeakerButtonProps): ReactElement {
  const label = `${playing ? "Playing" : "Play"} ${text}${source === "synthetic" ? " (synthetic voice)" : ""}`;
  return <IconButton label={label} icon="speaker" className={cx(playing && "is-playing", className)} {...rest} />;
}
