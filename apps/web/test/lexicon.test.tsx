import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LexiconResults } from "@/app/lexicon/LexiconResults";
import { LexiconSearch, SEARCH_DEBOUNCE_MS } from "@/app/lexicon/LexiconSearch";
import { apiPath, pageHref, parseQuery, type LexiconEntry, type LexiconQuery } from "@/lib/lexicon/types";

const router = { push: vi.fn(), replace: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

/** Entries from content/lexicon (verified). */
const entry = (over: Partial<LexiconEntry>): LexiconEntry => ({
  id: "ki.ni_wega",
  lang: "ki",
  text: "Nĩ wega",
  gloss_en: "thank you",
  dialect: "standard",
  register: "neutral",
  trust: "verified",
  tags: ["standard", "neutral", "phrase"],
  ...over,
});
const asante = entry({ id: "sw.asante", lang: "sw", text: "Asante", tags: ["standard", "neutral", "interjection"] });
const kongoi = entry({ id: "kln-nandi.kongoi", lang: "kln-nandi", text: "Kongoi", tags: ["nandi", "neutral", "interjection"] });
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

  it("the switch applies at once", () => {
    render(<LexiconSearch query={{ q: "", lang: "", verified: true }} />);
    fireEvent.click(screen.getByRole("switch"));
    expect(router.replace).toHaveBeenCalledWith("/lexicon?verified=false", { scroll: false });
  });
});

describe("LexiconResults", () => {
  it("word cards: term with lang, audio with the synthetic label, gloss, tags and an explainable badge", () => {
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
    expect(within(card).getByText("Nĩ wega").getAttribute("lang")).toBe("ki");
    expect(within(card).getByText("thank you")).toBeTruthy();
    expect(within(card).getAllByText(/Gĩkũyũ|standard|neutral|phrase/).map((t) => t.textContent)).toEqual(["Gĩkũyũ", "standard", "neutral", "phrase"]);
    expect(within(card).getByText("Synthetic voice")).toBeTruthy();
    act(() => within(card).getByRole("button", { name: "Play Nĩ wega (synthetic voice)" }).click());
    expect(played).toEqual(["https://audio.example/ni-wega.opus"]);
    // No clip, no speaker.
    expect(within(cards[1]!).queryByRole("button", { name: /Play/ })).toBeNull();
    act(() => within(card).getByRole("button", { name: "Native-verified: what does this mean?" }).click());
    const dialog = screen.getByRole("dialog", { name: "Native-verified" });
    expect(within(dialog).queryByRole("button", { name: "Report a problem" })).toBeNull();
    expect(screen.getByRole("status").textContent).toBe("2 words for “thank”");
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
    expect(within(screen.getAllByRole("article")[2]!).getByText("Kongoi").getAttribute("lang")).toBe("kln");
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
