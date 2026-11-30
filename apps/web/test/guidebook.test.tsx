import { readFileSync } from "node:fs";
import path from "node:path";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { GuidebookMarkdown, parseBlocks } from "@/lib/guidebook/markdown";

afterEach(cleanup);

/** The real guidebooks from content/ (the source of truth), so the renderer covers what ships. */
const guidebook = (file: string): string =>
  (JSON.parse(readFileSync(path.resolve(__dirname, "../../../content", file), "utf8")) as { guidebook_md: string }).guidebook_md;

describe("guidebook markdown", () => {
  it("parses headings, paragraphs, lists and tables", () => {
    const blocks = parseBlocks("## Title\n\nOne\ntwo.\n\n- a\n- b\n\n| X | Y |\n|---|---|\n| 1 | 2 |\n\n### Small");
    expect(blocks).toEqual([
      { kind: "heading", level: 2, text: "Title" },
      { kind: "paragraph", text: "One two." },
      { kind: "list", items: ["a", "b"] },
      { kind: "table", head: ["X", "Y"], rows: [["1", "2"]] },
      { kind: "heading", level: 3, text: "Small" },
    ]);
  });

  it("renders bold and italic, never raw HTML", () => {
    const { container } = render(<GuidebookMarkdown markdown={"Say *Habari?* ha-**BA**-ri <script>x</script>"} />);
    expect(container.querySelector("em")?.textContent).toBe("Habari?");
    expect(container.querySelector("strong")?.textContent).toBe("BA");
    expect(container.querySelector("script")).toBeNull();
    expect(container.textContent).toContain("<script>x</script>");
  });

  it("renders the Kiswahili unit 1 guidebook with its table, without repeating the title", () => {
    const { container } = render(<GuidebookMarkdown markdown={guidebook("sw/unit-01-greetings.json")} omitTitle="Greetings" />);
    expect(screen.queryByRole("heading", { name: "Greetings" })).toBeNull();
    expect(screen.getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Kiswahili", "English"]);
    expect(screen.getByRole("cell", { name: "Kwaheri" })).toBeTruthy();
    expect(container.textContent).not.toMatch(/\*|\|/);
  });

  it("marks italics and the language's table column with lang (M7-01)", () => {
    const { container } = render(<GuidebookMarkdown markdown={guidebook("sw/unit-01-greetings.json")} lang="sw" languageName="Kiswahili" />);
    expect(Array.from(container.querySelectorAll("em")).map((e) => e.getAttribute("lang"))).toEqual(["sw", "sw"]);
    expect(screen.getByRole("cell", { name: "Kwaheri" }).getAttribute("lang")).toBe("sw");
    expect(screen.getByRole("cell", { name: "Goodbye" }).hasAttribute("lang")).toBe(false);
  });

  it("keeps Gĩkũyũ text NFC, tildes intact", () => {
    const { container } = render(<GuidebookMarkdown markdown={guidebook("ki/unit-01-greetings.json").normalize("NFD")} />);
    const text = container.textContent ?? "";
    expect(text).toBe(text.normalize("NFC"));
    expect(text).toContain("Wĩ mwega?");
  });

  it("renders the Nandi list", () => {
    render(<GuidebookMarkdown markdown={guidebook("kln-nandi/unit-01-greetings.json")} />);
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Chamgei!: hello", "Iamunee?: how are you doing?", "Saisere!: bye bye"]);
  });
});
