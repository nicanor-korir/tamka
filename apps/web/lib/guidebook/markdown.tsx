/**
 * Renders a unit's `guidebook_md` (content/) as React elements. Only the subset the content guide
 * uses (docs/05-API.md → GET /units/{id}/guidebook): `##`/`###` headings, paragraphs, `-` lists,
 * `|` tables with a header row, `**bold**` and `*italic*`. Everything else is plain text: no raw
 * HTML, no links, nothing is injected. Text is NFC-normalised (CLAUDE.md rule 3).
 */
import type { ReactNode } from "react";

export type Block =
  | { kind: "heading"; level: 2 | 3; text: string }
  | { kind: "paragraph"; text: string }
  | { kind: "list"; items: string[] }
  | { kind: "table"; head: string[]; rows: string[][] };

const cells = (line: string): string[] =>
  line
    .trim()
    .replace(/^\|/, "")
    .replace(/\|$/, "")
    .split("|")
    .map((c) => c.trim());

const isDivider = (line: string): boolean => /^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?$/.test(line.trim());

/** Splits markdown into blocks (blank lines separate paragraphs). */
export function parseBlocks(markdown: string): Block[] {
  const lines = markdown.normalize("NFC").replace(/\r\n?/g, "\n").split("\n");
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i]!.trim();
    if (!line) {
      i++;
      continue;
    }
    const heading = /^(#{2,3})\s+(.*)$/.exec(line);
    if (heading) {
      blocks.push({ kind: "heading", level: heading[1]!.length === 2 ? 2 : 3, text: heading[2]!.trim() });
      i++;
      continue;
    }
    if (line.startsWith("|") && i + 1 < lines.length && isDivider(lines[i + 1]!)) {
      const head = cells(line);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && lines[i]!.trim().startsWith("|")) rows.push(cells(lines[i++]!));
      blocks.push({ kind: "table", head, rows });
      continue;
    }
    if (/^[-*]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^[-*]\s+/.test(lines[i]!.trim())) items.push(lines[i++]!.trim().replace(/^[-*]\s+/, ""));
      blocks.push({ kind: "list", items });
      continue;
    }
    const para: string[] = [];
    while (i < lines.length) {
      const next = lines[i]!.trim();
      if (!next || /^#{2,3}\s/.test(next) || /^[-*]\s+/.test(next) || next.startsWith("|")) break;
      para.push(next);
      i++;
    }
    blocks.push({ kind: "paragraph", text: para.join(" ") });
  }
  return blocks;
}

/**
 * `**bold**` and `*italic*` inside a line; everything else stays text. Italic is for target-language
 * words (docs/07 → Guidebook), so with `lang` it carries that tag (M7-01: screen readers switch voice).
 */
export function renderInline(text: string, lang?: string): ReactNode[] {
  const out: ReactNode[] = [];
  const pattern = /\*\*([^*]+)\*\*|\*([^*\s][^*]*)\*/g;
  let last = 0;
  let n = 0;
  for (let m = pattern.exec(text); m; m = pattern.exec(text)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    out.push(m[1] !== undefined ? <strong key={n++}>{m[1]}</strong> : <em key={n++} lang={lang}>{m[2]}</em>);
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

/**
 * `omitTitle`: the page's h1 already says it, so a leading `##` heading with exactly this text
 * (most guidebooks open with the unit title) isn't repeated. `lang` and `languageName`: italics and
 * the table column headed with the language's name are target-language text and get `lang`.
 */
export function GuidebookMarkdown({
  markdown,
  omitTitle,
  tableClassName,
  lang,
  languageName,
}: {
  markdown: string;
  omitTitle?: string;
  tableClassName?: string;
  lang?: string;
  languageName?: string;
}) {
  const inline = (text: string) => renderInline(text, lang);
  const blocks = parseBlocks(markdown);
  const first = blocks[0];
  if (omitTitle && first?.kind === "heading" && first.text === omitTitle.normalize("NFC")) blocks.shift();
  return (
    <>
      {blocks.map((block, b) => {
        switch (block.kind) {
          case "heading":
            return block.level === 2 ? <h2 key={b}>{inline(block.text)}</h2> : <h3 key={b}>{inline(block.text)}</h3>;
          case "list":
            return (
              <ul key={b}>
                {block.items.map((item, i) => (
                  <li key={i}>{inline(item)}</li>
                ))}
              </ul>
            );
          case "table": {
            const target = languageName ? block.head.findIndex((h) => h === languageName) : -1;
            return (
              <div key={b} className={tableClassName}>
                <table>
                  <thead>
                    <tr>
                      {block.head.map((h, i) => (
                        <th key={i} scope="col">
                          {inline(h)}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {block.rows.map((row, r) => (
                      <tr key={r}>
                        {row.map((c, i) => (
                          <td key={i} lang={i === target ? lang : undefined}>
                            {inline(c)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          }
          default:
            return <p key={b}>{inline(block.text)}</p>;
        }
      })}
    </>
  );
}
