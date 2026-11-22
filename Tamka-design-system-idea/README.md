# Tamka — design system

**Tamka** (Swahili: *to pronounce, to utter*) is a voice-first web app for learning Kenya's languages: Kenyan English, Kiswahili, Sheng, Gĩkũyũ and Nandi (Kalenjin). It looks like a game but behaves like a careful teacher. It never presents unchecked AI output as fact, and it treats every language as a language, not as a novelty.

*Tamka is a working name. Change `title` in the index and the cover if you rename it.*

## Principles

1. **Respect the language.** Native-verified content comes first. Diacritics (ĩ, ũ) are never dropped, dialects are labelled, and Sheng entries carry a date because Sheng changes quickly.
2. **Honest AI.** Every sentence the AI generates shows its status: *Native-verified*, *Pending review* or *AI-generated*. Learners can see which they are getting, and recruiters can see the system behind it.
3. **Voice first.** Hearing and saying come before reading and writing. The speaker and mic controls are the most prominent controls after the primary action.
4. **Light on data.** Pages work on a mid-range Android phone over 3G. Audio is cached, motion is short, and images are optional.
5. **Calm play.** Streaks and XP motivate but never shame. There are no guilt notifications and no countdown pressure.

## Voice and content

- Talk like a friendly older cousin: short, warm, direct. Use sentence case everywhere.
- Lead with the learner's action: "Tap what you hear", "Say it out loud".
- Celebrate in the target language, then translate: "Poa sana! *Very cool!*"
- Never mock mistakes. Feedback says what was right, then the fix: "Close. *Wĩ* takes the tilde: *Wĩ mwega?*"
- Don't use emoji in the UI, exclamation runs, or "Oops!".

| Do | Don't |
| --- | --- |
| "Niaje? Let's practise greetings." | "Hey there!!! 🎉 Ready to learn?!" |
| "Pending review: a Nandi speaker will check this." | "AI magic generated this for you!" |
| "You missed a day. Pick up where you left off." | "Your streak is DEAD." |

Sample greetings used across the product: Kiswahili *Habari yako?*, Sheng *Niaje? — Poa.*, Gĩkũyũ *Wĩ mwega?*, Nandi *Chamgei!*

## Visual foundations

**Colour.** Warm paper surfaces (`surface`, `surface-raised`) with one brand hue, `murram` (Kenya's red-earth roads). Use it for the single primary action per screen and for the learner's current lesson. `jacaranda` (Nairobi's purple trees) marks voice and selection: speaker, mic, selected option, AI badge. Feedback states are `leaf` (correct), `clay` (incorrect) and `amber` (close, or pending review). Each pairs with a `-soft` tint for fills, and text on a tint is always `ink` or the state colour itself. Each language has one identity colour (`lang-*`), used only as a small dot beside the language's name, never as a background.

- Text contrast is at least 4.5:1 on its stated surfaces in both themes. Control borders use `line-strong` (3:1).
- Never rely on colour alone. Correct and incorrect always carry an icon and a word.
- Don't use gradients, glassmorphism, left-border accent cards or tribal patterns (beadwork, shields).

**Type.** `display` (Bricolage Grotesque) is for headlines and celebration moments. `sans` (Source Sans 3, chosen for full Latin Extended-A coverage of ĩ ũ) is for everything else. Words in the language being learned use the `target` style, which is larger than surrounding UI text so tone marks stay legible. `mono` (JetBrains Mono) is only for scores and metrics.

**Shape and depth.** Radii are soft (`radius-md` for controls, `radius-lg` for cards), and chips and progress bars are pills. Depth comes from one device: a solid 4px *press edge* under buttons, options and path nodes (`shadow-press`, or `*-deep` under coloured fills). It collapses on press, which makes taps feel physical. There are no blurred drop shadows except `shadow-sheet` under lesson feedback.

**Spacing.** Spacing uses a 4px base: `space-3` between options, `space-4` card padding, `space-6` sheet padding, `space-12` desktop gutters. Touch targets are at least 44px, and lesson controls are 48–56px.

**Motion.** Keep it short (120–200ms) and functional: a press, a sheet sliding up, a progress fill. A correct answer gets a single 300ms bounce. Voice is the one place with continuous motion: the VoiceOrb breathes, ripples, bounces or pulses to show whose turn it is, and chat bubbles slide up 14px as they arrive. A wrong match shakes for 400ms. Respect `prefers-reduced-motion`: every animation stops and text labels carry the state.

## Iconography

Icons are line style, 24px grid, 1.75 stroke, round caps, drawn with `currentColor` (Lucide-compatible). The core set is speaker, mic, check, x, lock, flame (streak), star (XP), book (lexicon), shield-check (verified), sparkle (AI-generated) and clock (pending). Never use emoji as icons.

**Logo.** The wordmark is "tamka" set in `display` at 700, lowercase. The mark is three rounded vertical bars of rising height, like a voice waveform, in `murram`. No logo file has been drawn yet; set the wordmark in type until one is.

## Components

All components are plain CSS classes in `components/bundle.css` (prefix `tk-`) on top of `tokens.css`, so they work in any framework. Fonts load from Google Fonts via the `@import` at the top of `bundle.css`.

| Component | Use |
| --- | --- |
| Button | Primary (`murram`), quiet, ghost, correct, incorrect. One primary per screen. |
| LanguageChip | Choose or show a language: identity dot plus name. |
| ExerciseOption | Answer choices with keyboard hints and selected, correct and incorrect states. |
| FeedbackSheet | Bottom sheet after Check: correct or incorrect, with the fix and Continue. |
| Progress | Lesson progress bar plus streak and XP stats. |
| PathNode | Lesson nodes on the learning path: done, current, locked. |
| PronunciationMeter | Per-syllable pronunciation score from the speech model (GOP). |
| TrustBadge | Native-verified, Pending review or AI-generated status on any content. |
| WordCard | Lexicon entry: term, audio, gloss, dialect tag, date (Sheng). |
| VoiceOrb | Talk with Tamka: ready, listening, thinking and speaking states. |
| Switch | Instant on/off settings; privacy switches default to off. |
| TabBar | Mobile navigation with the raised Talk tab. |
| Banner | Offline, blocked mic, coming soon, report sent. |

## Themes

Light is the default; dark follows `prefers-color-scheme` and a manual toggle (`data-theme="dark"`). Every token has both values. Don't hard-code colours.
