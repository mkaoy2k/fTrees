-- Replace retired ngrok hosts in articles with the Cloudflare Tunnel hostnames.
--
-- This script does not run on startup and CI does not run it. Review it,
-- back up the database, then run it yourself against production PostgreSQL.
-- It is idempotent: a second run changes no row text.
--
-- Mapping (verified against the application and family_template.db):
--   bold-squirrel-vertically.ngrok-free.app
--     FamilyTreesOps journal. /feedback on that host is the ops_svr route,
--     now https://owon.ftrees.app/feedback.
--   bold-squirrel-vertical.ngrok-free.app
--     Typo of the same journal host (JP content, PL content).
--     The JP article also translated the path to /フィードバック.
--   bold-squirrel-verticalement.ngrok-free.app
--     French translation of the same journal host (FR content only).
--   crappie-on-kingfish.ngrok-free.app
--     FamilyTrees portal (FT_SVR, the journal motto button), now
--     https://www.ftrees.app. family_template.db does not store this host.
--     The statement below still rewrites it if a row does.
--
-- family_template.db image_url values are GitHub image links, not ngrok.
-- This script rewrites content and src_url only, as those are the columns
-- that stored the journal links.
--
-- articles.updated_at is maintained by BEFORE UPDATE trigger
-- update_article_timestamp (see db_schema._timestamp_trigger). Leaving that
-- trigger enabled would stamp these rows as edited now and move them in
-- the journal window. The trigger is disabled for this transaction and
-- enabled again before commit. Table name is the default, articles
-- (TBL_ARTICLES). Change it if this database renamed the table.
--
-- Preview, then run the transaction:
--   SELECT id, l10n,
--          content LIKE '%ngrok%' AS content_has_ngrok,
--          src_url LIKE '%ngrok%' AS src_has_ngrok
--   FROM articles
--   WHERE content LIKE '%ngrok%' OR src_url LIKE '%ngrok%';

BEGIN;

ALTER TABLE articles DISABLE TRIGGER update_article_timestamp;

-- Japanese content translated the path as well as shortening the host.
-- Do this before the host-only replace so the link stays /feedback.
UPDATE articles
SET content = REPLACE(
        REPLACE(
            content,
            'https://bold-squirrel-vertical.ngrok-free.app/フィードバック',
            'https://owon.ftrees.app/feedback'
        ),
        'http://bold-squirrel-vertical.ngrok-free.app/フィードバック',
        'https://owon.ftrees.app/feedback'
    )
WHERE content LIKE '%bold-squirrel-vertical.ngrok-free.app/フィードバック%';

-- Journal host, including http if a row stored that scheme.
UPDATE articles
SET
    content = REPLACE(
        REPLACE(
            content,
            'https://bold-squirrel-vertically.ngrok-free.app',
            'https://owon.ftrees.app'
        ),
        'http://bold-squirrel-vertically.ngrok-free.app',
        'https://owon.ftrees.app'
    ),
    src_url = REPLACE(
        REPLACE(
            src_url,
            'https://bold-squirrel-vertically.ngrok-free.app',
            'https://owon.ftrees.app'
        ),
        'http://bold-squirrel-vertically.ngrok-free.app',
        'https://owon.ftrees.app'
    )
WHERE content LIKE '%bold-squirrel-vertically.ngrok-free.app%'
   OR src_url LIKE '%bold-squirrel-vertically.ngrok-free.app%';

-- French typo host (content only in the sample; src_url used the real host).
UPDATE articles
SET
    content = REPLACE(
        REPLACE(
            content,
            'https://bold-squirrel-verticalement.ngrok-free.app',
            'https://owon.ftrees.app'
        ),
        'http://bold-squirrel-verticalement.ngrok-free.app',
        'https://owon.ftrees.app'
    ),
    src_url = REPLACE(
        REPLACE(
            src_url,
            'https://bold-squirrel-verticalement.ngrok-free.app',
            'https://owon.ftrees.app'
        ),
        'http://bold-squirrel-verticalement.ngrok-free.app',
        'https://owon.ftrees.app'
    )
WHERE content LIKE '%bold-squirrel-verticalement.ngrok-free.app%'
   OR src_url LIKE '%bold-squirrel-verticalement.ngrok-free.app%';

-- Shortened host (JP src_url already uses the full host; PL content uses this).
UPDATE articles
SET
    content = REPLACE(
        REPLACE(
            content,
            'https://bold-squirrel-vertical.ngrok-free.app',
            'https://owon.ftrees.app'
        ),
        'http://bold-squirrel-vertical.ngrok-free.app',
        'https://owon.ftrees.app'
    ),
    src_url = REPLACE(
        REPLACE(
            src_url,
            'https://bold-squirrel-vertical.ngrok-free.app',
            'https://owon.ftrees.app'
        ),
        'http://bold-squirrel-vertical.ngrok-free.app',
        'https://owon.ftrees.app'
    )
WHERE content LIKE '%bold-squirrel-vertical.ngrok-free.app%'
   OR src_url LIKE '%bold-squirrel-vertical.ngrok-free.app%';

-- Portal host, if an article stored the old FT_SVR default.
UPDATE articles
SET
    content = REPLACE(
        REPLACE(
            content,
            'https://crappie-on-kingfish.ngrok-free.app',
            'https://www.ftrees.app'
        ),
        'http://crappie-on-kingfish.ngrok-free.app',
        'https://www.ftrees.app'
    ),
    src_url = REPLACE(
        REPLACE(
            src_url,
            'https://crappie-on-kingfish.ngrok-free.app',
            'https://www.ftrees.app'
        ),
        'http://crappie-on-kingfish.ngrok-free.app',
        'https://www.ftrees.app'
    )
WHERE content LIKE '%crappie-on-kingfish.ngrok-free.app%'
   OR src_url LIKE '%crappie-on-kingfish.ngrok-free.app%';

-- A host-only replace done earlier would leave the translated JP path.
UPDATE articles
SET content = REPLACE(
        content,
        'https://owon.ftrees.app/フィードバック',
        'https://owon.ftrees.app/feedback'
    )
WHERE content LIKE '%owon.ftrees.app/フィードバック%';

ALTER TABLE articles ENABLE TRIGGER update_article_timestamp;

COMMIT;
