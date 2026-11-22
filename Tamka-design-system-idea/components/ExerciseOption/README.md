# ExerciseOption

One answer choice in a multiple-choice, listening or match exercise. A learner taps or presses the number key to **select** it (`jacaranda`, not yet judged), then presses *Check*. After checking, the chosen option shows **correct** or **incorrect**, and when the learner was wrong the right answer also shows correct. States carry an icon and a word, never colour alone.

- Use 2–4 options. Keyboard hints `1`–`4` are always visible on desktop.
- Option text uses `body-l`. Target-language options use the `target` style.
- Classes: `tk-option` + `is-selected | is-correct | is-incorrect`. Put the status in `.tk-state`.
