"""The PyTorch side of the own-voice fine-tune: Sauti TTS (Dia-1.6B, `msingiai/dia`) on the owner's
clips. GPU machine only (the `gpu` extra); `finetune.py` drives it.

It reuses dia-infer's own code (pinned in pyproject.toml) wherever inference already does the job,
so training and inference can't drift apart:

- the model classes and checkpoint loading (`dia.model.Dia.from_local`);
- text to tokens: `dia_infer.text.format_sw_prompt` (normalise, `[sw]`) and
  `Dia._prepare_text_input` (`[sw]` → byte 8, as the Sauti card says it was trained);
- audio to codec tokens: `Dia.load_audio` (44.1 kHz, DAC encode);
- the codebook delay pattern: `dia.audio.build_delay_indices` / `apply_audio_delay`.

What is new here, because dia-infer ships no training code:

- `teacher_forced_logits`: one parallel pass over a whole target sequence through the same
  encoder and decoder modules inference uses (causal decoder self-attention, cross-attention masked
  by the text padding). `tests/test_dia_train.py` checks it gives the same logits as dia-infer's
  step-by-step decoder.
- `dia_loss`: the loss of the Dia fine-tune recipe the Sauti card's training follows
  (`stlohrey/dia-finetuning`, Apache-2.0, whose `[sw]` language byte dia-infer keeps): target =
  BOS row, delayed codes, an EOS row; cross-entropy per codebook with the first codebook weighted
  `first_channel_weight` (4); the text dropped for `unconditional_frac` of the clips so
  classifier-free guidance keeps working (dropped the way inference builds its unconditional row:
  zero tokens, the real text's padding mask).
- `LoraDense`: LoRA on Dia's `DenseGeneral` layers. Export merges it into the fp32 base weights
  and saves a dia-infer `model.pth` with exactly the base's keys, plus the small adapter.
"""

from __future__ import annotations

import fnmatch
import json
import math
import random
import shutil
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import torch
from torch import nn
from torch.nn import functional as F

from tamka_voices.fetch_models import dac_download, sha256_file
from tamka_voices.finetune import FinetuneError, StepStats, lr_lambda
from tamka_voices.ftconfig import FinetuneConfig, LoraConfig
from tamka_voices.lock import Lock

# torch.Tensor. mypy runs where torch isn't installed (CI, the Mac: ignore_missing_imports), so
# torch types are Any there; the alias keeps the signatures readable.
type Tensor = Any


# ---------------------------------------------------------------------------------------------
# LoRA on DenseGeneral
# ---------------------------------------------------------------------------------------------
class LoraDense(nn.Module):  # type: ignore[misc]  # nn is Any without torch installed
    """y = base(x) + scale · (x A) B, with A, B in fp32 and B starting at zero (so at step 0 the
    model is exactly the base). Dia's DenseGeneral contracts the trailing input axes ((-1,) or
    (-2, -1)), so x flattens to (…, in_features) in the kernel's own row-major order."""

    def __init__(self, base: nn.Module, rank: int, alpha: float, dropout: float) -> None:
        super().__init__()
        in_shapes = tuple(int(s) for s in base.in_shapes)
        axis = tuple(int(a) for a in base.axis)
        if axis != tuple(range(-len(in_shapes), 0)):
            raise ValueError(f"LoRA needs the trailing input axes contracted, not {axis}")
        self.base = base
        self.in_shapes = in_shapes
        self.out_shape = tuple(int(s) for s in base.out_features)
        self.in_features = math.prod(in_shapes)
        self.out_features = math.prod(self.out_shape)
        self.scale = alpha / rank
        device = base.weight.device
        a = torch.empty(rank, self.in_features, dtype=torch.float32, device=device)
        nn.init.kaiming_uniform_(a, a=math.sqrt(5))
        self.lora_a = nn.Parameter(a.t().contiguous())
        self.lora_b = nn.Parameter(
            torch.zeros(rank, self.out_features, dtype=torch.float32, device=device)
        )
        self.drop = nn.Dropout(dropout) if dropout > 0 else nn.Identity()

    def forward(self, x: Tensor) -> Tensor:
        y = self.base(x)
        lead = x.shape[: x.ndim - len(self.in_shapes)]
        h = self.drop(x.reshape(*lead, self.in_features).to(self.lora_a.dtype))
        delta = (h @ self.lora_a) @ self.lora_b * self.scale
        return y + delta.reshape(*lead, *self.out_shape).to(y.dtype)

    def delta_weight(self) -> Tensor:
        """The update in the base kernel's layout (in_shapes + out_shape), fp32."""
        return (self.lora_a @ self.lora_b * self.scale).reshape(*self.in_shapes, *self.out_shape)


def apply_lora(model: nn.Module, lora: LoraConfig) -> list[str]:
    """Wrap every DenseGeneral whose module name matches a target pattern. Every pattern must
    match something (a typo in the config is an error, not a silent no-op)."""
    names = [n for n, m in model.named_modules() if type(m).__name__ == "DenseGeneral"]
    chosen: list[str] = []
    for pattern in lora.targets:
        hits = [n for n in names if fnmatch.fnmatchcase(n, pattern)]
        if not hits:
            raise FinetuneError(f"lora.targets: {pattern!r} matches no DenseGeneral layer")
        chosen += [n for n in hits if n not in chosen]
    for name in chosen:
        parent_name, _, child = name.rpartition(".")
        parent = model.get_submodule(parent_name) if parent_name else model
        setattr(
            parent, child, LoraDense(getattr(parent, child), lora.rank, lora.alpha, lora.dropout)
        )
    return chosen


def lora_modules(model: nn.Module) -> dict[str, LoraDense]:
    return {n: m for n, m in model.named_modules() if isinstance(m, LoraDense)}


def merged_state_dict(model: nn.Module, base_state: dict[str, Tensor]) -> dict[str, Tensor]:
    """The base state dict (original keys) with every LoRA update added, in fp32."""
    merged = {k: v.detach().clone() for k, v in base_state.items()}
    for name, module in lora_modules(model).items():
        key = f"{name}.weight"
        if key not in merged:
            raise FinetuneError(f"{key} is not in the base checkpoint")
        merged[key] = merged[key].float() + module.delta_weight().detach().float().cpu()
    return merged


# ---------------------------------------------------------------------------------------------
# Batches, the teacher-forced pass, the loss
# ---------------------------------------------------------------------------------------------
def make_batch(
    texts: Sequence[Sequence[int]],
    codes: Sequence[Tensor],
    data_cfg: Any,
    uncond: Sequence[bool],
    device: torch.device,
) -> dict[str, Tensor]:
    """src (B, S), src_valid (B, S), tgt (B, L+2, C), lens (B,) as the Dia fine-tune recipe lays
    them out: tgt[0] = BOS, tgt[1 : 1+L] = the delayed codes, tgt[1+L] = EOS, PAD after."""
    from dia.audio import apply_audio_delay, build_delay_indices

    pad_text = int(data_cfg.text_pad_value)
    bsz = len(texts)
    width = max(len(t) for t in texts)
    src = torch.full((bsz, width), pad_text, dtype=torch.long)
    valid = torch.zeros((bsz, width), dtype=torch.bool)
    for i, toks in enumerate(texts):
        valid[i, : len(toks)] = True
        if not uncond[i]:
            src[i, : len(toks)] = torch.tensor(list(toks), dtype=torch.long)
    channels = int(data_cfg.channels)
    lens_audio = [min(int(c.shape[0]), int(data_cfg.audio_length)) for c in codes]
    longest = max(lens_audio)
    padded = torch.zeros((bsz, longest, channels), dtype=torch.long)
    for i, c in enumerate(codes):
        padded[i, : lens_audio[i]] = c[: lens_audio[i]].long()
    delayed = apply_audio_delay(
        padded,
        int(data_cfg.audio_pad_value),
        int(data_cfg.audio_bos_value),
        build_delay_indices(bsz, longest, channels, list(data_cfg.delay_pattern)),
    )
    tgt = torch.full((bsz, longest + 2, channels), int(data_cfg.audio_pad_value), dtype=torch.long)
    tgt[:, 0, :] = int(data_cfg.audio_bos_value)
    for i, n in enumerate(lens_audio):
        tgt[i, 1 : 1 + n] = delayed[i, :n]
        tgt[i, 1 + n] = int(data_cfg.audio_eos_value)
    lens = torch.tensor([n + 2 for n in lens_audio], dtype=torch.long)
    return {
        "src": src.to(device),
        "src_valid": valid.to(device),
        "tgt": tgt.to(device),
        "lens": lens.to(device),
    }


def teacher_forced_logits(
    model: nn.Module, src: Tensor, src_valid: Tensor, tgt: Tensor, checkpointing: bool = False
) -> Tensor:
    """(B, T, C, V) float32 logits for every target position at once, through dia-infer's own
    Encoder, DecoderLayer, norm and logits modules (the decoder loop mirrors Decoder.forward)."""
    from dia.state import create_attn_mask

    bsz, width = src.shape
    steps = tgt.shape[1]
    device = src.device
    enc_pos = torch.arange(width, device=device, dtype=torch.float32).unsqueeze(0).expand(bsz, -1)
    enc_state = SimpleNamespace(
        positions=enc_pos, attn_mask=create_attn_mask(src_valid, src_valid, device, is_causal=False)
    )
    enc_out = model.encoder(src, enc_state)
    decoder = model.decoder
    cross = decoder.precompute_cross_attn_cache(enc_out, enc_pos)
    every = torch.ones((bsz, steps), dtype=torch.bool, device=device)
    dec_state = SimpleNamespace(
        enc_out=enc_out,
        enc_positions=enc_pos,
        dec_positions=torch.arange(steps, device=device, dtype=torch.int32)
        .unsqueeze(0)
        .expand(bsz, -1),
        dec_cross_attn_mask=create_attn_mask(every, src_valid, device, is_causal=False),
        self_attn_cache=[None] * len(decoder.layers),
        cross_attn_cache=cross,
        # DecoderLayer reads row 0 of this; with prefill=True attention is causal and ignores it.
        casual_attn_mask=torch.ones((1, 1), dtype=torch.bool, device=device),
    )
    x: Tensor | None = None
    for c, embedding in enumerate(decoder.embeddings):
        e = embedding(tgt[..., c])
        x = e if x is None else x + e
    assert x is not None
    for i, layer in enumerate(decoder.layers):
        if checkpointing and torch.is_grad_enabled():
            from torch.utils.checkpoint import checkpoint

            x = checkpoint(layer, x, dec_state, None, cross[i], True, use_reentrant=False)
        else:
            x = layer(x, dec_state, self_attn_cache=None, cross_attn_cache=cross[i], prefill=True)
    x = decoder.norm(x)
    return decoder.logits_dense(x).to(torch.float32)


def dia_loss(
    logits: Tensor, tgt: Tensor, lens: Tensor, pad_value: int, first_channel_weight: float
) -> Tensor:
    """Cross-entropy of each position predicting the next target row, up to and including EOS;
    codebook 0 weighted `first_channel_weight`, the others 1, normalised by the weights' sum."""
    longest = int(lens.max().item())
    logits = logits[:, : longest - 1]
    target = tgt[:, 1:longest]
    steps = target.shape[1]
    valid = torch.arange(steps, device=lens.device).unsqueeze(0) < (lens.unsqueeze(1) - 1)
    channels, vocab = target.shape[2], logits.shape[-1]
    weights = [first_channel_weight] + [1.0] * (channels - 1)
    total = logits.new_zeros(())
    for c, w in enumerate(weights):
        lc = logits[:, :, c, :].reshape(-1, vocab)[valid.reshape(-1)]
        tc = target[:, :, c].reshape(-1)[valid.reshape(-1)]
        total = total + w * F.cross_entropy(lc, tc, ignore_index=pad_value)
    return total / sum(weights)


# ---------------------------------------------------------------------------------------------
# The backend
# ---------------------------------------------------------------------------------------------
class DiaTrainBackend:
    def __init__(
        self,
        cfg: FinetuneConfig,
        lock: Lock,
        model_dir: Path,
        run_dir: Path,
        log: Callable[[str], None] = print,
        device: str | None = None,
    ) -> None:
        self.cfg = cfg
        self.lock = lock
        self.model_dir = model_dir
        self.run_dir = run_dir
        self.log = log
        self.device = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        self.texts: dict[str, list[int]] = {}
        self.codes: dict[str, Tensor] = {}
        self.val_ids: list[str] = []
        self.lora_names: list[str] = []
        self.dia: Any = None
        self.model: Any = None
        self.trainable: list[nn.Parameter] = []
        self.opt: Any = None
        self.sched: Any = None
        self.gen = torch.Generator().manual_seed(cfg.train.seed + 1)

    # setup ------------------------------------------------------------------------------------
    def _check_weights(self) -> None:
        bm = self.cfg.base_model
        weights = self.model_dir / bm.weights_file
        if not weights.is_file() or not (self.model_dir / "config.json").is_file():
            raise FinetuneError(f"{self.model_dir}: not fetched (run tamka_voices.fetch_models)")
        digest = sha256_file(weights)
        if digest != bm.weights_sha256:
            raise FinetuneError(f"{weights}: sha256 {digest[:12]} is not the pinned one")
        comp = self.lock.component(bm.codec)
        codec = dac_download(comp.dac_args)
        if sha256_file(codec) != comp.sha256:
            raise FinetuneError(f"{codec}: the codec weights differ from models.lock")

    def _seed(self) -> None:
        seed = self.cfg.train.seed
        random.seed(seed)
        torch.manual_seed(seed)
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(seed)
        torch.backends.cudnn.benchmark = False

    def load_model(self) -> None:
        """Base model (+ LoRA) on the device, trainable parameters chosen, optimiser built."""
        from dia.model import Dia

        lora = self.cfg.method == "lora"
        dtype = "bfloat16" if lora and self.cfg.train.precision == "bf16" else "float32"
        dia = Dia.from_local(
            str(self.model_dir / "config.json"),
            str(self.model_dir / self.cfg.base_model.weights_file),
            compute_dtype=dtype,
            device=torch.device("cpu"),
        )
        dia.model = dia.model.to(self.device)
        dia.dac_model = dia.dac_model.to(self.device)
        dia.device = self.device
        self.dia, self.model = dia, dia.model
        if lora:
            for p in self.model.parameters():
                p.requires_grad_(False)
            self.lora_names = apply_lora(self.model, self.cfg.lora)
            self.trainable = [p for n, p in self.model.named_parameters() if "lora_" in n]
        else:
            self.trainable = list(self.model.parameters())
            for p in self.trainable:
                p.requires_grad_(True)
        t = self.cfg.train
        self.opt = torch.optim.AdamW(self.trainable, lr=t.lr, weight_decay=t.weight_decay)
        self.sched = torch.optim.lr_scheduler.LambdaLR(
            self.opt, lr_lambda(t.warmup_steps, t.max_steps, t.min_lr_ratio)
        )

    def _encode(self, rows: Sequence[dict[str, Any]], dataset_dir: Path) -> None:
        from dia_infer.text import format_sw_prompt

        cache = self.run_dir / "codes"
        cache.mkdir(parents=True, exist_ok=True)
        data = self.model.config.data
        limit = int(data.audio_length)
        for row in rows:
            tokens = self.dia._prepare_text_input(format_sw_prompt(row["text"]))[0]
            used = int((tokens != int(data.text_pad_value)).sum().item())
            if used >= int(data.text_length):
                raise FinetuneError(f"{row['id']}: text longer than Dia's {data.text_length} bytes")
            self.texts[row["id"]] = tokens[:used].tolist()
            cached = cache / f"{row['sha256']}.pt"
            if cached.exists():
                codes = torch.load(cached, map_location="cpu", weights_only=True)
            else:
                with torch.no_grad():
                    codes = self.dia.load_audio(str(dataset_dir / row["file"])).to(torch.int16)
                codes = codes.cpu()
                torch.save(codes, cached)
            if codes.shape[0] > limit:
                raise FinetuneError(f"{row['id']}: {codes.shape[0]} codec frames > {limit}")
            self.codes[row["id"]] = codes

    def prepare(
        self, train: Sequence[dict[str, Any]], val: Sequence[dict[str, Any]], dataset_dir: Path
    ) -> None:
        self._check_weights()
        self._seed()
        self.load_model()
        self.log(f"encoding {len(train) + len(val)} clips with the codec (cached in codes/)")
        self._encode([*train, *val], dataset_dir)
        self.val_ids = sorted(r["id"] for r in val)
        info = self.describe()
        self.log(f"ready: {json.dumps(info)}")

    # steps ------------------------------------------------------------------------------------
    def _autocast(self) -> Any:
        if self.cfg.train.precision == "bf16":
            return torch.autocast(self.device.type, dtype=torch.bfloat16)
        return torch.autocast(self.device.type, enabled=False)

    def _batch(self, ids: Sequence[str], uncond: bool) -> dict[str, Tensor]:
        frac = self.cfg.train.unconditional_frac
        drop = (torch.rand(len(ids), generator=self.gen) < frac).tolist() if uncond else []
        flags = [bool(d) for d in drop] if uncond else [False] * len(ids)
        return make_batch(
            [self.texts[i] for i in ids],
            [self.codes[i] for i in ids],
            self.model.config.data,
            flags,
            self.device,
        )

    def _loss(self, batch: dict[str, Tensor]) -> Tensor:
        logits = teacher_forced_logits(
            self.model,
            batch["src"],
            batch["src_valid"],
            batch["tgt"],
            checkpointing=self.cfg.train.gradient_checkpointing,
        )
        data = self.model.config.data
        return dia_loss(
            logits,
            batch["tgt"],
            batch["lens"],
            int(data.audio_pad_value),
            self.cfg.train.first_channel_weight,
        )

    def train_step(self, micro_batches: Sequence[Sequence[str]]) -> StepStats:
        self.model.train()
        total = 0.0
        for ids in micro_batches:
            batch = self._batch(ids, uncond=True)
            with self._autocast():
                loss = self._loss(batch)
            (loss / len(micro_batches)).backward()
            total += float(loss.detach())
        norm = torch.nn.utils.clip_grad_norm_(self.trainable, self.cfg.train.grad_clip)
        self.opt.step()
        self.sched.step()
        self.opt.zero_grad(set_to_none=True)
        return StepStats(
            loss=total / len(micro_batches),
            lr=float(self.sched.get_last_lr()[0]),
            grad_norm=float(norm),
        )

    def validate(self) -> float:
        self.model.eval()
        size = self.cfg.train.batch_size
        total, count = 0.0, 0
        with torch.no_grad(), self._autocast():
            for start in range(0, len(self.val_ids), size):
                ids = self.val_ids[start : start + size]
                total += float(self._loss(self._batch(ids, uncond=False))) * len(ids)
                count += len(ids)
        return total / max(1, count)

    # checkpoints ------------------------------------------------------------------------------
    def _trainable_state(self) -> dict[str, Tensor]:
        return {
            n: p.detach().cpu().clone() for n, p in self.model.named_parameters() if p.requires_grad
        }

    def save(self, ckpt_dir: Path, with_optimizer: bool) -> None:
        torch.save(self._trainable_state(), ckpt_dir / "trainable.pt")
        if with_optimizer:
            torch.save(self.opt.state_dict(), ckpt_dir / "optimizer.pt")
            torch.save(self.sched.state_dict(), ckpt_dir / "scheduler.pt")
        rng: dict[str, Any] = {
            "torch": torch.get_rng_state(),
            "uncond": self.gen.get_state(),
            "python": random.getstate(),
        }
        if torch.cuda.is_available():
            rng["cuda"] = torch.cuda.get_rng_state_all()
        torch.save(rng, ckpt_dir / "rng.pt")
        meta = {
            "method": self.cfg.method,
            "lora_targets": self.lora_names,
            "base_sha256": self.cfg.base_model.weights_sha256,
        }
        (ckpt_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", "utf-8")

    def _load_trainable(self, ckpt_dir: Path) -> None:
        state = torch.load(ckpt_dir / "trainable.pt", map_location="cpu", weights_only=True)
        params = dict(self.model.named_parameters())
        missing = [n for n, p in params.items() if p.requires_grad and n not in state]
        unknown = [n for n in state if n not in params]
        if missing or unknown:
            raise FinetuneError(
                f"{ckpt_dir.name}: checkpoint doesn't fit the model "
                f"(missing {missing[:3]}, unknown {unknown[:3]})"
            )
        with torch.no_grad():
            for name, value in state.items():
                params[name].copy_(value.to(params[name].device, params[name].dtype))

    def load(self, ckpt_dir: Path) -> None:
        self._load_trainable(ckpt_dir)
        if (ckpt_dir / "optimizer.pt").exists():
            self.opt.load_state_dict(
                torch.load(ckpt_dir / "optimizer.pt", map_location="cpu", weights_only=False)
            )
            self.sched.load_state_dict(
                torch.load(ckpt_dir / "scheduler.pt", map_location="cpu", weights_only=False)
            )
        rng = torch.load(ckpt_dir / "rng.pt", map_location="cpu", weights_only=False)
        torch.set_rng_state(rng["torch"])
        self.gen.set_state(rng["uncond"])
        random.setstate(rng["python"])
        if "cuda" in rng and torch.cuda.is_available():
            torch.cuda.set_rng_state_all(rng["cuda"])

    def export(self, ckpt_dir: Path, out_dir: Path) -> dict[str, Any]:
        """`out_dir/model.pth` (bf16, the base's keys, loads in dia-infer), `config.json`, and for
        LoRA `adapter.pt` (the adapter alone: base + adapter = the voice)."""
        self._load_trainable(ckpt_dir)
        weights = self.model_dir / self.cfg.base_model.weights_file
        base = torch.load(weights, map_location="cpu", weights_only=True)
        if self.cfg.method == "lora":
            merged = merged_state_dict(self.model, base)
        else:
            merged = {k: v.detach().cpu() for k, v in self.model.state_dict().items()}
        if set(merged) != set(base):
            raise FinetuneError("the exported state dict doesn't have the base model's keys")
        state = {k: v.to(torch.bfloat16) if v.is_floating_point() else v for k, v in merged.items()}
        out_dir.mkdir(parents=True, exist_ok=True)
        part = out_dir / "model.pth.part"
        torch.save(state, part)
        part.replace(out_dir / "model.pth")
        shutil.copyfile(self.model_dir / "config.json", out_dir / "config.json")
        files = ["model.pth", "config.json"]
        if self.cfg.method == "lora":
            torch.save(
                {
                    "lora": {
                        n: p.detach().cpu()
                        for n, p in self.model.named_parameters()
                        if "lora_" in n
                    },
                    "rank": self.cfg.lora.rank,
                    "alpha": self.cfg.lora.alpha,
                    "targets": self.lora_names,
                    "base": f"{self.cfg.base_model.name}@{self.cfg.base_model.revision}",
                    "base_sha256": self.cfg.base_model.weights_sha256,
                },
                out_dir / "adapter.pt",
            )
            files.append("adapter.pt")
        hashes = {name: sha256_file(out_dir / name) for name in files}
        return {"dir": str(out_dir), "files": hashes, "dtype": "bfloat16"}

    def describe(self) -> dict[str, Any]:
        info: dict[str, Any] = {
            "torch": torch.__version__,
            "python": sys.version.split()[0],
            "device": str(self.device),
            "method": self.cfg.method,
        }
        if self.device.type == "cuda":
            props = torch.cuda.get_device_properties(self.device)
            info.update(
                {
                    "gpu": props.name,
                    "vram_gb": round(props.total_memory / 2**30, 1),
                    "cuda": torch.version.cuda,
                }
            )
        if self.model is not None:
            info["params"] = sum(p.numel() for p in self.model.parameters())
            info["trainable_params"] = sum(p.numel() for p in self.trainable)
        code = next((c for c in self.lock.raw.get("code", []) if c["name"] == "dia-infer"), None)
        if code is not None:
            info["dia_infer"] = code["commit"]
        return info
