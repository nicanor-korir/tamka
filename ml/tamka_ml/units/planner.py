"""Plan and write the units of one language (P4): which verified words go where, and the
template items that teach them. Pure functions over the content tree; `write_plan` is the only
writer.

Rules (docs/06 §4 → Unit builder):

- A word is **taught** once any non-generated item (any trust) lists it; it stays in the unit
  that teaches it first. Only verified words that no item teaches yet get new lessons, so
  re-running is idempotent and new verified words add new lessons.
- A topic's new words are split into lessons of 2 to 3 words (`words_per_lesson`); a single word
  waits for the next verified word of its topic.
- Words taught earlier that have a clip but no `listen_type` item get a "Listening practice"
  lesson once `listen_lesson_min` of them wait in a unit.
- Existing unit files only get lessons appended (the text before is kept byte for byte); existing
  items are never changed.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tamka_ml.evals.systems.dictionary import gloss_variants
from tamka_ml.units import templates as tpl
from tamka_ml.units.outline import Config, UnitSlot, lexicon_rows, read_topics, topic_of
from tamka_ml.units.templates import Word

TEMPLATE_SOURCE = "template"
NOTE = (
    "Built from verified words by tamka_ml.units ({version}, run {run_id}). TODO(native "
    "reviewer): check the exercise, and that no two options or pairs could be confused, "
    "before approving."
)
AUTO_VERIFIER = "auto:{version}"  # reviewed_by when --auto-verify-templates (owner decision)


@dataclass
class LessonPlan:
    id: str
    position: int
    title: str
    kind: str  # "new" (introduces words) or "listen" (listening practice)
    words: list[Word]
    items: list[dict[str, Any]] = field(default_factory=list)
    distractors: dict[str, list[str]] = field(default_factory=dict)  # item id → distractor ids

    def as_json(self, est_minutes: int) -> dict[str, Any]:
        return {
            "id": self.id,
            "position": self.position,
            "title": self.title,
            "est_minutes": est_minutes,
            "items": self.items,
        }


@dataclass
class UnitPlan:
    slot: UnitSlot
    path: Path
    exists: bool
    taught: list[Word]  # verified words existing items of this unit teach
    new: list[Word] = field(default_factory=list)  # placed in new lessons by this plan
    waiting: list[Word] = field(default_factory=list)  # assigned, not enough for a lesson yet
    skipped: list[tuple[Word, str]] = field(default_factory=list)
    lessons: list[LessonPlan] = field(default_factory=list)
    listen_waiting: list[Word] = field(default_factory=list)
    pending_assigned: int = 0  # pending words with this topic (used once verified)

    @property
    def words(self) -> list[Word]:
        return [*self.taught, *self.new]

    @property
    def new_items(self) -> int:
        return sum(len(les.items) for les in self.lessons)


@dataclass
class Plan:
    lang: str
    run_id: str
    audio_known: bool
    verified: int
    units: list[UnitPlan]
    unassigned: list[Word]  # verified, untaught, no topic
    no_entry: int  # words (any trust) missing from the topic file
    outside: list[str]  # existing unit ids the outline doesn't know

    @property
    def new_items(self) -> int:
        return sum(u.new_items for u in self.units)


# ───────────── reading the content tree ─────────────


def is_generated(item: dict[str, Any]) -> bool:
    prov = item.get("provenance")
    return isinstance(prov, dict) and prov.get("source") == "gen"


def unit_files(content: Path, lang: str) -> dict[str, tuple[Path, dict[str, Any]]]:
    """unit id → (path, unit), in position order."""
    out: list[tuple[int, str, Path, dict[str, Any]]] = []
    for path in sorted((content / lang).glob("unit-*.json")):
        unit = json.loads(path.read_text(encoding="utf-8"))
        if unit.get("lang") == lang:
            out.append((int(unit["position"]), unit["id"], path, unit))
    return {uid: (path, unit) for _, uid, path, unit in sorted(out)}


def _word(row: dict[str, Any], audio: set[str] | None) -> Word:
    return Word(
        id=row["id"],
        text=row["text"],
        gloss=row["gloss_en"],
        pos=row.get("pos"),
        has_audio=audio is not None and row["id"] in audio,
    )


def _title(words: Sequence[Word], fallback: str) -> str:
    heads = []
    for w in words:
        variants = gloss_variants(w.gloss)
        heads.append(" ".join(variants[0]) if variants else w.gloss)
    title = ", ".join(heads)
    if not title or len(title) > 60:
        return fallback
    return title[0].upper() + title[1:]


TEACHING_TYPES = ("choose_meaning", "choose_target", "listen_type")


def taught_units(files: dict[str, tuple[Path, dict[str, Any]]]) -> dict[str, str]:
    """word id → the first unit (by position) whose non-generated choose_meaning, choose_target
    or listen_type item teaches it. A word that is only a match_pairs pair or a distractor isn't
    taught yet."""
    taught: dict[str, str] = {}
    for uid, (_, unit) in files.items():
        for lesson in unit["lessons"]:
            for item in lesson["items"]:
                if item.get("type") in TEACHING_TYPES and not is_generated(item):
                    for lid in item.get("lexemes", []):
                        taught.setdefault(lid, uid)
    return taught


def group_words(words: Sequence[Word], sizes: Sequence[int]) -> list[list[Word]]:
    """Fill lessons of the given sizes in word order, keeping words that clash (two words glossed
    "boy", homographs) in different lessons when there is room elsewhere."""
    groups: list[list[Word]] = [[] for _ in sizes]
    for w in words:
        open_ = [g for g, size in zip(groups, sizes, strict=True) if len(g) < size]
        fits = [g for g in open_ if not any(tpl.clash(w, x) for x in g)]
        (fits or open_)[0].append(w)
    return groups


def lesson_sizes(n: int, per: int, low: int) -> list[int]:
    """Split n new words into lessons of at most `per` and at least `low` words, as even as
    possible ([] when n < low)."""
    if n < low:
        return []
    k = math.ceil(n / per)
    base, extra = divmod(n, k)
    return [base + 1 if i < extra else base for i in range(k)]


# ───────────── planning ─────────────


def make_plan(
    config: Config,
    content: Path,
    lang: str,
    *,
    audio: set[str] | None,
    units: set[int] | None,
    run_id: str,
    auto_verify: bool = False,
) -> Plan:
    """What `build` would write. `audio`: verified word ids with a servable clip (None: unknown,
    so no listen_type items and no `audio` flags). `units`: unit numbers to fill (None: all)."""
    rows = lexicon_rows(content, lang)
    mapping = read_topics(config, content, lang)
    verified_rows = [r for r in rows if r.get("trust") == "verified"]
    vwords = {r["id"]: _word(r, audio) for r in verified_rows}
    files = unit_files(content, lang)

    taught_in = taught_units(files)
    listened = {
        item["lexemes"][0]
        for _, unit in files.values()
        for lesson in unit["lessons"]
        for item in lesson["items"]
        if item.get("type") == "listen_type" and len(item.get("lexemes", [])) == 1
    }

    slot_ids = {s.unit_id for s in config.slots[lang]}
    outside = [uid for uid in files if uid not in slot_ids]
    tcfg = config.templates()
    per, low = int(tcfg.get("words_per_lesson", 3)), int(tcfg.get("min_words_per_lesson", 2))
    k = int(tcfg.get("options", 4)) - 1
    pairs = tcfg.get("match_pairs") or {}
    p_low, p_high = int(pairs.get("min", 3)), int(pairs.get("max", 5))
    l_low, l_high = int(tcfg.get("listen_lesson_min", 3)), int(tcfg.get("listen_lesson_max", 8))
    version = str(tcfg.get("version", "units-template.v1"))
    all_words = list(vwords.values())

    topic_words: dict[str, list[Word]] = {}
    unassigned: list[Word] = []
    pending_topics: Counter[str] = Counter()
    for row in rows:
        if row.get("trust") == "rejected" or row["id"] in taught_in:
            continue
        topic, _ = topic_of(row, mapping, config)
        if row.get("trust") != "verified":
            if topic:
                pending_topics[topic] += 1
            continue
        if topic is None:
            unassigned.append(vwords[row["id"]])
        else:
            topic_words.setdefault(topic, []).append(vwords[row["id"]])

    plans: list[UnitPlan] = []
    for slot in config.slots[lang]:
        if units is not None and slot.number not in units:
            continue
        found = files.get(slot.unit_id)
        path = found[0] if found else content / lang / slot.filename
        on_disk: dict[str, Any] = found[1] if found else {}
        plan = UnitPlan(
            slot=slot,
            path=path,
            exists=found is not None,
            taught=[w for wid, w in vwords.items() if taught_in.get(wid) == slot.unit_id],
            pending_assigned=pending_topics.get(slot.topic.name, 0),
        )
        candidates: list[Word] = []
        for w in topic_words.get(slot.topic.name, []):
            if pick_any(w, all_words):
                candidates.append(w)
            else:
                plan.skipped.append((w, "no verified word can be a distractor for it yet"))
        sizes = lesson_sizes(len(candidates), per, low)
        placed = sum(sizes)
        plan.new, plan.waiting = candidates[:placed], candidates[placed:]
        next_number = 1 + max(
            (int(les["id"].rsplit(".l", 1)[1]) for les in on_disk.get("lessons", [])),
            default=0,
        )
        next_position = 1 + max(
            (int(les["position"]) for les in on_disk.get("lessons", [])), default=0
        )
        earlier = list(plan.taught)  # match_pairs reviews words taught before the lesson
        elsewhere = [w for wid, w in vwords.items() if wid in taught_in and w not in plan.taught]
        for words in group_words(plan.new, sizes):
            lesson = LessonPlan(
                id=f"{slot.unit_id}.l{next_number:02d}",
                position=next_position,
                title=_title(words, f"{slot.topic.title}: new words"),
                kind="new",
                words=words,
            )
            next_number, next_position = next_number + 1, next_position + 1
            lesson.items = new_word_items(
                lesson,
                unit_words=plan.words,
                review=[list(earlier), elsewhere],
                all_words=all_words,
                k=k,
                pairs=(p_low, p_high),
            )
            earlier.extend(words)
            plan.lessons.append(lesson)

        gaps = [w for w in plan.taught if w.has_audio and w.id not in listened]
        if len(gaps) >= l_low:
            for chunk in [gaps[i : i + l_high] for i in range(0, len(gaps), l_high)]:
                if len(chunk) < l_low:
                    plan.listen_waiting.extend(chunk)
                    continue
                lesson = LessonPlan(
                    id=f"{slot.unit_id}.l{next_number:02d}",
                    position=next_position,
                    title="Listening practice",
                    kind="listen",
                    words=chunk,
                )
                next_number, next_position = next_number + 1, next_position + 1
                lesson.items = listen_items(lesson, unit_words=plan.words, pairs=(p_low, p_high))
                plan.lessons.append(lesson)
        else:
            plan.listen_waiting = gaps
        for lesson in plan.lessons:
            finish_items(lesson, version=version, run_id=run_id, auto_verify=auto_verify)
        plans.append(plan)

    return Plan(
        lang=lang,
        run_id=run_id,
        audio_known=audio is not None,
        verified=len(vwords),
        units=plans,
        unassigned=unassigned,
        no_entry=sum(1 for r in rows if r["id"] not in mapping and r.get("trust") != "rejected"),
        outside=outside,
    )


def pick_any(word: Word, all_words: Sequence[Word]) -> bool:
    """Can any verified word be a distractor for this one?"""
    return bool(tpl.pick_distractors(word, [all_words], seed=word.id, k=1))


def _tiers(
    word: Word, lesson: Sequence[Word], unit: Sequence[Word], all_words: Sequence[Word]
) -> list[list[Word]]:
    same_pos = [w for w in all_words if word.pos and w.pos == word.pos]
    return [list(lesson), list(unit), same_pos, list(all_words)]


def new_word_items(
    lesson: LessonPlan,
    *,
    unit_words: Sequence[Word],
    review: Sequence[Sequence[Word]],
    all_words: Sequence[Word],
    k: int,
    pairs: tuple[int, int],
) -> list[dict[str, Any]]:
    """choose_meaning for each word, then choose_target, then listen_type (words with a clip),
    then one match_pairs of the lesson's words plus words taught before it (`review`: this
    unit's first, then other units'), when 3 fit (docs/07 → Lesson shape)."""
    items: list[dict[str, Any]] = []

    def next_id() -> str:
        return f"{lesson.id}.i{len(items) + 1:02d}"

    for build in (tpl.choose_meaning, tpl.choose_target):
        for w in lesson.words:
            iid = next_id()
            tiers = _tiers(w, lesson.words, unit_words, all_words)
            distractors = tpl.pick_distractors(w, tiers, seed=iid, k=k)
            lesson.distractors[iid] = [d.id for d in distractors]
            items.append(build(iid, w, distractors))
    for w in lesson.words:
        if w.has_audio:
            items.append(tpl.listen_type(next_id(), w))
    iid = next_id()
    words = tpl.pair_words(lesson.words, review, seed=iid, low=pairs[0], high=pairs[1])
    if words:
        items.append(tpl.match_pairs(iid, words))
    return items


def listen_items(
    lesson: LessonPlan, *, unit_words: Sequence[Word], pairs: tuple[int, int]
) -> list[dict[str, Any]]:
    items = [tpl.listen_type(f"{lesson.id}.i{n:02d}", w) for n, w in enumerate(lesson.words, 1)]
    iid = f"{lesson.id}.i{len(items) + 1:02d}"
    words = tpl.pair_words(lesson.words, [unit_words], seed=iid, low=pairs[0], high=pairs[1])
    if words:
        items.append(tpl.match_pairs(iid, words))
    return items


def finish_items(lesson: LessonPlan, *, version: str, run_id: str, auto_verify: bool) -> None:
    """Trust, reviewer note and provenance on each template item of the lesson (in place)."""
    for item in lesson.items:
        distractors = lesson.distractors.get(item["id"])
        if auto_verify:  # owner decision pending: off unless --auto-verify-templates
            item["trust"] = "verified"
            item["reviewed_by"] = [AUTO_VERIFIER.format(version=version)]
            item["reviewed_revision"] = 1
        else:
            item["trust"] = "pending_review"
        item["notes"] = NOTE.format(version=version, run_id=run_id)
        item["provenance"] = {
            "source": TEMPLATE_SOURCE,
            "template": version,
            "lexeme_ids": list(item["lexemes"]),
            **({"distractor_ids": distractors} if distractors is not None else {}),
            "run_id": run_id,
        }


# ───────────── writing ─────────────


def est_minutes(items: Sequence[dict[str, Any]]) -> int:
    return max(2, min(20, round(len(items) / 2)))


def unit_json(slot: UnitSlot, lessons: Sequence[LessonPlan]) -> dict[str, Any]:
    return {
        "id": slot.unit_id,
        "lang": slot.lang,
        "position": slot.number,
        "title": slot.topic.title,
        "subtitle": slot.topic.subtitle,
        "lessons": [les.as_json(est_minutes(les.items)) for les in lessons],
    }


def append_lessons_text(text: str, lessons: Sequence[dict[str, Any]]) -> str:
    """The unit file's text with `lessons` appended to its `lessons` array, leaving every byte
    before them as it was (hand-formatted files stay hand-formatted). Falls back to a 2-space
    re-dump when the file's layout doesn't allow a clean insert."""
    unit = json.loads(text)
    expected = {**unit, "lessons": [*unit["lessons"], *lessons]}
    end = "\n" if text.endswith("\n") else ""
    body = text.rstrip()
    if list(unit)[-1] == "lessons" and body.endswith("}"):
        close = body[:-1].rstrip()
        if close.endswith("]"):
            head = close[:-1].rstrip()
            if head.endswith("}"):
                block = ",\n".join(
                    "\n".join("    " + line for line in json.dumps(les, ensure_ascii=False,
                                                                     indent=2).splitlines())
                    for les in lessons
                )  # fmt: skip
                tail = text[len(head) :]
                candidate = head + ",\n" + block + tail
                if json.loads(candidate) == expected:
                    return candidate
    return json.dumps(expected, ensure_ascii=False, indent=2) + end


def write_plan(plan: Plan) -> list[Path]:
    """Write every unit that has new lessons; returns the paths written."""
    written: list[Path] = []
    for unit in plan.units:
        if not unit.lessons:
            continue
        lessons = [les.as_json(est_minutes(les.items)) for les in unit.lessons]
        if unit.exists:
            text = unit.path.read_text(encoding="utf-8")
            unit.path.write_text(append_lessons_text(text, lessons), encoding="utf-8")
        else:
            unit.path.parent.mkdir(parents=True, exist_ok=True)
            data = unit_json(unit.slot, unit.lessons)
            unit.path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
        written.append(unit.path)
    return written
