"""`configs/finetune.<lang>.yaml`: one file for a whole own-voice run.

It holds the dataset rules (`tamka_voices.dataset`), the fine-tune (`tamka_voices.finetune`), the
listening test (`tamka_voices.eval_voice`) and the budget guard. Every key is required and an
unknown key is an error: a typo must never fall back silently to a default on a paid GPU.

`check_against_lock` ties the config to `models.lock`: the base model must be `approved`, at the
pinned revision, with the weights' sha256 the lock recorded; the codec and the ASR hint model must
be approved too. A language the lock doesn't list for the base model is refused unless the config
says `new_language_ok: true` (an owner decision, recorded in the config).
"""

from __future__ import annotations

import dataclasses
import hashlib
import re
import types
import typing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from tamka_voices import VOICES_DIR
from tamka_voices.lock import Lock, LockError
from tamka_voices.studio import LANGS
from tamka_voices.studio.store import SPEAKER_RE

CONFIGS_DIR = VOICES_DIR / "configs"
RUN_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
METHODS = ("lora", "full")
PRECISIONS = ("bf16", "fp32")
SYSTEMS = ("finetuned", "ref-prompt", "stock")
EXPORTS = ("best", "last")


class ConfigError(ValueError):
    """The config file is malformed or breaks a rule; the message says where."""


@dataclass(frozen=True)
class SplitRules:
    seed: int
    val_fraction: float
    test_fraction: float
    min_val_lines: int
    min_test_lines: int


@dataclass(frozen=True)
class DatasetRules:
    min_minutes: float  # refuse to build below this much speech (after trimming)
    recommended_minutes: float
    min_sample_rate: int
    max_clipped_samples: int
    min_snr_db: float
    trim_pad_s: float
    target_speech_dbfs: float
    peak_ceiling_dbfs: float
    min_seconds: float
    max_seconds: float
    exclude_flags: tuple[str, ...]
    refuse_digits: bool
    split: SplitRules


@dataclass(frozen=True)
class BaseModel:
    name: str  # a models.lock entry
    revision: str
    weights_file: str
    weights_sha256: str
    codec: str  # a models.lock component
    new_language_ok: bool  # train on a language the lock doesn't list for this model (owner call)


@dataclass(frozen=True)
class LoraConfig:
    rank: int
    alpha: float
    dropout: float
    targets: tuple[str, ...]  # fnmatch patterns over DiaModel module names


@dataclass(frozen=True)
class TrainConfig:
    seed: int
    max_steps: int
    batch_size: int
    grad_accum: int
    lr: float
    warmup_steps: int
    min_lr_ratio: float
    weight_decay: float
    grad_clip: float
    unconditional_frac: float
    first_channel_weight: float
    precision: str
    gradient_checkpointing: bool
    log_every: int


@dataclass(frozen=True)
class EvalConfig:
    every_steps: int
    early_stop_patience: int  # evals without a better val loss before stopping; 0 = off


@dataclass(frozen=True)
class CheckpointConfig:
    every_steps: int
    keep_last: int
    keep_best: bool
    save_optimizer: bool
    export: str  # which checkpoint the listening test renders: best | last


@dataclass(frozen=True)
class ListenConfig:
    systems: tuple[str, ...]
    seeds: int
    asr_hint: str | None  # an approved ASR model in models.lock, or null
    sample_rate: int
    reference_seconds: tuple[float, float]  # ref-prompt: train clips joined to this length


@dataclass(frozen=True)
class BudgetConfig:
    ledger: str  # relative to research/voices
    gpu: str
    price_usd_per_hour: float
    max_gpu_hours: float  # training stops (and saves) when it has run this long
    overhead_hours: float  # setup, downloads, encoding, export and the listening renders

    @property
    def estimate_hours(self) -> float:
        return self.max_gpu_hours + self.overhead_hours

    @property
    def estimate_usd(self) -> float:
        return round(self.estimate_hours * self.price_usd_per_hour, 2)

    def ledger_path(self, root: Path = VOICES_DIR) -> Path:
        path = Path(self.ledger)
        return path if path.is_absolute() else root / path


@dataclass(frozen=True)
class FinetuneConfig:
    version: int
    run_name: str
    lang: str
    speaker: str | None
    base_model: BaseModel
    dataset: DatasetRules
    method: str
    lora: LoraConfig
    train: TrainConfig
    eval: EvalConfig
    checkpoints: CheckpointConfig
    listen: ListenConfig
    budget: BudgetConfig
    path: Path = Path()
    sha256: str = ""

    def with_speaker(self, speaker: str | None) -> FinetuneConfig:
        """The config with the speaker from the command line (which wins over the file)."""
        chosen = speaker or self.speaker
        if chosen is None:
            raise ConfigError("no speaker: pass --speaker <id> (the studio speaker folder name)")
        if not SPEAKER_RE.match(chosen):
            raise ConfigError(f"speaker {chosen!r}: 1-32 lower-case letters, digits, '-' or '_'")
        return dataclasses.replace(self, speaker=chosen)

    @property
    def speaker_id(self) -> str:
        if self.speaker is None:
            raise ConfigError("no speaker: pass --speaker <id>")
        return self.speaker

    def to_json(self) -> dict[str, Any]:
        data = dataclasses.asdict(self)
        data["path"] = str(self.path)
        return data


def _convert(tp: Any, value: Any, where: str) -> Any:
    origin = typing.get_origin(tp)
    if dataclasses.is_dataclass(tp) and isinstance(tp, type):
        return _build(tp, value, where)
    if origin in (types.UnionType, typing.Union):
        args = typing.get_args(tp)
        if value is None and type(None) in args:
            return None
        inner = [a for a in args if a is not type(None)]
        return _convert(inner[0], value, where)
    if origin is tuple:
        args = typing.get_args(tp)
        if not isinstance(value, list):
            raise ConfigError(f"{where}: expected a list")
        if len(args) == 2 and args[1] is Ellipsis:
            return tuple(_convert(args[0], v, f"{where}[{n}]") for n, v in enumerate(value))
        if len(value) != len(args):
            raise ConfigError(f"{where}: expected {len(args)} values")
        pairs = enumerate(zip(args, value, strict=True))
        return tuple(_convert(a, v, f"{where}[{n}]") for n, (a, v) in pairs)
    if tp is bool:
        if not isinstance(value, bool):
            raise ConfigError(f"{where}: expected true or false")
        return value
    if tp is int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"{where}: expected a whole number")
        return value
    if tp is float:
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ConfigError(f"{where}: expected a number")
        return float(value)
    if tp is str:
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"{where}: expected text")
        return value
    raise ConfigError(f"{where}: unsupported type {tp!r}")  # pragma: no cover - a coding error


def _build(cls: type[Any], data: Any, where: str) -> Any:
    if not isinstance(data, dict):
        raise ConfigError(f"{where or 'config'}: expected a mapping")
    hints = typing.get_type_hints(cls)
    fields = [f for f in dataclasses.fields(cls) if f.name not in ("path", "sha256")]
    names = {f.name for f in fields}
    unknown = sorted(set(data) - names)
    if unknown:
        raise ConfigError(f"{where or 'config'}: unknown key(s) {', '.join(unknown)}")
    missing = sorted(names - set(data))
    if missing:
        raise ConfigError(f"{where or 'config'}: missing key(s) {', '.join(missing)}")
    kwargs = {
        f.name: _convert(hints[f.name], data[f.name], f"{where}.{f.name}" if where else f.name)
        for f in fields
    }
    return cls(**kwargs)


def _check(cfg: FinetuneConfig) -> None:
    def need(ok: bool, message: str) -> None:
        if not ok:
            raise ConfigError(f"{cfg.path.name}: {message}")

    need(cfg.version == 1, "version must be 1")
    need(bool(RUN_NAME_RE.match(cfg.run_name)), "run_name: lower-case letters, digits, . _ -")
    need(cfg.lang in LANGS, f"lang must be one of {', '.join(LANGS)}")
    need(cfg.speaker is None or bool(SPEAKER_RE.match(cfg.speaker)), "speaker: a studio name")
    need(len(cfg.base_model.revision) == 40, "base_model.revision: a full 40-character commit")
    need(bool(SHA256_RE.match(cfg.base_model.weights_sha256)), "base_model.weights_sha256")
    d = cfg.dataset
    need(0 < d.min_minutes <= d.recommended_minutes, "dataset: 0 < min_minutes <= recommended")
    need(d.min_sample_rate >= 16_000, "dataset.min_sample_rate >= 16000")
    need(d.max_clipped_samples >= 0, "dataset.max_clipped_samples >= 0")
    need(0 <= d.trim_pad_s <= 1, "dataset.trim_pad_s in [0, 1]")
    need(d.peak_ceiling_dbfs <= 0 and d.target_speech_dbfs < 0, "dataset levels are dBFS (< 0)")
    need(0 < d.min_seconds < d.max_seconds <= 30, "dataset: 0 < min_seconds < max_seconds <= 30")
    s = d.split
    need(0 <= s.val_fraction < 0.5 and 0 <= s.test_fraction < 0.5, "split fractions in [0, 0.5)")
    need(s.min_val_lines >= 0 and s.min_test_lines >= 0, "split minimums >= 0")
    need(cfg.method in METHODS, f"method must be one of {', '.join(METHODS)}")
    lo = cfg.lora
    need(lo.rank > 0 and lo.alpha > 0 and 0 <= lo.dropout < 1 and bool(lo.targets), "lora")
    t = cfg.train
    need(t.max_steps > 0 and t.batch_size > 0 and t.grad_accum > 0, "train: steps and batches > 0")
    need(t.lr > 0 and 0 <= t.min_lr_ratio <= 1 and t.warmup_steps >= 0, "train: lr schedule")
    need(t.grad_clip > 0 and t.weight_decay >= 0 and t.log_every > 0, "train: clip/decay/log")
    need(0 <= t.unconditional_frac < 1 and t.first_channel_weight > 0, "train: loss settings")
    need(t.precision in PRECISIONS, f"train.precision must be one of {', '.join(PRECISIONS)}")
    need(cfg.eval.every_steps > 0 and cfg.eval.early_stop_patience >= 0, "eval cadence")
    c = cfg.checkpoints
    need(c.every_steps > 0 and c.keep_last >= 1, "checkpoints: every_steps > 0, keep_last >= 1")
    need(c.export in EXPORTS, f"checkpoints.export must be one of {', '.join(EXPORTS)}")
    need(c.export != "best" or c.keep_best, "checkpoints.export: best needs keep_best: true")
    li = cfg.listen
    need(bool(li.systems) and set(li.systems) <= set(SYSTEMS), f"listen.systems ⊆ {SYSTEMS}")
    need(li.seeds >= 1 and li.sample_rate in (16_000, 22_050, 24_000, 44_100), "listen")
    lo_s, hi_s = li.reference_seconds
    need(0 < lo_s <= hi_s <= 15, "listen.reference_seconds: 0 < min <= max <= 15")
    # dia-infer's reference voice must be Kiswahili (DiaEngine.load refuses other languages).
    need("ref-prompt" not in li.systems or cfg.lang == "sw", "ref-prompt is Kiswahili only")
    b = cfg.budget
    need(b.price_usd_per_hour > 0 and b.max_gpu_hours > 0 and b.overhead_hours >= 0, "budget")


def load_config(path: Path) -> FinetuneConfig:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(f"no config at {path}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path.name}: not valid YAML ({exc})") from exc
    cfg = _build(FinetuneConfig, data, "")
    cfg = dataclasses.replace(
        cfg, path=path, sha256=hashlib.sha256(text.encode("utf-8")).hexdigest()
    )
    _check(cfg)
    return typing.cast(FinetuneConfig, cfg)


def default_config_path(lang: str) -> Path:
    return CONFIGS_DIR / f"finetune.{lang}.yaml"


def check_against_lock(cfg: FinetuneConfig, lock: Lock) -> None:
    """Refuse a config whose models aren't approved at the pinned revision and hashes."""
    bm = cfg.base_model
    pin = lock.model(bm.name)  # raises with the lock's reason if blocked or pending
    if pin.role != "tts":
        raise LockError(f"{bm.name} is not a TTS model")
    if pin.revision != bm.revision:
        raise LockError(
            f"{cfg.path.name}: base_model.revision {bm.revision[:8]} but models.lock pins "
            f"{pin.revision[:8]}"
        )
    if cfg.lang not in pin.langs and not bm.new_language_ok:
        raise LockError(
            f"{bm.name} is registered for {', '.join(pin.langs)} in models.lock, not {cfg.lang}. "
            "Using it as the base for another language is the owner's decision: set "
            "base_model.new_language_ok: true in the config once they have said yes."
        )
    entry = next(m for m in lock.raw["models"] if m["name"] == bm.name)
    locked = (entry.get("files") or {}).get(bm.weights_file)
    if locked is None:
        raise LockError(f"{bm.name}: no sha256 for {bm.weights_file} in models.lock (fetch first)")
    if locked != bm.weights_sha256:
        raise LockError(
            f"{cfg.path.name}: base_model.weights_sha256 differs from models.lock "
            f"({bm.weights_sha256[:12]} vs {locked[:12]})"
        )
    comp = lock.component(bm.codec)  # raises if the codec isn't approved
    if comp.used_by != bm.name:
        raise LockError(f"component {bm.codec} is for {comp.used_by}, not {bm.name}")
    if not comp.sha256:
        raise LockError(f"component {bm.codec}: no sha256 in models.lock (fetch first)")
    if cfg.listen.asr_hint is not None:
        asr = lock.model(cfg.listen.asr_hint)
        if asr.role != "asr":
            raise LockError(f"listen.asr_hint {asr.name} is not an ASR model")
