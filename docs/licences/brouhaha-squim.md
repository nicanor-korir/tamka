# Brouhaha and SQUIM Objective: use restrictions, for the owner's decision

Owner decision 6 (2026-11-25, [docs/14](../14-ML-PIPELINE-PLAN.md#owner-decisions-2026-11-25)): "Brouhaha and SQUIM Objective: show me their use restrictions first." This page shows what each one says, quoted, with where it was read (2026-11-25). Neither is approved or downloaded. Both would be used only on our own studio takes, to **flag** clips for a human listen (reverberation, noise, intelligibility). Neither would ever reach learners.

## Brouhaha (VAD + speech-to-noise ratio + C50 reverberation)

It is published in two places, under different terms.

| | Hugging Face `pyannote/brouhaha` | GitHub `marianne-m/brouhaha-vad` |
| --- | --- | --- |
| Licence | Model card metadata: `license: openrail`. The repo has **no LICENSE file** (files: `.gitattributes`, `README.md`, `brouhaha.gif`, `config.yaml`, `pytorch_model.bin`), so the specific OpenRAIL text, and therefore its use-restriction clauses, is **not published** | **MIT** (`LICENSE`: "MIT License, Copyright (c) 2020 CNRS"; the GitHub API reports `MIT`) |
| Weights | `pytorch_model.bin`, 47,224,097 bytes | `models/best/checkpoints/best.ckpt`, 47,224,097 bytes (the same size; whether the files are identical is **not verified**) |
| Gating | Gated (`gated: auto`, granted automatically). The page: "You need to agree to share your Hugging Face information to access this model. This repository is publicly accessible, but you have to accept the conditions to access its files and content. The collected information will help acquire a better knowledge of this model userbase and help its maintainers apply for grants to improve it further." Form fields: "Company/university", "Website", "I plan to use this model for (task, type of audio data, etc)". Your Hugging Face **username and email** are shared with the maintainers | None: public repository |
| Training data (card) | LibriSpeech, AudioSet, EchoThief, MIT Acoustical Reverberation Scene | same model (paper arXiv 2210.13248) |

What "OpenRAIL" means in general: it is a family of licences that allow commercial use but add **use-based restrictions** (things you agree not to use the model for). Hugging Face describes them as enabling "ethics-informed behavioral restrictions" (https://huggingface.co/blog/open_rail). Because the Brouhaha repo names only the family, it has **no restriction clauses to quote**. Which clauses would apply is unknown.

Sources: https://huggingface.co/pyannote/brouhaha (page and `/api/models/pyannote/brouhaha`), https://github.com/marianne-m/brouhaha-vad (LICENSE, `models/best/checkpoints/`).

**Options for the owner**
1. **Use the GitHub copy under MIT.** It has no use restrictions and no data sharing; attribution goes in the register. *Recommended:* it is the only copy with complete licence text.
2. Use the Hugging Face copy. This means accepting the gate (sharing your username and email) and an OpenRAIL licence whose restrictions aren't written down.
3. Don't use Brouhaha. The studio's own signal checks (SNR, level, clipping) stay the only gate, and reverberation goes unmeasured.

## SQUIM Objective (TorchAudio: estimates STOI, PESQ and SI-SDR without a clean reference)

| | |
| --- | --- |
| Weights licence | "The weights are under Creative Commons Attribution 4.0 International License." (torchaudio docs, `torchaudio.pipelines.SQUIM_OBJECTIVE`) |
| Code licence | TorchAudio: BSD 2-Clause (`pytorch/audio` LICENSE) |
| Use restrictions | **None** beyond CC BY 4.0's conditions: give attribution (credit, a link to the licence, and an indication of changes) and add no extra restrictions for others. Commercial use is allowed |
| Training data | "trained using approach described in [Kumar et al., 2023] on the DNS 2020 Dataset [Reddy et al., 2020]". The licences of the DNS 2020 source audio were **not verified** (the DNS-Challenge repo's non-code content is CC BY 4.0, per our research note) |
| Not to confuse with | **SQUIM Subjective**, whose weights are CC BY-NC 4.0: **excluded** (non-commercial) |
| Attribution text (if approved) | "SQUIM Objective (TorchAudio) by Kumar et al., 2023, weights CC BY 4.0; TorchAudio BSD-2-Clause" |

Sources: https://docs.pytorch.org/audio/stable/generated/torchaudio.pipelines.SQUIM_OBJECTIVE.html, https://github.com/pytorch/audio (LICENSE).

**Options for the owner**
1. Approve SQUIM Objective for flagging only, with attribution in the register.
2. Don't use it. Brouhaha (option 1 above) plus our signal checks are enough for single-speaker studio takes.

## Summary

| Tool | Restrictions | Data shared to get it | Recommendation |
| --- | --- | --- | --- |
| Brouhaha, GitHub copy | MIT: keep the copyright notice | None | Approve this copy |
| Brouhaha, Hugging Face copy | "openrail" with no text published | HF username, email, company, website, intended use | Avoid |
| SQUIM Objective | CC BY 4.0: attribution | None | Optional; approve if you want an intelligibility score |
