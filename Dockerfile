FROM python:3.13.17-slim

WORKDIR /fts

# Dependencies are installed before the application source so edits to
# the app do not rebuild the package layer.
COPY requirements.txt .
# Compose runs PostgreSQL 16. python:3.13-slim is Debian, whose default
# postgresql-client is newer and can emit SET transaction_timeout, which
# PostgreSQL 16 rejects during pg_restore. Install the PostgreSQL 16 client
# so pg_dump and pg_restore match the server.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && . /etc/os-release \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-16 \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 1000 appuser

COPY . .

# Exports land under /fts/data. The database is PostgreSQL, not a file here.
# Secrets are not copied into the image; pass them at runtime:
#   docker run --env-file .env -p 8501:8501 -v "$PWD/data:/fts/data" <image>
# The process runs as uid 1000. A bind-mounted data directory must be
# writable by that user (chown 1000:1000 on the host). A Docker-managed
# volume is created root-owned and is not writable until it is chowned.
RUN mkdir -p /fts/data \
    && chown -R appuser:appuser /fts

VOLUME ["/fts/data"]

USER appuser

EXPOSE 8501

# Headless: the container must not try to open a browser.
ENV STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_SERVER_ADDRESS=0.0.0.0 \
    STREAMLIT_SERVER_PORT=8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=3)"]

# www_app.py wraps fTrees.py with st.App (SEO, robots, 404, headers).
# Rollback: streamlit run ./fTrees.py --server.address=0.0.0.0 --server.port=8501 --server.headless=true
CMD ["streamlit", "run", "./www_app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true"]
