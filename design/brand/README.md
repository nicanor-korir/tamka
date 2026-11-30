# Tamka brand mark

Source files for the logo, the app icon and the images built from them. The mark already ships in
the app (`apps/web/components/Logo.tsx`); these files are its static copies. How the web app uses
them (favicons, manifest, social cards, SEO): `docs/brand.md`.

| File | What | Use it for |
| --- | --- | --- |
| `mark.svg` | The waveform: three rounded bars rising left to right, murram | Small spaces next to the word "tamka", inline in text |
| `logo.svg` | Mark + "tamka" wordmark (lower case, Bricolage Grotesque 700) | Documents, slides, the README. The text is live, so install the font or export to PNG/PDF first |
| `app-icon.svg` | White mark on a murram rounded tile | Favicons and home-screen icons (`apps/web/app/icon.svg` is the same drawing) |

**The idea.** *Tamka* is Kiswahili for "to pronounce". The bars are a voice getting louder: the app
is voice-first.

## Colours

Light-theme values of the tokens in `design/tokens.json` (static files can't read CSS variables; in
components always use `var(--murram)` etc.).

| Token | Hex | Role |
| --- | --- | --- |
| `murram` | `#b8440f` | The mark, the icon tile, the brand band on social cards |
| `on-murram` | `#ffffff` | The mark on a murram tile |
| `ink` | `#1d1a16` | The wordmark |
| `surface` | `#fbf7f0` | Background of social cards, manifest `background_color`/`theme_color` |
| `jacaranda` | `#6b4fbb` | Accent bars in the social card's wave (voice) |
| `leaf` / `leaf-soft` | `#276b43` / `#ddf1e3` | "Checked by native speakers" pill |

On dark backgrounds use the dark-theme murram (`#f07a3e`) for the mark and `#f4ede2` for the word.
`apps/web/test/seo.test.tsx` fails if `apps/web/lib/brand.ts` drifts from the tokens.

## Clear space and size

- Keep clear space of at least half the mark's height on every side of the mark or logo.
- Smallest sizes: mark 16 px, logo 96 px wide. Below 24 px use `app-icon.svg` (the tile reads
  better than the bare bars).
- Don't recolour the bars individually, rotate, outline, add shadows, or set "Tamka" in capitals in
  the logo (in running text it's "Tamka").
