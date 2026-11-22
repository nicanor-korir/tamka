# Banner

An inline, persistent message about the state of the app or a feature: offline, a blocked microphone, something not yet available, a report sent. The tone sets the soft fill and icon colour; text is always `ink`.

- Lead with the state in bold, then what the learner can do.
- `role="status"` for information; `role="alert"` only for errors that block the current task.
- Never use a banner to upsell or nag about streaks.
- Classes: `tk-banner` + `is-info | is-warn | is-error | is-success`.
