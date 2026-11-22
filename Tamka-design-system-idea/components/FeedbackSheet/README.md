# FeedbackSheet

The bottom sheet that slides up (160ms) after *Check*. It says whether the answer was right, gives a short explanation or the correct answer, and holds the *Continue* / *Got it* button. It is announced to screen readers with `role="status"`.

- The headline is in the target language when correct (*Poa sana!*). When wrong, it names the specific fix (*Close — check the tilde*), never just "Wrong".
- The body shows the correct form in bold. Add a speaker button to replay it when audio exists.
- The sheet's button matches its state: `tk-btn-correct` or `tk-btn-incorrect`.
