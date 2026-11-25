# README assets

Images shown in the [README](../../README.md). All of them come from the **Demo** workflow ([`.github/workflows/demo.yml`](../../.github/workflows/demo.yml)), which records [`apps/web/e2e/demo.spec.ts`](../../apps/web/e2e/demo.spec.ts) against the CI stack (a production build of the web app, the API, Postgres and SeaweedFS, with the content in `content/` loaded). Nothing here is hand-edited, apart from the crop and the format.

| File | From |
| --- | --- |
| `demo.gif` | The `demo-video` artifact (`demo.gif`, made by [`scripts/demo_encode.sh`](../../scripts/demo_encode.sh): at most 90 s, 800 px, under 8 MB) |
| `screens/*.webp` | The `demo-stills` artifact, converted to WebP (quality 82). `reviewer-desk.webp` is cropped to the task card and the quick guide (the header and the queue column are left out) |

The source run is named in the commit that adds or replaces these files.

To refresh: run Actions → Demo, download both artifacts, then from the repository root:

```sh
python3 - <<'EOF'
from pathlib import Path
from PIL import Image  # pip install pillow
src, out = Path("demo-stills"), Path("docs/assets/screens")
names = {  # still → README name
    "landing-desktop-light": "landing-light", "landing-desktop-dark": "landing-dark",
    "lesson-speak-desktop-light": "lesson-speak", "lesson-almost-desktop-light": "lesson-almost",
    "review-hub-desktop-light": "review-hub", "word-badge-desktop-light": "word-badge",
    "quality-desktop-light": "quality-light", "quality-desktop-dark": "quality-dark",
    "quality-probe-desktop-light": "quality-probe", "reviewer-desk-desktop-light": "reviewer-desk",
    "lesson-phone-light": "lesson-phone-light", "lesson-phone-dark": "lesson-phone-dark",
    "word-phone-dark": "word-phone-dark",
}
for still, name in names.items():
    image = Image.open(src / f"{still}.png").convert("RGB")
    if name == "reviewer-desk":
        image = image.crop((340, 81, image.width, image.height))
    image.save(out / f"{name}.webp", "WEBP", quality=82, method=6)
EOF
```

All language text in these images is verified content from `content/`, except where the image shows the review process itself (the reviewer desk shows a pending AI draft, which is its job) and the learner's deliberate typo in `lesson-almost`. The audio the demo plays is Chromium's fake-microphone test tone, recorded by a setup reviewer as a stand-in for a native recording.
