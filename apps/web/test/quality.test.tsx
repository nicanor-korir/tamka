import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { QualityView } from "@/app/quality/QualityView";
import { direction, leaderboard, percent, splitPair } from "@/lib/quality/format";
import type { AutoCheckMisses, CandidateRejection, CandidateRun, EvalResult, FullRun, HeldoutResult, Quality, WordProbe } from "@/lib/quality/types";

vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));

afterEach(cleanup);

// Synthetic test fixtures: the numbers are made up for the test, not results.
function result(system: string, pair: string, metric: string, value: number | null, extra: Partial<EvalResult> = {}): EvalResult {
  return {
    system_id: system,
    lang_pair: pair,
    split: "smoke",
    set: `${pair}/smoke`,
    task: "translate",
    metric,
    status: value === null ? "unsupported" : "ok",
    value,
    n: 5,
    ci: value === null ? null : [value - 4, Math.min(100, value + 4)],
    ref_in_lexicon: null,
    ...extra,
  };
}

const RESULTS: EvalResult[] = [
  result("dict-baseline", "en-sw", "chrf++", 100, { ref_in_lexicon: 1 }),
  result("dict-baseline", "en-sw", "exact", 100, { ref_in_lexicon: 1 }),
  result("nllb-600m-zs", "en-sw", "chrf++", 41.25),
  result("nllb-600m-zs", "en-sw", "exact", 20),
  result("nllb-600m-zs", "sw-kln-nandi", "chrf++", null, { n: 2 }),
  result("nllb-600m-zs", "sw-kln-nandi", "exact", null, { n: 2 }),
];

function quality(overrides: Partial<Quality> = {}): Quality {
  return {
    latest: {
      run: { id: "2026-11-23T030000Z-abc1234", created_at: "2026-11-23T03:00:00+00:00", git_sha: "abc1234def567890", git_dirty: false, sets_manifest_sha: "f33e63416f39aaaa" },
      results: RESULTS,
      routes: [],
    },
    headline_split: "smoke",
    kpis: { verified_items: 42, verified_languages: 3, reported_share_30d: 0.0238, reviewer_agreement_kappa: null, auto_check_reject_share: null },
    reviewers: [
      { lang: "ki", name: "Gĩkũyũ", lead: 0, regular: 1, verified_items: 12 },
      { lang: "kln-nandi", name: "Nandi", lead: 1, regular: 0, verified_items: 10 },
      { lang: "sw", name: "Kiswahili", lead: 1, regular: 2, verified_items: 20 },
    ],
    ...overrides,
  };
}

const RUN: FullRun = {
  run: quality().latest.run!,
  config: { systems: { "nllb-600m-zs": { model: "facebook/nllb-200-distilled-600M", revision: "f8d333a098d19b4fd9a8b18f94170487ad3f821d" } } },
  timings_s: null,
};

describe("quality helpers", () => {
  it("splits pairs whose target code has a dash", () => {
    expect(splitPair("sw-kln-nandi")).toEqual(["sw", "kln-nandi"]);
    expect(direction("sw-kln-nandi")).toBe("sw → kln-nandi");
    expect(direction("sw-kln")).toBe("sw → kln");
    expect(splitPair("sw-kln")).toEqual(["sw", "kln"]);
    expect(direction("en-ki")).toBe("en → ki");
  });

  it("builds one row per split, pair and system", () => {
    const rows = leaderboard(RESULTS, []);
    expect(rows.map((r) => `${r.pair} ${r.system} ${r.chrf} ${r.exact} ${r.status}`)).toEqual([
      "sw-kln-nandi nllb-600m-zs null null unsupported",
      "en-sw dict-baseline 100 100 ok",
      "en-sw nllb-600m-zs 41.25 20 ok",
    ]);
    expect(rows.find((r) => r.system === "dict-baseline")?.lookup).toBe(true);
  });

  it("never picks a route from smoke sets", () => {
    const routes = [{ lang: "sw", task: "translate", system_id: "nllb-600m-zs", run_id: "x" }];
    expect(leaderboard(RESULTS, routes).some((r) => r.picked)).toBe(false);
    const clean = RESULTS.map((r) => ({ ...r, split: "clean" as const }));
    expect(leaderboard(clean, routes).filter((r) => r.picked).map((r) => r.system)).toEqual(["nllb-600m-zs"]);
  });

  it("formats shares", () => {
    expect(percent(null)).toBeNull();
    expect(percent(0.0238)).toBe("2%");
    expect(percent(0.004)).toBe("0.4%");
  });
});

describe("<QualityView>", () => {
  it("labels smoke results and keeps the preview banner until a clean split exists", () => {
    render(<QualityView quality={quality()} run={RUN} />);
    expect(screen.getByRole("heading", { level: 1, name: "Model quality, in the open." })).toBeTruthy();
    expect(screen.getByText("Layout preview: values fill from the eval harness")).toBeTruthy();
    expect(screen.getByRole("heading", { level: 3, name: "Harness check, not a benchmark" })).toBeTruthy();
    expect(screen.getByText(/Only smoke sets exist so far \(2–5 phrases per language pair\)/)).toBeTruthy();
  });

  it("shows real numbers, not supported instead of 0, and flags lookups", () => {
    render(<QualityView quality={quality()} run={RUN} />);
    const table = screen.getByRole("region", { name: "Leaderboard: Harness check, not a benchmark" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(rows[0]!.textContent).toContain("Not supported");
    expect(rows[0]!.textContent).not.toContain("0.0 ");
    expect(rows[2]!.textContent).toContain("41.3");
    expect(rows[2]!.textContent).toContain("37.3–45.3");
    expect(rows[1]!.textContent).toContain("(a lookup: see the note below)");
    expect(screen.getByText(/score shows a lookup, not translation skill/)).toBeTruthy();
  });

  it("with no route at all: no Router column, one note under the tables", () => {
    render(<QualityView quality={quality()} run={RUN} />);
    const table = screen.getByRole("region", { name: "Leaderboard: Harness check, not a benchmark" });
    expect(within(table).queryByRole("columnheader", { name: "Router" })).toBeNull();
    expect(screen.queryByText("No pick from smoke sets")).toBeNull();
    expect(screen.getAllByText("No model is routed yet: routes are picked only from clean or public held-out sets.")).toHaveLength(1);
  });

  it("with a route: the Router column is back and the note goes", () => {
    const routes = [{ lang: "sw", task: "translate", system_id: "nllb-600m-zs", run_id: "x" }];
    render(<QualityView quality={quality({ latest: { ...quality().latest, routes } })} run={RUN} />);
    const table = screen.getByRole("region", { name: "Leaderboard: Harness check, not a benchmark" });
    expect(within(table).getByRole("columnheader", { name: "Router" })).toBeTruthy();
    expect(screen.getAllByText("No pick from smoke sets")).toHaveLength(3);
    expect(screen.queryByText(/No model is routed yet/)).toBeNull();
  });

  it("links back to the app", () => {
    render(<QualityView quality={quality()} run={RUN} />);
    expect(screen.getByRole("link", { name: "Back to Tamka" }).getAttribute("href")).toBe("/learn");
  });

  it("says “Not measured yet” for what isn't measured, with no bracket placeholders", () => {
    render(<QualityView quality={quality()} run={RUN} />);
    const kpis = screen.getByRole("region", { name: "Content quality" });
    expect(within(kpis).getByText("42")).toBeTruthy();
    expect(within(kpis).getByText("across 3 languages")).toBeTruthy();
    expect(within(kpis).getByText("2%")).toBeTruthy();
    expect(within(kpis).getAllByText("Not measured yet")).toHaveLength(2);
    // Adequacy: one per leaderboard row.
    const table = screen.getByRole("region", { name: "Leaderboard: Harness check, not a benchmark" });
    expect(within(table).getAllByText("Not measured yet")).toHaveLength(3);
    expect(document.body.textContent).not.toMatch(/\[(0\.00|%|0\.0)\]/);
  });

  it("shows the calibration's share of bad drafts caught once it is measured", () => {
    const kpis = { ...quality().kpis, auto_check_reject_share: 0.8333 };
    render(<QualityView quality={quality({ kpis })} run={RUN} />);
    const tiles = screen.getByRole("region", { name: "Content quality" });
    expect(within(tiles).getByText("83%")).toBeTruthy();
    expect(within(tiles).getByText("of bad drafts, caught before review")).toBeTruthy();
    expect(within(tiles).getAllByText("Not measured yet")).toHaveLength(1);
  });

  it("lists lead and regular reviewers and verified items per language, counts only", () => {
    render(<QualityView quality={quality()} run={RUN} />);
    const section = screen.getByRole("region", { name: "Native reviewers" });
    const sw = within(section).getByRole("row", { name: /Kiswahili/ });
    expect(within(sw).getAllByRole("cell").map((c) => c.textContent)).toEqual(["1", "2", "20"]);
  });

  it("records the run's code, sets and model revisions", () => {
    render(<QualityView quality={quality()} run={RUN} />);
    const how = screen.getByRole("region", { name: "How we measure" });
    expect(within(how).getByText("abc1234def56")).toBeTruthy();
    expect(within(how).getByText("manifest f33e63416f39")).toBeTruthy();
    expect(within(how).getByText("facebook/nllb-200-distilled-600M · rev f8d333a098")).toBeTruthy();
  });

  it("says when no run exists", () => {
    render(<QualityView quality={quality({ latest: { run: null, results: [], routes: [] }, headline_split: null })} run={null} />);
    expect(screen.getByText("No eval run yet")).toBeTruthy();
    expect(screen.getByText(/No eval run has been imported yet/)).toBeTruthy();
    expect(screen.getByText("Layout preview: values fill from the eval harness")).toBeTruthy();
  });

  it("“What the auto-checks miss” says Not measured yet with no numbers until measured (M8-06)", () => {
    for (const misses of [undefined, null]) {
      const { unmount } = render(<QualityView quality={quality({ auto_check_misses: misses })} run={RUN} />);
      const panel = screen.getByRole("region", { name: "What the auto-checks miss" });
      expect(within(panel).getByText("Not measured yet")).toBeTruthy();
      expect(within(panel).queryByRole("table")).toBeNull();
      expect(panel.textContent).not.toMatch(/\d+%/);
      unmount();
    }
  });

  it("breaks down reviewer reasons on drafts that passed every check, tagging reviewer-only ones", () => {
    const misses: AutoCheckMisses = {
      report_id: "calib-000000000013",
      reviewed: 40,
      rejected: 3,
      edited: 2,
      rejected_without_reason: 1,
      reasons: [
        { reason: "agreement_grammar", drafts: 3, share: 0.075, reviewer_only: true },
        { reason: "spelling", drafts: 1, share: 0.025, reviewer_only: false },
      ],
    };
    render(<QualityView quality={quality({ auto_check_misses: misses })} run={RUN} />);
    const panel = screen.getByRole("region", { name: "What the auto-checks miss" });
    expect(within(panel).queryByText("Not measured yet")).toBeNull();
    expect(panel.textContent).toContain("Of 40 reviewed drafts that passed every check, reviewers rejected 3 and corrected 2.");
    expect(panel.textContent).toContain("3 rejections name a reviewer-only reason.");
    const table = within(panel).getByRole("region", { name: "Reject reasons on drafts that passed every check" });
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Reason", "Drafts", "Of reviewed"]);
    const [agreement, spelling] = within(table).getAllByRole("row").slice(1);
    expect(within(agreement!).getByRole("rowheader").textContent).toBe("Agreement / grammarReviewer-only");
    expect(within(agreement!).getAllByRole("cell").map((c) => c.textContent)).toEqual(["3", "8%"]);
    expect(agreement!.hasAttribute("data-reviewer-only")).toBe(true);
    expect(within(spelling!).getByRole("rowheader").textContent).toBe("Spelling or tilde");
    expect(spelling!.hasAttribute("data-reviewer-only")).toBe(false);
    expect(within(panel).getByText("1 rejection has no reason code.")).toBeTruthy();
  });

  // P3: synthetic counts, not results.
  const candidates = (over: Partial<CandidateRejection> = {}): CandidateRejection => ({
    lang: "sw",
    name: "Kiswahili",
    proposed: 30,
    decided: 12,
    pending: 18,
    verified: 9,
    accepted: 9,
    rejected: 3,
    corrected: 0,
    rejected_or_corrected: 3,
    min_decided: 50,
    rejection_rate: null,
    ci: null,
    reasons: [],
    rejected_without_reason: null,
    ...over,
  });

  it("P3: AI-proposed words say Not measured yet below 50 decided, with n and no rate", () => {
    const rows = [candidates(), candidates({ lang: "kln-nandi", name: "Nandi", proposed: 0, decided: 0, pending: 0, verified: 0, accepted: 0, rejected: 0, rejected_or_corrected: 0 })];
    render(<QualityView quality={quality({ candidate_rejection: rows })} run={RUN} />);
    const panel = screen.getByRole("region", { name: "AI-proposed words" });
    const table = within(panel).getByRole("region", { name: "AI-proposed words rejected or corrected" });
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual([
      "Language",
      "Decided (n)",
      "Rejected",
      "Corrected",
      "Rejected or corrected",
    ]);
    const sw = within(table).getByRole("row", { name: /Kiswahili/ });
    expect(within(sw).getAllByRole("cell").map((c) => c.textContent)).toEqual(["12 of 50", "–", "–", "Not measured yet"]);
    expect(within(panel).getAllByText("Not measured yet")).toHaveLength(2);
    expect(table.textContent).not.toMatch(/\d+%/);
    expect(panel.querySelector("[data-candidate-reasons]")).toBeNull();
  });

  it("P3: from 50 decided, the rejected-or-corrected rate with its 95% interval and the reasons", () => {
    // 11 rejected + 4 corrected of 50 decided: 30%.
    const measured = candidates({
      decided: 50,
      rejected: 11,
      verified: 39,
      accepted: 35,
      corrected: 4,
      rejected_or_corrected: 15,
      rejection_rate: 0.3,
      ci: [0.191, 0.4375],
      reasons: [
        { reason: "made_up_word", words: 7, share: 0.6364 },
        { reason: "spelling", words: 3, share: 0.2727 },
      ],
      rejected_without_reason: 1,
    });
    render(<QualityView quality={quality({ candidate_rejection: [measured] })} run={RUN} />);
    const panel = screen.getByRole("region", { name: "AI-proposed words" });
    const sw = within(panel).getByRole("row", { name: /Kiswahili/ });
    expect(within(sw).getAllByRole("cell").map((c) => c.textContent)).toEqual(["50", "11", "4", "30%95% interval 19%–44%"]);
    const reasons = within(panel).getByRole("region", { name: "Reject reasons for AI-proposed Kiswahili words" });
    const [made, spelling] = within(reasons).getAllByRole("row").slice(1);
    expect(within(made!).getByRole("rowheader").textContent).toBe("Made-up word");
    expect(within(made!).getAllByRole("cell").map((c) => c.textContent)).toEqual(["7", "64%"]);
    expect(within(spelling!).getByRole("rowheader").textContent).toBe("Spelling");
    expect(within(panel).getByText("1 rejected word has no reason code.")).toBeTruthy();
  });

  it("P3: an older API without the field shows the panel empty", () => {
    render(<QualityView quality={quality()} run={RUN} />);
    expect(within(screen.getByRole("region", { name: "AI-proposed words" })).getByText("No AI-proposed words yet.")).toBeTruthy();
  });

  // P6: synthetic numbers, not results.
  const heldout = (system: string, metric: string, value: number | null): HeldoutResult => ({
    ...result(system, "sw-kln", metric, value, { split: "public-heldout", set: "sw-kln/public-heldout", n: 200 }),
    run_id: "2026-11-24T150000Z-aaa1111",
    run_created_at: "2026-11-24T15:00:00+00:00",
  });
  const HELDOUT = [
    heldout("llm-fewshot-rag", "chrf++", 30.5),
    heldout("llm-fewshot-rag", "exact", 1),
    heldout("nllb-600m-zs", "chrf++", null),
    heldout("nllb-600m-zs", "exact", null),
  ];

  it("P6: public held-out rows come from their own run, with the contamination caveat", () => {
    // The latest run's own held-out row is replaced by `public_heldout` (no duplicate rows).
    const stale = result("llm-fewshot-rag", "sw-kln", "chrf++", 1, { split: "public-heldout" });
    const latest = { ...quality().latest, results: [...RESULTS, stale] };
    render(<QualityView quality={quality({ latest, public_heldout: HELDOUT, headline_split: "public-heldout" })} run={RUN} />);
    const table = screen.getByRole("region", { name: "Leaderboard: Public held-out set (contamination risk)" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    expect(rows[0]!.textContent).toContain("Kalenjin (dialect not recorded)");
    expect(rows[0]!.textContent).toContain("30.5");
    expect(rows[0]!.textContent).not.toContain("1.0");
    expect(rows[1]!.textContent).toContain("Not supported");
    const caveat = document.querySelector("[data-heldout-caveat]")!;
    expect(caveat.textContent).toContain("Public data: models may have seen it.");
    expect(caveat.textContent).toContain("Run 2026-11-24T150000Z-aaa1111 (24 Nov 2026)");
    expect(screen.getByText(/models may have seen it during training and its scores may be too high/)).toBeTruthy();
    // Smoke results of the latest run still show under their own label.
    expect(screen.getByRole("heading", { level: 3, name: "Harness check, not a benchmark" })).toBeTruthy();
  });

  const probe = (over: Partial<WordProbe> = {}): WordProbe => ({
    lang: "sw",
    name: "Kiswahili",
    run_id: "probe-2026-11-24T1400Z-c0ffee",
    created_at: "2026-11-24T14:00:00+00:00",
    model: "claude-haiku-5-5",
    n: 25,
    min_n: 20,
    target_n: 100,
    measured: true,
    verdicts: [
      { verdict: "correct", words: 18, share: 0.72, ci: [0.5242, 0.8572] },
      { verdict: "partial", words: 3, share: 0.12, ci: [0.0417, 0.3] },
      { verdict: "wrong", words: 2, share: 0.08, ci: [0.0222, 0.2497] },
      { verdict: "abstained", words: 2, share: 0.08, ci: [0.0222, 0.2497] },
    ],
    refusals: 0,
    truncated: 0,
    labelled: 0,
    ...over,
  });
  const NANDI = probe({
    lang: "kln-nandi",
    name: "Nandi",
    n: 5,
    measured: false,
    verdicts: [
      { verdict: "correct", words: 0, share: null, ci: null },
      { verdict: "partial", words: 0, share: null, ci: null },
      { verdict: "wrong", words: 0, share: null, ci: null },
      { verdict: "abstained", words: 5, share: null, ci: null },
    ],
  });
  const RUNS: CandidateRun[] = [
    { run_id: "2026-11-24T1314Z-614ff1", created_at: null, lang: "sw", name: "Kiswahili", topic: "greetings", model: "claude-haiku-5-5", proposed: 27, accepted: 27 },
    { run_id: "2026-11-24T1316Z-e338e1", created_at: null, lang: "kln-nandi", name: "Nandi", topic: "greetings", model: "claude-haiku-5-5", proposed: 0, accepted: 0 },
  ];

  it("P6: the word probe shows shares and intervals from 20 words, counts only below", () => {
    render(<QualityView quality={quality({ word_probe: [probe(), NANDI], candidate_runs: RUNS })} run={RUN} />);
    const panel = screen.getByRole("region", { name: "Does the AI know the words?" });
    const table = within(panel).getByRole("region", { name: "Word knowledge per language" });
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual([
      "Language",
      "Words (n)",
      "Correct",
      "Partly right",
      "Wrong",
      "Said “I don’t know”",
    ]);
    const sw = within(table).getByRole("row", { name: /Kiswahili/ });
    expect(within(sw).getAllByRole("cell").map((c) => c.textContent)).toEqual([
      "25",
      "18 · 72%95% interval 52%–86%",
      "3 · 12%95% interval 4%–30%",
      "2 · 8%95% interval 2%–25%",
      "2 · 8%95% interval 2%–25%",
    ]);
    const nandi = within(table).getByRole("row", { name: /Nandi/ });
    expect(within(nandi).getAllByRole("cell").map((c) => c.textContent)).toEqual(["5 of 20", "0", "0", "0", "5"]);
    expect(within(panel).getByText("Fewer than 20 words probed: counts only, no share yet.")).toBeTruthy();
    // Owner decision 2026-11-24: 20 words for now, 100 later; the note goes once min_n reaches it.
    expect(panel.textContent).toContain(
      "Shares and a 95% interval appear once 20 words of a language are probed (for now: we will raise this to 100 as more words are verified).",
    );
    expect(panel.textContent).toContain("Model claude-haiku-5-5");
    const runs = panel.querySelector("[data-candidate-runs]")!;
    const items = within(runs as HTMLElement).getAllByRole("listitem").map((li) => li.textContent);
    expect(items).toEqual([
      "Kiswahili, greetings: 27 words proposed by claude-haiku-5-5 · run 2026-11-24T1314Z-614ff1",
      "Nandi, greetings: 0 words proposed by claude-haiku-5-5 (it declined to propose any) · run 2026-11-24T1316Z-e338e1",
    ]);
  });

  it("P6: a language never probed says Not measured yet; an older API says no probe yet", () => {
    const never = probe({ lang: "kln-nandi", name: "Nandi", run_id: null, created_at: null, model: null, n: 0, measured: false });
    const { unmount } = render(<QualityView quality={quality({ word_probe: [never] })} run={RUN} />);
    const panel = screen.getByRole("region", { name: "Does the AI know the words?" });
    const row = within(panel).getByRole("row", { name: /Nandi/ });
    expect(within(row).getAllByRole("cell").map((c) => c.textContent)).toEqual(["Not measured yet"]);
    expect(panel.querySelector("[data-candidate-runs]")).toBeNull();
    unmount();
    render(<QualityView quality={quality()} run={RUN} />);
    expect(within(screen.getByRole("region", { name: "Does the AI know the words?" })).getByText("No probe has run yet.")).toBeTruthy();
  });

  it("P6: the probe bar comes from the API; the raise note goes once it reaches its target", () => {
    render(<QualityView quality={quality({ word_probe: [probe({ n: 120, min_n: 100 })] })} run={RUN} />);
    const panel = screen.getByRole("region", { name: "Does the AI know the words?" });
    expect(panel.textContent).toContain("Shares and a 95% interval appear once 100 words of a language are probed.");
    expect(panel.textContent).not.toContain("we will raise this");
  });

  it("drops the banner once a clean split is the headline", () => {
    render(<QualityView quality={quality({ headline_split: "clean" })} run={RUN} />);
    expect(screen.queryByText("Layout preview: values fill from the eval harness")).toBeNull();
  });
});
