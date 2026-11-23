import type { ButtonHTMLAttributes, ReactElement, Ref } from "react";
import { cx } from "./cx";
import type { AudioSource } from "./domain";
import { Icon, type IconName } from "./Icon";
import { Waveform } from "./Voice";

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
  /** The clip is playing: the waveform replaces the icon and the name says "Playing <text>". */
  playing?: boolean;
}

export function SpeakerButton({ text, source, playing = false, className, type = "button", ...rest }: SpeakerButtonProps): ReactElement {
  const voice = source === "synthetic" ? " (synthetic voice)" : "";
  // One <button> in both states, so focus stays on it when playback starts.
  return (
    <button type={type} aria-label={`${playing ? "Playing" : "Play"} ${text}${voice}`} className={cx("tk-icon-btn", playing && "is-playing", className)} {...rest}>
      {playing ? <Waveform playing /> : <Icon name="speaker" />}
    </button>
  );
}
