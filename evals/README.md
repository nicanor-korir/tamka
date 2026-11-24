# Evaluation sets

```
evals/
  sets/
    MANIFEST.sha256              sha256  relative/path   (one line per file; committed)
    en-ki/smoke.jsonl            tiny fixture to test the harness. NOT a benchmark
    en-sw/smoke.jsonl
    sw-kln-nandi/smoke.jsonl
    en-ki/clean.jsonl            (to create with reviewers, 100–300 lines)
    en-ki/public-heldout.jsonl   (to create from a licensed parallel corpus)
    sw-kln/public-heldout.jsonl  200 lines from the USIU-Africa et al. corpus (see sw-kln/NOTICE.md)
  results/
    {run_id}.json                immutable run outputs
    probe-{run_id}.json          word-knowledge probe records (P6, `kind: "word-probe"`)
  templates/
    kln-nandi-clean.tsv          the owner's template for the Nandi clean set (P6)
  schema/
    clean-line.schema.json       a clean-set line, as built from that template
  private/                       git-ignored: the owner's clean set and its built sets until their first run
```

The Nandi clean set (`sw-kln-nandi/clean.jsonl` and `en-kln-nandi/clean.jsonl`, 150–300 lines each) is written by the owner from `templates/kln-nandi-clean.tsv`, checked and built by `python -m tamka_ml.evals.clean_set` into `private/sets/`, and never published before its first run: docs/06 §8.2 → Clean set format.

## Line format

```json
{"id":"en-ki.smoke.0001","src_lang":"en","tgt_lang":"ki","src":"Thank you","refs":["Nĩ wega"],"domain":"greetings","dialect":"standard","source":"tamka-seed","license":"CC-BY-SA-4.0","notes":""}
```

| field | required | notes |
| --- | --- | --- |
| `id` | yes | unique within the file |
| `src_lang`, `tgt_lang` | yes | `en`, `sw`, `ki`, `kln-nandi`, `kln` (Kalenjin, dialect not recorded) |
| `src` | yes | NFC |
| `refs` | yes | one or more reference translations, NFC |
| `domain` | no | greetings, market, family, … |
| `dialect` | for kln and kln-* | `nandi`, `kipsigis`, `mixed` (not recorded), … |
| `source`, `license` | yes | provenance; must be in the licence register |

## Splits

- **smoke**: about 5–10 lines per pair, only to prove the harness works end to end. Never report these numbers.
- **public-heldout**: a slice of a public corpus that we never train on. Report it, flagged with "contamination risk".
- **clean**: written fresh by our reviewers and never published before the run. This is the **headline** number on `/quality`.

## Freezing

```bash
cd evals/sets && find . -name '*.jsonl' -print0 | sort -z | xargs -0 sha256sum > MANIFEST.sha256
```

The harness verifies the manifest before every run (`uv run python -m tamka_ml.evals.sets ../evals/sets` from `ml/`; CI runs it too). It refuses a changed file, a `.jsonl` the manifest doesn't list and a listed file that's missing. `--allow-unfrozen` lets a draft run through, marked unfrozen; such runs are never published. On macOS use `shasum -a 256` in place of `sha256sum`. File names are `{split}.jsonl` or `{split}.vN.jsonl`, with split `smoke`, `public-heldout` or `clean`. To change a set, add a new versioned file (`clean.v2.jsonl`); don't edit a frozen one.
