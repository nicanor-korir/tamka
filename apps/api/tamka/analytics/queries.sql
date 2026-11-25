-- Tamka product analytics: dashboard queries (M7-03; docs/09 → Product analytics).
--
-- Every query reads `analytics_events` only (pseudonymous: no email, id, IP or free text) over a
-- time window [:since, :until). /admin/usage runs these same queries (tamka.analytics.usage loads
-- this file by the `-- name:` lines), so what the page shows is exactly what is documented here.
--
-- To run one by hand on the server (docs/11 → Observability), replace :since and :until, e.g.
--   docker compose exec db psql -U tamka -d tamka
--   ... WHERE occurred_at >= now() - interval '30 days' AND occurred_at < now() ...
--
-- Definitions:
-- * A lesson is *started* when its first answer of a run reaches the server (`lesson_started`)
--   and *completed* when the run is completed (`lesson_completed`). Completion rate =
--   completed ÷ started. Per day it can pass 100%: a lesson started yesterday and completed today
--   counts on both days. Days are UTC.
-- * Accuracy = accepted answers (correct, or correct but for the diacritics) ÷ answers, from
--   `answer_checked`; lesson and review answers are kept apart (`context`).
-- * Learners = distinct actor keys. Keys rotate every ANALYTICS_KEY_ROTATION_DAYS (30 by
--   default), so a learner active on both sides of a rotation counts twice: an upper bound.

-- name: lesson_completion_by_lang_day
-- Lesson completion rate per language and UTC day: completed ÷ started.
SELECT lang,
       (occurred_at AT TIME ZONE 'UTC')::date AS day,
       count(*) FILTER (WHERE name = 'lesson_started') AS started,
       count(*) FILTER (WHERE name = 'lesson_completed') AS completed,
       round(count(*) FILTER (WHERE name = 'lesson_completed')::numeric
             / nullif(count(*) FILTER (WHERE name = 'lesson_started'), 0), 4) AS completion_rate
FROM analytics_events
WHERE name IN ('lesson_started', 'lesson_completed')
  AND occurred_at >= :since AND occurred_at < :until
GROUP BY lang, day
ORDER BY day, lang;

-- name: lesson_completion_by_lesson
-- Lesson completion rate per lesson (the most started first), with the lesson's title.
SELECT e.lesson_id,
       l.title,
       max(e.lang) AS lang,
       count(*) FILTER (WHERE e.name = 'lesson_started') AS started,
       count(*) FILTER (WHERE e.name = 'lesson_completed') AS completed,
       round(count(*) FILTER (WHERE e.name = 'lesson_completed')::numeric
             / nullif(count(*) FILTER (WHERE e.name = 'lesson_started'), 0), 4) AS completion_rate
FROM analytics_events e
LEFT JOIN lessons l ON l.id = e.lesson_id
WHERE e.name IN ('lesson_started', 'lesson_completed')
  AND e.lesson_id IS NOT NULL
  AND e.occurred_at >= :since AND e.occurred_at < :until
GROUP BY e.lesson_id, l.title
ORDER BY started DESC, completed DESC, e.lesson_id
LIMIT :limit;

-- name: answer_accuracy_by_item_type
-- Answer accuracy per exercise type, lesson and review answers apart.
SELECT item_type,
       context,
       count(*) AS answers,
       count(*) FILTER (WHERE correct) AS correct,
       round(count(*) FILTER (WHERE correct)::numeric / nullif(count(*), 0), 4) AS accuracy
FROM analytics_events
WHERE name = 'answer_checked'
  AND occurred_at >= :since AND occurred_at < :until
GROUP BY item_type, context
ORDER BY item_type, context;

-- name: answer_accuracy_by_lang
-- Answers and accuracy per language (lesson and review answers together).
SELECT lang,
       count(*) AS answers,
       count(*) FILTER (WHERE correct) AS correct,
       count(*) FILTER (WHERE context = 'review') AS review_answers,
       round(count(*) FILTER (WHERE correct)::numeric / nullif(count(*), 0), 4) AS accuracy
FROM analytics_events
WHERE name = 'answer_checked'
  AND occurred_at >= :since AND occurred_at < :until
GROUP BY lang
ORDER BY lang;

-- name: review_completion_by_lang
-- Review sessions completed per language, the cards they reviewed and their most common length.
SELECT lang,
       count(*) AS sessions,
       coalesce(sum(item_count), 0) AS cards_reviewed,
       mode() WITHIN GROUP (ORDER BY duration_bucket) AS typical_length
FROM analytics_events
WHERE name = 'review_completed'
  AND occurred_at >= :since AND occurred_at < :until
GROUP BY lang
ORDER BY lang;

-- name: reports_per_100_lessons_by_lang
-- Learner reports per 100 completed lessons, per language.
SELECT lang,
       count(*) FILTER (WHERE name = 'report_sent') AS reports,
       count(*) FILTER (WHERE name = 'lesson_completed') AS lessons_completed,
       round(100.0 * count(*) FILTER (WHERE name = 'report_sent')
             / nullif(count(*) FILTER (WHERE name = 'lesson_completed'), 0), 2)
         AS reports_per_100_lessons
FROM analytics_events
WHERE name IN ('report_sent', 'lesson_completed')
  AND occurred_at >= :since AND occurred_at < :until
GROUP BY lang
ORDER BY lang;

-- name: learners
-- Distinct learners (actor keys) with any event in the window: an upper bound (see above).
SELECT count(DISTINCT actor_key) AS learners
FROM analytics_events
WHERE occurred_at >= :since AND occurred_at < :until;
