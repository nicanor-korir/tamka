"""M1-03 audio pipeline: synthetic (MMS-TTS) and native audio for items and lexemes.

- `targets`: which items/lexemes need audio, what text they speak, which TTS model (pure logic).
- `synth`: text → WAV with MMS-TTS. Needs the `tts` extra (torch); runs in a Linux container.
- `encode`: WAV/any → Ogg Opus 24 kbps mono via ffmpeg, with the 40 KB budget.
- `registry`: reads targets and assets from Postgres, writes `audio_assets`, `items.audio_status`.
- `batch`: CLI: plan → synth → apply (encode, upload, register).
- `native`: CLI: upload native recordings (they always win over synthetic audio).
"""
