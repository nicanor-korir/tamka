"use client";

import { Button, Icon, cx } from "@tamka/ui";
import { useEffect, useId, useState, type ReactNode } from "react";
import { Sheet } from "@/components/trust/Sheet";
import { ApiError } from "@/lib/api/client";
import { giveVoiceConsent } from "@/lib/voice/api";
import { AGE_RANGES, type AgeRange, type ConsentIn } from "@/lib/trust/types";
import styles from "./voice.module.css";

export interface ConsentDialogProps {
  /** The task's language name, e.g. "Kiswahili" (the title says "Lend your voice to …"). */
  languageName: string;
  /** The reviewer's dialects for this language (the dialect question offers them). */
  dialects: string[];
  onConsented: () => void;
  onClose: () => void;
}

/**
 * One-time voice consent (design: "Donate your voice" artboard; docs/09 → Voice recording). Step 1
 * says what we keep, what for and what you control; step 2 has the two required boxes (18+,
 * training use), which alone enable "Agree", and two optional ones (open dataset, credit), all
 * unticked. Dialect and age range are optional; nothing else about you is asked.
 */
export function ConsentDialog({ languageName, dialects, onConsented, onClose }: ConsentDialogProps) {
  const id = useId();
  const [step, setStep] = useState<"intro" | "consent">("intro");
  const [form, setForm] = useState<ConsentIn>({ adult: false, training: false, open_dataset: false, credit: false });
  const [creditName, setCreditName] = useState("");
  const [dialect, setDialect] = useState("");
  const [age, setAge] = useState<AgeRange | "">("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [moved, setMoved] = useState(false);

  // The Sheet focuses the first control when it opens; after a step change, focus follows.
  useEffect(() => {
    if (!moved) return;
    document.getElementById(step === "consent" ? `${id}-adult` : `${id}-continue`)?.focus();
  }, [step, moved, id]);
  const go = (next: "intro" | "consent") => {
    setMoved(true);
    setStep(next);
  };

  const required = form.adult && form.training;
  const ready = required && (!form.credit || creditName.trim().length > 0);
  const tick = (key: keyof Pick<ConsentIn, "adult" | "training" | "open_dataset" | "credit">) => (checked: boolean) => setForm((f) => ({ ...f, [key]: checked }));

  const submit = async () => {
    if (!ready || busy) return;
    setBusy(true);
    setError(null);
    try {
      await giveVoiceConsent({
        ...form,
        credit_name: form.credit ? creditName.trim() : null,
        dialect: dialect || null,
        age_range: age || null,
      });
      onConsented();
    } catch (e) {
      setError(e instanceof ApiError && e.status < 500 ? e.message : "We couldn't save your consent. Check your connection and try again.");
      setBusy(false);
    }
  };

  return (
    <Sheet labelledBy={`${id}-title`} onClose={onClose}>
      {step === "intro" ? (
        <div className={styles.dialog} data-step="intro">
          <span className={styles.micTile} aria-hidden="true">
            <Icon name="mic" />
          </span>
          <h2 id={`${id}-title`} className={styles.dialogTitle}>
            Lend your voice to {languageName}
          </h2>
          <p className={styles.lede}>
            Speech tech barely understands Kenyan languages yet. Reading lesson items aloud gives learners a real voice instead of a synthetic one, and
            helps fix that, for everyone.
          </p>
          <dl className={styles.facts}>
            <div>
              <dt>What we keep</dt>
              <dd>Your recordings, and the dialect and age range if you give them. Your name only if you ask for credit. Never your location.</dd>
            </div>
            <div>
              <dt>What for</dt>
              <dd>Learners hear your recordings in lessons, and Tamka may use them to train its speech recognition and voices.</dd>
            </div>
            <div>
              <dt>Your control</dt>
              <dd>Listen to or delete any recording, or withdraw and delete them all, any time.</dd>
            </div>
          </dl>
          <div className={styles.dialogActions}>
            <Button id={`${id}-continue`} variant="primary" block data-autofocus onClick={() => go("consent")}>
              Continue
            </Button>
            <Button variant="ghost" block onClick={onClose}>
              Not now
            </Button>
          </div>
        </div>
      ) : (
        <form
          className={styles.dialog}
          data-step="consent"
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
        >
          <h2 id={`${id}-title`} className={styles.dialogTitle}>
            Before you record
          </h2>
          <fieldset className={styles.fieldset}>
            <legend className={styles.legend}>Required</legend>
            <Check id={`${id}-adult`} checked={form.adult} onChange={tick("adult")}>
              I&apos;m 18 or over.
            </Check>
            <Check id={`${id}-training`} checked={form.training} onChange={tick("training")}>
              Learners may hear my recordings, and Tamka may use them to train its speech models.
            </Check>
          </fieldset>
          <fieldset className={styles.fieldset}>
            <legend className={styles.legend}>Optional</legend>
            <Check id={`${id}-open`} checked={form.open_dataset} onChange={tick("open_dataset")}>
              Include my recordings in an open dataset (CC BY 4.0), without my name.
            </Check>
            <Check id={`${id}-credit`} checked={form.credit} onChange={tick("credit")}>
              Credit me by name as a contributor.
            </Check>
            {form.credit ? (
              <div className={styles.field}>
                <label htmlFor={`${id}-credit-name`} className={styles.label}>
                  Name to credit
                </label>
                <input
                  id={`${id}-credit-name`}
                  className="tk-input"
                  maxLength={80}
                  autoComplete="name"
                  value={creditName}
                  onChange={(e) => setCreditName(e.target.value)}
                />
              </div>
            ) : null}
          </fieldset>
          <p className={styles.warning} id={`${id}-recall`}>
            <Icon name="info" />
            <span>
              Withdrawing deletes your recordings from Tamka and keeps them out of future training and dataset releases. Dataset versions that were
              already released can&apos;t be recalled.
            </span>
          </p>
          <div className={styles.formRow}>
            <div className={styles.field}>
              <label htmlFor={`${id}-dialect`} className={styles.label}>
                Your dialect (optional)
              </label>
              <select id={`${id}-dialect`} className={cx("tk-input", styles.select)} value={dialect} onChange={(e) => setDialect(e.target.value)}>
                <option value="">Prefer not to say</option>
                {dialects.map((d) => (
                  <option key={d} value={d}>
                    {d.charAt(0).toUpperCase() + d.slice(1).replace(/[_-]+/g, " ")}
                  </option>
                ))}
              </select>
            </div>
            <div className={styles.field}>
              <label htmlFor={`${id}-age`} className={styles.label}>
                Age range (optional)
              </label>
              <select id={`${id}-age`} className={cx("tk-input", styles.select)} value={age} onChange={(e) => setAge(e.target.value as AgeRange | "")}>
                <option value="">Prefer not to say</option>
                {AGE_RANGES.map((a) => (
                  <option key={a} value={a}>
                    {a}
                  </option>
                ))}
              </select>
            </div>
          </div>
          {error ? (
            <p className={styles.error} role="alert">
              {error}
            </p>
          ) : null}
          {!required ? (
            <p className={styles.muted} id={`${id}-needs`}>
              Tick both required boxes to continue.
            </p>
          ) : null}
          <div className={styles.dialogActions}>
            <Button type="submit" variant="primary" block disabled={!ready || busy} aria-describedby={`${id}-recall${required ? "" : ` ${id}-needs`}`}>
              Agree and continue
            </Button>
            <Button variant="ghost" block onClick={() => go("intro")}>
              Back
            </Button>
          </div>
        </form>
      )}
    </Sheet>
  );
}

function Check({ id, checked, onChange, children }: { id: string; checked: boolean; onChange: (checked: boolean) => void; children: ReactNode }) {
  return (
    <label className={styles.check} htmlFor={id}>
      <input id={id} type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span>{children}</span>
    </label>
  );
}
