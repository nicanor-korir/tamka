"""The PyTorch side of the fine-tune (dia_train.py), on a tiny random Dia: no weights, no GPU.

Skipped where torch and dia-infer aren't installed (CI's research job, the Mac). The pipeline runs
it on the GPU machine before any training (`tamka_voices.pipeline`, step 4), so a wrong layout or
a dia-infer change is caught in seconds, not after an hour of paid GPU time.

The key test: the teacher-forced pass used for training gives the same logits, position by
position, as dia-infer's own step-by-step decoder (KV caches, the [uncond, cond] batch).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("dia.layers")  # dia-infer, the gpu extra

from dia.config import DiaConfig  # noqa: E402
from dia.layers import DiaModel  # noqa: E402
from dia.state import DecoderInferenceState, EncoderInferenceState  # noqa: E402

from tamka_voices.dia_train import (  # noqa: E402
    DiaTrainBackend,
    LoraDense,
    apply_lora,
    dia_loss,
    lora_modules,
    make_batch,
    merged_state_dict,
    teacher_forced_logits,
)
from tamka_voices.finetune import lr_lambda  # noqa: E402
from tamka_voices.ftconfig import FinetuneConfig, LoraConfig  # noqa: E402
from tamka_voices.lock import Lock  # noqa: E402
from tests.voice_helpers import make_config  # noqa: E402

DELAYS = [0, 8, 9, 10, 11, 12, 13, 14, 15]
TARGETS = (
    "decoder.layers.*.self_attention.*_proj",
    "decoder.layers.*.cross_attention.*_proj",
    "decoder.layers.*.mlp.wi_fused",
    "decoder.layers.*.mlp.wo",
)


def tiny_config() -> Any:
    return DiaConfig.model_validate(
        {
            "version": "0.1",
            "model": {
                "encoder": {
                    "n_layer": 2,
                    "n_embd": 32,
                    "n_hidden": 64,
                    "n_head": 2,
                    "head_dim": 16,
                },
                "decoder": {
                    "n_layer": 2,
                    "n_embd": 32,
                    "n_hidden": 64,
                    "gqa_query_heads": 4,
                    "kv_heads": 2,
                    "gqa_head_dim": 8,
                    "cross_query_heads": 2,
                    "cross_head_dim": 8,
                },
                "src_vocab_size": 256,
                "tgt_vocab_size": 1028,
            },
            "data": {
                "text_length": 128,
                "audio_length": 128,
                "channels": 9,
                "delay_pattern": DELAYS,
            },
        }
    )


def tiny_model(seed: int = 0) -> Any:
    torch.manual_seed(seed)
    model = DiaModel(tiny_config(), torch.float32)
    with torch.no_grad():
        for _name, p in model.named_parameters():
            if p.ndim == 1:
                p.fill_(1.0)  # RMSNorm scales
            else:
                p.normal_(0.0, 0.05)
    return model.eval()


def example(seed: int, text_len: int = 20, frames: int = 30) -> tuple[list[int], Any]:
    g = torch.Generator().manual_seed(seed)
    text = torch.randint(3, 120, (text_len,), generator=g).tolist()
    codes = torch.randint(0, 1024, (frames, 9), generator=g)
    return text, codes


def test_batch_layout_follows_the_recipe() -> None:
    data = tiny_config().data
    text, codes = example(1, text_len=3, frames=5)
    b = make_batch([text], [codes], data, [False], torch.device("cpu"))
    tgt = b["tgt"][0]
    assert tgt.shape == (7, 9) and int(b["lens"][0]) == 7
    assert (tgt[0] == data.audio_bos_value).all()
    assert torch.equal(tgt[1:6, 0], codes[:, 0])  # channel 0 has no delay
    assert (tgt[1:6, 1:] == data.audio_bos_value).all()  # delays 8..15 > 5 frames: BOS
    assert (tgt[6] == data.audio_eos_value).all()
    assert b["src"][0].tolist() == text and b["src_valid"][0].all()
    unc = make_batch([text], [codes], data, [True], torch.device("cpu"))
    assert (unc["src"] == 0).all() and unc["src_valid"].all()  # zeros, the text's mask


def test_teacher_forced_equals_dia_infer_step_decoding() -> None:
    cfg = tiny_config()
    model = tiny_model()
    text, codes = example(2)
    # Inference's batch: row 0 unconditional (zero tokens), row 1 the text, one padding mask.
    b = make_batch([text, text], [codes, codes], cfg.data, [True, False], torch.device("cpu"))
    with torch.no_grad():
        tf = teacher_forced_logits(model, b["src"], b["src_valid"], b["tgt"])
        cond = torch.zeros((1, cfg.data.text_length), dtype=torch.long)
        cond[0, : len(text)] = torch.tensor(text)
        enc_state = EncoderInferenceState.new(cfg, cond)
        enc_out = model.encoder(torch.cat([torch.zeros_like(cond), cond]), enc_state)
        cross = model.decoder.precompute_cross_attn_cache(enc_out, enc_state.positions)
        state = DecoderInferenceState.new(cfg, enc_state, enc_out, cross, torch.float32)
        steps = b["tgt"].shape[1]
        for t in range(steps):
            state.prepare_step(t)
            step = model.decoder.decode_step(b["tgt"][:, t : t + 1], state, torch.tensor([t]))
            assert torch.allclose(step[:, 0], tf[:, t], atol=1e-4), f"position {t}"


def test_lora_starts_at_the_base_and_merges_exactly() -> None:
    cfg = tiny_config()
    base = tiny_model()
    base_state = {k: v.clone() for k, v in base.state_dict().items()}
    text, codes = example(3)
    b = make_batch([text], [codes], cfg.data, [False], torch.device("cpu"))
    with torch.no_grad():
        before = teacher_forced_logits(base, b["src"], b["src_valid"], b["tgt"])
    names = apply_lora(base, LoraConfig(rank=4, alpha=8, dropout=0.0, targets=TARGETS))
    assert names and all(isinstance(m, LoraDense) for m in lora_modules(base).values())
    with torch.no_grad():
        assert torch.allclose(
            teacher_forced_logits(base, b["src"], b["src_valid"], b["tgt"]), before, atol=1e-6
        )
        for m in lora_modules(base).values():
            m.lora_b.normal_(0.0, 0.05)
        adapted = teacher_forced_logits(base, b["src"], b["src_valid"], b["tgt"])
    assert not torch.allclose(adapted, before, atol=1e-4)
    merged = merged_state_dict(base, base_state)
    assert set(merged) == set(base_state)
    fresh = DiaModel(cfg, torch.float32)
    fresh.load_state_dict(merged)
    fresh.eval()
    with torch.no_grad():
        again = teacher_forced_logits(fresh, b["src"], b["src_valid"], b["tgt"])
    assert torch.allclose(again, adapted, atol=1e-4)


def test_a_typo_in_lora_targets_is_an_error() -> None:
    from tamka_voices.finetune import FinetuneError

    with pytest.raises(FinetuneError, match="matches no DenseGeneral"):
        apply_lora(
            tiny_model(),
            LoraConfig(rank=2, alpha=2, dropout=0.0, targets=("decoder.layers.*.mlp.wii",)),
        )


def test_loss_ignores_padding_and_training_lowers_it() -> None:
    cfg = tiny_config()
    model = tiny_model()
    ex = [example(10, frames=12), example(11, text_len=8, frames=20)]
    b = make_batch(
        [e[0] for e in ex], [e[1] for e in ex], cfg.data, [False, False], torch.device("cpu")
    )
    pad = cfg.data.audio_pad_value
    with torch.no_grad():
        logits = teacher_forced_logits(model, b["src"], b["src_valid"], b["tgt"])
        loss = dia_loss(logits, b["tgt"], b["lens"], pad, 4.0)
        noisy = logits.clone()
        noisy[0, 13:] += 100.0  # beyond the first clip's EOS: must not count
        assert torch.allclose(dia_loss(noisy, b["tgt"], b["lens"], pad, 4.0), loss)
    # Full fine-tuning memorises two clips of random codes quickly; LoRA (few parameters) moves
    # the loss more slowly but must move it.
    for lora, bar in ((False, 0.6), (True, 0.97)):
        model = tiny_model()
        if lora:
            apply_lora(model, LoraConfig(rank=8, alpha=16, dropout=0.0, targets=TARGETS))
        params = [p for n, p in model.named_parameters() if not lora or "lora_" in n]
        for p in model.parameters():
            p.requires_grad_(False)
        for p in params:
            p.requires_grad_(True)
        opt = torch.optim.AdamW(params, lr=1e-2)
        model.train()
        first: float | None = None
        for _ in range(40):
            loss = dia_loss(
                teacher_forced_logits(model, b["src"], b["src_valid"], b["tgt"]),
                b["tgt"],
                b["lens"],
                pad,
                4.0,
            )
            first = first if first is not None else float(loss.detach())
            opt.zero_grad()
            loss.backward()
            opt.step()
        assert first is not None and float(loss.detach()) < bar * first, (lora, first, loss)


def test_gradient_checkpointing_gives_the_same_gradients() -> None:
    cfg = tiny_config()
    text, codes = example(5)
    b = make_batch([text], [codes], cfg.data, [False], torch.device("cpu"))
    grads = []
    for ckpt in (False, True):
        model = tiny_model()
        model.train()
        loss = dia_loss(
            teacher_forced_logits(model, b["src"], b["src_valid"], b["tgt"], ckpt),
            b["tgt"],
            b["lens"],
            cfg.data.audio_pad_value,
            4.0,
        )
        loss.backward()
        grads.append(model.decoder.layers[0].mlp.wo.weight.grad.clone())
    assert torch.allclose(grads[0], grads[1], atol=1e-6)


# --- The backend: steps, checkpoints, resume, export (the model is built here, not loaded) ----
def _backend(tmp_path: Path, lock: Lock, cfg: FinetuneConfig) -> DiaTrainBackend:
    """A DiaTrainBackend around the tiny model, with the base weights in a tmp model dir (what
    load_model would do from model.pth, minus the codec)."""
    model_dir = tmp_path / "model"
    model_dir.mkdir(parents=True, exist_ok=True)
    base = tiny_model()
    if not (model_dir / "model.pth").exists():
        torch.save(base.state_dict(), model_dir / "model.pth")
        (model_dir / "config.json").write_text(json.dumps(tiny_config().model_dump()), "utf-8")
    backend = DiaTrainBackend(
        cfg, lock, model_dir, tmp_path / "run", log=lambda _: None, device="cpu"
    )
    base.load_state_dict(torch.load(model_dir / "model.pth", weights_only=True))
    for p in base.parameters():
        p.requires_grad_(False)
    backend.model = base
    backend.lora_names = apply_lora(base, cfg.lora)
    backend.trainable = [p for n, p in base.named_parameters() if "lora_" in n]
    backend.opt = torch.optim.AdamW(backend.trainable, lr=cfg.train.lr)
    backend.sched = torch.optim.lr_scheduler.LambdaLR(
        backend.opt, lr_lambda(cfg.train.warmup_steps, cfg.train.max_steps, cfg.train.min_lr_ratio)
    )
    for i in range(6):
        text, codes = example(20 + i, text_len=10 + i, frames=15 + i)
        backend.texts[f"c{i}"] = text
        backend.codes[f"c{i}"] = codes.to(torch.int16)
    backend.val_ids = ["c4", "c5"]
    return backend


def _cfg(tmp_path: Path) -> FinetuneConfig:
    return make_config(
        tmp_path,
        "sw",
        {
            "train": {
                "precision": "fp32",
                "batch_size": 2,
                "grad_accum": 1,
                "lr": 1e-2,
                "warmup_steps": 1,
                "max_steps": 10,
            },
            "lora": {"rank": 4, "alpha": 8, "dropout": 0.0, "targets": list(TARGETS)},
        },
    )


def test_backend_resumes_exactly_and_exports_for_dia_infer(tmp_path: Path, lock: Lock) -> None:
    cfg = _cfg(tmp_path)
    batches = [[["c0", "c1"]], [["c2", "c3"]], [["c1", "c2"]], [["c0", "c3"]]]
    whole = _backend(tmp_path / "a", lock, cfg)
    losses_whole = [whole.train_step(b).loss for b in batches]
    split = _backend(tmp_path / "b", lock, cfg)
    losses = [split.train_step(b).loss for b in batches[:2]]
    ckpt = tmp_path / "b" / "ckpt"
    ckpt.mkdir()
    split.save(ckpt, with_optimizer=True)
    resumed = _backend(tmp_path / "b", lock, cfg)
    resumed.load(ckpt)
    losses += [resumed.train_step(b).loss for b in batches[2:]]
    assert losses == pytest.approx(losses_whole, rel=1e-5)
    assert resumed.validate() == pytest.approx(whole.validate(), rel=1e-5)
    out = tmp_path / "export"
    final = tmp_path / "b" / "final"
    final.mkdir()
    resumed.save(final, with_optimizer=False)
    info = resumed.export(final, out)
    assert set(info["files"]) == {"model.pth", "config.json", "adapter.pt"}
    state = torch.load(out / "model.pth", weights_only=True)
    base_keys = set(torch.load(tmp_path / "b" / "model" / "model.pth", weights_only=True))
    assert set(state) == base_keys and all(v.dtype == torch.bfloat16 for v in state.values())
    fresh = DiaModel(tiny_config(), torch.float32)
    fresh.load_state_dict({k: v.float() for k, v in state.items()})
    fresh.eval()
    resumed.model.eval()
    b = make_batch(
        [resumed.texts["c0"]],
        [resumed.codes["c0"]],
        tiny_config().data,
        [False],
        torch.device("cpu"),
    )
    with torch.no_grad():
        exported = teacher_forced_logits(fresh, b["src"], b["src_valid"], b["tgt"])
        trained = teacher_forced_logits(resumed.model, b["src"], b["src_valid"], b["tgt"])
    assert torch.allclose(exported, trained, atol=5e-2)  # bf16 rounding of the export only
