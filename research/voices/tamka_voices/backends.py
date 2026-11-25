"""The real model calls. GPU machine only (the `gpu` extra); unit tests replace these with fakes.

Each backend follows the inference path its model card documents, and nothing else:

- Kakara (KalenjinAI/kakara card → "Use"): `from kakara import Kakara; tts = Kakara(path);
  audio = tts(text, voice=..., speed=...)`, float32 at 24 kHz, onnxruntime on CPU.
- Sauti TTS (msingiai/dia card → "Python API", runtime Msingi-AI/dia-infer):
  `DiaEngine.load(model_dir, compile=...)`, `engine.stream(text, generation_config=
  GenerationConfig(temperature=1.3, seed=...))`, float32 at 44.1 kHz, which we resample to 24 kHz.
- Whisper large-v3 and Sauti ASR (both cards → "Usage"): `AutoModelForSpeechSeq2Seq` +
  `AutoProcessor` + `pipeline("automatic-speech-recognition", ...)`, with
  `generate_kwargs={"language": ..., "task": "transcribe"}`.

Models load from `out/models/<name>/`, which fetch_models.py filled at the pinned revision.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

from tamka_voices import SAMPLE_RATE
from tamka_voices.lock import Lock, ModelPin


class TtsBackend(Protocol):
    voices: tuple[str, ...]

    def synthesize(
        self, text: str, voice: str, seed: int
    ) -> tuple[Sequence[float], int, dict[str, Any]]:
        """(samples in [-1, 1], sample rate, generation params to record in the manifest)."""
        ...


class AsrBackend(Protocol):
    def transcribe(self, wav: Path, language: str) -> str: ...


def kakara_speed(text: str) -> float:
    """The Kakara card: "Use speed=1.1-1.3 for short phrases; 1.0 suits longer sentences."
    Our verified Nandi texts are mostly one to three words."""
    return 1.2 if len(text.split()) <= 3 else 1.0


class KakaraBackend:
    voices: tuple[str, ...] = ("female", "male", "blend")  # the three voices on the card

    def __init__(self, model_dir: Path) -> None:
        sys.path.insert(0, str(model_dir))  # kakara.py ships in the pinned snapshot
        from kakara import Kakara

        self._tts: Any = Kakara(model_dir)

    def synthesize(
        self, text: str, voice: str, seed: int
    ) -> tuple[Sequence[float], int, dict[str, Any]]:
        speed = kakara_speed(text)
        audio = self._tts(text, voice=voice, speed=speed)  # deterministic: no sampling, no seed
        return audio.tolist(), SAMPLE_RATE, {"speed": speed}


class EmptyTakeError(RuntimeError):
    pass


class SautiTtsBackend:
    """Dia samples, and the card says an occasional take comes back empty ("instant-EOS"): "retry
    only an empty result". We retry an empty take up to 3 times with the next seed and record it.

    No voice reference: the card says the model "needs no reference audio" and its learned voice
    "is not intended to represent any identifiable individual". dia-infer's bundled reference clip
    is a real person's recording whose consent terms aren't published, so we pass
    `reference_manifest=None` (a documented parameter of `DiaEngine.load`).
    """

    voices: tuple[str, ...] = ("default",)
    MAX_ATTEMPTS = 3

    def __init__(
        self,
        model_dir: Path,
        compile_model: bool = False,
        reference_manifest: Path | None = None,
        rate: int = SAMPLE_RATE,
    ) -> None:
        """`model_dir` holds config.json + model.pth: the stock download, or an own-voice export
        (`finetune` → `out/finetune/<run>/export/`). `reference_manifest` is only ever the owner's
        own consented clip (eval_voice's ref-prompt system), never dia-infer's bundled voice."""
        from dia_infer import DiaEngine

        self._engine: Any = DiaEngine.load(
            str(model_dir), compile=compile_model, reference_manifest=reference_manifest
        )
        self._reference = str(reference_manifest) if reference_manifest else None
        self._rate = rate

    def synthesize(
        self, text: str, voice: str, seed: int
    ) -> tuple[Sequence[float], int, dict[str, Any]]:
        import numpy as np
        import torch
        import torchaudio
        from dia_infer import SAMPLE_RATE as DIA_RATE
        from dia_infer import GenerationConfig

        for attempt in range(self.MAX_ATTEMPTS):
            config = GenerationConfig(temperature=1.3, seed=seed + attempt)
            chunks = list(self._engine.stream(text, generation_config=config))
            if chunks and sum(len(c) for c in chunks) > 0:
                audio = np.concatenate(chunks).astype("float32")
                resampled = torchaudio.functional.resample(
                    torch.from_numpy(audio), DIA_RATE, self._rate
                )
                params = {
                    "temperature": 1.3,
                    "cfg_scale": config.cfg_scale,
                    "top_p": config.top_p,
                    "cfg_filter_top_k": config.cfg_filter_top_k,
                    "seed": seed + attempt,
                    "attempts": attempt + 1,
                    "reference": self._reference,
                    "resampled_from": DIA_RATE,
                }
                return resampled.numpy().tolist(), self._rate, params
        raise EmptyTakeError(f"{self.MAX_ATTEMPTS} empty takes for {text!r}")


class WhisperPipelineBackend:
    """Whisper large-v3 and Sauti ASR (a Whisper fine-tune) share the cards' documented usage."""

    def __init__(self, model_dir: Path) -> None:
        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline

        device = "cuda:0" if torch.cuda.is_available() else "cpu"
        dtype = torch.float16 if torch.cuda.is_available() else torch.float32
        model = AutoModelForSpeechSeq2Seq.from_pretrained(
            str(model_dir), torch_dtype=dtype, low_cpu_mem_usage=True, use_safetensors=True
        )
        model.to(device)
        processor = AutoProcessor.from_pretrained(str(model_dir))
        self._pipe: Any = pipeline(
            "automatic-speech-recognition",
            model=model,
            tokenizer=processor.tokenizer,
            feature_extractor=processor.feature_extractor,
            torch_dtype=dtype,
            device=device,
        )

    def transcribe(self, wav: Path, language: str) -> str:
        import soundfile as sf
        import torch
        import torchaudio

        audio, rate = sf.read(str(wav), dtype="float32")
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        # Resample to Whisper's 16 kHz ourselves. Handing the pipeline 24 or 44.1 kHz audio with
        # its `sampling_rate` made Whisper loop ("Kwa hivyo, kwa hivyo, …") even on the Sauti
        # card's own samples (GPU run 2026-11-23); resampled first, it transcribes them correctly.
        target = int(self._pipe.feature_extractor.sampling_rate)
        if rate != target:
            audio = torchaudio.functional.resample(torch.from_numpy(audio), rate, target).numpy()
        result = self._pipe(
            {"raw": audio, "sampling_rate": target},
            generate_kwargs={"language": language, "task": "transcribe"},
        )
        return str(result["text"]).strip()


def _require_fetched(lock: Lock, pin: ModelPin, model_dir: Path) -> None:
    entry = next(m for m in lock.raw["models"] if m["name"] == pin.name)
    if not entry.get("files") or not model_dir.is_dir():
        raise FileNotFoundError(f"{pin.name}: not fetched; run tamka_voices.fetch_models first")


def make_tts(lock: Lock, pin: ModelPin, model_dir: Path, compile_model: bool = False) -> TtsBackend:
    _require_fetched(lock, pin, model_dir)
    if pin.name == "kakara":
        return KakaraBackend(model_dir)
    if pin.name == "sauti-tts":
        lock.component("dac-44khz")  # Dia's codec must be approved too (raises with the reason)
        return SautiTtsBackend(model_dir, compile_model=compile_model)
    raise ValueError(f"no TTS backend for {pin.name}")


def make_asr(lock: Lock, pin: ModelPin, model_dir: Path) -> AsrBackend:
    _require_fetched(lock, pin, model_dir)
    if pin.role != "asr":
        raise ValueError(f"{pin.name} is not an ASR model")
    return WhisperPipelineBackend(model_dir)
