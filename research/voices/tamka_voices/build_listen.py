"""out/listen.html: one page to listen to every stock clip and write down what sounds wrong.

    python -m tamka_voices.build_listen            # after synth_stock (and check_asr, optional)

One row per clip: the text, an audio player, the ASR error rate (Kiswahili only; Nandi says
"not reliable - no Kalenjin recogniser yet" and never shows a number), and blank "Sounds right?"
and "Notes" inputs. "Save as CSV" downloads the answers. The page is self-contained: the audio is
embedded, there are no external requests (a Content-Security-Policy forbids them), and it works
from a file:// URL. Standard library only, so it also runs on the Mac.
"""

from __future__ import annotations

import argparse
import base64
import html
import sys
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from tamka_voices import DEFAULT_LOCK, DEFAULT_OUT
from tamka_voices.check_asr import NANDI_NOTE, SCORED_LANGS
from tamka_voices.lock import load_lock
from tamka_voices.synth_stock import read_jsonl

LANG_NAMES = {"sw": "Kiswahili", "kln-nandi": "Nandi", "sheng": "Sheng"}

CSP = (
    "default-src 'none'; media-src data:; img-src data:; "
    "style-src 'unsafe-inline'; script-src 'unsafe-inline'"
)

STYLE = """
:root { color-scheme: light dark; }
body { margin: 0; padding: 16px; background: Canvas; color: CanvasText;
  font: 16px/1.5 system-ui, sans-serif; }
main { max-width: 72rem; margin: 0 auto; }
table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; vertical-align: top; padding: 8px; border-bottom: 1px solid GrayText; }
td.text { font-size: 1.15rem; }
audio { width: 16rem; max-width: 100%; min-height: 44px; }
select, input[type=text], button { font: inherit; min-height: 44px; box-sizing: border-box; }
input[type=text] { width: 100%; min-width: 10rem; }
button { padding: 0 16px; cursor: pointer; }
:focus-visible { outline: 3px solid Highlight; outline-offset: 2px; }
.check { margin: 0 0 4px; }
.muted { color: GrayText; }
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
@media (max-width: 48rem) {
  thead { display: none; }
  tr, td { display: block; }
  tr { border-bottom: 2px solid GrayText; padding: 8px 0; }
  td { border: 0; padding: 4px 0; }
}
"""

SCRIPT = """
(function () {
  const KEY = "tamka-voices-listen:";
  const rows = Array.from(document.querySelectorAll("tr[data-clip]"));
  function store(id, field, value) {
    try { localStorage.setItem(KEY + id + ":" + field, value); } catch (e) { /* private mode */ }
  }
  function restore(id, field) {
    try { return localStorage.getItem(KEY + id + ":" + field); } catch (e) { return null; }
  }
  rows.forEach(function (tr) {
    const id = tr.dataset.clip;
    const sel = tr.querySelector("select");
    const note = tr.querySelector("input[type=text]");
    const s = restore(id, "ok"); if (s !== null) sel.value = s;
    const n = restore(id, "note"); if (n !== null) note.value = n;
    sel.addEventListener("change", function () { store(id, "ok", sel.value); });
    note.addEventListener("input", function () { store(id, "note", note.value); });
  });
  function cell(v) {
    v = v == null ? "" : String(v);
    return /[",\\n\\r]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
  }
  document.getElementById("save").addEventListener("click", function () {
    const head = ["clip_id", "language", "model", "voice", "text", "seconds", "cer",
                  "sounds_right", "notes"];
    const lines = [head.join(",")];
    rows.forEach(function (tr) {
      const d = tr.dataset;
      lines.push([d.clip, d.lang, d.model, d.voice, d.text, d.seconds, d.cer,
                  tr.querySelector("select").value,
                  tr.querySelector("input[type=text]").value].map(cell).join(","));
    });
    const blob = new Blob(["\\ufeff" + lines.join("\\r\\n") + "\\r\\n"], {type: "text/csv"});
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "listen-notes.csv";
    document.body.appendChild(a); a.click(); a.remove();
    document.getElementById("status").textContent =
      "Saved listen-notes.csv (" + rows.length + " rows).";
  });
})();
"""


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _checks_html(clip: dict[str, Any], checks: Sequence[dict[str, Any]]) -> tuple[str, str]:
    """(HTML for the error-rate cell, the CER for the CSV: the first scored checker's, or '')."""
    if not checks:
        return '<p class="check muted">Not checked yet</p>', ""
    parts: list[str] = []
    csv_cer = ""
    scored_lang = clip["language"] in SCORED_LANGS
    for c in checks:
        name = _esc(c["checker"])
        if c["status"] in {"blocked", "pending_owner", "unknown"}:
            parts.append(
                f'<p class="check muted">{name}: {_esc(c["status"])}, not run (see models.lock)</p>'
            )
            continue
        heard = _esc(c.get("transcript") or "")
        if scored_lang and c.get("cer") is not None:
            pct = f"{100 * float(c['cer']):.1f}%"
            csv_cer = csv_cer or f"{float(c['cer']):.4f}"
            parts.append(
                f'<p class="check">{name}: <strong>{pct}</strong> CER'
                f'<br><span class="muted">heard “{heard}”</span></p>'
            )
        else:  # Nandi (or any unscored language): never a number
            parts.append(
                f'<p class="check">{name}: {_esc(NANDI_NOTE)}'
                f'<br><span class="muted">heard “{heard}”</span></p>'
            )
    return "".join(parts), csv_cer


def build(
    clips: Sequence[dict[str, Any]],
    asr: Sequence[dict[str, Any]],
    out_dir: Path,
    credits: Sequence[str] = (),
) -> str:
    by_clip: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in asr:
        by_clip[row["clip_id"]].append(row)
    body: list[str] = []
    for n, clip in enumerate(clips, 1):
        wav = (out_dir / clip["file"]).read_bytes()
        src = "data:audio/wav;base64," + base64.b64encode(wav).decode("ascii")
        checks, csv_cer = _checks_html(clip, by_clip.get(clip["id"], []))
        lang = LANG_NAMES.get(clip["language"], clip["language"])
        cid = f"c{n}"
        body.append(
            f'<tr data-clip="{_esc(clip["id"])}" data-lang="{_esc(clip["language"])}" '
            f'data-model="{_esc(clip["model"])}" data-voice="{_esc(clip["voice"])}" '
            f'data-text="{_esc(clip["text"])}" data-seconds="{_esc(clip["seconds"])}" '
            f'data-cer="{_esc(csv_cer)}">'
            f'<td class="text" lang="{_esc(clip["language"].split("-")[0])}" id="{cid}-t">'
            f"{_esc(clip['text'])}</td>"
            f'<td>{_esc(lang)}<br><span class="muted">{_esc(clip["model"])} · '
            f"{_esc(clip['voice'])} · {float(clip['seconds']):.1f} s</span></td>"
            f'<td><audio controls preload="none" src="{src}" '
            f'aria-labelledby="{cid}-t"></audio></td>'
            f"<td>{checks}</td>"
            f'<td><label class="sr-only" for="{cid}-ok">Sounds right?</label>'
            f'<select id="{cid}-ok"><option value=""></option><option value="yes">Yes</option>'
            f'<option value="no">No</option><option value="unsure">Not sure</option></select></td>'
            f'<td><label class="sr-only" for="{cid}-note">Notes</label>'
            f'<input type="text" id="{cid}-note" autocomplete="off"></td></tr>'
        )
    credit_html = "".join(f"<li>{_esc(c)}</li>" for c in credits)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<title>Tamka stock voices</title>
<style>{STYLE}</style>
</head>
<body>
<main>
<h1>Tamka stock voices: listen and note</h1>
<p>Stock (not fine-tuned) synthetic voices for verified lesson text. Research only: none of this
reaches learners. CER is the share of characters an ASR model heard differently from the text
(lower is better). Nandi has no Kalenjin recogniser yet, so its transcripts are shown but not
scored. Your answers stay in this browser until you press “Save as CSV”.</p>
<p><button type="button" id="save">Save as CSV</button> <span id="status" role="status"
aria-live="polite"></span></p>
<table>
<thead><tr><th scope="col">Text</th><th scope="col">Language · model</th>
<th scope="col">Listen</th><th scope="col">Error rate (ASR)</th>
<th scope="col">Sounds right?</th><th scope="col">Notes</th></tr></thead>
<tbody>
{"".join(body)}
</tbody>
</table>
<h2>Credits</h2>
<ul>{credit_html}</ul>
</main>
<script>{SCRIPT}</script>
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    args = ap.parse_args(argv)
    clips = read_jsonl(args.out / "manifest.jsonl")
    if not clips:
        print(f"error: no clips in {args.out / 'manifest.jsonl'}", file=sys.stderr)
        return 2
    asr = read_jsonl(args.out / "asr.jsonl")
    lock = load_lock(args.lock)
    used = {c["model"] for c in clips} | {r["checker"] for r in asr if r.get("transcript")}
    credits = [
        str(m["attribution"]) for m in lock.raw["models"] if m["name"] in used and m["attribution"]
    ]
    credits += [
        str(c["attribution"]) for c in lock.raw.get("components", []) if c.get("used_by") in used
    ]
    page = build(clips, asr, args.out, credits)
    target = args.out / "listen.html"
    target.write_text(page, encoding="utf-8")
    print(f"wrote {target} ({len(clips)} clips, {len(asr)} ASR rows, {len(page) / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
