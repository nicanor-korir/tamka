# PronunciationMeter

Per-syllable feedback from the pronunciation model (CTC-based goodness of pronunciation). It sits beside the large jacaranda record button. Each syllable gets a bar and a word: **Clear** (`leaf`), **Close** (`amber`) or **Try again** (`clay`).

- Score syllables, not the whole word, so learners know exactly what to fix.
- Tapping a syllable plays the native recording of just that part.
- When the model's confidence is low, show nothing rather than a guess, and say "I couldn't hear that clearly".
