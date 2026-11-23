# sw-kln/public-heldout.jsonl: source and changes

**Source.** "Parallel Corpora for Kiswahili and Kidaw'ida, Kalenjin and Dholuo" v1.0.0, by
United States International University Africa, Kabarak University and Maseno University, funded by
the Lacuna Fund. Zenodo: https://doi.org/10.5281/zenodo.13355021 (record licence: CC BY 4.0).
GitHub: waleghwa/low-resource-language-data (licence: Apache-2.0, copied here as
`LICENSE-USIU-corpus`). File used: `Kalenjin-Kiswahili-Parallel-Corpus.csv` from the v1.0.0 zip
(SHA-256 95708accbd14717624f81135e1a2fc04db42a0a047008660a915d3058d823341).

**Changes made by Tamka** (`ml/tamka_ml/evals/build_public_heldout.py`, seed 13):
- rows that were not valid UTF-8 (81) were dropped, not re-encoded;
- whitespace collapsed and text NFC-normalised; empty (6) and duplicate (8,702) pairs dropped;
- direction reversed to Kiswahili → Kalenjin; every Kalenjin translation of the same Kiswahili
  sentence became a reference of one line;
- Kiswahili sources of 3 to 20 words kept; 200 sampled; Tamka's JSONL fields added.

**Caveats.** The corpus doesn't record the Kalenjin dialect, so the pair is `sw-kln` with
dialect `mixed`, not Nandi. It has been public since 2024-08: models (and LoRAs trained on it) may
have seen these sentences, so results are reported as "contamination risk". Tamka never trains on it.
