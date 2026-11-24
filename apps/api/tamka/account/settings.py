"""Learner settings (M8-03; docs/05-API.md → Settings).

Stored sparsely, only what the learner changed, in `users.settings` or (migration 0020)
`guests.settings`; `resolve` fills in the defaults. A guest's settings merge into the account on
sign-in, and the account's own choices win (`tamka.auth.magic.merge_guest`).

The server acts on them, it doesn't only store them:
- `strict_tildes`: server-side grading marks an answer that differs only in diacritics wrong
  instead of "almost" (CLAUDE.md rules 4 and 8), and the offline answer key says so too;
- `native_audio_only`: every clip this learner is served is a native recording: lessons, reviews,
  word pages and the lexicon, the path's phrases and the phrase of the day, and the landing
  sample (`hears_native_only`, the one place it is read; owner decision 5);
- `playback_rate` and `show_translations` ride along with the lesson and review payloads
  (`prefs`), so the player reads them without another request;
- `main_lang` is the course /learn opens without `?lang=`;
- `theme` and `reduce_motion` are applied by the web client before first paint, from the device
  (localStorage); the account keeps a copy so a new device picks them up on sign-in.
The daily goal and the learning reason aren't here: they are per course, on the enrolment
(`daily_min`, `goal`; M8-03b, `PATCH /v1/enrolments/{lang}`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator
from sqlalchemy.orm import Session

from tamka.auth.session import Learner
from tamka.models import Guest, User

PLAYBACK_RATES = (0.5, 0.75, 1.0, 1.25, 1.5)
Theme = Literal["system", "light", "dark"]


def _rate(v: float) -> float:
    if v not in PLAYBACK_RATES:
        raise ValueError(f"playback_rate must be one of {list(PLAYBACK_RATES)}")
    return float(v)


class LearnerSettings(BaseModel):
    """Every setting with its default."""

    model_config = ConfigDict(extra="ignore")

    strict_tildes: bool = False
    show_translations: bool = True
    informal_sheng: bool = False  # stored; Sheng is paused, so nothing uses it yet
    native_audio_only: bool = False
    playback_rate: float = 1.0
    theme: Theme = "system"
    reduce_motion: bool = False
    main_lang: str | None = None

    @field_validator("playback_rate")
    @classmethod
    def _check_rate(cls, v: float) -> float:
        return _rate(v)


class SettingsPatch(BaseModel):
    """PATCH /v1/me/settings: any subset. `main_lang: null` clears it."""

    model_config = ConfigDict(extra="forbid")

    strict_tildes: bool | None = None
    show_translations: bool | None = None
    informal_sheng: bool | None = None
    native_audio_only: bool | None = None
    playback_rate: float | None = None
    theme: Theme | None = None
    reduce_motion: bool | None = None
    main_lang: str | None = None

    @field_validator("playback_rate")
    @classmethod
    def _check_rate(cls, v: float | None) -> float | None:
        return None if v is None else _rate(v)


class PlayerPrefs(BaseModel):
    """What the lesson and review player needs (in their payloads, with a session)."""

    playback_rate: float
    show_translations: bool


def resolve(stored: Mapping[str, Any]) -> LearnerSettings:
    """The stored keys over the defaults. Unknown keys and values that no longer validate (an
    older format) are ignored rather than failing the request."""
    known = {k: v for k, v in stored.items() if k in LearnerSettings.model_fields}
    try:
        return LearnerSettings.model_validate(known)
    except ValidationError as exc:
        bad = {e["loc"][0] for e in exc.errors() if e["loc"]}
        return LearnerSettings.model_validate({k: v for k, v in known.items() if k not in bad})


def owner_row(db: Session, learner: Learner) -> User | Guest | None:
    if learner.kind == "user":
        return db.get(User, learner.id)
    return db.get(Guest, learner.id)


def stored_settings(db: Session, learner: Learner) -> dict[str, Any]:
    row = owner_row(db, learner)
    return dict(row.settings) if row is not None else {}


def learner_settings(db: Session, learner: Learner | None) -> LearnerSettings:
    """The learner's settings, or the defaults without a session."""
    return resolve(stored_settings(db, learner)) if learner is not None else LearnerSettings()


def hears_native_only(db: Session, learner: Learner | None) -> bool:
    """Whether every clip served to this learner must be a native recording ("Native recordings
    only", M8-03; owner decision 5: everywhere the learner hears audio, per their own setting).
    Visitors without a session hear the default: approved synthetic clips too, labelled. Pass the
    answer as `native_only` to the clip functions (tamka.voice.clips)."""
    return learner_settings(db, learner).native_audio_only


def player_prefs(settings: LearnerSettings) -> PlayerPrefs:
    return PlayerPrefs(
        playback_rate=settings.playback_rate, show_translations=settings.show_translations
    )


def merged(guest: Mapping[str, Any], user: Mapping[str, Any]) -> dict[str, Any]:
    """Sign-in: the guest's choices fill in what the account hasn't set; the account wins."""
    return {**guest, **user}
