import type { ReactElement } from "react";
import type { AudioSource } from "./domain";
import { Icon } from "./Icon";

export interface AudioSourceLabelProps {
  source: AudioSource;
  /** Native audio: the speaker credit from `audio_assets.speaker`. Ignored for synthetic audio. */
  speaker?: string | null;
}

/**
 * Says where a clip's voice came from, next to its speaker button. Synthetic (MMS-TTS) audio is
 * always labelled "Synthetic voice" (docs/09 → honesty about AI; the model licence requires it).
 * Reuses the TrustBadge styles, so no new colours.
 */
export function AudioSourceLabel({ source, speaker }: AudioSourceLabelProps): ReactElement {
  if (source === "synthetic") {
    return (
      <span className="tk-trust ai" data-audio-source="synthetic">
        <Icon name="sparkle" />
        Synthetic voice
      </span>
    );
  }
  const credit = speaker?.trim();
  return (
    <span className="tk-trust verified" data-audio-source="native">
      <Icon name="mic" />
      {credit ? `Recorded by ${credit}` : "Native speaker"}
    </span>
  );
}
