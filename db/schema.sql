-- Tamka reference schema (Postgres 16). Real migrations: apps/api/alembic.
-- Conventions: uuid PKs, timestamptz, text in NFC, snake_case.

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS citext;
CREATE EXTENSION IF NOT EXISTS unaccent;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS vector;

-- ───────────── Enums ─────────────
CREATE TYPE trust_status   AS ENUM ('verified', 'pending_review', 'rejected', 'ai_generated');
CREATE TYPE exercise_type  AS ENUM ('choose_meaning', 'choose_target', 'listen_type', 'match_pairs', 'speak_compare');
CREATE TYPE verdict        AS ENUM ('correct', 'almost', 'incorrect', 'skipped');
CREATE TYPE audio_source   AS ENUM ('native', 'synthetic');
CREATE TYPE user_role      AS ENUM ('learner', 'reviewer', 'admin');
CREATE TYPE decision_kind  AS ENUM ('approve', 'edit', 'reject', 'skip', 'revoke');
CREATE TYPE task_kind      AS ENUM ('new_content', 'learner_report', 'revision', 'lexeme', 'new_lexeme');

-- ───────────── Identity ─────────────
-- Never deleted (owner, 2026-11-24: "no user is ever permanently deleted"; M8-03, migration 0021):
-- "Delete account" schedules the deletion and the daily job finalises it in place.
CREATE TABLE users (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email         citext,
  -- M8-05: a sign-in phone number in E.164 (+254712345678), or none. An account has an email, a
  -- phone number or both.
  phone         text CONSTRAINT users_phone_e164_check CHECK (phone ~ '^\+[1-9][0-9]{7,14}$'),
  display_name  text,
  timezone      text NOT NULL DEFAULT 'Africa/Nairobi',
  ui_locale     text NOT NULL DEFAULT 'en',
  -- Only what the learner changed (M8-03, tamka.account.settings): strict_tildes,
  -- show_translations, informal_sheng, native_audio_only, playback_rate, theme, reduce_motion,
  -- main_lang. Each course's daily goal and reason live on enrolments (M8-03b).
  settings      jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at    timestamptz NOT NULL DEFAULT now(),
  -- Scheduled for deletion: when they asked, and when the daily job finalises it (+30 days).
  -- Set = deactivated (no session, recordings not served), restorable until the due date.
  deletion_requested_at timestamptz,
  deletion_due_at       timestamptz,
  -- The deletion is final (and, before 0021, a tombstone). Never signs in again. Under the
  -- `retain` final action the email stays; under `anonymise` it is NULL.
  deleted_at    timestamptz,
  CONSTRAINT users_deletion_schedule_check
    CHECK ((deletion_requested_at IS NULL) = (deletion_due_at IS NULL))
);
-- One account per email among those not finally deleted (a retained deleted account keeps its
-- email; the address can still sign up again as a new account).
CREATE UNIQUE INDEX users_email_live ON users (email) WHERE deleted_at IS NULL;
CREATE UNIQUE INDEX users_phone_live ON users (phone) WHERE deleted_at IS NULL;  -- M8-05, the same
CREATE TABLE guests (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  merged_into   uuid REFERENCES users(id),
  timezone      text NOT NULL DEFAULT 'Africa/Nairobi',   -- IANA zone; streak days are local days
  created_at    timestamptz NOT NULL DEFAULT now(),
  settings      jsonb NOT NULL DEFAULT '{}'::jsonb      -- as users.settings; merged on sign-in
);
-- One row per (user, role). 'learner' is implicit for every user; rows exist for reviewer/admin.
CREATE TABLE user_roles (
  user_id   uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role      user_role NOT NULL,
  granted_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, role)
);
CREATE TABLE magic_links (
  token_hash  text PRIMARY KEY,
  email       citext NOT NULL,
  guest_id    uuid REFERENCES guests(id),
  expires_at  timestamptz NOT NULL,
  used_at     timestamptz
);
-- M8-05: sign-in codes sent by text. Only HMACs of the number and the code (key derived from
-- SESSION_SECRET); bound to the session that asked (exactly one of guest_id/user_id); 10 minutes,
-- single use, 5 wrong tries burn it. The API deletes rows older than two days.
CREATE TABLE phone_codes (
  id          uuid PRIMARY KEY,
  phone_hash  text NOT NULL,
  code_hash   text NOT NULL,
  guest_id    uuid REFERENCES guests(id) ON DELETE CASCADE,
  user_id     uuid REFERENCES users(id) ON DELETE CASCADE,
  created_at  timestamptz NOT NULL DEFAULT now(),
  expires_at  timestamptz NOT NULL,
  attempts    smallint NOT NULL DEFAULT 0 CONSTRAINT phone_codes_attempts_check CHECK (attempts >= 0),
  used_at     timestamptz,
  CONSTRAINT phone_codes_learner_check CHECK ((user_id IS NULL) <> (guest_id IS NULL))
);
CREATE INDEX phone_codes_phone_created ON phone_codes (phone_hash, created_at);

-- A learner is either a user or a guest. Progress tables reference "learner_id" with a kind.
-- Simplest approach: store both nullable columns + CHECK exactly one.

-- ───────────── Course content ─────────────
CREATE TABLE languages (
  code        text PRIMARY KEY,        -- 'sw', 'ki', 'kln-nandi', 'sheng', 'en-KE'
  name        text NOT NULL,           -- native display name: 'Kiswahili', 'Gĩkũyũ', 'Nandi'
  status      text NOT NULL DEFAULT 'core',   -- core | beta | coming_soon
  color_token text NOT NULL            -- 'lang-swahili' etc.
);
-- What a reviewer may review. The app only writes rows for users holding the 'reviewer' role.
CREATE TABLE reviewer_languages (
  user_id   uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  lang      text NOT NULL REFERENCES languages(code),
  dialect   text NOT NULL DEFAULT 'standard',   -- e.g. 'standard', 'nandi', 'kipsigis'
  is_lead   boolean NOT NULL DEFAULT false,     -- a lead's approval counts as two for this language
  -- A4 (C-01, migration 0023): the dialect or area they gave when they signed up to review, in
  -- their own words (reviewer_interest.dialect), kept when invited. Not a review key.
  area      text CONSTRAINT reviewer_languages_area_check CHECK (area IS NULL OR char_length(area) <= 80),
  PRIMARY KEY (user_id, lang, dialect)
);
CREATE TABLE units (
  id          text PRIMARY KEY,        -- 'sw.u01'
  lang        text NOT NULL REFERENCES languages(code),
  position    int  NOT NULL,
  title       text NOT NULL,
  subtitle    text,
  guidebook_md text,
  UNIQUE (lang, position)
);
CREATE TABLE lessons (
  id          text PRIMARY KEY,        -- 'sw.u01.l01'
  unit_id     text NOT NULL REFERENCES units(id),
  position    int  NOT NULL,
  title       text NOT NULL,
  est_minutes int  NOT NULL DEFAULT 5,
  UNIQUE (unit_id, position)
);
CREATE TABLE lexemes (
  id            text PRIMARY KEY,      -- 'ki.ni_wega'
  lang          text NOT NULL REFERENCES languages(code),
  text          text NOT NULL,         -- NFC, e.g. 'Nĩ wega'
  text_folded   text NOT NULL,         -- lower + unaccent, for search/grading
  gloss_en      text NOT NULL,
  gloss_sw      text,
  pos           text,                  -- phrase | noun | verb | number | ...
  dialect       text,                  -- required for kln-* ; 'standard' otherwise
  register      text NOT NULL DEFAULT 'neutral',   -- neutral | informal | vulgar
  notes         text,
  first_seen    date,                  -- Sheng: when attested
  last_seen     date,
  trust         trust_status NOT NULL DEFAULT 'pending_review',
  revision      int  NOT NULL DEFAULT 1,      -- bumped when text/gloss content changes
  content_hash  text NOT NULL,                -- sha256 of the authored fields (loader change detection)
  sources       text[] NOT NULL DEFAULT '{}', -- provenance, e.g. {'owner'}, {'seed-kit'}
  reviewed_by   text[] NOT NULL DEFAULT '{}', -- reviewer ids that signed the current revision
  embedding     vector(384),           -- multilingual-e5-small (M8)
  suggested_by  uuid REFERENCES users(id) ON DELETE SET NULL,  -- suggested in the reviewer desk (M7-07)
  provenance    jsonb NOT NULL DEFAULT '{}'::jsonb,  -- P3 AI candidates: {source: 'ai-candidate', model, run_id, topic, confidence, needs_lead?}
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now()
);
-- Immutable snapshot of each lexeme revision (M7-07: keeps reviewer corrections on reload).
CREATE TABLE lexeme_revisions (
  lexeme_id     text REFERENCES lexemes(id) ON DELETE CASCADE,
  revision      int  NOT NULL,
  text          text NOT NULL,
  gloss_en      text NOT NULL,
  gloss_sw      text,
  pos           text,
  dialect       text,
  register      text NOT NULL,
  notes         text,
  content_hash  text NOT NULL,
  created_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (lexeme_id, revision)
);
CREATE INDEX lexemes_trgm ON lexemes USING gin (text_folded gin_trgm_ops);
CREATE INDEX lexemes_gloss_trgm ON lexemes USING gin (lower(gloss_en) gin_trgm_ops);

CREATE TABLE items (
  id            text PRIMARY KEY,      -- 'ki.u01.l01.i03'
  lesson_id     text NOT NULL REFERENCES lessons(id),
  position      int  NOT NULL,
  type          exercise_type NOT NULL,
  prompt        jsonb NOT NULL,        -- type-specific (see docs/07)
  answer        jsonb NOT NULL,        -- {accepted: [...], options?: [...], pairs?: [...]}
  explanation   text,
  notes         text,                  -- author/reviewer notes; never shown to learners
  revision      int  NOT NULL DEFAULT 1,
  content_hash  text NOT NULL,         -- sha256 of type, prompt, answer, explanation, lexemes
  trust         trust_status NOT NULL DEFAULT 'pending_review',
  reviewed_by   text[] NOT NULL DEFAULT '{}',   -- reviewer ids that signed the current revision
  audio_status  text NOT NULL DEFAULT 'not_needed'
                CHECK (audio_status IN ('not_needed', 'missing', 'ready')),  -- set by the audio pipeline (M1-03)
  provenance    jsonb NOT NULL DEFAULT '{}'::jsonb,   -- {source: 'author'|'gen', system_id, prompt_hash, retrieved_ids, scores}
  created_at    timestamptz NOT NULL DEFAULT now(),
  updated_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (lesson_id, position)
);
-- Immutable snapshot of each revision (history; attempts.item_revision points here).
CREATE TABLE item_revisions (
  item_id       text REFERENCES items(id) ON DELETE CASCADE,
  revision      int  NOT NULL,
  type          exercise_type NOT NULL,
  prompt        jsonb NOT NULL,
  answer        jsonb NOT NULL,
  explanation   text,
  lexeme_ids    text[] NOT NULL,
  content_hash  text NOT NULL,
  created_at    timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (item_id, revision)
);
CREATE TABLE item_lexemes (
  item_id    text REFERENCES items(id) ON DELETE CASCADE,
  lexeme_id  text REFERENCES lexemes(id),
  PRIMARY KEY (item_id, lexeme_id)
);
CREATE TABLE audio_assets (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  lexeme_id   text REFERENCES lexemes(id),
  item_id     text REFERENCES items(id),
  source      audio_source NOT NULL,
  storage_key text NOT NULL,
  duration_ms int,
  speaker     text,                    -- native speaker credit (with consent) or model id
  sha256      text NOT NULL,
  -- M7-08: a reviewer's recording in the desk (NULL for TTS and the offline native uploader).
  -- consent_id references voice_consents (FK added below, after that table).
  recorded_by uuid REFERENCES users(id),
  consent_id  uuid,
  -- Owner decision 2026-11-23 (migration 0014_clip_revision): the item revision a reviewer clip
  -- was recorded or last confirmed for. When the item has a newer revision the clip is stale and
  -- isn't served until the recorder or a lead confirms it. NULL (TTS, offline uploader): never stale.
  item_revision int,
  -- P2 (migration 0016_p2_audio): the same pin for a word clip (lexeme revision). NULL: never stale.
  lexeme_revision int,
  -- P2 (owner 2026-11-24): synthetic clips only. pending = a draft, never served; approved = a
  -- reviewer of the language said it sounds right (served when there's no native clip);
  -- rejected = never served; retired = taken out by an owner decision (MMS-TTS). NULL for native.
  listen_status text,
  -- R-11 (migration 0025_studio_clips): a studio take imported on /admin/audio. The sha256 of the
  -- WAV in the zip (importing it again is a no-op) and the studio script line id. NULL otherwise.
  studio_sha256 text,
  studio_line   text,
  created_at  timestamptz NOT NULL DEFAULT now(),
  CHECK (lexeme_id IS NOT NULL OR item_id IS NOT NULL),
  CONSTRAINT audio_assets_studio_check CHECK (
    studio_sha256 IS NULL OR (source = 'native' AND recorded_by IS NOT NULL
      AND lexeme_id IS NOT NULL AND studio_line IS NOT NULL)),
  CONSTRAINT audio_assets_pin_check CHECK (item_revision IS NULL OR item_id IS NOT NULL),
  CONSTRAINT audio_assets_lexeme_pin_check CHECK (lexeme_revision IS NULL OR lexeme_id IS NOT NULL),
  CONSTRAINT audio_assets_listen_status_check CHECK (
    (source = 'native' AND listen_status IS NULL) OR
    (source = 'synthetic' AND listen_status IS NOT NULL
     AND listen_status IN ('pending', 'approved', 'rejected', 'retired')))
);
-- One recording per reviewer and item (and per reviewer and word): recording again replaces it.
CREATE UNIQUE INDEX audio_assets_one_per_recorder_item ON audio_assets (recorded_by, item_id)
  WHERE recorded_by IS NOT NULL;
CREATE UNIQUE INDEX audio_assets_one_per_recorder_lexeme ON audio_assets (recorded_by, lexeme_id)
  WHERE recorded_by IS NOT NULL AND lexeme_id IS NOT NULL;

-- ───────────── Learner progress ─────────────
CREATE TABLE enrolments (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id     uuid REFERENCES users(id),
  guest_id    uuid REFERENCES guests(id),
  lang        text NOT NULL REFERENCES languages(code),
  -- Why they're learning it (M8-03b): only personalises copy.
  goal        text CONSTRAINT enrolments_goal_check
                CHECK (goal IS NULL OR goal IN ('family', 'travel', 'work', 'school', 'culture', 'other')),
  daily_min   int  NOT NULL DEFAULT 10,  -- this course's own daily goal (5, 10, 15 or 20)
  level       text NOT NULL DEFAULT 'new',
  created_at  timestamptz NOT NULL DEFAULT now(),
  CHECK ((user_id IS NULL) <> (guest_id IS NULL))
);
-- One enrolment per (learner, lang). Partial indexes because user_id/guest_id are nullable
-- (a plain UNIQUE treats NULLs as distinct). Same pattern as cards.
CREATE UNIQUE INDEX enrolments_user_lang  ON enrolments (user_id, lang)  WHERE user_id IS NOT NULL;
CREATE UNIQUE INDEX enrolments_guest_lang ON enrolments (guest_id, lang) WHERE guest_id IS NOT NULL;
-- A14 (C-01, migration 0023): each course's daily goal from the learner's local date it took
-- effect, so /progress judges a past day against that day's goal. One row per enrolment and day;
-- enrolments.daily_min stays the current goal. Days before the first row use the first row.
CREATE TABLE enrolment_goals (
  enrolment_id uuid NOT NULL REFERENCES enrolments(id) ON DELETE CASCADE,
  effective_on date NOT NULL,
  daily_min    int  NOT NULL CONSTRAINT enrolment_goals_daily_min_check CHECK (daily_min BETWEEN 1 AND 240),
  created_at   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (enrolment_id, effective_on)
);
CREATE TABLE lesson_completions (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id      uuid REFERENCES users(id),
  guest_id     uuid REFERENCES guests(id),
  lesson_id    text NOT NULL REFERENCES lessons(id),
  xp           int  NOT NULL,
  accuracy     real NOT NULL,
  duration_ms  int  NOT NULL,
  completed_at timestamptz NOT NULL DEFAULT now(),
  CHECK ((user_id IS NULL) <> (guest_id IS NULL))
);
-- A13 (C-01, migration 0023): the progress reads (a learner's completions; a lesson's last one).
CREATE INDEX lesson_completions_user  ON lesson_completions (user_id, lesson_id, completed_at)  WHERE user_id IS NOT NULL;
CREATE INDEX lesson_completions_guest ON lesson_completions (guest_id, lesson_id, completed_at) WHERE guest_id IS NOT NULL;
-- Finished review sessions (M4-02); their minutes count toward streaks like lessons.
CREATE TABLE review_sessions (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id      uuid REFERENCES users(id),
  guest_id     uuid REFERENCES guests(id),
  lang         text NOT NULL REFERENCES languages(code),
  reviewed     int  NOT NULL,
  accuracy     real NOT NULL,
  duration_ms  int  NOT NULL,
  completed_at timestamptz NOT NULL DEFAULT now(),
  CHECK ((user_id IS NULL) <> (guest_id IS NULL))
);
CREATE INDEX review_sessions_user  ON review_sessions (user_id, lang, completed_at)  WHERE user_id IS NOT NULL;
CREATE INDEX review_sessions_guest ON review_sessions (guest_id, lang, completed_at) WHERE guest_id IS NOT NULL;
-- Append-only event log
CREATE TABLE attempts (
  id           bigserial PRIMARY KEY,
  user_id      uuid REFERENCES users(id),
  guest_id     uuid REFERENCES guests(id),
  item_id      text NOT NULL REFERENCES items(id),
  item_revision int NOT NULL,
  context      text NOT NULL,          -- lesson | review
  answer       jsonb NOT NULL,
  verdict      verdict NOT NULL,
  latency_ms   int,
  hints_used   int NOT NULL DEFAULT 0,
  client_ts    timestamptz,
  app_version  text,
  idempotency_key uuid,                -- client-generated per answer; NULL from older clients
  created_at   timestamptz NOT NULL DEFAULT now(),
  CHECK ((user_id IS NULL) <> (guest_id IS NULL))
);
-- A retried POST /attempts with a used key replays the logged attempt (owner, 2026-11-23).
-- Keys are unique per learner, not globally.
CREATE UNIQUE INDEX attempts_user_idempotency_key ON attempts (user_id, idempotency_key)
  WHERE user_id IS NOT NULL AND idempotency_key IS NOT NULL;
CREATE UNIQUE INDEX attempts_guest_idempotency_key ON attempts (guest_id, idempotency_key)
  WHERE guest_id IS NOT NULL AND idempotency_key IS NOT NULL;
-- A13 (C-01, migration 0023): a learner's answers in time order (progress, reviews, lesson runs).
CREATE INDEX attempts_user_time  ON attempts (user_id, created_at)  WHERE user_id IS NOT NULL;
CREATE INDEX attempts_guest_time ON attempts (guest_id, created_at) WHERE guest_id IS NOT NULL;
-- Append-only, except one narrow case: the guest -> user merge (M3-06) runs
-- SET LOCAL tamka.merging = 'on' and may move an attempt from a guest to a user, nothing else.
-- (Account deletion moves nothing since 0021: rows stay on the account.)
CREATE OR REPLACE FUNCTION forbid_mutation() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND TG_TABLE_NAME = 'attempts'
     AND current_setting('tamka.merging', true) = 'on'
     AND OLD.guest_id IS NOT NULL AND OLD.user_id IS NULL
     AND NEW.guest_id IS NULL AND NEW.user_id IS NOT NULL
     AND (to_jsonb(NEW) - 'user_id' - 'guest_id') = (to_jsonb(OLD) - 'user_id' - 'guest_id')
  THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END; $$ LANGUAGE plpgsql;
CREATE TRIGGER attempts_no_update BEFORE UPDATE OR DELETE ON attempts
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
CREATE TRIGGER attempts_no_truncate BEFORE TRUNCATE ON attempts
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();

-- FSRS
CREATE TABLE cards (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id      uuid REFERENCES users(id),
  guest_id     uuid REFERENCES guests(id),
  lexeme_id    text NOT NULL REFERENCES lexemes(id),
  state        jsonb NOT NULL,         -- serialized fsrs.Card
  due          timestamptz NOT NULL,
  stability    real,
  difficulty   real,
  last_review  timestamptz,
  CHECK ((user_id IS NULL) <> (guest_id IS NULL))
);
CREATE UNIQUE INDEX cards_user_lexeme  ON cards (user_id, lexeme_id)  WHERE user_id IS NOT NULL;
CREATE UNIQUE INDEX cards_guest_lexeme ON cards (guest_id, lexeme_id) WHERE guest_id IS NOT NULL;
CREATE INDEX cards_due ON cards (due);
CREATE TABLE review_logs (
  id          bigserial PRIMARY KEY,
  card_id     uuid NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
  attempt_id  bigint REFERENCES attempts(id),
  rating      smallint NOT NULL,       -- 1 Again 2 Hard 3 Good 4 Easy
  elapsed_days real,
  scheduled_days real,
  retrievability_before real,
  reviewed_at timestamptz NOT NULL DEFAULT now()
);
-- A13 (C-01, migration 0023): a card's history; an attempt's log (replays).
CREATE INDEX review_logs_card    ON review_logs (card_id, reviewed_at);
CREATE INDEX review_logs_attempt ON review_logs (attempt_id) WHERE attempt_id IS NOT NULL;

-- ───────────── Trust loop ─────────────
CREATE TABLE review_tasks (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  kind        task_kind NOT NULL,
  item_id     text REFERENCES items(id),
  lexeme_id   text REFERENCES lexemes(id),
  lang        text NOT NULL REFERENCES languages(code),
  priority    int  NOT NULL DEFAULT 0,          -- reports: 10
  status      text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
  created_at  timestamptz NOT NULL DEFAULT now(),
  resolved_at timestamptz
);
-- One open task per item: learner reports attach to it (and raise its priority).
CREATE UNIQUE INDEX review_tasks_one_open_per_item ON review_tasks (item_id)
  WHERE status = 'open' AND item_id IS NOT NULL;
-- Lexeme tasks (kind lexeme | new_lexeme, M7-07): one open task per lexeme too.
CREATE UNIQUE INDEX review_tasks_one_open_per_lexeme ON review_tasks (lexeme_id)
  WHERE status = 'open' AND lexeme_id IS NOT NULL;
CREATE INDEX review_tasks_queue ON review_tasks (lang, status, priority);
CREATE TABLE review_decisions (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  task_id      uuid NOT NULL REFERENCES review_tasks(id),
  reviewer_id  uuid NOT NULL REFERENCES users(id),
  decision     decision_kind NOT NULL,
  dialect      text,
  correction   jsonb,                  -- proposed new prompt/answer when decision='edit'
  reasons      text[] NOT NULL DEFAULT '{}',   -- wrong_word | unnatural | wrong_dialect | spelling | offensive | audio | agreement_grammar (reviewer-only, M8-06)
  item_revision int,
  created_at   timestamptz NOT NULL DEFAULT now(),
  UNIQUE (task_id, reviewer_id)
);
CREATE TABLE reports (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  item_id     text NOT NULL REFERENCES items(id),
  user_id     uuid REFERENCES users(id),
  guest_id    uuid REFERENCES guests(id),
  reason      text NOT NULL,
  details     text,
  task_id     uuid REFERENCES review_tasks(id),
  created_at  timestamptz NOT NULL DEFAULT now(),
  resolved_at timestamptz,            -- set when the linked task is resolved
  resolution  text CHECK (resolution IS NULL OR resolution IN ('kept', 'corrected', 'removed')),
  seen_at     timestamptz             -- the learner saw the in-app note (M5-04)
);
-- People who offered to review a language (owner decision 2026-11-23, docs/09 → Reviewer
-- interest). Personal data: kept until the person is invited or declined (P7: /reviewer/
-- applications or the admin CLI), then deleted.
CREATE TABLE reviewer_interest (
  id           bigserial PRIMARY KEY,
  email        citext NOT NULL,
  lang         text NOT NULL REFERENCES languages(code),
  note         text,                    -- optional: anything else (max 500)
  created_at   timestamptz NOT NULL DEFAULT now(),
  contacted_at timestamptz,             -- set by the admin CLI once someone wrote to them
  proficiency  text CONSTRAINT reviewer_interest_proficiency_check
                 CHECK (proficiency IS NULL OR proficiency IN ('native', 'fluent')),  -- P7; NULL before
  dialect      text CONSTRAINT reviewer_interest_dialect_check
                 CHECK (dialect IS NULL OR char_length(dialect) <= 80),  -- P7: area, city or estate
  can_record   boolean NOT NULL DEFAULT false,                         -- P7: "I can record audio"
  UNIQUE (email, lang)
);

-- P7: append-only audit of reviewer applications and role changes. No email address: user_id is
-- the person (NULL for a declined applicant, who has no account), actor_id who did it (NULL = the
-- admin CLI). Never updated or deleted (trigger below, after forbid_any_mutation()).
CREATE TABLE role_events (
  id         bigserial PRIMARY KEY,
  event      text NOT NULL CONSTRAINT role_events_event_check
               CHECK (event IN ('invited', 'declined', 'granted', 'revoked')),
  role       text NOT NULL CONSTRAINT role_events_role_check
               CHECK (role IN ('reviewer', 'lead', 'admin')),
  lang       text REFERENCES languages(code),   -- NULL for admin
  user_id    uuid REFERENCES users(id),
  actor_id   uuid REFERENCES users(id),
  emailed    boolean NOT NULL DEFAULT false,    -- the invitation or decline email went out
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX role_events_lang ON role_events (lang, created_at);

-- ───────────── Voice (reviewer recordings, M7-08; docs/09 → Voice recording) ─────────────
-- One row per consent given. The current consent is the user's latest row not withdrawn.
-- Never deleted; withdrawing sets withdrawn_at once (and clears credit_name), nothing else.
CREATE TABLE voice_consents (
  id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id         uuid NOT NULL REFERENCES users(id),
  adult           boolean NOT NULL,     -- 18 or over (required)
  training        boolean NOT NULL,     -- learners hear it; training use (required)
  open_dataset    boolean NOT NULL,     -- open dataset, CC BY 4.0, no name (optional)
  credit          boolean NOT NULL,     -- credited by name (optional)
  credit_name     text,
  dialect         text,                 -- never a precise location
  age_range       text CHECK (age_range IS NULL OR age_range IN
                    ('18-24', '25-34', '35-44', '45-54', '55-64', '65+')),
  consent_version text NOT NULL,        -- the wording agreed to, e.g. voice-v1
  created_at      timestamptz NOT NULL DEFAULT now(),
  withdrawn_at    timestamptz,
  CHECK (adult AND training),
  CHECK (credit OR credit_name IS NULL)
);
CREATE INDEX voice_consents_user ON voice_consents (user_id, created_at);
ALTER TABLE audio_assets ADD FOREIGN KEY (consent_id) REFERENCES voice_consents(id);
-- Withdrawing is the one change a consent row allows.
CREATE OR REPLACE FUNCTION voice_consents_guard() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'UPDATE' THEN
    IF OLD.withdrawn_at IS NULL AND NEW.withdrawn_at IS NOT NULL
       AND (NEW.credit_name IS NULL OR NEW.credit_name = OLD.credit_name)
       AND (to_jsonb(NEW) - 'withdrawn_at' - 'credit_name')
         = (to_jsonb(OLD) - 'withdrawn_at' - 'credit_name')
    THEN
      RETURN NEW;
    END IF;
  END IF;
  RAISE EXCEPTION '% is append-only (withdrawing is the only change)', TG_TABLE_NAME;
END; $$ LANGUAGE plpgsql;
CREATE TRIGGER voice_consents_no_change BEFORE UPDATE OR DELETE ON voice_consents
  FOR EACH ROW EXECUTE FUNCTION voice_consents_guard();
CREATE TRIGGER voice_consents_no_truncate BEFORE TRUNCATE ON voice_consents
  FOR EACH STATEMENT EXECUTE FUNCTION voice_consents_guard();

-- Append-only audit log: consent given or withdrawn, recording uploaded or deleted. No audio and
-- no personal data beyond the user id; asset_id/item_id have no FKs (the asset is gone after a
-- deletion).
CREATE TABLE voice_events (
  id         bigserial PRIMARY KEY,
  user_id    uuid NOT NULL REFERENCES users(id),
  kind       text NOT NULL CHECK (kind IN
               ('consent_given', 'consent_withdrawn', 'recording_uploaded', 'recording_deleted',
                'recording_confirmed')),
  asset_id   uuid,
  item_id    text,
  lexeme_id  text,                     -- P2: a word recording
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX voice_events_user ON voice_events (user_id);
-- Append-only, no exceptions (voice_events, role_events, audio_ratings, account_deletions).
CREATE OR REPLACE FUNCTION forbid_any_mutation() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END; $$ LANGUAGE plpgsql;
CREATE TRIGGER voice_events_no_update BEFORE UPDATE OR DELETE ON voice_events
  FOR EACH ROW EXECUTE FUNCTION forbid_any_mutation();
CREATE TRIGGER voice_events_no_truncate BEFORE TRUNCATE ON voice_events
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_any_mutation();
CREATE TRIGGER role_events_no_update BEFORE UPDATE OR DELETE ON role_events
  FOR EACH ROW EXECUTE FUNCTION forbid_any_mutation();
CREATE TRIGGER role_events_no_truncate BEFORE TRUNCATE ON role_events
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_any_mutation();

-- Each step of an account deletion (M8-03). Not personal: a SHA-256 of the account's id (to
-- re-apply the step after restoring a backup), the step, when it falls due, the final action, the
-- recordings deleted with it, when. Rows from before 0021 are immediate deletions ('finalised',
-- final_action NULL). Append-only.
CREATE TABLE account_deletions (
  id                 bigserial PRIMARY KEY,
  subject_sha256     text NOT NULL,
  recordings_deleted int NOT NULL DEFAULT 0,
  created_at         timestamptz NOT NULL DEFAULT now(),
  event              text NOT NULL DEFAULT 'finalised'
                     CONSTRAINT account_deletions_event_check
                     CHECK (event IN ('scheduled', 'restored', 'finalised')),
  due_at             timestamptz,
  final_action       text CONSTRAINT account_deletions_final_action_check
                     CHECK (final_action IS NULL OR final_action IN ('anonymise', 'retain'))
);
CREATE TRIGGER account_deletions_no_update BEFORE UPDATE OR DELETE ON account_deletions
  FOR EACH ROW EXECUTE FUNCTION forbid_any_mutation();
CREATE TRIGGER account_deletions_no_truncate BEFORE TRUNCATE ON account_deletions
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_any_mutation();

-- P2 (owner 2026-11-24): listen checks of synthetic clips, the human audio ratings. Append-only.
-- No FK to audio_assets: a rating outlives its clip (speaker and text keep what was heard).
CREATE TABLE audio_ratings (
  id         bigserial PRIMARY KEY,
  asset_id   uuid NOT NULL,
  user_id    uuid NOT NULL REFERENCES users(id),
  lang       text NOT NULL,
  item_id    text,
  lexeme_id  text,
  revision   int  NOT NULL,            -- of the item or word heard
  text       text NOT NULL,            -- what the clip says (verified content)
  speaker    text,                     -- the voice, e.g. 'Kakara (KalenjinAI), synthetic'
  verdict    text NOT NULL CONSTRAINT audio_ratings_verdict_check
               CHECK (verdict IN ('sounds_right', 'doesnt_sound_right')),
  note       text,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT audio_ratings_target_check CHECK ((item_id IS NULL) <> (lexeme_id IS NULL))
);
CREATE INDEX audio_ratings_lang ON audio_ratings (lang, created_at);
CREATE TRIGGER audio_ratings_no_update BEFORE UPDATE OR DELETE ON audio_ratings
  FOR EACH ROW EXECUTE FUNCTION forbid_any_mutation();
CREATE TRIGGER audio_ratings_no_truncate BEFORE TRUNCATE ON audio_ratings
  FOR EACH STATEMENT EXECUTE FUNCTION forbid_any_mutation();

-- ───────────── Evals ─────────────
CREATE TABLE eval_runs (
  id          text PRIMARY KEY,        -- e.g. '2026-11-30T020000Z-ab12cd3'
  config      jsonb NOT NULL,
  git_sha     text NOT NULL,
  sets_manifest_sha text NOT NULL,
  sets_frozen boolean NOT NULL DEFAULT true,   -- unfrozen runs are never imported
  git_dirty   boolean NOT NULL DEFAULT false,
  hardware    jsonb,
  timings_s   jsonb,
  created_at  timestamptz NOT NULL DEFAULT now()  -- when the run ran (from its JSON)
);
CREATE TABLE eval_results (
  run_id      text REFERENCES eval_runs(id) ON DELETE CASCADE,
  system_id   text NOT NULL,           -- 'nllb-600m-zs', 'llm-fewshot-rag', 'dict-baseline'
  lang_pair   text NOT NULL,           -- 'en-ki', 'sw-kln-nandi'
  split       text NOT NULL DEFAULT 'smoke' CHECK (split IN ('smoke', 'public-heldout', 'clean')),
  task        text NOT NULL,           -- 'translate' | 'gloss'
  metric      text NOT NULL,           -- 'chrf++' | 'exact' | 'human_adequacy'
  status      text NOT NULL DEFAULT 'ok',  -- 'unsupported' = the system can't do the pair: no value, never 0
  value       real,
  n           int  NOT NULL,
  ci_low      real,
  ci_high     real,
  set_name    text,                    -- 'en-ki/smoke'
  ref_in_lexicon real,                 -- share of references the system can look up in its lexicon
  PRIMARY KEY (run_id, system_id, lang_pair, split, task, metric),
  CHECK ((status = 'ok' AND value IS NOT NULL) OR (status = 'unsupported' AND value IS NULL))
);
CREATE TABLE model_routes (
  lang        text NOT NULL,
  task        text NOT NULL,
  system_id   text NOT NULL,
  run_id      text REFERENCES eval_runs(id),
  updated_at  timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (lang, task)
);
-- Generation calibration reports (M8-01, ml/tamka_ml/generate/calibrate.py), imported by
-- `python -m tamka.evals.load … --calibration …`. Immutable per id; /quality reads the newest.
CREATE TABLE generation_calibrations (
  id           text PRIMARY KEY,          -- 'calib-<12 hex>': a hash of the report content
  created_at   timestamptz NOT NULL,      -- when the report was computed (from its JSON)
  min_reviewed int NOT NULL,              -- the report's "measured" bar (default 50)
  n_reviewed   int NOT NULL,              -- reviewed drafts, all languages
  measured     boolean NOT NULL,
  caught_by_auto_checks real,             -- null unless measured
  report       jsonb NOT NULL,            -- the whole report
  imported_at  timestamptz NOT NULL DEFAULT now(),
  CHECK (measured OR caught_by_auto_checks IS NULL)
);
-- P6 word-knowledge probe runs (ml/tamka_ml/evals/probe.py; evals/results/probe-<id>.json),
-- imported with the eval runs. Immutable per id; /quality shows the newest run per language.
CREATE TABLE word_probe_runs (
  id           text PRIMARY KEY,          -- 'probe-<UTC time>-<6 hex>'
  created_at   timestamptz NOT NULL,      -- when the probe ran (from its JSON)
  model        text NOT NULL,             -- e.g. 'claude-haiku-5-5'
  record       jsonb NOT NULL,            -- the whole record: summary, every word's answer and verdict
  imported_at  timestamptz NOT NULL DEFAULT now()
);

-- ───────────── Observability (M7-03, migration 0022; docs/09 → Product analytics) ─────────────
-- First-party product analytics. Pseudonymous: actor_key = HMAC(ANALYTICS_SECRET, window|learner)
-- (tamka.analytics.events), never an id; no email, IP address, user agent or free text (a report's
-- reason code only). The checks keep ids and codes id-shaped. Append-only, except the retention
-- purge (`SET LOCAL tamka.purging = 'on'`, python -m tamka.admin purge-analytics).
CREATE TABLE analytics_events (
  id              bigserial PRIMARY KEY,
  name            text NOT NULL CONSTRAINT analytics_events_name_check
                    CHECK (name IN ('lesson_started', 'lesson_completed', 'answer_checked',
                                    'review_completed', 'report_sent')),
  occurred_at     timestamptz NOT NULL DEFAULT now(),
  actor_key       text NOT NULL CONSTRAINT analytics_events_actor_key_check
                    CHECK (actor_key ~ '^[0-9a-f]{32}$'),
  learner_kind    text NOT NULL CONSTRAINT analytics_events_learner_kind_check
                    CHECK (learner_kind IN ('guest', 'user')),
  client          text NOT NULL DEFAULT 'web' CONSTRAINT analytics_events_client_check
                    CHECK (client IN ('web', 'offline_sync')),
  device          text CONSTRAINT analytics_events_device_check
                    CHECK (device IS NULL OR device IN ('mobile', 'desktop')),
  lang            text,
  unit_id         text,
  lesson_id       text,
  item_id         text,
  item_type       text,
  context         text CONSTRAINT analytics_events_context_check
                    CHECK (context IS NULL OR context IN ('lesson', 'review')),
  verdict         text CONSTRAINT analytics_events_verdict_check
                    CHECK (verdict IS NULL OR verdict IN ('correct', 'almost', 'incorrect', 'skipped')),
  correct         boolean,              -- accepted: correct, or correct but for the diacritics
  duration_bucket text CONSTRAINT analytics_events_duration_bucket_check
                    CHECK (duration_bucket IS NULL OR duration_bucket IN ('0-2s', '2-5s', '5-10s',
                      '10-30s', '30s+', '0-1m', '1-3m', '3-5m', '5-10m', '10-20m', '20m+')),
  item_count      int CONSTRAINT analytics_events_item_count_check
                    CHECK (item_count IS NULL OR item_count BETWEEN 0 AND 1000),
  reason          text,                 -- report_sent: the reason code only, never the details
  CONSTRAINT analytics_events_codes_check CHECK (
    coalesce(lang, '') ~ '^[A-Za-z0-9-]{0,16}$'
    AND coalesce(unit_id, '') ~ '^[A-Za-z0-9._-]{0,64}$'
    AND coalesce(lesson_id, '') ~ '^[A-Za-z0-9._-]{0,64}$'
    AND coalesce(item_id, '') ~ '^[A-Za-z0-9._-]{0,64}$'
    AND coalesce(item_type, '') ~ '^[a-z_]{0,32}$'
    AND coalesce(reason, '') ~ '^[a-z_]{0,40}$')
);
CREATE INDEX analytics_events_name_time ON analytics_events (name, occurred_at);
CREATE INDEX analytics_events_time ON analytics_events (occurred_at);
CREATE FUNCTION analytics_events_guard() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'DELETE' AND current_setting('tamka.purging', true) = 'on' THEN
    RETURN OLD;
  END IF;
  RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END; $$ LANGUAGE plpgsql;
CREATE TRIGGER analytics_events_append_only BEFORE UPDATE OR DELETE ON analytics_events
  FOR EACH ROW EXECUTE FUNCTION analytics_events_guard();
CREATE TRIGGER analytics_events_no_truncate BEFORE TRUNCATE ON analytics_events
  FOR EACH STATEMENT EXECUTE FUNCTION analytics_events_guard();

-- Caught errors (unhandled API exceptions, browser error reports) for /admin/errors. Scrubbed
-- (tamka.core.scrub.scrub_message), grouped by fingerprint, kept 30 days (the same purge).
CREATE TABLE error_events (
  id          bigserial PRIMARY KEY,
  source      text NOT NULL CONSTRAINT error_events_source_check CHECK (source IN ('api', 'web')),
  fingerprint text NOT NULL CONSTRAINT error_events_fingerprint_check
                CHECK (fingerprint ~ '^[0-9a-f]{16}$'),
  kind        text NOT NULL,           -- the exception class, or error / unhandledrejection / render
  message     text NOT NULL,
  route       text,                    -- a template: /v1/lessons/{lesson_id}, /lesson/:id
  status      int,
  release     text,                    -- the git sha (API: TAG; web: the build's release)
  request_id  text,
  created_at  timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT error_events_size_check CHECK (
    char_length(kind) <= 64 AND char_length(message) <= 300
    AND char_length(coalesce(route, '')) <= 200
    AND char_length(coalesce(release, '')) <= 64
    AND char_length(coalesce(request_id, '')) <= 32)
);
CREATE INDEX error_events_time ON error_events (created_at);
CREATE INDEX error_events_fingerprint ON error_events (fingerprint, created_at);

-- ───────────── Operations (C-01, migration 0023; docs/11 → Ops heartbeats) ─────────────
-- One row per finished run of the nightly backup (backup.sh nightly) and the nightly review
-- export (export-reviews.sh heartbeat), written by `python -m tamka.admin heartbeat`; /admin shows
-- the newest per job and turns red after 36 hours without a successful run. No personal data.
CREATE TABLE ops_heartbeats (
  id          bigserial PRIMARY KEY,
  job         text NOT NULL CONSTRAINT ops_heartbeats_job_check CHECK (job IN ('backup', 'export')),
  ok          boolean NOT NULL,
  detail      text CONSTRAINT ops_heartbeats_detail_check CHECK (detail IS NULL OR char_length(detail) <= 200),
  finished_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ops_heartbeats_job_time ON ops_heartbeats (job, finished_at);

-- R-13 (owner decision 14, migration 0026_listening): blind A/B listening tests. Rendered clips
-- only (never a model), stored privately; listeners use invite links (no account; only the
-- token's sha256 is kept; the label is the admin's own note, never a name).
CREATE TABLE listening_tests (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  lang          text NOT NULL REFERENCES languages(code),
  title         text NOT NULL,
  status        text NOT NULL DEFAULT 'open' CONSTRAINT listening_tests_status_check CHECK (status IN ('open', 'closed')),
  bundle_sha256 text NOT NULL UNIQUE,
  created_by    uuid REFERENCES users(id) ON DELETE SET NULL,
  created_at    timestamptz NOT NULL DEFAULT now(),
  closed_at     timestamptz
);
CREATE TABLE listening_clips (
  id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  test_id     uuid NOT NULL REFERENCES listening_tests(id) ON DELETE CASCADE,
  name        text NOT NULL,
  storage_key text NOT NULL,
  sha256      text NOT NULL,
  duration_ms integer NOT NULL,
  UNIQUE (test_id, name)
);
CREATE TABLE listening_pairs (
  id       uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  test_id  uuid NOT NULL REFERENCES listening_tests(id) ON DELETE CASCADE,
  pair_key text NOT NULL,
  position integer NOT NULL,
  text     text NOT NULL,
  system   text NOT NULL,
  clip_a   uuid NOT NULL REFERENCES listening_clips(id) ON DELETE CASCADE,
  clip_b   uuid NOT NULL REFERENCES listening_clips(id) ON DELETE CASCADE,
  real     text NOT NULL CONSTRAINT listening_pairs_real_check CHECK (real IN ('A', 'B')),
  UNIQUE (test_id, pair_key)
);
CREATE TABLE listening_invites (
  id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  test_id       uuid NOT NULL REFERENCES listening_tests(id) ON DELETE CASCADE,
  label         text NOT NULL CONSTRAINT listening_invites_label_check CHECK (char_length(label) <= 40),
  token_sha256  text NOT NULL UNIQUE,
  created_at    timestamptz NOT NULL DEFAULT now(),
  expires_at    timestamptz NOT NULL,
  revoked_at    timestamptz,
  first_seen_at timestamptz
);
CREATE TABLE listening_answers (
  invite_id   uuid NOT NULL REFERENCES listening_invites(id) ON DELETE CASCADE,
  pair_id     uuid NOT NULL REFERENCES listening_pairs(id) ON DELETE CASCADE,
  picked      text NOT NULL CONSTRAINT listening_answers_picked_check CHECK (picked IN ('A', 'B', 'unsure')),
  answered_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (invite_id, pair_id)
);
