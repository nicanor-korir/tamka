# VoiceOrb

The single control for voice conversations with Tamka. One button shows four states, each with its own motion so learners always know whose turn it is:

- **Ready**: a slow breathing scale (3.2s).
- **Listening**: three ripple rings plus a live level meter.
- **Thinking**: three bouncing dots.
- **Speaking**: an equalizer.

- Pair it with a text status line (`tk-orb-label`) and update `aria-label` per state; never rely on motion alone.
- 104px, `jacaranda` fill with a `jacaranda-soft` halo. Only one orb per screen.
- All motion stops under `prefers-reduced-motion`; the label carries the state.
- Classes: `tk-orb` + `is-idle`, with children `.ring`, `.eq > i`, `.dots > span` per state.
