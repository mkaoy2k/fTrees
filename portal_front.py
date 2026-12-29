"""ASGI front layer for the FamilyTrees portal.

``www_app.py`` wraps ``fTrees.py`` with Streamlit's ``st.App``. This module
rewrites the homepage HTML for crawlers, serves robots.txt and sitemap.xml,
returns a real 404 for unknown paths, and adds the same public security
headers the journal and editor already send. Hostnames come from
``public_urls.portal_url()``. Nothing here names a production host.
"""
from __future__ import annotations

import gzip
import hashlib
import html
import os
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv

import seo
from portal_meta import portal_page_title
from public_urls import portal_url

_ROOT = Path(__file__).resolve().parent
_PAGES_DIR = _ROOT / "pages"

# Streamlit 1.66 serves the SPA shell for unknown paths. These prefixes and
# exact files are registered by the installed Streamlit server.
_STREAMLIT_FILE_PATHS = frozenset({
    "/favicon.png",
    "/index.html",
    "/manifest.json",
})

_TITLE = re.compile(r"<title\b[^>]*>.*?</title>", re.IGNORECASE | re.DOTALL)
_HEAD_CLOSE = re.compile(r"</head\s*>", re.IGNORECASE)
_HTML_OPEN = re.compile(r"<html\b([^>]*)>", re.IGNORECASE)
_HTML_LANG = re.compile(r"\blang\s*=", re.IGNORECASE)
_NOINDEX_META = re.compile(
    r"<meta\b[^>]*\bname\s*=\s*['\"]robots['\"][^>]*>",
    re.IGNORECASE,
)
_CANONICAL = re.compile(r"""<link\b[^>]*\brel\s*=\s*['"]canonical['"][^>]*>""", re.IGNORECASE)

_HEALTH_PATHS = frozenset({
    "/_stcore/health",
    "/_stcore/script-health-check",
})
_WEBSOCKET_PATHS = frozenset({
    "/_stcore/stream",
})

# Report-Only so a mismatch is logged and Streamlit is not blocked.
# Streamlit needs inline script/style, blob workers, and websocket
# connections. Family media loads http(s) images, video, and YouTube
# iframes. Pyvis graphs load vis-network from cdnjs inside srcdoc frames.
PORTAL_CSP_REPORT_ONLY = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' 'unsafe-eval' blob: https://cdnjs.cloudflare.com https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdnjs.cloudflare.com https://cdn.jsdelivr.net; "
    "font-src 'self' data:; "
    "img-src 'self' data: blob: http: https:; "
    "media-src 'self' blob: http: https:; "
    "frame-src 'self' blob: data: http: https:; "
    "connect-src 'self' ws: wss: http: https:; "
    "worker-src 'self' blob:; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'self'"
)

_DEFAULT_DESCRIPTION = (
    "Sign in to FamilyTrees to view or manage a family tree, including "
    "member relationships, birthdays, and shared family media."
)
_SEO_CACHE = {"key": None}


class _HeaderMap:
    """Case-insensitive header lookup for ``seo`` helpers."""

    def __init__(self, raw_headers):
        self._headers = {}
        for key, value in raw_headers or ():
            name = key.decode("latin-1") if isinstance(key, (bytes, bytearray)) else str(key)
            text = value.decode("latin-1") if isinstance(value, (bytes, bytearray)) else str(value)
            self._headers[name.lower()] = text

    def get(self, name, default=""):
        if not isinstance(name, str):
            return default
        return self._headers.get(name.lower(), default)


class AsgiRequest:
    """Minimal request object for ``seo.https_redirect_url``."""

    def __init__(self, scope):
        self.headers = _HeaderMap(scope.get("headers") or ())
        self.host = self.headers.get("host", "")
        path = scope.get("path") or "/"
        self.path = path if isinstance(path, str) and path else "/"
        query = scope.get("query_string") or b""
        self.query_string = query if isinstance(query, (bytes, bytearray)) else str(query).encode("latin-1")
        self.method = str(scope.get("method") or "GET").upper()
        self.is_secure = str(scope.get("scheme") or "").lower() == "https"
        self.scope = scope


def load_portal_env(dotenv_path=None):
    """Load the repo ``.env`` without overriding variables already set.

    ``fTrees.py`` calls ``load_dotenv()`` when a browser session runs the
    script. The front layer answers ``/``, ``/robots.txt``, ``/sitemap.xml``,
    and the HTTPS redirect before that, so ``www_app.py`` loads the same
    file at startup. Unit tests import this module and do not call this.
    """
    path = Path(dotenv_path) if dotenv_path is not None else _ROOT / ".env"
    load_dotenv(path, override=False)


def portal_brand():
    """Configured app name, or ``FamilyTrees``."""
    return (os.getenv("APP_NAME") or "").strip() or "FamilyTrees"


def _seo_cache_key():
    return (
        os.getenv("APP_NAME") or "",
        os.getenv("L10N") or "",
        os.getenv("L10N_FILE") or "",
        os.getenv("FT_SVR") or "",
    )


def _seo_bundle():
    """Title, description, and head tags, rebuilt when the public env changes."""
    key = _seo_cache_key()
    if _SEO_CACHE.get("key") != key:
        title = portal_page_title()
        _SEO_CACHE.clear()
        _SEO_CACHE.update({
            "key": key,
            "title": title,
            "safe_title": html.escape(title, quote=False),
            "tags": portal_head_tags(),
        })
    return _SEO_CACHE


def portal_page_description():
    """Homepage description for crawlers and social cards."""
    brand = portal_brand()
    if brand.casefold() == "familytrees":
        return _DEFAULT_DESCRIPTION
    return (
        f"Sign in to {brand} to view or manage a family tree, including "
        "member relationships, birthdays, and shared family media."
    )


def portal_canonical_url():
    """Absolute homepage URL from ``FT_SVR``, never from the Host header."""
    return portal_url().rstrip("/") + "/"


def portal_robots_txt():
    sitemap = portal_url().rstrip("/") + "/sitemap.xml"
    return "User-agent: *\nAllow: /\nSitemap: " + sitemap + "\n"


def portal_sitemap_xml():
    return seo.sitemap_xml([{"loc": portal_canonical_url()}])


def portal_json_ld():
    payload = {
        "@context": "https://schema.org",
        "@type": "WebApplication",
        "name": portal_brand(),
        "url": portal_canonical_url(),
        "description": portal_page_description(),
        "applicationCategory": "LifestyleApplication",
        "operatingSystem": "Any",
    }
    return seo.dump_json_ld(payload)


def portal_head_tags():
    """Escaped SEO tags inserted into the Streamlit shell."""
    title = html.escape(portal_page_title(), quote=True)
    description = html.escape(portal_page_description(), quote=True)
    canonical = html.escape(portal_canonical_url(), quote=True)
    site_name = html.escape(portal_brand(), quote=True)
    json_ld = portal_json_ld()
    return (
        f'<meta name="description" content="{description}">'
        f'<link rel="canonical" href="{canonical}">'
        f'<meta property="og:title" content="{title}">'
        f'<meta property="og:description" content="{description}">'
        f'<meta property="og:url" content="{canonical}">'
        '<meta property="og:type" content="website">'
        f'<meta property="og:site_name" content="{site_name}">'
        '<meta name="twitter:card" content="summary">'
        f'<meta name="twitter:title" content="{title}">'
        f'<meta name="twitter:description" content="{description}">'
        f'<script type="application/ld+json">{json_ld}</script>'
    )


def rewrite_portal_html(markup):
    """Return homepage HTML with one title and the public SEO tags.

    Existing ``<html lang>`` is kept. A missing lang becomes ``en``.
    Robots noindex tags are removed. Values are escaped.
    """
    text = "" if markup is None else str(markup)
    bundle = _seo_bundle()
    replacement = f"<title>{bundle['safe_title']}</title>"
    if _TITLE.search(text):
        seen = {"count": 0}

        def _keep_one(match):
            seen["count"] += 1
            return replacement if seen["count"] == 1 else ""

        text = _TITLE.sub(_keep_one, text)
    elif _HEAD_CLOSE.search(text):
        text = _HEAD_CLOSE.sub(lambda match: replacement + match.group(0), text, count=1)
    else:
        text = replacement + text

    def _ensure_lang(match):
        attrs = match.group(1) or ""
        if _HTML_LANG.search(attrs):
            return match.group(0)
        return f'<html lang="en"{attrs}>'

    if _HTML_OPEN.search(text):
        text = _HTML_OPEN.sub(_ensure_lang, text, count=1)

    text = _NOINDEX_META.sub("", text)
    text = _CANONICAL.sub("", text)
    tags = bundle["tags"]
    if _HEAD_CLOSE.search(text):
        text = _HEAD_CLOSE.sub(lambda match: tags + match.group(0), text, count=1)
    else:
        text = text + tags
    return text


def _decode_html_body(body, encoding):
    raw = body or b""
    codec = (encoding or "").strip().lower()
    if codec in {"gzip", "x-gzip"}:
        raw = gzip.decompress(raw)
    elif codec:
        raise ValueError(f"unsupported content encoding {encoding!r}")
    return raw.decode("utf-8")


def rewrite_portal_response_body(body, encoding=None):
    """Decompress if needed, rewrite HTML, and return UTF-8 bytes."""
    html_text = _decode_html_body(body, encoding)
    rewritten = rewrite_portal_html(html_text)
    return rewritten.encode("utf-8")


def portal_etag(body):
    digest = hashlib.sha256(body or b"").hexdigest()
    return f'"{digest}"'


def _normalize_path(path):
    text = path if isinstance(path, str) and path else "/"
    if not text.startswith("/"):
        text = "/" + text
    if text != "/" and text.endswith("/"):
        text = text.rstrip("/") or "/"
    return text


@lru_cache(maxsize=1)
def streamlit_route_prefixes():
    """Reserved Streamlit prefixes from the installed package."""
    prefixes = ["/_stcore", "/media", "/static", "/component", "/app/static", "/auth"]
    try:
        from streamlit.web.server.starlette.starlette_routes import (
            BASE_ROUTE_COMPONENT,
            BASE_ROUTE_CORE,
            BASE_ROUTE_MEDIA,
            BASE_ROUTE_STATIC,
        )
        prefixes = [
            f"/{BASE_ROUTE_CORE}",
            f"/{BASE_ROUTE_MEDIA}",
            f"/{BASE_ROUTE_STATIC}",
            f"/{BASE_ROUTE_COMPONENT}",
            "/app/static",
            "/auth",
        ]
    except Exception:
        pass
    return tuple(prefixes)


@lru_cache(maxsize=1)
def streamlit_exact_paths():
    """Exact Streamlit files and auth callback paths."""
    paths = set(_STREAMLIT_FILE_PATHS)
    paths.add("/oauth2callback")
    try:
        from streamlit.web.server.starlette import starlette_auth_routes as auth
        for name in ("_ROUTE_AUTH_LOGIN", "_ROUTE_AUTH_LOGOUT", "_ROUTE_OAUTH_CALLBACK"):
            value = getattr(auth, name, None)
            if isinstance(value, str) and value:
                paths.add("/" + value.lstrip("/"))
    except Exception:
        paths.update({"/auth/login", "/auth/logout"})
    try:
        from streamlit.file_util import get_static_dir
        static_dir = Path(get_static_dir())
        if static_dir.is_dir():
            for child in static_dir.iterdir():
                if child.is_file():
                    paths.add("/" + child.name)
    except Exception:
        pass
    return frozenset(paths)


def multipage_slugs(pages_dir=None):
    """URL path segments Streamlit derives from ``pages/*.py`` filenames."""
    directory = Path(pages_dir) if pages_dir is not None else _PAGES_DIR
    slugs = set()
    if not directory.is_dir():
        return slugs
    try:
        from streamlit.source_util import page_icon_and_name
    except Exception:
        page_icon_and_name = None
    for script in directory.glob("*.py"):
        name = ""
        if page_icon_and_name is not None:
            try:
                _icon, name = page_icon_and_name(script)
            except Exception:
                name = ""
        if not name:
            stem = script.stem
            name = re.sub(r"^[0-9]*[_ -]*", "", stem)
        name = str(name or "").strip()
        if name:
            slugs.add(name)
    return slugs


@lru_cache(maxsize=1)
def _default_multipage_slugs():
    return frozenset(multipage_slugs())


def is_streamlit_internal_path(path):
    normalized = _normalize_path(path)
    if normalized in streamlit_exact_paths():
        return True
    for prefix in streamlit_route_prefixes():
        if normalized == prefix or normalized.startswith(prefix + "/"):
            return True
    return False


def is_known_portal_path(path, pages_dir=None):
    """True when Streamlit should handle this path (homepage, page, or asset)."""
    normalized = _normalize_path(path)
    if normalized == "/":
        return True
    if is_streamlit_internal_path(normalized):
        return True
    slug = normalized.lstrip("/")
    if "/" in slug:
        return False
    slugs = _default_multipage_slugs() if pages_dir is None else multipage_slugs(pages_dir)
    return slug in slugs


def _header_value(headers, name):
    target = name.lower().encode("latin-1")
    for key, value in headers or ():
        if key.lower() == target:
            return value.decode("latin-1")
    return ""


def _drop_headers(headers, names):
    blocked = {name.lower().encode("latin-1") for name in names}
    return [(key, value) for key, value in headers or () if key.lower() not in blocked]


def _set_header(headers, name, value):
    key = name.lower().encode("latin-1")
    encoded = value.encode("latin-1") if isinstance(value, str) else value
    kept = [(item_key, item_value) for item_key, item_value in headers if item_key.lower() != key]
    kept.append((key, encoded))
    return kept


def portal_security_header_pairs(request):
    """Header pairs for a public portal response. Never sets noindex."""
    pairs = [
        (b"x-content-type-options", b"nosniff"),
        (b"referrer-policy", b"strict-origin-when-cross-origin"),
        (b"x-frame-options", b"SAMEORIGIN"),
        (b"content-security-policy-report-only", PORTAL_CSP_REPORT_ONLY.encode("latin-1")),
        (b"permissions-policy", seo.PERMISSIONS_POLICY.encode("latin-1")),
    ]
    if seo.request_is_https(request):
        pairs.append((b"strict-transport-security", seo.HSTS_VALUE.encode("latin-1")))
    return pairs


def apply_portal_security_headers(headers, request):
    updated = list(headers or ())
    for key, value in portal_security_header_pairs(request):
        updated = _set_header(updated, key.decode("latin-1"), value)
    # Never advertise noindex, even if an inner response tried to.
    updated = [
        (key, value)
        for key, value in updated
        if key.lower() != b"x-robots-tag"
    ]
    return updated


def _is_websocket_request(scope):
    if scope.get("type") == "websocket":
        return True
    headers = _HeaderMap(scope.get("headers") or ())
    upgrade = headers.get("upgrade", "").lower()
    connection = headers.get("connection", "").lower()
    path = _normalize_path(scope.get("path") or "/")
    return upgrade == "websocket" or "upgrade" in connection or path in _WEBSOCKET_PATHS


def encoded_request_path(scope):
    """Percent-encoded path for a Location header.

    ASGI ``scope["path"]`` is decoded, so a non-ASCII path cannot be placed
    in a latin-1 header and a decoded ``%3F`` would change the URL. Prefer
    ``raw_path``, which is the original request target without the query.
    """
    raw = scope.get("raw_path")
    if isinstance(raw, (bytes, bytearray)) and raw.startswith(b"/"):
        path = raw.split(b"?", 1)[0]
        try:
            return path.decode("ascii")
        except UnicodeDecodeError:
            pass
    path = scope.get("path") or "/"
    if not isinstance(path, str) or not path:
        path = "/"
    if not path.startswith("/"):
        path = "/" + path
    return quote(path, safe="/")


def portal_https_redirect_url(scope):
    """HTTPS Location for a public HTTP GET/HEAD, or ``None``."""
    if scope.get("type") != "http":
        return None
    if _is_websocket_request(scope):
        return None
    path = _normalize_path(scope.get("path") or "/")
    if path in _HEALTH_PATHS:
        return None
    request = AsgiRequest(scope)
    request.path = encoded_request_path(scope)
    return seo.https_redirect_url(request, portal_url())


def _accepts_html(scope):
    accept = _HeaderMap(scope.get("headers") or ()).get("accept", "*/*").lower()
    return "text/html" in accept


def _not_found_body(scope):
    if _accepts_html(scope):
        body = (
            "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<title>Not found</title></head><body><h1>Not found</h1>"
            "<p><a href=\"/\">Back to home</a></p></body></html>"
        )
        return body.encode("utf-8"), "text/html; charset=utf-8"
    return b"Not found\n", "text/plain; charset=utf-8"


async def _send_response(send, status, headers, body, method):
    payload = body or b""
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": headers,
    })
    if method == "HEAD":
        await send({"type": "http.response.body", "body": b"", "more_body": False})
        return
    await send({"type": "http.response.body", "body": payload, "more_body": False})


def _response_headers(content_type, body, request, extra=None):
    headers = [
        (b"content-type", content_type.encode("latin-1")),
        (b"content-length", str(len(body or b"")).encode("latin-1")),
        (b"cache-control", b"public, max-age=300"),
    ]
    if extra:
        headers.extend(extra)
    return apply_portal_security_headers(headers, request)


class PortalFrontMiddleware:
    """Pure ASGI middleware in front of the Streamlit portal."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = AsgiRequest(scope)
        method = request.method
        path = _normalize_path(scope.get("path") or "/")

        redirect = portal_https_redirect_url(scope)
        if redirect:
            headers = apply_portal_security_headers(
                [
                    (b"location", redirect.encode("latin-1")),
                    (b"content-length", b"0"),
                    (b"cache-control", b"no-cache"),
                ],
                request,
            )
            await _send_response(send, 301, headers, b"", method)
            return

        if path == "/robots.txt" and method in {"GET", "HEAD"}:
            body = portal_robots_txt().encode("utf-8")
            headers = _response_headers("text/plain; charset=utf-8", body, request)
            await _send_response(send, 200, headers, body, method)
            return

        if path == "/sitemap.xml" and method in {"GET", "HEAD"}:
            body = portal_sitemap_xml().encode("utf-8")
            headers = _response_headers("application/xml; charset=utf-8", body, request)
            await _send_response(send, 200, headers, body, method)
            return

        if path in {"/robots.txt", "/sitemap.xml"}:
            body, content_type = b"Method not allowed\n", "text/plain; charset=utf-8"
            headers = _response_headers(content_type, body, request)
            await _send_response(send, 405, headers, body, method)
            return

        if not is_known_portal_path(path):
            body, content_type = _not_found_body(scope)
            headers = _response_headers(content_type, body, request)
            headers = _set_header(headers, "cache-control", "no-cache")
            await _send_response(send, 404, headers, body, method)
            return

        if path == "/" and method in {"GET", "HEAD"}:
            await self._rewrite_homepage(scope, receive, send, request)
            return

        await self._passthrough_with_headers(scope, receive, send, request)

    async def _passthrough_with_headers(self, scope, receive, send, request):
        path = _normalize_path(scope.get("path") or "/")
        # Hashed Streamlit bundles are not documents. Leaving their headers
        # unchanged keeps cache validators and avoids re-parsing CSP on every
        # module the login page loads.
        skip_headers = path.startswith("/static/") or path.startswith("/media/")

        async def send_wrapper(message):
            if message["type"] == "http.response.start" and not skip_headers:
                headers = apply_portal_security_headers(message.get("headers") or [], request)
                message = dict(message)
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_wrapper)

    async def _rewrite_homepage(self, scope, receive, send, request):
        method = request.method
        inner_scope = dict(scope)
        inner_scope["method"] = "GET"
        inner_headers = _drop_headers(
            scope.get("headers") or [],
            ("range", "if-none-match", "if-modified-since", "if-range", "accept-encoding"),
        )
        inner_headers.append((b"accept-encoding", b"identity"))
        inner_scope["headers"] = inner_headers

        start = {"status": 200, "headers": []}
        chunks = []

        async def capture(message):
            if message["type"] == "http.response.start":
                start["status"] = message.get("status", 200)
                start["headers"] = list(message.get("headers") or [])
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body") or b"")

        await self.app(inner_scope, receive, capture)
        status = int(start["status"] or 200)
        headers = list(start["headers"])
        body = b"".join(chunks)
        content_type = _header_value(headers, "content-type").lower()

        if status != 200 or "text/html" not in content_type:
            headers = apply_portal_security_headers(headers, request)
            await send({"type": "http.response.start", "status": status, "headers": headers})
            if method == "HEAD":
                await send({"type": "http.response.body", "body": b"", "more_body": False})
                return
            await send({"type": "http.response.body", "body": body, "more_body": False})
            return

        encoding = _header_value(headers, "content-encoding")
        try:
            rewritten = rewrite_portal_response_body(body, encoding or None)
        except (OSError, ValueError, UnicodeDecodeError):
            headers = apply_portal_security_headers(headers, request)
            await send({"type": "http.response.start", "status": status, "headers": headers})
            if method == "HEAD":
                await send({"type": "http.response.body", "body": b"", "more_body": False})
                return
            await send({"type": "http.response.body", "body": body, "more_body": False})
            return

        etag = portal_etag(rewritten)
        inm = request.headers.get("if-none-match", "")
        headers = _drop_headers(
            headers,
            (
                "content-length",
                "content-encoding",
                "etag",
                "last-modified",
                "accept-ranges",
                "content-range",
                "transfer-encoding",
            ),
        )
        headers = _set_header(headers, "content-type", "text/html; charset=utf-8")
        headers = _set_header(headers, "etag", etag)
        headers = _set_header(headers, "cache-control", "no-cache")
        headers = apply_portal_security_headers(headers, request)

        if inm and etag in {part.strip() for part in inm.split(",")}:
            headers = _drop_headers(headers, ("content-length",))
            await send({"type": "http.response.start", "status": 304, "headers": headers})
            await send({"type": "http.response.body", "body": b"", "more_body": False})
            return

        headers = _set_header(headers, "content-length", str(len(rewritten)))
        await send({"type": "http.response.start", "status": 200, "headers": headers})
        if method == "HEAD":
            await send({"type": "http.response.body", "body": b"", "more_body": False})
            return
        await send({"type": "http.response.body", "body": rewritten, "more_body": False})
