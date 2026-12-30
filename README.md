# FamilyTrees (`fTrees`)

## Introduction

The "FamilyTrees Platform" is a service platform that provides a variety of services to help you build and manage your family tree. As your family grows, your family tree will become part of a legacy that will be passed down to future generations. This platform currently includes two web services and one backend database server:

1. The first service, named **"FamilyTrees"** is a web-based platform designed for registered family members and administrators.
   It allows registered members to view their family data, while enabling administrators to manage the information of family members. Default port: `8501`

2. The second service, named **"FamilyTreesOps"** is a public-facing web platform for newsletters and subscriptions.
   Provides each family with a dedicated, public-facing webpage—a newsletter-style platform where family members can share news, stories, and events. It also offers a subscription service, allowing family members to receive periodical newsletters via email. Default port: `5566`.

3. The backend DB server (self-hosted PostgreSQL) runs on port: `5432`

FamilyTrees, FamilyTreesOps, and the article editor are published with a Cloudflare Tunnel. Deployment / public access lists the hostnames. PostgreSQL stays on the home server.

### Quick start

The virtualenv (including Windows), conda, and `uv lock` / `uv export` steps are under Installation. `uv sync --extra qt` installs only the optional desktop editor.

Copy the environment file. Edit it for language, mail, and the admin account. Database settings are `DB_SVR=postgres`, `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, and `DB_PASSWORD`. `DATABASE_URL` overrides those when it is set. `template.env.txt` uses `DB_HOST=localhost`, `DB_PORT=5432`, `DB_NAME=ftrees`, `DB_USER=ftrees`, and `DB_PASSWORD=ftrees`. Its commented `DATABASE_URL` is `postgresql://ftrees:ftrees@localhost:5432/ftrees`.

```bash
cp template.env.txt .env
```

Install the locked dependencies from `requirements.txt` (the export of `pyproject.toml`).

```bash
pip install -r requirements.txt
```

#### Launching the servers

**1. PostgreSQL** on port `5432`. Role, password, and database are `ftrees`, the same values as `template.env.txt` and the Compose `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `POSTGRES_DB` settings.

Option A — Docker Compose. Start the `postgres` service (`image: postgres:16` in `docker-compose.yml`). It publishes `5432:5432`, so a host app connects at `localhost:5432` with `DB_HOST=localhost` and `DB_PORT=5432`. The `ftrees` service inside Compose sets `DB_HOST=postgres` and `DB_PORT=5432`.

```bash
docker compose up postgres
```

Stop the `postgres` service. `docker compose up` runs in the foreground; run this from another shell.

```bash
docker compose stop postgres
```

How to Use starts `postgres` and `ftrees` together with `docker compose up --build`.

Option B — PostgreSQL 16 on the host, without Docker. Start the Homebrew service (PostgreSQL 16, the version in System Requirements and `postgres:16`).

```bash
brew services start postgresql@16
```

Stop the Homebrew service.

```bash
brew services stop postgresql@16
```

Start a data directory on port `5432`. `<datadir>` is an existing PostgreSQL data directory.

```bash
pg_ctl -D <datadir> -o "-p 5432" start
```

Stop that data directory.

```bash
pg_ctl -D <datadir> stop
```

Create the role and database once, as a PostgreSQL superuser, on `localhost` port `5432`.

```bash
psql -h localhost -p 5432 -d postgres -c "CREATE USER ftrees WITH PASSWORD 'ftrees';"
psql -h localhost -p 5432 -d postgres -c "CREATE DATABASE ftrees OWNER ftrees;"
```

The same role and database with `createuser` and `createdb`. At the password prompt, enter `ftrees` (`DB_PASSWORD`).

```bash
createuser -h localhost -p 5432 --pwprompt ftrees
createdb -h localhost -p 5432 -O ftrees ftrees
```

With PostgreSQL accepting connections, create the data directory, the tables, and the admin account. `genesis.py` calls `init_db()` and reads `DB_ADMIN` and `DB_ADMIN_PW` from `.env`. Host apps use `DB_HOST=localhost` and `DB_PORT=5432` for Option A (`localhost:5432`) and Option B. The Compose `ftrees` service uses `DB_HOST=postgres`.

```bash
mkdir -p data
python genesis.py
```

Loading an existing SQLite file stays under Moving an existing SQLite database. The Docker section runs that loader as `DB_HOST=localhost python tools/migrate_sqlite_to_pg.py data/family.db`.

**2. FamilyTrees** on port `8501`. The image command is `streamlit run ./www_app.py --server.address=0.0.0.0 --server.port=8501 --server.headless=true`, and Compose publishes `8501:8501`. `www_app.py` wraps `fTrees.py` with Streamlit's `st.App`. Trial the front layer on another port first. `streamlit run fTrees.py` is the rollback and still listens on `8501`.

Trial on port `8511` (does not replace a process already on `8501`):

```bash
streamlit run www_app.py --server.port 8511
```

Cut over on `8501`:

```bash
streamlit run www_app.py --server.port 8501
```

Rollback:

```bash
streamlit run fTrees.py
```

**3. FamilyTreesOps** on port `5566`. `ops_svr.py` serves with waitress on `OPS_SVR_HOST` (default `127.0.0.1`) and `OPS_SVR_PORT` (default `5566`). `--family_id` overrides `FAMILY_ID` and must be an integer.

```bash
python ops_svr.py --family_id 1
```

Flask's development server (not for production). The listen port is still `OPS_SVR_PORT`.

```bash
python ops_svr.py --dev --family_id 1   # Flask debugger, not for production
```

**4. Article batch editor** on port `8502`. `ops_artHttp.py` is the HTTP form of the optional PyQt editor `ops_artBatch.py`. It edits one family's `articles` rows in the browser and writes the checked rows when you choose Save Changes. Flask and waitress serve it, the same stack as FamilyTreesOps, so the page can be tested with Flask's test client. The port sits beside Streamlit on `8501`. This process is not a second Streamlit app.

```bash
python ops_artHttp.py --family-id 1
```

Open `http://127.0.0.1:8502` and sign in. Only a platform admin or a family admin can sign in. A family admin sees only `users.family_id`. A platform admin can open any family. `--family-id` is optional. When it is an integer, it is the family a platform admin sees first. A family admin is still limited to their own family. `--port` overrides `ART_HTTP_PORT` (default `8502`). `--host` overrides `ART_HTTP_HOST` (default `127.0.0.1`). `--table` selects the article table (default `TBL_ARTICLES`). `--db` is accepted and ignored. `--dev`, or `ART_HTTP_DEV=1`, runs Flask's debugger instead of waitress. Keep the default bind address unless the network is trusted.

## Deployment / public access

Production publishes the three web services through a Cloudflare Tunnel on the owner's domain. `cloudflared` runs on the home server, and the firewall stays closed. Each subdomain is a Public Hostname mapped to an HTTP origin on that machine. Checked live on 2026-12-10: HTTPS returned 200, and the Streamlit WebSocket upgrade returned 101.

1. `https://www.ftrees.app` is the FamilyTrees portal (Streamlit). The origin is `http://localhost:8501`.
2. `https://owon.ftrees.app` is the FamilyTreesOps public journal for `family_id` 1 ("The Owon Kaos Journal"). The origin is `http://localhost:5566`.
3. `https://db.ftrees.app` is the FamilyTrees Article Editor. The origin is `http://localhost:8502`. Opening `/` redirects to `/login`.

Point each Public Hostname at an `http://` origin. These local servers speak HTTP. An `https://` origin fails with `tls: first record does not look like a TLS handshake`, and the tunnel returns 502.

PostgreSQL on port `5432` stays on the home server. Launch the three processes as in Quick start. The sample `OPS_SVR` in `template.env.txt` remains `http://127.0.0.1:5566`, the listener address.

The three sites are public and should be indexed. Canonical URLs, the sitemap, and the editor's password-reset link read `FT_SVR`, `OPS_SVR` / `OPS_URL`, and `ART_HTTP_URL` (`public_urls.py`). Templates do not name a host.

FamilyTreesOps serves `/robots.txt` (crawl allowed, with a `Sitemap:` line) and `/sitemap.xml`. The sitemap lists the public pages and this family's approved News, Story, Events, FAQ, and About articles. Each of those articles has a page at `/article/<id>`. Contact and feedback rows stay out of the sitemap. Pages include a description, Open Graph and Twitter tags, a canonical link, JSON-LD, and `html lang` for the language of the request. `/favicon.ico` is served by the app. A YouTube iframe in article HTML is a click-to-play control, so the player is not part of the first paint. On a narrow screen the sidebar, including the subscribe form, is the first column. The email field has a label. Unsubscribe is a text button under Subscribe and still posts to `/subscribe`.

FamilyTreesOps and the article editor send `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, and `X-Frame-Options: SAMEORIGIN`. They also send `Content-Security-Policy-Report-Only` (journal and editor policies differ; Report-Only does not block resources) and `Permissions-Policy` (`camera=()`, `microphone=()`, `geolocation=()`, and other unused features; YouTube playback features stay available). `Strict-Transport-Security` is set only when the request is HTTPS or the proxy forwards the scheme (`X-Forwarded-Proto`, `Forwarded`, or `CF-Visitor`). The tunnel's origin request is HTTP, so that forwarded scheme is what turns HSTS on. These responses do not send `X-Robots-Tag: noindex`.

A GET or HEAD for the configured public host (`OPS_SVR` / `ART_HTTP_URL` with an `https://` scheme) is redirected with HTTP 301 to the same path and query on `https://` when a proxy header explicitly says the client used HTTP (`X-Forwarded-Proto: http`, `Forwarded: proto=http`, or `CF-Visitor` with `{"scheme":"http"}`). Local listeners (`127.0.0.1`, `localhost`), requests with no such proxy header, and requests whose `Host` does not match that public host are left on HTTP. POST and other unsafe methods are not redirected, so a form body is not dropped.

The article editor's `/login` page is indexable. Its title and description come from the operations catalogs. Forgot password links to `{FT_SVR}/?forgot=1`, which opens the portal's existing reset request. The password is the same `users` row. The signed-in editor grid still has a `noindex` meta tag. That screen is an admin tool.

The editor serves `/robots.txt` (`User-agent: *`, `Allow: /`, and a `Sitemap:` line for `{ART_HTTP_URL}/sitemap.xml`, for example `Sitemap: https://db.ftrees.app/sitemap.xml`) and `/sitemap.xml`. The sitemap lists the public login page (`{ART_HTTP_URL}/login`). An anonymous request for `/` redirects to `/login`; the signed-in editor page is marked `noindex`. The editor also serves `/favicon.ico`. `/login`, `/logout`, `/static/`, `/robots.txt`, `/sitemap.xml`, and `/favicon.ico` do not require a session. A path with no route is HTTP 404. The session cookie stays unmarked on `http://127.0.0.1` and `http://localhost`, because the CSRF token lives in that cookie and a `Secure` cookie would be dropped. The cookie is `Secure` when the request is HTTPS (`X-Forwarded-Proto`, `Forwarded`, or `CF-Visitor`), and also when `ART_HTTP_URL` is https and the host is not local. `Secure` on a real HTTP response breaks login.

The Streamlit portal sets `page_title` from `APP_NAME` and the catalog's `family_tree` phrase, and starts with the sidebar collapsed so it does not cover the login form on a phone. `[client] showSidebarNavigation` is false, so the file names under `pages/` are not a menu. After sign-in, `nav.py` still draws the links for that role, and each page still calls `require_role`.

`streamlit run fTrees.py` still answers every path, including `/robots.txt` and `/sitemap.xml`, with the app shell (HTTP 200). `enableStaticServing` only publishes files under `/app/static/`. `www_app.py` is the public front layer: `/` stays HTTP 200 with a crawler-readable title, description, canonical URL, Open Graph tags, and JSON-LD; `/robots.txt` and `/sitemap.xml` are real files whose absolute URLs come from `FT_SVR` (`public_urls.portal_url()`); unknown paths are HTTP 404. Homepage query strings such as `/?forgot=1` and `/?token=...` stay on `/`. Multipage routes under `pages/` keep Streamlit's slug URLs (`/usrMgmt`, `/show_3G`). HTTP requests for the configured public host are redirected to HTTPS with the same proxy-header rules as the journal. Security headers match the other sites, with a Streamlit Content-Security-Policy sent as Report-Only. Nothing in this layer is configured in Cloudflare.

Trial, cutover, and rollback:

```bash
# Trial on port 8511
streamlit run www_app.py --server.port 8511
# Cut over on port 8501
streamlit run www_app.py --server.port 8501
# Rollback
streamlit run fTrees.py
```

After deploying, restart the three processes. If Cloudflare still serves a managed `robots.txt` for the journal host, the editor host, or the portal host, turn that off so crawlers receive the app's file. In Google Search Console, submit the journal sitemap (`OPS_SVR` + `/sitemap.xml`, for example `https://owon.ftrees.app/sitemap.xml` when that variable has the production value). The article editor also publishes `/sitemap.xml` (`ART_HTTP_URL` + `/sitemap.xml`, for example `https://db.ftrees.app/sitemap.xml`), which can be submitted in Google Search Console if desired. The portal sitemap is `{FT_SVR}/sitemap.xml` (for example `https://www.ftrees.app/sitemap.xml`).

## How It Works

`fTrees` stores members, relationships, and accounts in PostgreSQL. Family members can add and update records, then query them as tables or as an interactive graph. The three-generation graph is HTML embedded in the page. Each generation is one row, top to bottom, and the page does not export a PNG or SVG.

1. _Sharing_: several people can maintain parts of the same tree and keep one shared database.

2. _Languages_: the catalogs in `L10N.json` are 繁中, 简中, 日本語, 한국어, Danish, German, French, Lithuanian, Polish, Spanish, and US. To add another language, add a catalog file and a line in `L10N.json`. Questions can go to [Michael Kao](mailto:mkaoy2k@gmail.com).

3. _Family Media_: a signed-in platform admin, family admin, or family member opens one family's links as a generation grid. A member can have several links in `member_media`. The first link remains `members.url`.

The application is licensed under the MIT License. See `LICENSE`.

### System Requirements

- Python 3.12 or newer (CI runs 3.12; the container image is Python 3.13)
- PostgreSQL 16 (Docker Compose starts it, or use a server you already run)
- PostgreSQL client tools (`pg_dump`, `pg_restore`, and `psql`) on the machine that runs FamilyTrees, for whole-database backup. The container image installs `postgresql-client-16`, matching Compose `postgres:16`. On Ubuntu/Debian: `sudo apt-get install postgresql-client`. On macOS, Homebrew often installs the newest client: `brew install libpq` and put its `bin` directory on `PATH`, or install the client that matches the server (`brew install postgresql@16`). The client major version must be at least the server version. A newer client can back up and restore PostgreSQL 16; restore drops settings the server does not recognize and keeps the restore in one transaction.
- An SMTP account if you send password-reset or birthday mail

### Installation

1. **Clone this repository**

   ```bash
   git clone https://github.com/mkaoy2k/fTrees.git
   cd fTrees
   ```

2. **Create a virtual environment**

   ```bash
   python -m venv .venv
   source .venv/bin/activate  # Linux/Mac
   # or
   .\.venv\Scripts\activate  # Windows
   ```

3. **Install dependencies**

   Direct dependencies are declared in `pyproject.toml`. `requirements.txt` and `uv.lock` are the lockfile exported from that declaration. Pandas and Streamlit pull in numpy themselves. Graphs use `pyvis`.

   ```bash
   pip install -r requirements.txt
   ```

   With conda, the environment file installs Python 3.12 and the same lockfile:

   ```bash
   conda env create -f environment.yaml
   conda activate ftrees
   ```

   Refresh the lock after changing `pyproject.toml`:

   ```bash
   uv lock
   uv export --frozen --no-dev --no-hashes --no-emit-project -o requirements.txt
   ```

4. **Configure environment variables**

   ```bash
   cp template.env.txt .env
   ```

   Edit `.env` for language, mail, and the admin account created by `genesis.py`. Database settings are `DB_SVR=postgres`, `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, and `DB_PASSWORD`. `DATABASE_URL` overrides those when it is set. Language names must match the keys in `L10N.json` (`Spanish`, `US`, `繁中`, and the others). Matching is case-insensitive.

5. **Create the data directory and the admin account**

   Start PostgreSQL, then create the admin account. Quick start has the Docker Compose and native PostgreSQL commands. Compose brings up the database and the app together (see Docker below). Without Compose:

   ```bash
   mkdir -p data
   python genesis.py
   ```

   `genesis.py` calls `init_db()`, which creates the tables in the configured PostgreSQL database. That includes `member_media` and `link_preview_cache`. A real `members.url` is copied into `member_media`. `members.url` is left unchanged.

### Moving an existing SQLite database

Older installs kept the tree in `data/family.db`. Copy that file aside first. The loader does not change the SQLite file in place:

```bash
cp -a data/family.db data/family.db.bak
python tools/migrate_sqlite_to_pg.py data/family.db
```

`family_template.db` is the empty-tree sample (articles only) and loads the same way. The script prints a sqlite and postgres row count for each table. A table that already has rows is skipped. `init_db()` on PostgreSQL adds foreign keys, turns references that do not point at a real row into NULL, removes orphaned password-reset tokens, and hashes leftover plaintext reset tokens. If an older article table has no `family_id` column, the migration adds `family_id INTEGER DEFAULT 1` and backfills existing article rows with 1.

`init_db()` also creates `member_media` and `link_preview_cache`, and copies a real `members.url` into `member_media` without changing `members.url`. The copy skips a blank value, `https://`, `http://`, and any value that is not an `http` or `https` address. A URL already stored in `member_media` is left alone.

Death dates are no longer the sentinels `0000-00-00` (alive, date unknown) and `0000-01-01` (deceased, date unknown). They are `death_date`, `is_deceased`, and `death_date_precision` (`exact`, `month`, `year`, or `unknown`). A month is stored as the first day of that month and shown as `YYYY-MM`. A year is stored as January 1 and shown as `YYYY`. `mirrors.Died` uses the same mapping, including `0000-01-01` as deceased with an unknown date.

### Tests

```bash
pip install -r requirements.txt ruff
ruff check --select F,E
python -m unittest discover -s tests -t . -v
```

### Whole-database backup and restore

A platform admin can back up and restore the whole PostgreSQL database from Database Management, in the Back-end Database Backup Settings area next to the per-table export. The section stays available when the database has no tables, so a restore is still possible. Backups are custom-format `ftrees-backup-*.dump` files in the data folder (`FSS_DIR_PATH`, default `./data`). The same work is available from the command line:

```bash
python backup_db.py
python restore_db.py --list
python restore_db.py --latest
python restore_db.py data/ftrees-backup-YYYY-MM-DD.dump
```

`backup_db.py` writes `ftrees-backup-YYYY-MM-DD.dump` through a temporary file with owner-only permissions. If that day's file already exists, the new backup adds a time suffix and keeps the earlier file. A failed run leaves the previous backup in place. After a successful backup, files older than 30 days are removed. Restore checks that the selected file is a readable dump, then takes a safety backup of the current database and aborts if that backup fails. Restore runs in a single transaction and stops if a lock is not available within 15 seconds, leaving the current data unchanged. The UI restores only files listed from the backup folder and asks the admin to type the backup file name before the restore button is enabled. After a restore, restart FamilyTreesOps and the article editor so those processes reconnect.

Connection settings are the same ones the app uses (`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, or `DATABASE_URL`). The password is passed to `pg_dump` and `pg_restore` through the environment, never on the command line.

## Directory Structure

```text
fTrees/
├── .agents/              # Devin agent skills
├── .github/              # GitHub workflows
│   └── workflows/
│       └── ci.yml        # Lint and unit tests
├── .streamlit/           # Streamlit configuration
│   └── config.toml       # Streamlit settings
├── .gitignore            # Git ignore patterns
├── .dockerignore         # Docker ignore patterns
├── archive/              # Archived files
│   └── personal-edition/ # Retired personal-edition samples
│       ├── me.sample.csv
│       └── template.csv
├── auth_utils.py         # Authentication utilities
├── backup_db.py          # CLI: dump the whole PostgreSQL database
├── birthday_helpers.py   # Birthday rows, headers, and in-memory CSV
├── birthday_news.py      # Multilingual birthday News articles for the owon journal
├── case_helpers.py       # Case-form helpers
├── context_utils.py      # Context management
├── data/                 # Local data (mostly untracked)
│   └── family.db         # Old SQLite file, if you still have one to migrate
├── db_articles.py        # Article records, scoped by family_id
├── db_backup.py          # Shared dump, list, and restore helpers
├── db_backup_ui.py       # Whole-database backup controls on Database Management
├── db_connection.py      # PostgreSQL connection management
├── db_dates.py           # Death-date and sentinel mapping
├── db_exchange.py        # Data import/export
├── db_families.py        # Family database operations
├── db_media.py           # Member links and the Family Media query
├── db_members.py         # Member database operations
├── db_relations.py       # Relationship database operations
├── db_schema.py          # Database schema definitions
├── db_users.py           # User database operations
├── db_utils.py           # Database facade
├── docker-compose.yml    # PostgreSQL and the fTrees app
├── Dockerfile            # Container image
├── editor_guard.py       # CSV/JSON overwrite confirmation helpers
├── editor_paths.py       # CSV/JSON editor path checks
├── email_utils.py        # Email functionality
├── environment.yaml      # Conda env (uses the lockfile)
├── family_accounts.py    # Family account operations
├── family_picker.py      # Shared family and member pickers
├── family_template.db    # Empty-tree sample (articles only)
├── fTrees.py             # Main Streamlit app
├── forms.py              # Feedback and contact forms
├── funcUtils.py          # Utility functions
├── genesis.py            # Create the admin account
├── graph_layout.py       # Graph layout utilities
├── graph_text.py         # Graph text utilities
├── L10N.json             # Localization catalog index
├── L10N_CN.json          # Simplified Chinese catalog
├── L10N_DE.json          # German catalog
├── L10N_DK.json          # Danish catalog
├── L10N_ES.json          # Spanish catalog
├── L10N_FR.json          # French catalog
├── L10N_JP.json          # Japanese catalog
├── L10N_KR.json          # Korean catalog
├── L10N_LT.json          # Lithuanian catalog
├── L10N_PL.json          # Polish catalog
├── L10N_TW.json          # Traditional Chinese catalog
├── L10N_US.json          # US English catalog
├── LICENSE               # MIT License
├── link_preview.py       # Open Graph fetch and preview cache
├── media_grid.py         # Generation grid and cursor moves
├── media_urls.py         # URL checks and link types
├── member_links_ui.py    # Link editor on the member update form
├── nav.py                # Shared sidebar and role gate
├── newsletter_publish.py # Newsletter snapshot and subscriber updates
├── ops_artBatch.py       # Optional PyQt article editor (one family)
├── ops_artHttp.py        # HTTP article batch editor (Flask and waitress, port 8502)
├── ops_svr.py            # Public journal server (waitress)
├── ops_dbMgmt.py         # Database management operations
├── ops_L10N.json         # Operations-server language index (same keys as L10N.json)
├── ops_L10N_CN.json      # Operations-server Simplified Chinese (简中, labelled CN)
├── ops_L10N_DE.json      # Operations-server German
├── ops_L10N_DK.json      # Operations-server Danish
├── ops_L10N_ES.json      # Operations-server Spanish
├── ops_L10N_FR.json      # Operations-server French
├── ops_L10N_JP.json      # Operations-server Japanese
├── ops_L10N_KR.json      # Operations-server Korean
├── ops_L10N_LT.json      # Operations-server Lithuanian
├── ops_L10N_PL.json      # Operations-server Polish
├── ops_L10N_TW.json      # Operations-server Traditional Chinese
├── ops_L10N_US.json      # Operations-server US English
├── ops_menu.json         # Operations-server menu
├── page_category.json    # Which article categories fill each public page
├── portal_front.py       # Portal SEO HTML, robots, sitemap, 404s, headers
├── portal_meta.py        # Portal page title and login sidebar state
├── prod_push.sh          # Production deployment script
├── public_urls.py        # Public URL utilities
├── pyproject.toml        # Direct dependencies
├── README.md             # Project documentation
├── requirements.txt      # Locked dependencies
├── restore_db.py         # CLI: list dumps and restore the database
├── ruff.toml             # Ruff linting configuration
├── scripts/              # Migration scripts
│   ├── add_article_translation_group.sql
│   └── migrate_ngrok_to_ftrees_app.sql
├── seo.py                # Public SEO, sitemap, robots, and response headers
├── static/               # Journal and editor static files
│   ├── favicon.ico
│   ├── main.css
│   └── og-cover.png
├── template.env.txt      # Environment template
├── templates/            # Operations-server pages and email bodies
│   ├── about.html
│   ├── art_batch.html
│   ├── art_batch_login.html
│   ├── article.html      # Public journal article page
│   ├── articles.html     # Public journal article list
│   ├── bday.html         # Birthday email template
│   ├── contact.html
│   ├── email/            # Email templates
│   │   ├── newsletter.html
│   │   ├── password_reset.html
│   │   ├── register_first.html
│   │   └── verification.html
│   ├── faq.html
│   ├── feedback.html
│   ├── home.html
│   ├── layout.html
│   ├── privacy.html
│   ├── reset_password.html
│   └── terms.html
├── www_app.py            # st.App front layer for the portal
├── tests/                # Unit tests
│   ├── __init__.py
│   ├── db_harness.py     # Test database setup
│   ├── test_access.py    # Access control tests
│   ├── test_admin_home_db_mgmt.py # Platform Admin Home and DB management gate
│   ├── test_db_backup.py # Whole-database dump, restore, and path checks
│   ├── test_art_http.py  # Article HTTP editor tests
│   ├── test_birthday_card.py # Birthday card template path
│   ├── test_birthday_news.py # Owon birthday filter, access, and News articles
│   ├── test_wave3a_safety_i18n.py # Birthday, editor, and family/relation safety i18n
│   ├── test_dates.py     # Date handling tests
│   ├── test_db_layer.py  # Database layer tests
│   ├── test_editor_paths.py # Editor path tests
│   ├── test_family_accounts.py # Family account tests
│   ├── test_family_picker.py # Shared family picker and 3G member search
│   ├── test_family_subscribe_smoke.py # Subscribe gate and article family scope
│   ├── test_feedback_html.py # Feedback HTML allowlist and plain-text rule
│   ├── test_feedback_input.py # Feedback HTML, plain text, and URL checks
│   ├── test_repair_feedback_html.py # Repair stored feedback HTML for articles 253-256
│   ├── test_https_redirect.py # HTTP to HTTPS redirects on journal and editor
│   ├── test_l10n.py      # Localization tests
│   ├── test_log_activity.py # Login/logout activity log tests
│   ├── test_media.py     # Family Media links, grid, and previews
│   ├── test_newsletter.py # Newsletter role, subscribers, and snapshot
│   ├── test_owon_a11y.py # Journal accessibility tests
│   ├── test_packaging.py # Packaging tests
│   ├── test_password_auth.py # Password authentication tests
│   ├── test_public_navbar.py # Public navbar tests
│   ├── test_public_seo.py # Public SEO, sitemap, and robots tests
│   ├── test_portal_front.py # Portal st.App front layer tests
│   ├── test_public_urls.py # Public URL tests
│   ├── test_regressions.py # Regression tests
│   ├── test_reset_password_page.py # Reset-password success message
│   ├── test_review_email.py # Review email tests
│   └── test_security_headers.py # CSP Report-Only and Permissions-Policy tests
├── tools/                # Database tools
│   └── migrate_sqlite_to_pg.py  # Load a SQLite family.db into PostgreSQL
├── pages/                # Multipage screens for fTrees.py
│   ├── 1_usrMgmt.py      # User management
│   ├── 2_famMgmt.py      # Family management
│   ├── 3_csv_editor.py   # CSV editor
│   ├── 4_json_editor.py  # JSON editor
│   ├── 5_artMgmt.py      # Article management (family and platform admin)
│   ├── 6_show_3G.py      # Three-generation graph
│   ├── 7_show_related.py # Relationship graph
│   ├── 8_caseMgmt.py     # Case management
│   ├── 9_birthday.py     # Birthday notifications
│   ├── 10_newsletter.py  # Newsletter (family and platform admin)
│   ├── 11_family_media.py # Family Media grid (signed-in users)
│   └── 12_dbMgmt.py      # Database management (platform admin)
└── uv.lock               # Lockfile
```

## How to Use

### Docker

Compose starts PostgreSQL 16 (named volume `ftrees_pg`) and the app. Quick start starts the `postgres` service on its own and documents PostgreSQL 16 without Docker. Copy `template.env.txt` to `.env` first. The app service overrides `DB_HOST` to the `postgres` service, so a `.env` written for localhost still reaches the database in Compose.

```bash
cp template.env.txt .env
docker compose up --build
```

The process listens on port 8501 without opening a browser (`--server.headless=true`). The image starts `www_app.py`. A health check requests `http://127.0.0.1:8501/_stcore/health`. Rollback inside the container is `streamlit run ./fTrees.py` with the same server flags.

The image declares `VOLUME /fts/data` and runs as uid 1000 (`appuser`). Exports under `/fts/data` use the `ftrees_data` volume. Pass secrets with `--env-file` or `-e`. The image build ignores `.env` and local database files. To load an old SQLite file after Postgres is up:

```bash
DB_HOST=localhost python tools/migrate_sqlite_to_pg.py data/family.db
```

Open `http://localhost:8501`.

### Python

Same launch as Quick start.

```bash
streamlit run www_app.py --server.port 8511
```

Open `http://localhost:8511`. Cut over with `streamlit run www_app.py --server.port 8501`. Rollback is `streamlit run fTrees.py` on `8501`.

### Birthday of the month

`pages/9_birthday.py` lists living members of the owon family (`family_id` 1, or `BIRTHDAY_FAMILY_ID` when that environment variable is a positive integer) whose birth date is exact and falls in the chosen month. A platform admin can open the page. A family admin can open it only when their login `family_id` is that birthday family; another family's admin does not see the sidebar link and the page refuses access before it reads the list.

Querying a month is read-only. The table and CSV keep the existing columns, including the full stored birthday and email for the administrator. Publishing still requires the confirmation checkbox, and the publish button stays disabled until that box is checked. One confirmed publish sends the existing birthday email when at least one listed member has an address, then writes one approved `News` article per journal language (`繁中`, `简中`, `日本語`, `한국어`, `Danish`, `German`, `French`, `Lithuanian`, `Polish`, `Spanish`, `US`) for `family_id` 1. If nobody on the list has an email, the email is skipped and the articles are still published. Email and article results are reported separately. A retry after a successful send does not email the same list again.

Each article title includes the month and year in that language. The body lists each name with month and day only, sorted by day, then a greeting card based on `templates/bday.html`. Names are HTML-escaped. Birth year, age, email, and member id are left out. Republishing the same month and year updates those eleven articles. The public journal homepage loads News for the article window (`ARTICLE_WINDOW`, default 7 days) into process memory at startup. After a publish, restart FamilyTreesOps, or open a language switch (`/setL10N`), so the homepage picks up the new articles. The newsletter snapshot reads articles from the database on each render.

### Article management

There is no `pages/5_*.py` collision in this tree (the numbers jump from 4 to 6), so article management is `pages/5_artMgmt.py`. Family admins and platform admins see it. Family members do not.

A family admin (`users.is_admin` = family admin) is limited to the `family_id` stored on that user at login. A platform admin sees every family's articles, with `family_id` on each row, and can filter to one family. Creating an article as a platform admin asks for the `family_id`. A family admin's new article uses their own id.

Review Feedback shows the next pending feedback for the current scope. When `articles.translation_group` exists, the admin chooses **Translation of** and **Language** above Approve. Translation of lists the 40 most recent approved public articles in the same family as the article under review, with id, language, and title. An older article is reached by typing its id; the admin never types a group number. If the article already has a group, the review section shows that group and its members, and the default choice is to keep the current group. An article with no group still defaults to standalone. Language is prefilled from the submission. A missing or unknown stored language stays visible and must be chosen before Approve. Approve writes review state, category, language, and `translation_group` in one transaction. If that write is refused, no approval email is sent. Choosing an article that already has a group joins that group. Choosing an article with no group uses that article's id as the group number and sets it on both rows. Only an explicit standalone choice removes the article from its group. A non-zero older article ID that cannot be used blocks Approve and Save: nothing is written and no email is sent. Reject does not change language or `translation_group`. Contact messages are never grouped.

After Query by ID retrieves an article, the same two fields appear with that article's current values and a Save button. Save can correct the language, keep the current group, move the article to another group, or remove it from its group. Keeping the current group still checks that no other member already uses the same journal language. The page sends the language and group it was showing. Under the row lock, Approve and Save refuse the write when those values no longer match the database, and the widgets then reload the current values. Removing the article whose id is the group number leaves the remaining members linked to each other under that same number. A pending sibling in a prepared group keeps its group number while more than one row still stores that number. A group left with one member is dissolved: that member's `translation_group` is cleared, and the success message names that leftover article. A group may hold only one article per journal HTML language (`ops_html_lang`), so two stored codes that map to the same HTML language conflict. If the chosen article has no group, but other rows already store that article's id as their group number, the save is refused rather than merging those rows. Family scope is enforced in the database layer: a family admin cannot read, join, or alter another family's articles, and a platform admin still cannot link across families. If `translation_group` is not a column yet, these fields stay hidden and review works as before. Database writes happen only when Approve, Reject, or Save is clicked. Each result appears beside the section whose button was clicked, including after review moves on to the next article or finds none left, and the message clears on the next interaction. If the approval email fails, the page says the approval was saved and shows the send failure with its reason.

The optional desktop editor edits one family at a time. PyQt5 is not required for Streamlit or `ops_svr`:

```bash
pip install "PyQt5>=5.15.11"
python ops_artBatch.py --family-id 1
```

`uv sync --extra qt` installs the same optional extra.

The same batch editor is available in the browser, without PyQt, on port `8502`:

```bash
python ops_artHttp.py --family-id 1
```

Open `http://127.0.0.1:8502`. Sign in with a platform admin or a family admin. The password check is the same PBKDF2 check as the Streamlit login. A family member, a wrong password, and an unknown email get the same rejection. A family admin's grid is `users.family_id` even if the request asks for another family. A platform admin uses the Family field to switch; `--family-id` is optional and only chooses that admin's first family. The grid lists one family's `articles` rows. Add Record inserts the same default row as the desktop editor (`title` New Article, `category` News, `l10n` US, `is_censored` 0, `user_id` 0, empty text fields, and timestamps of now). Delete asks for confirmation, then drops the selected rows from the page. Cell edits, new rows, and deletions stay in the browser until Save Changes. Save Changes writes one PostgreSQL transaction containing only the checked rows, plus any deletions already staged by Delete. Pressing Enter in a cell does not submit the editor. Add Record checks the new row. Uncheck a row to leave it out of the save. A successful save reloads the family, so unchecked edits are dropped from the page and stay as they were in PostgreSQL. Refresh reloads the family and discards anything not saved. Every saved row keeps the family id that admin is allowed to edit. Changing a field other than `updated_at` stamps `updated_at`. A change to `updated_at` alone does not enable Save. On an existing row, the database trigger stores the database clock in `updated_at` when the update commits. A new row keeps the timestamps from the page. After a successful save the editor checks that the row count in PostgreSQL matches the rows for that family. `--port` or `ART_HTTP_PORT` sets the listen port (default `8502`). `--host` or `ART_HTTP_HOST` sets the listen address (default `127.0.0.1`).

### Operations server

`ops_svr.py` is the public family journal (home, FAQ, about, feedback, subscribe). It is a Flask app served by waitress. Pass the family this process serves (same launch as Quick start):

```bash
python ops_svr.py --family_id 1
```

`--family_id` overrides `FAMILY_ID` in `.env`. The value must be an integer. If both are blank, or the value is not an integer, the process exits with a non-zero status and does not serve. `waitress-serve` does not read the flag, so set `FAMILY_ID` for that process. Content pages load only articles with that integer `family_id`. Feedback inserts and updates write that same id. A subscriber is a row in the shared `users` table whose `family_id` equals the server's family id. The address match is case-insensitive. Password reset uses the existing `password_reset_tokens` table.

```bash
python ops_svr.py --dev --family_id 1   # Flask debugger, not for production
```

The default listen address is `127.0.0.1:5566` (`OPS_SVR_HOST`, `OPS_SVR_PORT`). Language is chosen per request from the switcher. Catalog keys match `L10N.json`: `繁中` (Traditional Chinese), `简中` (Simplified Chinese, shown as CN), `日本語` (Japanese, shown as JP), `한국어` (Korean, shown as KR), `Danish` (DK), `German` (DE), `French` (FR), `Lithuanian` (LT), `Polish` (PL), `Spanish` (ES), and `US` (English). A request for `CN` or `zh-CN` selects `简中`. `JP`, `ja`, or `ja-JP` selects `日本語`. `KR`, `ko`, or `ko-KR` selects `한국어`. `DK`, `da`, or `da-DK` selects `Danish`. `DE`, `de`, or another `de-*` tag selects `German`. `FR` or `fr-*` selects `French`. `LT`, `lt`, or `lt-LT` selects `Lithuanian`. `PL`, `pl`, or `pl-PL` selects `Polish`. `ES`, `es`, or another `es-*` tag selects `Spanish`. A saved switcher choice wins over the browser. On a first visit with no saved language, `Accept-Language` selects one of these catalogs when it names one. Copy the new keys from `template.env.txt` into `.env` before starting the server. Do not commit `.env`.

### Newsletter

`pages/10_newsletter.py` is for platform admins (`users.is_admin` = 2) and family admins (`users.is_admin` = 1). Family members do not see it in the sidebar, and opening the page directly stops before it reads subscriber or article data. The family_id field sits above the language field. A platform admin can type any family_id. A family admin sees their own family_id and cannot change it.

Subscribers are rows in the shared `users` table. The page lists the rows for the selected family_id. Unsubscribe sets `is_active` to inactive and clears the token, which is the same update `ops_svr` applies after an unsubscribe is confirmed. Adding an address succeeds only when that address, compared without case after stripping whitespace, is already a user whose `family_id` equals the selected family. The row is marked active immediately. No confirmation mail is sent. The page does not insert a user and does not change `family_id`. An address that is not a member of that family shows an error in English and Traditional Chinese.

Publication previews the operations-server home page (`templates/home.html`) for the selected family_id and language. The preview uses the same article query as the public main page: approved articles in the article window for that `family_id`. English (`US`) and Traditional Chinese (`繁中`) also require `article.l10n` to match. Simplified Chinese (`简中`, labelled CN) shows a `繁中` article in that category when no `简中` article exists, then a `US` article. Japanese (`日本語`, labelled JP), Korean (`한국어`, labelled KR), Danish (`Danish`, labelled DK), German (`German`, labelled DE), French (`French`, labelled FR), Lithuanian (`Lithuanian`, labelled LT), Polish (`Polish`, labelled PL), and Spanish (`Spanish`, labelled ES) show a `US` article in that category when none exists in the chosen language. The newsletter language list shows CN for `简中`, JP for `日本語`, KR for `한국어`, DK for `Danish`, DE for `German`, FR for `French`, LT for `Lithuanian`, PL for `Polish`, and ES for `Spanish`. Relative image and link URLs are rewritten to `OPS_SVR`, and `static/main.css` is inlined, because an email client does not resolve `/static/...` against the server. Nothing is sent until you preview and then choose send. Recipients are that family's active subscribers whose `l10n` equals the edition language. The subject line is the journal heading plus the family name and the family id. If the family row or its name is missing, the subject still includes the family id. Mail is not sent when `CI` or `GITHUB_ACTIONS` is set, or when `NEWSLETTER_DISABLE_SEND` is `1`. The sample `OPS_SVR` in `template.env.txt` is `http://127.0.0.1:5566`, the same address the listener uses by default (`OPS_SVR_HOST` `127.0.0.1`, `OPS_SVR_PORT` `5566`). If `OPS_SVR` is unset, newsletter links use that listener address (a wildcard host is written as `127.0.0.1`).

`/pub` on the operations server uses that same snapshot. `dry_run=1` (or `preview=1`) returns the HTML and does not send. A family admin is locked to their own family_id. A platform admin may pass `family_id`.

The three-generation page and the relationship page draw interactive HTML in the page using `st.iframe` with pyvis graphs. Names in the hover text are escaped. The three-generation graph and the relationship graph each place a generation on its own row, smaller generation numbers above larger ones. There is no PNG or SVG download. Relationship edges stay gray and are labeled with the relation type.

The retired personal-edition sample and CSV template are in `archive/personal-edition/`. A `data/me.csv` left on a machine is not read by this app and is not committed.

### Family Media

`pages/11_family_media.py` is for a signed-in platform admin (`users.is_admin` = 2), a family admin (`users.is_admin` = 1), or a family member (`users.is_admin` = 0). A visitor who is not signed in is sent back to the login page. A family admin or a family member sees only the `family_id` stored on that user. A platform admin picks a family. The grid loads members of that family. Links for living members are included once someone is logged in.

The page searches for a focus member. The search can be limited to members who have a link. Generations are the distance from the focus along `dad_id` and `mom_id`. Parents and grandparents are above the focus. Children are below. People in one generation are grouped by their parents, and a current spouse sits beside their partner. A relative with no link stays as a dimmed cell so the tree shape holds. Show only members with links drops those cells. The depth control includes 1 to 4 generations above and below the focus. The default is 2.

One cell is highlighted. Left and right move one cell in the same generation. Up and down move one generation and prefer a blood relative, a person whose id is the other's `dad_id` or `mom_id`. When that generation has no blood relative, the highlight stays in the same column. The on-screen Left, Right, Up, and Down buttons do the same move. The buttons use the Streamlit shortcuts `Left`, `Right`, `Up`, and `Down`. Those shortcuts stay quiet while a text field is focused, so the name search keeps the arrow keys. A key pressed while the page is still rerunning can be dropped. The next press after the page settles moves the highlight.

The highlighted cell shows that member's links. A YouTube address is an embedded player at `https://www.youtube-nocookie.com/embed/{id}`, and the player loads after Click to play. An image address is shown with `st.image`. A video file is shown with `st.video`. The browser fetches the image or the video. A social address (Facebook, Instagram, Threads, X, LinkedIn, or TikTok) is an icon, a caption, and an Open link. Any other address is a link card. Load preview reads the Open Graph title, description, and image when you ask for it, and stores the result in `link_preview_cache` (30 days for a successful read, 1 day for an error). The fetch allows `http` and `https` only, refuses a private, loopback, or link-local address, and checks redirects. It does not run while the page is rendering.

Each member can have more than one link. The rows are in `member_media`: `member_id`, `url`, `media_type` (`youtube`, `image`, `social`, `website`, `video`, or `other`), an optional `title`, and `sort_order`. The row with the lowest `sort_order` is the primary link and is stored on the member as `members.url`. Clearing that field removes the row. A blank value, `https://`, or `http://` is no link. Any other value must be `http` or `https`, with a host and no userinfo. The home search table shows `members.url` as a link. On the member update form in `pages/2_famMgmt.py`, a family admin edits links for their own family, and a platform admin edits links for any member. A family member can open Family Media. The link editor is on the member update form, which family admins and platform admins use.

`init_db()` creates `member_media` and `link_preview_cache`. It copies an existing `members.url` into `member_media` when the value is a real address. Placeholders and invalid URLs are skipped. `members.url` is not rewritten. The copy runs again safely: a URL that is already stored is left alone. `genesis.py` calls `init_db()` at setup, and the app calls it on startup. `TBL_MEMBER_MEDIA` names the link table (default `member_media`). `TBL_LINK_PREVIEWS` names the preview cache (default `link_preview_cache`).

CSV and JSON export of the members table write `members.url` and do not write the other rows in `member_media`. A valid URL on import is stored as `members.url` and as the first media row.

Created by [Michael Kao](https://github.com/mkaoy2k/fTrees).
