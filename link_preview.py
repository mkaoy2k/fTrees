"""Open Graph cards for a member's website, fetched only on request.

The page does not fetch during render. A preview is stored in
``link_preview_cache`` and reused until it expires. Member URLs are
untrusted: only public http(s) hosts are fetched, each redirect is checked
again, and the body is capped.
"""
import hashlib
import ipaddress
import socket
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

from db_connection import db_tables, get_db_connection, quote_ident
from media_urls import normalize_member_url

OK_TTL = timedelta(days=30)
ERROR_TTL = timedelta(days=1)
MAX_BYTES = 1_000_000
MAX_REDIRECTS = 3
TIMEOUT_SECONDS = 5
USER_AGENT = "fTrees-link-preview"

_BLOCKED_HOSTS = frozenset({
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
})


def _as_utc_naive(moment):
    if moment is None:
        moment = datetime.now(timezone.utc)
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
    return moment


def is_public_ip(value) -> bool:
    """True when an address is a global unicast address."""
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    if mapped is not None:
        address = mapped
    return bool(address.is_global) and not address.is_multicast


def _hostname_blocked(host: str) -> bool:
    host = (host or "").lower().rstrip(".")
    if not host or host in _BLOCKED_HOSTS:
        return True
    return host.endswith(".localhost") or host.endswith(".local") or host.endswith(".internal")


def public_http_target(url, resolve):
    """Return ``(url, host)`` when every resolved address is public, else None."""
    try:
        normalized = normalize_member_url(url)
    except ValueError:
        return None
    if not normalized:
        return None
    parsed = urlparse(normalized)
    host = (parsed.hostname or "").lower().rstrip(".")
    if _hostname_blocked(host):
        return None
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        literal = ipaddress.ip_address(host)
        addresses = [str(literal)]
    except ValueError:
        try:
            addresses = list(resolve(host, port))
        except OSError:
            return None
    if not addresses or not all(is_public_ip(item) for item in addresses):
        return None
    return normalized, host


def default_resolve(host, port):
    """IP addresses for ``host``. Tests pass their own resolver."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [item[4][0] for item in infos]


class _OpenGraph(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.document_title = ""
        self.description = ""
        self.image = ""
        self._in_title = False
        self._title_parts = []

    def handle_starttag(self, tag, attrs):
        attr = {str(key).lower(): value or "" for key, value in attrs}
        if tag.lower() == "title" and not self.title:
            self._in_title = True
            self._title_parts = []
        if tag.lower() != "meta":
            return
        key = (attr.get("property") or attr.get("name") or "").strip().lower()
        content = (attr.get("content") or "").strip()
        if not content:
            return
        if key == "og:title":
            self.title = content
        elif key in {"og:description", "description"} and not self.description:
            self.description = content
        elif key == "og:image" and not self.image:
            self.image = content

    def handle_data(self, data):
        if self._in_title:
            self._title_parts.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "title" and self._in_title:
            self._in_title = False
            self.document_title = "".join(self._title_parts).strip()


def parse_open_graph(body, page_url, resolve):
    """Title, description, and a public image URL from an HTML body."""
    if isinstance(body, bytes):
        text = body.decode("utf-8", errors="replace")
    else:
        text = body or ""
    parser = _OpenGraph()
    try:
        parser.feed(text[:MAX_BYTES])
        parser.close()
    except Exception:
        return {"title": "", "description": "", "image_url": None}
    image = None
    if parser.image:
        absolute = urljoin(page_url, parser.image.strip())
        checked = public_http_target(absolute, resolve)
        if checked:
            image = checked[0]
    return {
        "title": (parser.title or parser.document_title)[:300],
        "description": parser.description[:500],
        "image_url": image,
    }


def _default_open(url, timeout):
    import requests

    response = requests.get(
        url,
        timeout=timeout,
        allow_redirects=False,
        stream=True,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
    )
    try:
        payload = response.raw.read(MAX_BYTES, decode_content=True) or b""
        return response.status_code, {key.lower(): value for key, value in response.headers.items()}, payload
    finally:
        response.close()


def fetch_link_preview(url, *, resolve=None, opener=None, timeout=TIMEOUT_SECONDS, max_redirects=MAX_REDIRECTS):
    """Fetch one page and return a preview dict. Never raises for a bad URL.

    ``opener(url, timeout)`` returns ``(status, headers, body)`` and must not
    follow redirects. ``resolve(host, port)`` returns IP strings.
    """
    resolve = resolve or default_resolve
    opener = opener or _default_open
    current = url
    try:
        for _hop in range(max_redirects + 1):
            checked = public_http_target(current, resolve)
            if not checked:
                return _error(url)
            current = checked[0]
            status, headers, body = opener(current, timeout)
            if status in {301, 302, 303, 307, 308}:
                location = headers.get("location") or headers.get("Location")
                if not location:
                    return _error(url)
                current = urljoin(current, location.strip())
                continue
            if status != 200:
                return _error(url)
            parsed = parse_open_graph(body or b"", current, resolve)
            return {
                "url": current,
                "status": "ok",
                "title": parsed["title"],
                "description": parsed["description"],
                "image_url": parsed["image_url"],
            }
    except Exception:
        return _error(url)
    return _error(url)


def _error(url):
    try:
        shown = normalize_member_url(url)
    except ValueError:
        shown = None
    return {
        "url": shown,
        "status": "error",
        "title": "",
        "description": "",
        "image_url": None,
    }


def _url_hash(url) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def _table():
    return quote_ident(db_tables["link_previews"])


def _fresh(row, now):
    fetched = row.get("fetched_at")
    if fetched is None:
        return False
    if getattr(fetched, "tzinfo", None) is not None:
        fetched = fetched.astimezone(timezone.utc).replace(tzinfo=None)
    limit = OK_TTL if row.get("status") == "ok" else ERROR_TTL
    return now - fetched < limit


def cached_preview(url, *, now=None):
    """Stored preview when it is still fresh, else None."""
    try:
        normalized = normalize_member_url(url)
    except ValueError:
        return None
    if not normalized:
        return None
    moment = _as_utc_naive(now)
    with get_db_connection() as conn:
        row = conn.execute(
            f"SELECT * FROM {_table()} WHERE url_hash = %s",
            (_url_hash(normalized),),
        ).fetchone()
    if not row or not _fresh(dict(row), moment):
        return None
    return dict(row)


def store_preview(url, preview, *, now=None):
    """Insert or replace the cache row for ``url``. Returns the stored row."""
    normalized = normalize_member_url(url)
    if not normalized:
        raise ValueError("no link to cache")
    moment = _as_utc_naive(now)
    status = preview.get("status") if preview.get("status") in {"ok", "error"} else "error"
    payload = (
        _url_hash(normalized),
        normalized,
        (preview.get("title") or "")[:300] or None,
        (preview.get("description") or "")[:500] or None,
        preview.get("image_url"),
        status,
        moment,
    )
    with get_db_connection() as conn:
        conn.execute(
            f"""
            INSERT INTO {_table()} (
                url_hash, url, title, description, image_url, status, fetched_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (url_hash) DO UPDATE SET
                url = EXCLUDED.url,
                title = EXCLUDED.title,
                description = EXCLUDED.description,
                image_url = EXCLUDED.image_url,
                status = EXCLUDED.status,
                fetched_at = EXCLUDED.fetched_at
            """,
            payload,
        )
        row = conn.execute(
            f"SELECT * FROM {_table()} WHERE url_hash = %s",
            (payload[0],),
        ).fetchone()
    return dict(row) if row else None


def refresh_preview(url, *, resolve=None, opener=None, now=None):
    """Fetch ``url`` with the SSRF checks and store the result."""
    preview = fetch_link_preview(url, resolve=resolve, opener=opener)
    if not preview.get("url"):
        preview = dict(preview)
        try:
            preview["url"] = normalize_member_url(url)
        except ValueError:
            preview["url"] = None
    if not preview.get("url"):
        return preview
    return store_preview(preview["url"], preview, now=now)
