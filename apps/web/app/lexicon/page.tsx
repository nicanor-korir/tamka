import { Banner, Sidebar, TabBar } from "@tamka/ui";
import type { Metadata } from "next";
import Link from "next/link";
import { Logo } from "@/components/Logo";
import { apiGet } from "@/lib/api-server";
import { FALLBACK_LANGUAGES, langColorStyle, type Language } from "@/lib/languages";
import { appNav } from "@/lib/learn/nav";
import { apiPath, pageHref, parseQuery, type LexiconPage, type LexiconQuery } from "@/lib/lexicon/types";
import { LexiconResults } from "./LexiconResults";
import { LexiconSearch } from "./LexiconSearch";
import styles from "./lexicon.module.css";
import { publicMetadata } from "@/lib/seo";

export const metadata: Metadata = publicMetadata(
  "/lexicon",
  "Lexicon",
  "Search Tamka's words and phrases in Kenya's languages, each marked with who checked it.",
);

type SearchParams = Record<string, string | string[] | undefined>;

/**
 * /lexicon (M5-05, design: Lexicon — living dictionary; the Sheng drift panel and "Suggest a word"
 * are v2). Server-rendered from GET /v1/lexicon, so search, chips and paging work without JS
 * (`?q=&lang=&verified=&cursor=`). The client parts: search as you type, audio, Load more in place.
 */
export default async function LexiconPageRoute({ searchParams }: { searchParams: Promise<SearchParams> }) {
  const params = await searchParams;
  const query = parseQuery(params);
  const cursor = typeof params.cursor === "string" ? params.cursor : null;

  const [languagesRes, page] = await Promise.all([
    apiGet<Language[]>("/v1/languages", { revalidate: 3600 }),
    // Audio URLs are signed for 1 h: never cached. The session goes along: "Native recordings
    // only" applies here too (M8-03).
    apiGet<LexiconPage>(`/v1${apiPath(query, cursor)}`, { session: true }),
  ]);
  const languages = languagesRes.ok ? languagesRes.data : FALLBACK_LANGUAGES;
  const nav = appNav("lexicon", 0);
  // Languages with no words yet show as "Soon" (unknown counts: every chip stays a link).
  const words = page.ok ? page.data.words_by_lang : undefined;
  // Dev-only, like /styleguide: production learners only ever see verified words (CLAUDE.md rule 1).
  const dev = process.env.NODE_ENV !== "production";

  return (
    <div className={styles.layout}>
      <header className={styles.sidebar}>
        <Logo size="sm" />
        <Sidebar items={nav.sidebar} label="App" />
      </header>

      <main id="main" className={styles.main}>
        <div className={styles.head}>
          <h1 className={styles.title}>Lexicon</h1>
          <p className={styles.sub}>Every word in the course, with audio, dialect and who checked it.</p>
        </div>

        <LexiconSearch query={query} showVerifiedToggle={dev} />

        <nav aria-label="Languages" className={styles.chips}>
          <LanguageLink query={query} code="" name="All languages" />
          {languages.map((l) =>
            words && words[l.code] === 0 ? (
              <SoonChip key={l.code} code={l.code} name={l.name} colorToken={l.color_token} />
            ) : (
              <LanguageLink key={l.code} query={query} code={l.code} name={l.name} colorToken={l.color_token} />
            ),
          )}
        </nav>

        <Results query={query} page={page} cursor={cursor} languages={languages} />
      </main>

      <div className={styles.tabbar}>
        <TabBar items={nav.tabs} label="Tabs" />
      </div>
    </div>
  );
}

function LanguageLink({ query, code, name, colorToken }: { query: LexiconQuery; code: string; name: string; colorToken?: string }) {
  const active = query.lang === code;
  return (
    <Link
      className="tk-lang"
      style={code ? langColorStyle(code, colorToken) : langColorStyle("", "line-strong")}
      href={pageHref({ ...query, lang: code })}
      aria-current={active ? "page" : undefined}
      scroll={false}
    >
      <i aria-hidden="true" />
      {name}
    </Link>
  );
}

/** Not a link: a disabled one, so it reads as "link, dimmed" among the other chips. */
function SoonChip({ code, name, colorToken }: { code: string; name: string; colorToken?: string }) {
  return (
    <span role="link" aria-disabled="true" className={`tk-lang ${styles.soon}`} style={langColorStyle(code, colorToken)} data-soon>
      <i aria-hidden="true" />
      {name} <small>Soon</small>
    </span>
  );
}

function Results({
  query,
  page,
  cursor,
  languages,
}: {
  query: LexiconQuery;
  page: Awaited<ReturnType<typeof apiGet<LexiconPage>>>;
  cursor: string | null;
  languages: Language[];
}) {
  if (!page.ok) {
    if (page.code === "language_not_found") {
      return <Banner tone="warn">We don&apos;t have that language. Pick one above.</Banner>;
    }
    if (page.code === "invalid_cursor") {
      return (
        <Banner tone="warn">
          That page link has expired. <Link href={pageHref(query)}>Start from the first page</Link>.
        </Banner>
      );
    }
    return <Banner tone="error">The lexicon isn&apos;t answering right now. Try again in a moment.</Banner>;
  }
  const names = Object.fromEntries(languages.map((l) => [l.code, l.name]));
  return <LexiconResults key={`${apiPath(query)}|${cursor ?? ""}`} query={query} initial={page.data} names={names} paged={cursor !== null} />;
}
