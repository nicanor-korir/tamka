"use client";

import { Banner, Button, LanguageChip, Tag, TrustBadge, cx, type LanguageCode } from "@tamka/ui";
import Link from "next/link";
import { useId, useRef, useState, type FormEvent } from "react";
import { ApiError } from "@/lib/api/client";
import { langTag, languageName } from "@/lib/lesson/language";
import { suggestWord } from "@/lib/trust/api";
import { MEANING_MAX, POS_LABEL, POS_VALUES, REGISTERS, WORD_MAX, type Pos, type Register, type SuggestionOut } from "@/lib/trust/types";
import styles from "../reviewer.module.css";

export interface SuggestWordFormProps {
  /** The reviewer's languages and their dialects (GET /reviewer/queue → `languages`). */
  languages: Record<string, string[]>;
  /** Languages where you're a lead (GET /reviewer/queue → `leads`): you may approve your own word. */
  leads?: string[];
  initialLang?: string;
}

type Field = "text" | "gloss_en";
type Errors = Partial<Record<Field, string>>;

const tidy = (s: string): string => s.normalize("NFC").replace(/\s+/g, " ").trim();
const dialectName = (d: string): string => d.charAt(0).toUpperCase() + d.slice(1).replace(/[_-]+/g, " ");
const KNOWN_CHIPS: readonly string[] = ["sw", "ki", "kln-nandi", "sheng", "en-KE"];

/** Client-side checks (the API checks again): word and meaning are required, within limits. */
export function validateSuggestion(text: string, gloss: string): Errors {
  const errors: Errors = {};
  const t = tidy(text);
  const g = tidy(gloss);
  if (!t) errors.text = "Type the word or phrase.";
  else if (t.length > WORD_MAX) errors.text = `Keep it under ${WORD_MAX} characters.`;
  if (!g) errors.gloss_en = "Say what it means in English.";
  else if (g.length > MEANING_MAX) errors.gloss_en = `Keep it under ${MEANING_MAX} characters.`;
  return errors;
}

/**
 * "Suggest a word" (M7-07; design: Suggest a word). Reviewers add a word in one of their
 * languages; it's stored as `pending_review` and goes to the queue for *another* reviewer, or
 * stays in yours if you're a lead for the language (owner decision 2026-11-23).
 * The optional recording on the artboard waits for the voice-donation consent flow (M7-08).
 */
export function SuggestWordForm({ languages, leads = [], initialLang }: SuggestWordFormProps) {
  const id = useId();
  const codes = Object.keys(languages);
  const [lang, setLang] = useState(initialLang && codes.includes(initialLang) ? initialLang : (codes[0] ?? ""));
  const dialects = languages[lang] ?? [];
  const defaultDialect = (forLang: string) => {
    const ds = languages[forLang] ?? [];
    return ds.includes("standard") ? "standard" : (ds[0] ?? "");
  };
  const [text, setText] = useState("");
  const [gloss, setGloss] = useState("");
  const [example, setExample] = useState("");
  const [dialect, setDialect] = useState(() => defaultDialect(lang));
  const [register, setRegister] = useState<Register>("neutral");
  const [pos, setPos] = useState<Pos | "">("");
  const [errors, setErrors] = useState<Errors>({});
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<(SuggestionOut & { text: string; lang: string }) | null>(null);
  const textRef = useRef<HTMLInputElement>(null);
  const glossRef = useRef<HTMLInputElement>(null);
  const doneRef = useRef<HTMLHeadingElement>(null);
  const tag = langTag(lang);
  const name = languageName(lang);

  const pickLang = (code: string) => {
    setLang(code);
    setDialect(defaultDialect(code));
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    const found = validateSuggestion(text, gloss);
    setErrors(found);
    setProblem(null);
    if (found.text || found.gloss_en) {
      (found.text ? textRef : glossRef).current?.focus();
      return;
    }
    setBusy(true);
    try {
      const out = await suggestWord({
        lang,
        text: tidy(text),
        gloss_en: tidy(gloss),
        register,
        ...(dialect ? { dialect } : {}),
        ...(pos ? { pos } : {}),
        ...(tidy(example) ? { example: tidy(example) } : {}),
      });
      setDone({ ...out, text: tidy(text), lang });
      requestAnimationFrame(() => doneRef.current?.focus());
    } catch (err) {
      if (err instanceof ApiError && err.code === "duplicate_lexeme") {
        setErrors({ text: err.message });
        textRef.current?.focus();
      } else {
        setProblem(err instanceof ApiError && err.status < 500 ? err.message : "We couldn't reach Tamka. Check your connection and try again.");
      }
    } finally {
      setBusy(false);
    }
  };

  const again = () => {
    setDone(null);
    setText("");
    setGloss("");
    setExample("");
    setRegister("neutral");
    setPos("");
    setErrors({});
    requestAnimationFrame(() => textRef.current?.focus());
  };

  if (codes.length === 0) {
    return <Banner tone="info">You don&apos;t have a language to review yet, so there&apos;s nowhere to suggest a word.</Banner>;
  }

  return (
    <div className={styles.suggest}>
      <div className={styles.suggestMain}>
        {done ? (
          <section className={styles.task} aria-labelledby={`${id}-done`} data-lexeme-id={done.lexeme_id}>
            <h2 id={`${id}-done`} ref={doneRef} tabIndex={-1} className={styles.taskTitle}>
              Thank you! Your word is waiting for review
            </h2>
            <p role="status">
              <b lang={langTag(done.lang)}>{done.text}</b> was added as <span className={styles.mono}>{done.lexeme_id}</span>.{" "}
              {leads.includes(done.lang)
                ? "It's in your queue: as a lead you can approve it yourself, or leave it for another reviewer."
                : `Another ${languageName(done.lang)} reviewer checks it next.`}{" "}
              Learners won&apos;t see it until it&apos;s verified.
            </p>
            <div className={styles.actions}>
              <Button variant="primary" onClick={again}>
                Suggest another word
              </Button>
              <Link className="tk-btn" href="/reviewer">
                Back to the review queue
              </Link>
            </div>
          </section>
        ) : (
          <form className={cx(styles.task, styles.form)} noValidate onSubmit={(e) => void submit(e)} aria-describedby={problem ? `${id}-problem` : undefined}>
            <div className={styles.fieldset} role="group" aria-labelledby={`${id}-lang-label`}>
              <span id={`${id}-lang-label`} className={styles.label}>
                Language
              </span>
              <div className={styles.reasons}>
                {codes.map((code) =>
                  KNOWN_CHIPS.includes(code) ? (
                    <LanguageChip key={code} lang={code as LanguageCode} name={languageName(code)} pressed={code === lang} onClick={() => pickLang(code)} />
                  ) : (
                    <button key={code} type="button" className="tk-lang" aria-pressed={code === lang} onClick={() => pickLang(code)}>
                      {languageName(code)}
                    </button>
                  ),
                )}
              </div>
            </div>

            <div className={styles.formRow}>
              <div className={styles.field}>
                <label htmlFor={`${id}-text`} className={styles.label}>
                  Word or phrase
                </label>
                <input
                  ref={textRef}
                  id={`${id}-text`}
                  className="tk-input"
                  lang={tag}
                  autoComplete="off"
                  maxLength={WORD_MAX}
                  placeholder="e.g. [new word]"
                  value={text}
                  aria-invalid={errors.text ? true : undefined}
                  aria-describedby={errors.text ? `${id}-text-error` : undefined}
                  onChange={(e) => setText(e.target.value)}
                />
                {errors.text ? (
                  <p id={`${id}-text-error`} className={styles.hint}>
                    {errors.text}
                  </p>
                ) : null}
              </div>
              <div className={styles.field}>
                <label htmlFor={`${id}-gloss`} className={styles.label}>
                  What it means
                </label>
                <input
                  ref={glossRef}
                  id={`${id}-gloss`}
                  className="tk-input"
                  autoComplete="off"
                  maxLength={MEANING_MAX}
                  placeholder="In English"
                  value={gloss}
                  aria-invalid={errors.gloss_en ? true : undefined}
                  aria-describedby={errors.gloss_en ? `${id}-gloss-error` : undefined}
                  onChange={(e) => setGloss(e.target.value)}
                />
                {errors.gloss_en ? (
                  <p id={`${id}-gloss-error`} className={styles.hint}>
                    {errors.gloss_en}
                  </p>
                ) : null}
              </div>
            </div>

            <div className={styles.field}>
              <label htmlFor={`${id}-example`} className={styles.label}>
                Use it in a sentence (optional)
              </label>
              <input
                id={`${id}-example`}
                className="tk-input"
                lang={tag}
                autoComplete="off"
                maxLength={MEANING_MAX}
                placeholder="How you'd actually say it"
                aria-describedby={`${id}-example-help`}
                value={example}
                onChange={(e) => setExample(e.target.value)}
              />
              <p id={`${id}-example-help`} className={styles.muted}>
                Examples help reviewers check the meaning.
              </p>
            </div>

            <div className={styles.formRow}>
              <div className={styles.field}>
                <label htmlFor={`${id}-dialect`} className={styles.label}>
                  Where do people say it?
                </label>
                <select id={`${id}-dialect`} className={cx("tk-input", styles.select)} value={dialect} onChange={(e) => setDialect(e.target.value)}>
                  {(dialects.length > 0 ? dialects : ["standard"]).map((d) => (
                    <option key={d} value={d}>
                      {dialectName(d)} {name}
                    </option>
                  ))}
                </select>
              </div>
              <div className={styles.field}>
                <label htmlFor={`${id}-pos`} className={styles.label}>
                  Kind of word (optional)
                </label>
                <select id={`${id}-pos`} className={cx("tk-input", styles.select)} value={pos} onChange={(e) => setPos(e.target.value as Pos | "")}>
                  <option value="">Not sure</option>
                  {POS_VALUES.map((p) => (
                    <option key={p} value={p}>
                      {POS_LABEL[p]}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <fieldset className={styles.fieldset}>
              <legend className={styles.label}>How polite is it?</legend>
              <div className={styles.reasons}>
                {REGISTERS.map((r) => (
                  <label key={r.value} className={styles.reason}>
                    <input type="radio" name={`${id}-register`} value={r.value} checked={register === r.value} onChange={() => setRegister(r.value)} />
                    <span>{r.label}</span>
                  </label>
                ))}
              </div>
            </fieldset>

            <div aria-live="assertive">
              {problem ? (
                <Banner tone="error">
                  <span id={`${id}-problem`}>{problem}</span>
                </Banner>
              ) : null}
              {errors.text || errors.gloss_en ? <p className="visually-hidden">Check the highlighted fields: {[errors.text, errors.gloss_en].filter(Boolean).join(" ")}</p> : null}
            </div>

            <div className={styles.actions}>
              <Button variant="primary" type="submit" disabled={busy}>
                {busy ? "Sending…" : "Send suggestion"}
              </Button>
              <Link className="tk-btn tk-btn-ghost" href="/reviewer">
                Cancel
              </Link>
            </div>
          </form>
        )}
      </div>

      {/* Not an <aside>: it sits inside <main>, and complementary landmarks must be top-level. */}
      <div className={styles.suggestSide}>
        <h2 className={styles.queueTitle}>Preview</h2>
        <div className={styles.previewCard} data-preview>
          <p className={styles.target} lang={text.trim() ? tag : undefined}>
            {tidy(text) || "[new word]"}
          </p>
          <p className={styles.source}>{tidy(gloss) || "[meaning]"}</p>
          <span className={styles.tags}>
            <Tag>{name}</Tag>
            {dialect && dialect !== "standard" ? <Tag>{dialectName(dialect)}</Tag> : null}
            {register !== "neutral" ? <Tag>{REGISTERS.find((r) => r.value === register)?.label}</Tag> : null}
          </span>
          <TrustBadge status="pending_review" />
        </div>
        <section className={styles.guide} aria-labelledby={`${id}-next`}>
          <h2 id={`${id}-next`} className={styles.guideTitle}>
            What happens next
          </h2>
          <ol className={styles.nextList}>
            <li>Two {name} reviewers check it. A lead reviewer&apos;s approval counts as two.</li>
            <li>
              {leads.includes(lang)
                ? `You're a ${name} lead, so you can approve your own word; your approval verifies it.`
                : "You can't approve your own word: it goes to someone else's queue."}
            </li>
            <li>Once it&apos;s verified, it joins the lexicon. Until then, learners never see it.</li>
          </ol>
        </section>
      </div>
    </div>
  );
}
