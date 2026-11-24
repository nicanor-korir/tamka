# 08 — Design system and UI spec

The visual source of truth is the **Tamka** design system (tokens, brand book, 13 components) and the 23-artboard screens canvas; links are in the README. Everything needed to build is copied into `design/`:

- `design/tokens.json`: the token definitions (light and dark).
- `design/tamka.css`: compiled CSS variables plus all `tk-*` component classes. Import it once in `apps/web/app/layout.tsx` via `packages/ui`.
- `design/SCREENS.md`: every screen, what's on it, its states and its route.

## Brand in one paragraph

Warm paper surfaces, with one brand hue, **murram** (red earth), used only for the single primary action per screen and the current lesson. **Jacaranda** (purple) means voice and selection: speaker, mic, the voice orb, selected options, AI badges. Feedback colours are **leaf** (correct), **clay** (incorrect) and **amber** (almost / pending / fading), each with a `-soft` fill. Each language has an identity dot (`lang-*`), used only beside the language's name, with one exception: the unit banner (below). Type: **Bricolage Grotesque** for display, **Source Sans 3** for UI (it has full ĩ/ũ coverage), **JetBrains Mono** for numbers. Depth comes from a solid 4px *press edge* under buttons and options that collapses on tap. No gradients, no emoji, no tribal patterns.

## Tokens (summary; full list in `design/tokens.json`)

| Group | Tokens |
| --- | --- |
| Surfaces | `surface`, `surface-raised`, `surface-sunken`, `line`, `line-strong` |
| Text | `ink`, `ink-muted` |
| Brand | `murram`, `murram-deep`, `murram-soft`, `on-murram` |
| Voice / selection | `jacaranda`, `jacaranda-soft`, `focus` |
| Feedback | `leaf`/`-deep`/`-soft`/`on-leaf`, `clay`/`-deep`/`-soft`/`on-clay`, `amber`/`-soft` |
| Languages | `lang-english`, `lang-swahili`, `lang-sheng`, `lang-kikuyu`, `lang-nandi` (identity dots); `lang-*-fill` and `on-lang-fill` (unit banner, design pass 2026-11-23) |
| Type | `display-xl 56/60`, `display-l 40/44`, `heading 28/34`, `title 20/26`, `target 24/34` (target-language text), `body-l 18/28`, `body 16/24`, `label 14/20`, `caption 13/18`, `data 14/20 mono` |
| Space | `space-1` 4 · `space-2` 8 · `space-3` 12 · `space-4` 16 · `space-6` 24 · `space-8` 32 · `space-12` 48 |
| Radius | `radius-sm` 6 · `radius-md` 12 · `radius-lg` 20 · `radius-pill` 999 |
| Shadow | `shadow-press`, `shadow-sheet` |

Themes: `data-theme="light|dark"` on `<html>`. The default follows `prefers-color-scheme`, and the settings toggle overrides it.

## Components (class → React component to build in `packages/ui`)

| CSS class | React component | Notes |
| --- | --- | --- |
| `tk-btn` (+ `-primary`, `-correct`, `-incorrect`, `-ghost`, `-block`) | `<Button variant>` | One primary per screen. Min height 48 |
| `tk-icon-btn` (+ `is-voice`) | `<IconButton>`, `<SpeakerButton>` | `aria-label` required |
| `tk-lang` | `<LanguageChip lang pressed>` | Sets `--c` to the `lang-*` token |
| `tk-option` (+ `is-selected`, `is-correct`, `is-incorrect`) | `<ExerciseOption>` | Keys 1–4; status uses an icon and a word |
| `tk-feedback` (+ `is-correct`, `is-incorrect`; add `is-almost` using amber) | `<FeedbackSheet>` | `role="status"`; slides up in 160 ms. `headingLevel` (default 4) fits the title into the page outline; the lesson player uses 2 |
| `tk-progress`, `tk-stat` | `<ProgressBar>`, `<Stat kind="streak\|xp">` | |
| `tk-node` (+ `is-done`, `is-current`, `is-locked`) | `<PathNode>` | Zig-zag path; only one current. `href` renders done/current nodes as links (no JS needed); `bubble` is the "Lesson 3 · 6 min" note; `offset` sets the zig-zag (`--x`, scaled by `--tk-path-scale`, 0.6 on mobile). A locked node with `onOpen` is a working button (`aria-expanded`) that shows `explanation` ("Finish “X” to unlock this lesson.") in a `role="status"` bubble (`tk-node-explain`); Escape or a tap elsewhere closes it |
| `tk-pron`, `tk-syl` | `<PronunciationMeter>` | v2 (scoring) |
| `tk-trust` (+ `verified`, `review`, `ai`) | `<TrustBadge>` | Tap opens the explainer and Report |
| `tk-word`, `tk-tag` | `<WordCard>`, `<Tag>` | Dialect and date tags |
| `tk-orb` (+ `is-idle`, rings, eq, dots) | `<VoiceOrb state>` | v2 (Talk); has a reduced-motion fallback |
| `tk-switch` | `<Switch>` | A real checkbox with `role="switch"` |
| `tk-tabbar`, `tk-tab` | `<TabBar>` | Mobile only: one global rule in `packages/ui/tamka.css` hides every `.tk-tabbar` from 768 px, where the page's sidebar (`tk-nav`) shows instead; pages only position it (fixed to the bottom). `inline` (`.is-inline`) keeps a specimen visible at any width (styleguide). Raised Talk tab (hidden until v2). Items with `soon` (route not built yet) render as text with a "Soon" label, not links |
| `tk-banner` (+ `is-info\|warn\|error\|success`) | `<Banner>` | Offline, mic blocked, coming soon |
| `tk-nav` | `<Sidebar>` | Desktop navigation. `soon` items as in `<TabBar>` (`.tk-nav .is-soon`) |

**Unit banner (M3-04): the one exception to "language colours are identity dots"** (owner decision 2026-11-22, matching the Learn artboard). The banner background is the language's `lang-*-fill` token and all text and icons on it use `on-lang-fill` (design pass 2026-11-23; before, `lang-*` with `surface-raised` text). No identity dot inside the banner (it would vanish against its own colour). Every `lang-*` token must keep ≥ 4.5:1 against `surface-raised` in light and dark; `packages/ui/test/lang-contrast.test.ts` enforces it, so a token change that breaks the banner fails CI. Current minimum: 6.0:1 (`lang-swahili`, light). The language switcher is a `<details>` disclosure of `tk-lang` links (works without JS); `a.tk-lang[aria-current="page"]` marks the active one.

**Review hub (M4-03), app-level (apps/web/app/review, not in `packages/ui` yet).** The mode control is a pill group of real `<button aria-pressed>` (Mixed / Listening; Speaking is v2 and omitted) that sets the Start review link, which defaults to Mixed without JS. Strength bars reuse `tk-bar`, filled with `leaf` (Strong ≥ 0.85), `amber` (Fading 0.60–0.85) or `clay` (Weak < 0.60) from the API's `strength`; the bar is `aria-hidden` and always sits next to its word label (plus a visually hidden "N% chance you'd recall it"). Due words come in two groups from the API's FSRS `state`: **Fading** (review state; the hero is amber, headline "N words are fading", line "A M-minute review now keeps it/them from slipping away.") and **Still learning** (learning / relearning state; rows labelled Learning / Relearning with a `jacaranda` bar). When only learning words are due the hero is `jacaranda-soft` with headline "Still learning: practise again" and "N words need another go before they stick. It takes about M minutes." (never "fading": they're between short steps right after a lesson); when both are due the headline counts the fading words and the line starts "Plus N words still learning.". Each group is an `<h3>` "Fading (N)" / "Still learning (N)" naming its list, with its own "+ N more fading" / "+ N more still learning". The "Why now?" chart is inline SVG coloured only through classes that use tokens (curve `jacaranda`, forecast dashed, target line `amber`, past reviews `leaf`, due `murram`, axes `line`/`line-strong`); for a learning or relearning card it draws the real curve up to now solid and the API's `forecast` (the curve after one more good answer) dashed, with the due dot on the predicted next review and the caption giving the next interval ("Practise it again and Tamka predicts the next review in about 2 days"), instead of a fading story; it is a `<figure>` whose `<figcaption>` is the text alternative (the SVG's `aria-labelledby`), with the points in a "Chart data" `<details>` table; its fade-in only runs under `prefers-reduced-motion: no-preference`. Nav badges: `NavItem.countLabel` ("3 due") names the link "Review, 3 due" for screen readers in `<Sidebar>` and `<TabBar>`. The badge number is drawn by CSS (`.tk-count-text::before { content: attr(data-count) }`), so the link's visible text is just "Review", which the `aria-label` contains (WCAG 2.5.3 Label in Name; axe `label-content-name-mismatch` counts `aria-hidden` text as visible). Don't name it from content instead: Chromium puts spaces between flex children ("Review , 3 due"). The same rule applies to any control with visible text: its `aria-label`, if any, must contain that text (e.g. "Play slowly, 0.7× speed").

**Progress (M8-02), app-level (apps/web/app/progress).** Charts are HTML and CSS with tokens, no chart library and no client JS. The month calendar is a `<table>` (weekday headers, one cell per day with its state in visually hidden text): no practice `surface-sunken`, practised `leaf-soft` with a 2 px `leaf` border, goal met solid `leaf` with `on-leaf` numbers, today a 3 px `murram` outline; the border, the fill weight and the text say it, not the hue alone. Skill bars reuse `tk-bar` filled with `jacaranda`, always next to their percentage. XP week bars show each day's number above the bar (the bars are `aria-hidden`; each day has a visually hidden "Tuesday (today): 25 XP"); past days are `color-mix(in srgb, var(--murram) 35%, var(--surface-raised))` so they read in both themes (`murram-soft` vanishes on the dark card), today is solid `murram`. The weakest-skill tip is `ink` on `amber-soft` with a `murram` link (4.7:1 light, 5.2:1 dark). Strength labels in the words table follow the review hub (leaf / amber / clay, Learning in jacaranda). Sort controls are header links with `aria-sort` on the active column and an `aria-hidden` arrow.

**Trust loop (M5), app-level in `apps/web/components/trust`.** `<TrustBadge onOpen>` renders the badge as a real `<button aria-haspopup="dialog" aria-expanded>` named "Native-verified: what does this mean?" (a 44 px hit area around the 28 px pill); without `onOpen` it stays plain text. `<TrustInfo>` pairs it with the explainer: a modal bottom sheet (`<Sheet>`: `role="dialog"`, `aria-modal`, portal to `<body>`, the page behind is `inert`, focus trapped, Escape / X / backdrop close, focus returns to the badge) using the shared `TRUST_EXPLAINER` copy, plus "Report a problem" when there's an item id (lesson header, feedback sheet). Lexicon words have no item id, so their explainer says where to report instead. The report sheet (State — report a problem) is the same `<Sheet>`: item text with its `lang` and badge, reasons as radios (selected = jacaranda), details ≤ 500 with a visible counter, Send report (murram) → success `Banner`; 429 shows a friendly limit message. `<FeedbackSheet extra>` holds the badge and "Report a problem" under the action; `<Banner action>` holds a Dismiss button (in-app notes on /learn and /review). `<WordCard audio badge>` take a custom speaker (or `null` for no clip) and an explainable badge; synthetic clips add `AudioSourceLabel`. The reviewer desk (/reviewer) follows the Native reviewer queue artboard without the XP and "Your impact" panels (no API for them yet): the correct option is marked with a check and the word "Correct"; reject reasons are checkbox pills (checked = clay-soft); A / E / R / S are window shortcuts that never fire while typing in a text field, select or textarea.

**Provenance and reviewer desk (owner design review, 2026-11-22).** One mapping says where content came from: `provenanceText(origin, trust)` in `apps/web/lib/trust/provenance.ts`, used by the reviewer task card ("Where it came from" and each word row) and the `<TrustInfo origin>` explainer in lessons, reviews and the lexicon. `person` → "Hand-written course content." (the only origin that may say hand-written); `ai_assisted` → "Starter-kit draft, written with AI assistance." + "Not yet checked by a speaker." / "Checked by a native speaker."; `ai_generated` → "Drafted by AI." + the same check clause; `unknown` or missing → "Source not recorded." Word rows have no trust status in the API, so they get the first sentence only (no check claim). Desk layout: the header row and the three columns share one `.container` (max 1440 px, 16 / 32 px gutters) so their left edges align; "N tasks left" sits next to a small `tk-progress` labelled "3 of 10 reviewed this session" (decided here / decided + left). Queue cards: title = the API's target-language `title` with its `lang`, subtitle = `subtitle_en` · exercise type in plain words (Choose the meaning, Choose the phrase, Type what you hear, Match pairs); kind and language become tags. The proposed-text panes align to the top; the target pane (jacaranda border) holds the speaker and its synthetic label beside the target text. "Your correction (optional)" is a visible group label beside Dialect with a "+ Add a correction" disclosure `<button aria-expanded aria-controls>` (no `<details>`); its fields each have a real `<label>` above a `tk-input` (textareas are `tk-input` with auto height). Lead reviewers (`queue.leads`) see "Lead reviewer: your approval counts as two." above the actions (referenced by Approve's `aria-describedby`); the approvals bar always shows the server's weighted numbers.

M3 additions to `packages/ui/tamka.css` (not in `design/tamka.css`) are grouped at its end under "M3 additions".

**Design pass (owner, 2026-11-23).** Additions at the end of `packages/ui/tamka.css`, under "Design pass":

- **Unit banner fill.** The banner now fills with `lang-*-fill` and puts `on-lang-fill` text on it (tokens in `design/tokens.json` and both CSS files). In light mode the fill equals the identity colour with white text, as before; in dark mode it is a deeper tint of the language colour with light text (`#f4ede2`), instead of the pastel identity colour with dark text, which looked washed out. `packages/ui/test/lang-contrast.test.ts` checks all five languages in both themes (≥ 4.5:1) and that every dark fill is deeper than its identity colour; `e2e/design.spec.ts` measures the rendered Kiswahili and Nandi banners in both themes.
- **Waveform**: the logo's three bars as the audio-playing indicator. Pure CSS on a speaker button: add `.is-playing` to the same `.tk-icon-btn` (focus stays put) and CSS hides the speaker icon and draws the bars with an `::after` (animated; static at the logo's 40/70/100 % under `prefers-reduced-motion`). The app's `<PlayButton url text source>` (`apps/web/components/audio/PlayButton.tsx`) shares one `<audio>` per page (a new clip stops the last), names the button "Playing <text>" while it plays, adds a polite live region ("Playing …"), and without a clip shows `tk-no-audio`, a muted dashed "No audio yet" note (not a control). Used on the landing card, /learn, /lexicon and the word page. The lesson player only toggles the class on its existing buttons (a `playing` state in its audio hook; no new component), which keeps its route under the 150 KB budget; its button names stay "Play …" there.
- **Path.** `<PathNode detail nextOffset>`: `detail` shows under the title (the lesson's key phrase, with its `lang`); `nextOffset` draws a line to the next node (`[data-link]::after`, length and angle from CSS `hypot()`/`atan2()`, rows of a fixed height so the drop is `--tk-node-pitch`). The current lesson's bubble floats above its node. Browsers without `hypot()` simply show no line.
- **Word card link.** `<WordCard href>` makes the term a link whose hit area covers the card (`.tk-word.is-linked`); the play button, badge and Details stay on top and keep working.
- **Coming-soon chip.** `.tk-lang.is-soon`: dashed and muted, as the lexicon's "Soon" chips.

**Profile and settings (M8-03), app-level in `apps/web/app/settings`.** From the Profile & settings artboard: the app shell (sidebar / tab bar, Profile active), a header with an avatar initial on `murram-soft`, the email and "Learning since", reviewer badges (`--ink` on `--leaf-soft`: `--leaf-deep` on it is only 4.3:1 in dark mode), a section list from 1100 px, and one `tk-card` per section with rows split by `line`. Switches are `<Switch>`; choices (daily goal, theme) are a **segmented control**: real radio inputs in a named `role="radiogroup"`, each input laid over its pill (opacity 0, the pill takes the focus ring), the checked pill on `surface-raised` with a `line-strong` ring; 44 px tall. Playback speed is a native range (44 px tall, `accent-color: var(--jacaranda)`) with an `<output>` and `aria-valuetext` ("1.25×"). Danger actions (Delete…, Delete my account) use `--clay` text and border on the quiet button, not `--clay-deep` (4.2:1 on `surface-raised` in dark mode). The delete confirm is an alertdialog (focus on "Keep my account", Escape cancels, typed "delete"). Saves are announced in a polite `role="status"` toast (`surface` text on an `ink` pill) above the tab bar.

**Speak (M7-06), app-level in `apps/web/app/lesson/[id]/SpeakPanel.tsx` + `speak.module.css`.** From the "Lesson — say it" artboard, without the v2 per-word meter: a quiet "Speak" button (mic icon) under the choose_meaning card or the listening controls, on items with a clip, hidden where the browser has no MediaRecorder. It opens a raised card "Say it yourself": the `.tk-orb` at 80 px as the record button (mic when idle, the equaliser bars while recording, a `clay-soft` halo instead of `jacaranda-soft`; named Record / Stop / Record again, the same word under it), "Recording: n of 10 seconds", then "Play your take" and "Play the native clip" (or "Play the clip (synthetic voice)") side by side, the playing one with a jacaranda border. Status in a polite live region; mic problems in a `role=alert` box with a clay border ("Microphone is blocked" + how to allow it + "You can carry on with the lesson without it."). The privacy line with a lock icon closes the card: "Your recording stays on this device. Tamka never uploads or keeps it."

## Motion

| Interaction | Spec |
| --- | --- |
| Button or option press | `translateY(4px)`, press edge removed, 80 ms |
| Feedback sheet | Slide up 100% → 0, 160 ms ease-out |
| Correct answer | One 300 ms scale bounce on the option |
| Wrong match pair | Shake ±6 px, 400 ms |
| Progress bar | Width transition, 200 ms |
| Lesson complete | Badge pop (scale 0.6 → 1.08 → 1), 450 ms |
| Voice orb (v2) | Idle breathe 3.2 s; listening ripples 1.8 s ×3; thinking dots; speaking equaliser |

`prefers-reduced-motion: reduce`, or the in-app setting (/settings → Appearance → Reduce motion, M8-03: `data-motion="reduce"` on `<html>`, set before first paint by the boot script; `apps/web/app/globals.css` stops every animation and transition under it, as it does for the media query), turns all of these off. Text labels always carry the state.

## Copy voice

Warm, short and direct, in sentence case. Celebrate in the target language, then translate ("Poa sana! Very cool"). Never shame ("You missed a day. Pick up where you left off."). No emoji, no "Oops!".

## Accessibility checklist (every screen)

- [ ] Text contrast ≥ 4.5:1 (tokens are pre-checked; don't put `ink-muted` on tints).
- [ ] Every control is a real `<button>`, `<a>` or `<input>` with a label. Icon buttons have an `aria-label`.
- [ ] A focus ring is visible (`--focus`, 3 px, 3 px offset).
- [ ] Feedback is announced (`role="status"` / `aria-live="polite"`).
- [ ] Correct and incorrect are never shown by colour alone.
- [ ] Touch targets ≥ 44 px. Lesson buttons are 56 px on mobile.
- [ ] Target-language text has `lang` attributes (`lang="sw"`, `lang="ki"`, `lang="kln"`).
- [ ] The page works at 360 px wide and at 200% zoom.
