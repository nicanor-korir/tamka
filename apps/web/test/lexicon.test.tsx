import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import LexiconPageRoute from "@/app/lexicon/page";
import { LexiconResults } from "@/app/lexicon/LexiconResults";
import { LexiconSearch, SEARCH_DEBOUNCE_MS } from "@/app/lexicon/LexiconSearch";
import { apiPath, cardTags, pageHref, parseQuery, wordCount, type LexiconEntry, type LexiconPage, type LexiconQuery } from "@/lib/lexicon/types";

const router = { push: vi.fn(), replace: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/lexicon" }));

const apiPages: { lexicon: LexiconPage | null } = { lexicon: null };
vi.mock("@/lib/api-server", () => ({
  apiGet: vi.fn(async (path: string) => {
    if (path === "/v1/languages") {
      return {
        ok: true,
        data: [
          { code: "sw", name: "Kiswahili", status: "core", color_token: "lang-swahili" },
          { code: "sheng", name: "Sheng", status: "coming_soon", color_token: "lang-sheng" },
        ],
      };
    }
    return apiPages.lexicon ? { ok: true, data: apiPages.lexicon } : { ok: false, code: "internal_error", status: 500 };
  }),
}));

/** Entries from content/lexicon (verified). */
const entry = (over: Partial<LexiconEntry>): LexiconEntry => ({
  id: "ki.ni_wega",
  lang: "ki",
  text: "Nĩ wega",
  gloss_en: "thank you",
  dialect: "standard",
  register: "neutral",
  trust: "verified",
  pos: "phrase",
  tags: [],
  checked_by: { count: 1, lang: "ki", lang_name: "Gĩkũyũ" },
  ...over,
});
const asante = entry({ id: "sw.asante", lang: "sw", text: "Asante", pos: "interjection", checked_by: { count: 2, lang: "sw", lang_name: "Kiswahili" } });
const kongoi = entry({ id: "kln-nandi.kongoi", lang: "kln-nandi", text: "Kongoi", pos: "interjection", tags: ["nandi"], checked_by: null });
const names = { sw: "Kiswahili", ki: "Gĩkũyũ", "kln-nandi": "Nandi" };
const query: LexiconQuery = { q: "thank", lang: "", verified: true };

const played: string[] = [];
const fetched: string[] = [];
beforeEach(() => {
  router.replace.mockReset();
  played.length = 0;
  fetched.length = 0;
  vi.stubGlobal(
    "Audio",
    class {
      src = "";
      currentTime = 0;
      play() {
        played.push(this.src);
        return Promise.resolve();
      }
      pause() {}
    },
  );
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      fetched.push(url);
      return new Response(JSON.stringify({ items: [kongoi], next_cursor: null }), { status: 200 });
    }),
  );
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("lexicon query helpers", () => {
  it("parses the no-JS form: the checkbox's last value wins, verified defaults to on", () => {
    expect(parseQuery({})).toEqual({ q: "", lang: "", verified: true });
    expect(parseQuery({ q: " wega ", lang: "ki", verified: "false" })).toEqual({ q: "wega", lang: "ki", verified: false });
    expect(parseQuery({ verified: ["false", "true"] }).verified).toBe(true);
  });

  it("builds page and API URLs", () => {
    expect(pageHref({ q: "", lang: "", verified: true })).toBe("/lexicon");
    expect(pageHref({ q: "nĩ wega", lang: "ki", verified: false }, { cursor: "abc" })).toBe("/lexicon?q=n%C4%A9+wega&lang=ki&verified=false&cursor=abc");
    expect(apiPath({ q: "wega", lang: "ki", verified: true }, "c1")).toBe("/lexicon?limit=24&verified=true&q=wega&lang=ki&cursor=c1");
  });
});

describe("card helpers", () => {
  it("drops default tags and the part of speech (older API responses still sent them)", () => {
    const old = entry({ tags: ["standard", "neutral", "phrase"] });
    expect(cardTags(old, "Gĩkũyũ")).toEqual(["Gĩkũyũ"]);
    // A dialect that just repeats the language name isn't a second tag (design pass item 10).
    expect(cardTags(kongoi, "Nandi")).toEqual(["Nandi"]);
    expect(cardTags({ ...kongoi, tags: ["kipsigis"] }, "Nandi")).toEqual(["Nandi", "kipsigis"]);
  });

  it("counts words exactly when the API sends a total", () => {
    expect(wordCount(24, 23, false)).toBe("23 words");
    expect(wordCount(24, 57, true)).toBe("57 words");
    expect(wordCount(1, 1, false)).toBe("1 word");
    expect(wordCount(24, undefined, true)).toBe("24+ words");
  });
});

describe("LexiconSearch", () => {
  it("is a plain GET form to /lexicon without JS", () => {
    const { container } = render(<LexiconSearch query={{ q: "wega", lang: "ki", verified: true }} />);
    const form = container.querySelector("form")!;
    expect(form.getAttribute("action")).toBe("/lexicon");
    expect(form.getAttribute("method")).toBe("get");
    expect(screen.getByRole("searchbox", { name: "Search the lexicon" }).getAttribute("name")).toBe("q");
    expect((container.querySelector('input[type="hidden"][name="lang"]') as HTMLInputElement).value).toBe("ki");
    // verified=false, then verified=true while checked.
    const verified = [...form.querySelectorAll<HTMLInputElement>('input[name="verified"]')].map((i) => [i.type, i.value]);
    expect(verified).toEqual([
      ["hidden", "false"],
      ["checkbox", "true"],
    ]);
    expect(screen.getByRole("switch", { name: /Verified only/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Search" }).getAttribute("type")).toBe("submit");
  });

  it("searches as you type, debounced", () => {
    vi.useFakeTimers();
    render(<LexiconSearch query={{ q: "", lang: "sw", verified: true }} />);
    const box = screen.getByRole("searchbox");
    fireEvent.change(box, { target: { value: "w" } });
    fireEvent.change(box, { target: { value: "weg" } });
    fireEvent.change(box, { target: { value: "wega" } });
    expect(router.replace).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(SEARCH_DEBOUNCE_MS));
    expect(router.replace).toHaveBeenCalledTimes(1);
    expect(router.replace).toHaveBeenCalledWith("/lexicon?q=wega&lang=sw", { scroll: false });
  });

  it("hides the Verified only switch outside development", () => {
    const { container } = render(<LexiconSearch query={{ q: "", lang: "", verified: true }} showVerifiedToggle={false} />);
    expect(screen.queryByRole("switch")).toBeNull();
    expect(container.querySelectorAll('input[name="verified"]')).toHaveLength(0);
  });

  it("the switch applies at once", () => {
    render(<LexiconSearch query={{ q: "", lang: "", verified: true }} />);
    fireEvent.click(screen.getByRole("switch"));
    expect(router.replace).toHaveBeenCalledWith("/lexicon?verified=false", { scroll: false });
  });
});

describe("/lexicon page", () => {
  it("marks languages with no words as Soon: a disabled chip, not a link", async () => {
    apiPages.lexicon = { items: [asante], next_cursor: null, total: 1, words_by_lang: { sw: 3, sheng: 0 } };
    render(await LexiconPageRoute({ searchParams: Promise.resolve({}) }));
    const nav = screen.getByRole("navigation", { name: "Languages" });
    expect(within(nav).getByRole("link", { name: "Kiswahili" }).getAttribute("href")).toBe("/lexicon?lang=sw");
    const soon = within(nav).getByRole("link", { name: "Sheng Soon" });
    expect(soon.tagName).toBe("SPAN");
    expect(soon.getAttribute("aria-disabled")).toBe("true");
    expect(soon.hasAttribute("href")).toBe(false);
  });

  it("keeps every chip a link when the counts are unknown", async () => {
    apiPages.lexicon = { items: [asante], next_cursor: null };
    render(await LexiconPageRoute({ searchParams: Promise.resolve({}) }));
    const nav = screen.getByRole("navigation", { name: "Languages" });
    expect(within(nav).getByRole("link", { name: "Sheng" }).getAttribute("href")).toBe("/lexicon?lang=sheng");
  });
});

describe("LexiconResults", () => {
  it("word cards: term with lang, audio with the synthetic label, gloss, tags and an explainable badge", async () => {
    // (Default tags are hidden; the part of speech is behind Details.)
    render(
      <LexiconResults
        query={query}
        names={names}
        initial={{ items: [entry({ audio_url: "https://audio.example/ni-wega.opus", audio_source: "synthetic" }), asante], next_cursor: null }}
      />,
    );
    const cards = screen.getAllByRole("article");
    expect(cards).toHaveLength(2);
    const card = cards[0]!;
    expect(within(card).getByRole("link", { name: "Nĩ wega" }).getAttribute("lang")).toBe("ki");
    expect(within(card).getByText("thank you")).toBeTruthy();
    expect([...card.querySelectorAll(".tk-tag")].map((t) => t.textContent)).toEqual(["Gĩkũyũ"]);
    expect(within(card).queryByText(/^(standard|neutral)$/)).toBeNull();
    // Synthetic voice: a small label next to the play button, in the card header.
    const header = card.querySelector("header")!;
    expect(within(header).getByText("Synthetic voice")).toBeTruthy();
    expect(within(header).getByRole("button", { name: "Play Nĩ wega (synthetic voice)" })).toBeTruthy();
    // Part of speech: in a <details>, reachable by keyboard and screen readers.
    const details = card.querySelector("details")!;
    expect(details.open).toBe(false);
    expect(details.querySelector("summary")!.textContent).toBe("Details for Nĩ wega");
    expect(within(details).getByText("Part of speech")).toBeTruthy();
    expect(within(details).getByText("phrase")).toBeTruthy();
    // One line for the badge and who checked it (design pass item 10): counts, never names.
    expect(within(card).queryByText(/^Checked by/)).toBeNull();
    expect(within(card).getByRole("button", { name: "Verified · 1 Gĩkũyũ speaker: what does this mean?" })).toBeTruthy();
    expect(within(cards[1]!).getByRole("button", { name: "Verified · 2 Kiswahili speakers: what does this mean?" })).toBeTruthy();
    // The term opens the word page (design pass item 11).
    expect(within(card).getByRole("link", { name: "Nĩ wega" }).getAttribute("href")).toBe("/lexicon/ki.ni_wega");
    await act(async () => within(card).getByRole("button", { name: "Play Nĩ wega (synthetic voice)" }).click());
    expect(played).toEqual(["https://audio.example/ni-wega.opus"]);
    // While it plays: the waveform, and the name says so.
    expect(within(card).getByRole("button", { name: "Playing Nĩ wega (synthetic voice)" }).className).toContain("is-playing");
    // No clip: an honest "No audio yet", not a button (design pass item 9).
    expect(within(cards[1]!).queryByRole("button", { name: /Play/ })).toBeNull();
    expect(within(cards[1]!).getByText("No audio yet")).toBeTruthy();
    act(() => within(card).getByRole("button", { name: "Verified · 1 Gĩkũyũ speaker: what does this mean?" }).click());
    const dialog = await screen.findByRole("dialog", { name: "Native-verified" });
    expect(within(dialog).queryByRole("button", { name: "Report a problem" })).toBeNull();
    expect(within(dialog).getByText("Checked by 1 reviewer · Gĩkũyũ speaker")).toBeTruthy();
    expect(screen.getByRole("status").textContent).toBe("2 words for “thank”");
  });

  it("groups All languages by language, with a header and the language's word count", () => {
    render(
      <LexiconResults
        query={{ ...query, q: "" }}
        names={names}
        initial={{ items: [asante, kongoi, entry({ id: "sw.asante_sana", lang: "sw", text: "Asante sana" })], next_cursor: null, total: 3, words_by_lang: { sw: 23, "kln-nandi": 5, ki: 0 } }}
      />,
    );
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(headings).toEqual(["Kiswahili 23 words", "Nandi 5 words"]);
    const sw = screen.getByRole("region", { name: "Kiswahili 23 words" });
    expect(within(sw).getAllByRole("article")).toHaveLength(2);
  });

  it("doesn't group when one language is picked", () => {
    render(<LexiconResults query={{ ...query, lang: "sw" }} names={names} initial={{ items: [asante], next_cursor: null }} />);
    expect(screen.queryByRole("heading", { level: 2 })).toBeNull();
  });

  it("shows one verified example of the word in use", () => {
    const withExample = { ...asante, example: { item_id: "sw.u01.l01.i07", lesson_id: "sw.u01.l01", text: "Asante sana", gloss_en: "Thank you very much" } };
    render(<LexiconResults query={query} names={names} initial={{ items: [withExample], next_cursor: null }} />);
    const example = screen.getByText("Asante sana").closest("p")!;
    expect(example.getAttribute("lang")).toBe("sw");
    expect(example.textContent).toBe("Asante sana · “Thank you very much”");
    expect(within(example).getByText(/Thank you very much/).getAttribute("lang")).toBe("en");
  });

  it("shows the exact count for the query, not just this page", () => {
    render(<LexiconResults query={query} names={names} initial={{ items: [asante, entry({})], next_cursor: "c2", total: 23 }} />);
    expect(screen.getByRole("status").textContent).toBe("23 words for “thank”");
  });

  it("unchecked words say nothing about who checked them", () => {
    render(<LexiconResults query={query} names={names} initial={{ items: [kongoi, entry({ id: "ki.x", trust: "pending_review", checked_by: { count: 1, lang: "ki", lang_name: "Gĩkũyũ" } })], next_cursor: null }} />);
    expect(screen.queryByText(/^Checked by/)).toBeNull();
    expect(screen.getByRole("button", { name: "Verified: what does this mean?" })).toBeTruthy();
    expect(screen.queryByText(/speaker/)).toBeNull();
  });

  it("Load more appends the next page and focuses the first new card", async () => {
    render(<LexiconResults query={query} names={names} initial={{ items: [asante, entry({})], next_cursor: "c2" }} />);
    const more = screen.getByRole("link", { name: "Load more" });
    expect(more.getAttribute("href")).toBe("/lexicon?q=thank&cursor=c2");
    expect(screen.getByRole("status").textContent).toBe("2+ words for “thank”");
    await act(async () => more.click());
    await waitFor(() => expect(screen.getAllByRole("article")).toHaveLength(3));
    expect(fetched).toEqual(["/api/v1/lexicon?limit=24&verified=true&q=thank&cursor=c2"]);
    expect(screen.queryByRole("link", { name: "Load more" })).toBeNull();
    expect(within(screen.getAllByRole("article")[2]!).getByRole("link", { name: "Kongoi" }).getAttribute("lang")).toBe("kln");
  });

  it("says when nothing matches", () => {
    render(<LexiconResults query={{ ...query, q: "zzz" }} names={names} initial={{ items: [], next_cursor: null }} />);
    expect(screen.getByRole("status").textContent).toBe("No words match “zzz”.");
  });

  it("has no axe violations", async () => {
    const { container } = render(<LexiconResults query={query} names={names} initial={{ items: [asante, kongoi], next_cursor: "c2" }} />);
    const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(results.violations.map((v) => v.id)).toEqual([]);
  });
});
