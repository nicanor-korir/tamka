"""Per-take quality checks. They warn; the owner decides (nothing is blocked on them).

The page computes the same numbers in the browser (`static/qc.js`, thresholds from
`/api/config`) for instant feedback; the server re-computes them here on the stored file, and
only the server's numbers are written to takes.jsonl.

How it works, on 20 ms frames:
- level of a frame = its RMS in dBFS (0 dBFS = full scale);
- a frame is speech if it is louder than both `loudest frame - SPEECH_BELOW_LOUDEST_DB` and
  `SPEECH_FLOOR_DBFS`; leading/trailing silence = the time before the first / after the last
  speech frame;
- noise floor = RMS of the non-speech frames before and after the speech (at least 100 ms of
  them), else of the quietest 10% of frames;
- duration sanity = letters per second of speech (a rough check: a fast read, a long pause or a
  wrong line shows up there).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field

FULL_SCALE = 32768.0
FRAME_SECONDS = 0.02
DBFS_FLOOR = -120.0

THRESHOLDS: dict[str, float] = {
    "clip_level": 32_700,  # |sample| at or above this (≈ -0.02 dBFS) counts as clipped
    "speech_below_loudest_db": 30.0,
    "speech_floor_dbfs": -55.0,
    "too_quiet_peak_dbfs": -20.0,  # aim for peaks around -12 to -6 dBFS
    "too_quiet_speech_dbfs": -40.0,
    "lead_in_min_s": 0.1,  # leave a breath of silence before speaking...
    "tail_min_s": 0.1,  # ...and after
    "silence_max_s": 1.0,  # more than this is wasted (trimmed later, but check the take)
    "noise_floor_max_dbfs": -50.0,
    "snr_min_db": 25.0,
    "fast_letters_per_s": 20.0,
    "slow_letters_per_s": 4.0,
    "slow_min_speech_s": 1.0,  # don't call a short word slow
}

WARNINGS = {
    "no_speech": "No speech found: check the mic and its input level.",
    "clipping": "Clipping: the take hit full scale. Turn the gain down or move back a little.",
    "too_quiet": "Too quiet: turn the mic gain up or move a little closer.",
    "no_lead_in": "Speech starts at the very start: wait a moment after starting.",
    "no_tail": "Speech runs to the very end: wait a moment before stopping.",
    "long_lead_in": "Long silence before speaking.",
    "long_tail": "Long silence after speaking.",
    "noisy": "Noisy background (high noise floor or low signal-to-noise ratio).",
    "too_fast": "Very fast for this text: check every word was read.",
    "too_slow": "Slow for this text: a long pause or a restart?",
}


@dataclass
class Qc:
    duration_s: float
    peak_dbfs: float
    rms_dbfs: float
    clipped_samples: int
    speech_s: float
    speech_dbfs: float
    noise_floor_dbfs: float
    snr_db: float
    leading_silence_s: float
    trailing_silence_s: float
    letters: int
    letters_per_s: float
    warnings: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, object]:
        return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def db(power: float) -> float:
    """dBFS of a mean power (in full-scale units squared)."""
    return max(DBFS_FLOOR, 10 * math.log10(power)) if power > 0 else DBFS_FLOOR


def letters_in(text: str) -> int:
    return sum(1 for ch in text if ch.isalpha())


def _silent(
    duration: float, peak: float, rms: float, clipped: int, noise: float, letters: int
) -> Qc:
    return Qc(
        duration_s=duration,
        peak_dbfs=peak,
        rms_dbfs=rms,
        clipped_samples=clipped,
        speech_s=0.0,
        speech_dbfs=DBFS_FLOOR,
        noise_floor_dbfs=noise,
        snr_db=0.0,
        leading_silence_s=duration,
        trailing_silence_s=0.0,
        letters=letters,
        letters_per_s=0.0,
        warnings=["no_speech"],
    )


def analyse(samples: Sequence[int], rate: int, text: str) -> Qc:
    t = THRESHOLDS
    n = len(samples)
    duration = n / rate if rate else 0.0
    if n == 0:
        return _silent(0.0, DBFS_FLOOR, DBFS_FLOOR, 0, DBFS_FLOOR, letters_in(text))
    peak = max(max(samples), -min(samples))
    clip = t["clip_level"]
    clipped = sum(1 for s in samples if s >= clip or s <= -clip)
    size = max(1, round(rate * FRAME_SECONDS))
    powers: list[float] = []
    total = 0.0
    for start in range(0, n, size):
        frame = samples[start : start + size]
        energy = float(sum(s * s for s in frame))
        total += energy
        powers.append(energy / len(frame) / FULL_SCALE**2)
    frame_s = size / rate
    levels = [db(p) for p in powers]
    threshold = max(max(levels) - t["speech_below_loudest_db"], t["speech_floor_dbfs"])
    speech = [i for i, lv in enumerate(levels) if lv > threshold]
    warnings: list[str] = []
    peak_dbfs = 20 * math.log10(peak / FULL_SCALE) if peak > 0 else DBFS_FLOOR
    rms_dbfs = db(total / n / FULL_SCALE**2)
    letters = letters_in(text)
    if not speech:
        quiet = sorted(powers)[: max(1, len(powers) // 10)]
        noise = db(sum(quiet) / len(quiet))
        return _silent(duration, peak_dbfs, rms_dbfs, clipped, noise, letters)
    first, last = speech[0], speech[-1]
    leading = first * frame_s
    trailing = max(0.0, duration - (last + 1) * frame_s)
    speech_s = (last - first + 1) * frame_s
    speech_db = db(sum(powers[first : last + 1]) / (last - first + 1))
    outside = powers[:first] + powers[last + 1 :]
    if len(outside) * frame_s >= 0.1:
        noise = db(sum(outside) / len(outside))
    else:
        quiet = sorted(powers)[: max(1, len(powers) // 10)]
        noise = db(sum(quiet) / len(quiet))
    snr = speech_db - noise
    rate_lps = letters / speech_s if speech_s > 0 else 0.0

    if clipped > 0:
        warnings.append("clipping")
    if peak_dbfs < t["too_quiet_peak_dbfs"] or speech_db < t["too_quiet_speech_dbfs"]:
        warnings.append("too_quiet")
    if leading < t["lead_in_min_s"]:
        warnings.append("no_lead_in")
    elif leading > t["silence_max_s"]:
        warnings.append("long_lead_in")
    if trailing < t["tail_min_s"]:
        warnings.append("no_tail")
    elif trailing > t["silence_max_s"]:
        warnings.append("long_tail")
    if noise > t["noise_floor_max_dbfs"] or snr < t["snr_min_db"]:
        warnings.append("noisy")
    if letters and rate_lps > t["fast_letters_per_s"]:
        warnings.append("too_fast")
    elif letters and rate_lps < t["slow_letters_per_s"] and speech_s > t["slow_min_speech_s"]:
        warnings.append("too_slow")
    return Qc(
        duration_s=duration,
        peak_dbfs=peak_dbfs,
        rms_dbfs=rms_dbfs,
        clipped_samples=clipped,
        speech_s=speech_s,
        speech_dbfs=speech_db,
        noise_floor_dbfs=noise,
        snr_db=snr,
        leading_silence_s=leading,
        trailing_silence_s=trailing,
        letters=letters,
        letters_per_s=rate_lps,
        warnings=warnings,
    )
