-- Add articles.translation_group so the journal can emit hreflang
-- for translations of one story.
--
-- This script does not run on startup and CI does not run it. Review it,
-- back up the database, then run it yourself against production PostgreSQL.
-- It is idempotent: a second run adds nothing.
--
-- articles.id is INTEGER. translation_group uses the same type and is
-- nullable. Articles that share one non-null value are one translation
-- group. NULL means the article stands alone.
--
-- The table name is the default, articles (TBL_ARTICLES). Change it if
-- this database renamed the table.
--
-- ops_artHttp.py reads columns from information_schema on each request.
-- After this column exists, the db.ftrees.app grid shows translation_group
-- and saves it. A blank cell is stored as NULL. The editor does not
-- mention the column before this migration, so no editor change is
-- required and the editor keeps working if this script has not been run.
-- The journal also keeps working before this script: it emits a
-- self-referencing hreflang until the column exists and a row sets it.
--
-- Run:
--   psql -d ftrees -f scripts/add_article_translation_group.sql

ALTER TABLE articles
    ADD COLUMN IF NOT EXISTS translation_group INTEGER;

CREATE INDEX IF NOT EXISTS idx_article_translation_group
    ON articles (translation_group);
