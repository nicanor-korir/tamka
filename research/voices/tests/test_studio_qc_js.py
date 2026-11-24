"""The browser's checks (static/qc.js) give the same numbers as the server's (qc.py).

Runs qc.js under Node (no npm packages) when `node` is on PATH; skipped otherwise.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tamka_voices.studio import STATIC_DIR
from tamka_voices.studio.qc import THRESHOLDS, analyse
from tamka_voices.studio.wavcheck import encode_wav, parse_wav
from tests.studio_helpers import noise, sine, take_wav, to_int16

NODE = shutil.which("node")

SCRIPT = """
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
const [qcPath, wavPath, text, thresholds] = process.argv.slice(1);
const { analyse, encodeWav, floatToInt16 } = await import(pathToFileURL(qcPath).href);
const bytes = readFileSync(wavPath);
const rate = bytes.readUInt32LE(24);
const start = bytes.byteOffset + 44;
const samples = new Int16Array(bytes.buffer.slice(start, bytes.byteOffset + bytes.length));
const qc = analyse(samples, rate, text, JSON.parse(thresholds));
// The browser's encoder must write the same bytes as Python's wave module.
const wav = Buffer.from(encodeWav(samples, rate));
const f = floatToInt16(new Float32Array([0, 1, -1, 0.5, 2]));
console.log(JSON.stringify({ qc, same_wav: wav.equals(bytes), f16: Array.from(f) }));
"""

CASES = {
    "clean": (take_wav(), "Asante sana"),
    "late": (take_wav(lead=1.5, tail=0.0), "Habari"),
    "clipped": (encode_wav(to_int16(noise(0.3, 0.0002) + sine(1.0, 1.5)), 48_000), "Habari"),
    "quiet": (encode_wav(to_int16(sine(1.0, 0.004)), 16_000), "Habari"),
    "noisy": (encode_wav(to_int16(noise(0.5, 0.03) + sine(1.0, 0.5)), 44_100), "x" * 40),
    "silence": (encode_wav(to_int16([0.0] * 24_000), 48_000), "Habari"),
}


@pytest.mark.skipif(NODE is None, reason="node is not installed")
@pytest.mark.parametrize("case", sorted(CASES))
def test_browser_and_server_checks_agree(case: str, tmp_path: Path) -> None:
    wav, text = CASES[case]
    path = tmp_path / "take.wav"
    path.write_bytes(wav)
    out = subprocess.run(
        [NODE or "node", "--input-type=module", "-e", SCRIPT, "--",
         str(STATIC_DIR / "qc.js"), str(path), text, json.dumps(THRESHOLDS)],
        capture_output=True, text=True, check=True, timeout=60,
    )  # fmt: skip
    result = json.loads(out.stdout)
    assert result["same_wav"] is True
    assert result["f16"] == [0, 32767, -32767, 16384, 32767]
    pcm = parse_wav(wav)
    expected = analyse(pcm.samples, pcm.rate, text).to_json()
    browser = result["qc"]
    assert browser["warnings"] == expected["warnings"]
    for key, value in expected.items():
        if key != "warnings":
            assert browser[key] == pytest.approx(value, abs=0.002), key
