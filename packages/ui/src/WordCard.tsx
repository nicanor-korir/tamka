import type { ReactElement, ReactNode } from "react";
import { SpeakerButton } from "./Button";
import { TrustBadge, type BadgeTrustStatus } from "./TrustBadge";

export function Tag({ children }: { children: ReactNode }): ReactElement {
  return <span className="tk-tag">{children}</span>;
}

export interface WordCardProps {
  /** The lexeme text, NFC. */
  term: string;
  /** BCP 47 tag of the term. */
  lang?: string;
  /** English gloss. */
  gloss: string;
  /** Language, dialect/region and (Sheng) date tags. */
  tags?: string[];
  trust: BadgeTrustStatus;
  /** Optional example sentence (target language). */
  example?: ReactNode;
  onPlay?: () => void;
  /** Replaces the default speaker button (e.g. one with a source label); `null` = no audio. */
  audio?: ReactNode;
  /** Replaces the default static badge (e.g. a badge that opens its explainer). */
  badge?: ReactNode;
  /** Extra lines under the tags (e.g. who checked it, a <details> with the part of speech). */
  details?: ReactNode;
  /** The word's own page: the term becomes a link and the whole card opens it (design pass). */
  href?: string;
}

/** A lexicon entry. */
export function WordCard({ term, lang, gloss, tags = [], trust, example, onPlay, audio, badge, details, href }: WordCardProps): ReactElement {
  return (
    <article className={href ? "tk-word is-linked" : "tk-word"}>
      <header>
        {href ? (
          <a className="term" lang={lang} href={href}>
            {term}
          </a>
        ) : (
          <span className="term" lang={lang}>
            {term}
          </span>
        )}
        {audio === undefined ? <SpeakerButton text={term} onClick={onPlay} /> : audio}
      </header>
      <p className="gloss">{gloss}</p>
      <div className="meta">
        {tags.map((t) => (
          <Tag key={t}>{t}</Tag>
        ))}
        {badge ?? <TrustBadge status={trust} />}
      </div>
      {details}
      {example ? (
        <p className="example" lang={lang}>
          {example}
        </p>
      ) : null}
    </article>
  );
}
