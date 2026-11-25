# Draft: email to KalenjinAI about Kakara's training-data terms

For the owner to send (owner decision 4, 2026-11-25). Kakara (`KalenjinAI/kakara`, Apache-2.0) has been in product use since P2: male-voice Nandi drafts, reviewer-gated and labelled "Synthetic voice". The next step is to adapt it to the owner's and his wife's voices (decision 1). Its card says it was trained on the ANV Kalenjin data, `Anv-ke/Kalenjin`, under CC BY 4.0.

**Where:** a discussion on https://huggingface.co/KalenjinAI/kakara/discussions (public), or the contact on the KalenjinAI organisation page (private). Prefer the private channel if there is one. Fill in the placeholders.

---

**Subject:** Kakara: training-data terms and fine-tuning on our own voices

Hello KalenjinAI team,

Thank you for Kakara. It is the only openly licensed Kalenjin voice we found, and its male voice already reads our Nandi words well. We use it in Tamka, a language-learning app for Kenyan languages. Every clip is reviewed by a Nandi speaker before learners hear it, and labelled as synthetic, as your card asks.

We have four short questions:

1. The card says Kakara was trained on the ANV Kalenjin dataset (CC BY 4.0). Did the dataset's access or consent terms include any condition beyond CC BY 4.0, such as non-commercial or research-only use, that applies to Kakara or to audio it produces?
2. We plan to adapt Kakara to two consenting speakers (ourselves) with your kikiri-tts recipe, keep the resulting weights private, and never publish them. Is there anything in Kakara's licence or data terms against that?
3. kikiri-tts uses StyleTTS2's helper models (the JDC pitch extractor, the ASR aligner and PL-BERT). Which exact checkpoints did you use for Kakara, and did you replace the English PL-BERT?
4. How would you like Kakara credited in the app? Today we use: "Kakara by KalenjinAI (Apache-2.0), a fine-tune of Kokoro-82M by hexgrad (Apache-2.0), trained on the ANV Kalenjin dataset (CC BY 4.0)".

Thank you for your work on Kalenjin speech.

[OWNER NAME]
Tamka, [CITY], Kenya
[CONTACT EMAIL]

---

Record the answer in docs/06 → Licence register (Kakara row and AfriVoices-KE row), with the date.
