"""Public SEO and response headers for the journal and the article editor.

Hostnames come from ``public_urls``. Nothing here names a production host.
"""
import html
import json
import re
from urllib.parse import urlparse
from xml.sax.saxutils import escape

from public_urls import editor_public_url, journal_public_url

# Pages a crawler should read. Token and admin endpoints stay out.
PUBLIC_PATHS = (
    "/",
    "/articles",
    "/faq",
    "/about",
    "/privacy",
    "/terms",
    "/contact",
    "/feedback",
)

# Still reachable. Listed so a crawler does not treat them as content.
ROBOTS_DISALLOW = (
    "/pub",
    "/verify-email",
    "/reset-password",
    "/setL10N",
    "/subscribe",
)

_DESC_FIELDS = {
    "home": "META_DESC_HOME",
    "faq": "META_DESC_FAQ",
    "about": "META_DESC_ABOUT",
    "privacy": "META_DESC_PRIVACY",
    "terms": "META_DESC_TERMS",
    "contact": "META_DESC_CONTACT",
    "feedback": "META_DESC_FEEDBACK",
    "article": "META_DESC_ARTICLE",
    "articles": "META_DESC_ARTICLES",
}

_ENDPOINTS = {
    "home": "home",
    "faq": "faq",
    "about": "about",
    "privacy": "privacy",
    "terms": "terms",
    "contact": "contact",
    "feedback": "feedback",
    "article": "article",
    "articles": "articles",
}

_OG_LOCALE = {
    "en": "en_US",
    "zh-Hant": "zh_TW",
    "zh-CN": "zh_CN",
    "ja": "ja_JP",
    "ko": "ko_KR",
    "da": "da_DK",
    "de": "de_DE",
    "fr": "fr_FR",
    "lt": "lt_LT",
    "pl": "pl_PL",
    "es": "es_ES",
}

_IFRAME = re.compile(
    r"<iframe\b([^>]*?)(?:/>|>)(?:\s*</iframe>)?",
    re.IGNORECASE,
)
_SRC = re.compile(r"""\bsrc\s*=\s*(['"])(.*?)\1""", re.IGNORECASE)
_LOADING = re.compile(r"""\bloading\s*=\s*(['"]).*?\1""", re.IGNORECASE)
_TAGS = re.compile(r"<[^>]+>")
_BR = re.compile(r"<br\s*/?>", re.IGNORECASE)
_SPACE = re.compile(r"\s+")
# Drop the whole block, including CSS or script text. Tag stripping alone
# would leave ``.class { ... }`` in a meta description or article summary.
_STYLE_OR_SCRIPT = re.compile(
    r"<(style|script)\b[^>]*>.*?</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_STYLE_OR_SCRIPT_OPEN = re.compile(
    r"<(style|script)\b[^>]*>.*",
    re.IGNORECASE | re.DOTALL,
)
_PROTO_HTTPS = re.compile(r"(?i)(?:^|[;,])\s*proto\s*=\s*https\b")
_PROTO_HTTP = re.compile(r"(?i)(?:^|[;,])\s*proto\s*=\s*http\b")
_LOCAL_HTTP_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_SAFE_REDIRECT_METHODS = frozenset({"GET", "HEAD"})
# github.com/OWNER/REPO/blob/BRANCH/PATH?raw=true is a file view, not an image.
_GITHUB_BLOB_RAW = re.compile(
    r"^https?://github\.com/([^/]+)/([^/]+)/blob/([^/]+)/([^?]+)\?raw=true$",
    re.IGNORECASE,
)

HSTS_VALUE = "max-age=31536000"


def _cf_visitor_scheme(value):
    """Scheme from Cloudflare's ``CF-Visitor`` header, or ``None``."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        payload = json.loads(value)
    except (ValueError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    scheme = payload.get("scheme")
    if not isinstance(scheme, str):
        return None
    text = scheme.strip().lower()
    return text or None


def _cf_visitor_https(value):
    """True when Cloudflare's ``CF-Visitor`` header says the scheme is https."""
    return _cf_visitor_scheme(value) == "https"


def request_is_https(req):
    """True when the client used HTTPS or a proxy forwarded that scheme.

    The journal and the editor listen on HTTP. Cloudflare Tunnel terminates
    TLS and should send ``X-Forwarded-Proto: https``, ``Forwarded``, or
    ``CF-Visitor``.
    """
    if getattr(req, "is_secure", False):
        return True
    headers = getattr(req, "headers", None)
    if headers is None:
        return False
    forwarded = headers.get("X-Forwarded-Proto", "")
    if isinstance(forwarded, str) and forwarded.split(",")[0].strip().lower() == "https":
        return True
    standard = headers.get("Forwarded", "")
    if isinstance(standard, str) and _PROTO_HTTPS.search(standard):
        return True
    if _cf_visitor_https(headers.get("CF-Visitor", "")):
        return True
    return False


def proxy_indicates_http(req):
    """True when a proxy header explicitly says the client used HTTP.

    ``X-Forwarded-Proto: http``, ``Forwarded`` with ``proto=http``, or
    ``CF-Visitor`` ``{"scheme":"http"}``. A missing header is not enough:
    local listeners speak HTTP without a proxy.
    """
    headers = getattr(req, "headers", None)
    if headers is None:
        return False
    forwarded = headers.get("X-Forwarded-Proto", "")
    if isinstance(forwarded, str) and forwarded.split(",")[0].strip().lower() == "http":
        return True
    standard = headers.get("Forwarded", "")
    if isinstance(standard, str) and _PROTO_HTTP.search(standard):
        return True
    return _cf_visitor_scheme(headers.get("CF-Visitor", "")) == "http"


def request_hostname(req):
    """Hostname without a port. ``request.host`` keeps a non-standard port."""
    raw = str(getattr(req, "host", "") or "").strip().lower()
    if raw.startswith("["):
        end = raw.find("]")
        if end > 1:
            return raw[1:end]
    return raw.split(":", 1)[0]


def https_public_origin(public_url):
    """``https://host`` origin when ``public_url`` is configured with https.

    Returns ``(origin, hostname)``. A non-https URL, a blank host, or a
    local hostname yields ``(None, None)`` so the apps do not redirect.
    """
    if not isinstance(public_url, str) or not public_url.strip():
        return None, None
    parsed = urlparse(public_url.strip())
    if parsed.scheme.lower() != "https":
        return None, None
    host = (parsed.hostname or "").strip().lower()
    if not host or host in _LOCAL_HTTP_HOSTS:
        return None, None
    if parsed.port and parsed.port != 443:
        netloc = f"[{host}]:{parsed.port}" if ":" in host else f"{host}:{parsed.port}"
    elif ":" in host:
        netloc = f"[{host}]"
    else:
        netloc = host
    return f"https://{netloc}", host


def _request_path(req):
    path = getattr(req, "path", None)
    text = path if isinstance(path, str) and path else "/"
    if not text.startswith("/"):
        text = "/" + text
    return text


def _request_query_suffix(req):
    raw = getattr(req, "query_string", b"") or b""
    if isinstance(raw, bytes):
        text = raw.decode("latin-1")
    else:
        text = str(raw)
    if not text:
        return ""
    return "?" + text


def https_redirect_url(req, public_url):
    """HTTPS URL for a public HTTP request, or ``None`` when no redirect.

    Redirect only when all of these hold:

    * the method is GET or HEAD (a 301 on POST can drop the body);
    * :func:`request_is_https` is false;
    * a proxy header explicitly indicates ``http``;
    * the request host matches the configured public host from an
      ``https://`` URL.

    The Location uses that configured origin, plus the request path and
    query string. The request ``Host`` is never copied into the redirect,
    so a mismatched or injected host cannot open-redirect.
    """
    method = str(getattr(req, "method", "GET") or "GET").upper()
    if method not in _SAFE_REDIRECT_METHODS:
        return None
    if request_is_https(req):
        return None
    if not proxy_indicates_http(req):
        return None
    origin, public_host = https_public_origin(public_url)
    if not origin or not public_host:
        return None
    host = request_hostname(req)
    if not host or host in _LOCAL_HTTP_HOSTS or host != public_host:
        return None
    return origin + _request_path(req) + _request_query_suffix(req)


# Report-Only so a mismatch is logged and nothing on the page is blocked.
# Journal: Bootstrap 4, jQuery, and Popper from the CDNs in layout.html;
# inline style and script already on those pages; Google Fonts on /feedback;
# article images and leftover iframes may be any http(s) URL; YouTube plays
# from youtube.com or youtube-nocookie.com after the click-to-play control.
JOURNAL_CSP_REPORT_ONLY = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://code.jquery.com https://cdnjs.cloudflare.com https://maxcdn.bootstrapcdn.com; "
    "style-src 'self' 'unsafe-inline' https://maxcdn.bootstrapcdn.com https://fonts.googleapis.com; "
    "font-src 'self' data: https://fonts.gstatic.com https://fonts.googleapis.com; "
    "img-src 'self' data: http: https:; "
    "media-src 'self' http: https:; "
    "frame-src 'self' http: https:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'self'"
)

# Editor pages load no CDN, font, or third-party frame. Inline style, JSON-LD,
# the editor script, and the delete confirm handler still need 'unsafe-inline'.
EDITOR_CSP_REPORT_ONLY = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'self'"
)

# Features neither site uses. fullscreen, autoplay, encrypted-media,
# picture-in-picture, accelerometer, and gyroscope stay unrestricted so a
# YouTube embed on the journal can still use them.
PERMISSIONS_POLICY = (
    "camera=(), microphone=(), geolocation=(), payment=(), usb=(), "
    "midi=(), magnetometer=(), display-capture=(), "
    "interest-cohort=(), browsing-topics=()"
)

_CSP_BY_SITE = {
    "journal": JOURNAL_CSP_REPORT_ONLY,
    "editor": EDITOR_CSP_REPORT_ONLY,
}


def apply_public_security_headers(response, req, site="journal"):
    """Headers for a public site. Does not set ``X-Robots-Tag``.

    ``site`` is ``journal`` (FamilyTreesOps) or ``editor`` (article editor).
    CSP is Report-Only. Permissions-Policy is enforced.
    """
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    if request_is_https(req):
        response.headers["Strict-Transport-Security"] = HSTS_VALUE
    try:
        csp = _CSP_BY_SITE[site]
    except KeyError as exc:
        raise ValueError(f"unknown security-header site {site!r}") from exc
    response.headers["Content-Security-Policy-Report-Only"] = csp
    response.headers["Permissions-Policy"] = PERMISSIONS_POLICY
    return response


def canonical_url(path="/"):
    """Absolute public URL for one path on the journal."""
    origin = journal_public_url()
    text = path if isinstance(path, str) and path.startswith("/") else "/" + str(path or "")
    if text != "/" and text.endswith("/"):
        text = text.rstrip("/")
    return origin + text


def site_image_url():
    return canonical_url("/static/og-cover.png")


def _catalog(loc, key, fallback):
    value = loc.get(key) if isinstance(loc, dict) else None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return fallback


def plain_text(value, limit=160):
    """Visible text for a meta description, shortened to one snippet.

    Entities are decoded first so stored ``&lt;p&gt;`` becomes a tag and
    is then stripped. ``<style>`` and ``<script>`` blocks are removed with
    their contents before tags are stripped, so CSS never appears in the
    excerpt. Article list summaries and newsletter-related excerpts that
    call this helper get the same treatment.
    """
    text = "" if value is None else str(value)
    text = html.unescape(text)
    text = _STYLE_OR_SCRIPT.sub(" ", text)
    text = _STYLE_OR_SCRIPT_OPEN.sub(" ", text)
    # Drop <br> before the general tag strip so a plain-text "<3<br>"
    # cannot be read as one tag that swallows the heart.
    text = _BR.sub(" ", text)
    text = _TAGS.sub(" ", text)
    text = html.unescape(text)
    text = _SPACE.sub(" ", text).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].strip()
    if len(cut) < limit // 2:
        cut = text[:limit].rstrip()
    return cut.rstrip(".,;:") + "..."


def _github_raw_media(url):
    """Image host for a GitHub blob link that asks for the raw file.

    ``github.com/OWNER/REPO/blob/BRANCH/PATH?raw=true`` becomes
    ``raw.githubusercontent.com/OWNER/REPO/BRANCH/PATH``. Other URLs,
    including a blob link without ``?raw=true``, are left unchanged.
    """
    match = _GITHUB_BLOB_RAW.match(url)
    if not match:
        return None
    owner, repo, branch, path = match.groups()
    return f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{path}"


def _absolute_media(url):
    text = str(url or "").strip()
    if not text:
        return site_image_url()
    raw = _github_raw_media(text)
    if raw:
        return raw
    if text.startswith(("http://", "https://")):
        return text
    if "://" in text or text.lower().startswith("javascript:"):
        return site_image_url()
    return canonical_url(text if text.startswith("/") else "/" + text)


def _lastmod(value):
    if value is None:
        return None
    if hasattr(value, "strftime"):
        try:
            return value.strftime("%Y-%m-%d")
        except (TypeError, ValueError):
            return None
    text = str(value).strip()
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return text[:10]
    return None


def robots_txt(sitemap_url):
    lines = ["User-agent: *", "Allow: /"]
    for path in ROBOTS_DISALLOW:
        lines.append(f"Disallow: {path}")
    lines.append("")
    lines.append(f"Sitemap: {sitemap_url}")
    lines.append("")
    return "\n".join(lines)


def editor_robots_txt():
    """Crawlers may read the editor site, including `/`.

    :func:`robots_txt` is the journal file. The editor file also allows
    the site and names the editor sitemap. An anonymous request for `/`
    redirects to `/login`, and the signed-in editor page carries
    `<meta name="robots" content="noindex">`, so admin content stays out
    of search results.
    """
    sitemap_url = editor_public_url() + "/sitemap.xml"
    return "User-agent: *\nAllow: /\nSitemap: " + sitemap_url + "\n"


def editor_sitemap_entries():
    """Public editor URLs. Anonymous `/` redirects to the login page."""
    return [{"loc": editor_public_url() + "/login"}]


def editor_login_json_ld(name, description, page_url, image=None):
    """JSON-LD for the public article-editor login page."""
    payload = {
        "@context": "https://schema.org",
        "@type": "WebApplication",
        "name": name,
        "url": page_url,
        "description": description,
        "applicationCategory": "BusinessApplication",
        "operatingSystem": "Any",
    }
    if image:
        payload["image"] = image
    return dump_json_ld(payload)


def sitemap_xml(entries):
    """Sitemap document. ``entries`` are ``{"loc", "lastmod"}`` dicts."""
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for entry in entries:
        loc = escape(str(entry.get("loc") or ""), {'"': "&quot;"})
        lines.append("  <url>")
        lines.append(f"    <loc>{loc}</loc>")
        lastmod = entry.get("lastmod")
        if lastmod:
            lines.append(f"    <lastmod>{escape(str(lastmod))}</lastmod>")
        lines.append("  </url>")
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


def dump_json_ld(payload):
    """JSON-LD safe to place in a script tag."""
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )


def _website_node(site_name, description, page_url, html_lang, image):
    return {
        "@type": "WebSite",
        "name": site_name,
        "url": canonical_url("/"),
        "description": description,
        "inLanguage": html_lang or "en",
        "image": image,
        "publisher": {
            "@type": "Organization",
            "name": site_name,
            "url": canonical_url("/"),
        },
    }


def _article_node(article, description, page_url, html_lang, image, site_name):
    headline = str(article.get("title") or "").strip() or "Article"
    node = {
        "@type": "BlogPosting",
        "headline": headline,
        "description": description,
        "mainEntityOfPage": page_url,
        "url": page_url,
        "image": image,
        "inLanguage": html_lang or "en",
        "publisher": {
            "@type": "Organization",
            "name": site_name,
            "url": canonical_url("/"),
        },
    }
    author = str(article.get("author") or "").strip()
    if author:
        node["author"] = {"@type": "Person", "name": author}
    published = _lastmod(article.get("created_at"))
    if published:
        node["datePublished"] = published
    lastmod = _lastmod(article.get("updated_at"))
    if lastmod:
        node["dateModified"] = lastmod
    return node


def hreflang_links(page_url, html_lang, alternates=None):
    """``rel=alternate`` links for one article, plus ``x-default``.

    ``alternates`` are ``{"hreflang", "href"}`` dicts. The first href for a
    language wins. When none are given, the page references itself.
    ``x-default`` uses the English alternate when one is present, otherwise
    this page.
    """
    seen = {}
    for alt in alternates or []:
        if not isinstance(alt, dict):
            continue
        href = str(alt.get("href") or "").strip()
        lang = str(alt.get("hreflang") or "").strip()
        if not href or not lang or lang == "x-default" or lang in seen:
            continue
        seen[lang] = href
    lang = (html_lang or "en").strip() or "en"
    if lang not in seen:
        seen[lang] = page_url
    links = [{"hreflang": code, "href": seen[code]} for code in sorted(seen)]
    links.append({"hreflang": "x-default", "href": seen.get("en") or page_url})
    return links


def public_meta(loc, html_lang, endpoint, path, article=None):
    """Template values for description, canonical URL, social tags, and JSON-LD."""
    site_name = _catalog(loc, "HOME_HTML_H1", "FamilyTrees")
    page = "article" if article else _ENDPOINTS.get(endpoint or "", "")
    if not page and path in ("", "/"):
        page = "home"
    field = _DESC_FIELDS.get(page, "META_DESC_HOME")
    fallback = _catalog(loc, field, site_name)
    if article:
        headline = str(article.get("title") or "").strip() or site_name
        body = plain_text(article.get("content"))
        description = body or fallback.replace("{title}", headline)
        page_path = f"/article/{int(article['id'])}"
        image = _absolute_media(article.get("image_url"))
        og_type = "article"
    else:
        description = fallback
        page_path = path or "/"
        image = site_image_url()
        og_type = "website"
        headline = site_name
    page_url = canonical_url(page_path)
    if article:
        graph = [
            _website_node(site_name, _catalog(loc, "META_DESC_HOME", site_name), canonical_url("/"), html_lang, site_image_url()),
            _article_node(article, description, page_url, html_lang, image, site_name),
        ]
    else:
        graph = [_website_node(site_name, description, page_url, html_lang, image)]
    # The home page is the site. Other pages still name the organization.
    if not article and page == "home":
        graph[0]["@type"] = ["WebSite", "Organization"]
    return {
        "meta_description": description,
        "canonical_url": page_url,
        "og_image": image,
        "og_type": og_type,
        "og_locale": _OG_LOCALE.get(html_lang or "", "en_US"),
        "og_site_name": site_name,
        "structured_data": dump_json_ld({
            "@context": "https://schema.org",
            "@graph": graph,
        }),
        "seo_headline": headline,
    }


def public_sitemap_entries(articles):
    """Public pages plus one URL per published article row."""
    entries = [{"loc": canonical_url(path)} for path in PUBLIC_PATHS]
    for article in articles or []:
        try:
            number = int(article.get("id"))
        except (TypeError, ValueError):
            continue
        if number <= 0:
            continue
        entries.append({
            "loc": canonical_url(f"/article/{number}"),
            "lastmod": _lastmod(article.get("updated_at")),
        })
    return entries


def _youtube_id(url):
    try:
        from media_urls import youtube_id
    except Exception:
        return None
    return youtube_id(url)


def defer_embeds(value, play_label="Play video"):
    """Replace a YouTube iframe with a click-to-play control.

    Any other iframe gets ``loading="lazy"``. Article HTML is otherwise
    left as the editor stored it.
    """
    if value is None:
        return ""
    text = str(value)
    if "<iframe" not in text.lower():
        return text
    label = html.escape(play_label or "Play video", quote=False)

    def replacer(match):
        raw_attrs = match.group(1).strip()
        if raw_attrs.endswith("/"):
            raw_attrs = raw_attrs[:-1].rstrip()
        src_match = _SRC.search(raw_attrs)
        src = src_match.group(2).strip() if src_match else ""
        video = _youtube_id(src) if src else None
        if video or (src and ("youtube.com" in src or "youtube-nocookie.com" in src or "youtu.be" in src)):
            safe_src = html.escape(src, quote=True)
            poster = ""
            if video:
                poster_url = html.escape(f"https://i.ytimg.com/vi/{video}/hqdefault.jpg", quote=True)
                poster = f'<img src="{poster_url}" alt="" loading="lazy">'
            return (
                f'<button type="button" class="yt-facade" data-src="{safe_src}">'
                f"{poster}<span class=\"yt-facade-label\">{label}</span></button>"
            )
        if _LOADING.search(raw_attrs):
            return match.group(0)
        return f"<iframe loading=\"lazy\" {raw_attrs}></iframe>"

    return _IFRAME.sub(replacer, text)


# An <a> element whose href is a mailto: link.
_MAILTO_ANCHOR = re.compile(
    r"""<a\b(?:[^>"']|"[^"]*"|'[^']*')*?\bhref\s*=\s*(?:"\s*mailto:[^"]*"|'\s*mailto:[^']*'|mailto:[^\s>]*)"""
    r"""(?:[^>"']|"[^"]*"|'[^']*')*>.*?</a\s*>""",
    re.IGNORECASE | re.DOTALL,
)
_EMAIL_OFF_OPEN = "<!--email_off-->"
_EMAIL_OFF_CLOSE = "<!--/email_off-->"
_EMAIL_OFF_REGION = re.compile(
    re.escape(_EMAIL_OFF_OPEN) + r".*?" + re.escape(_EMAIL_OFF_CLOSE),
    re.IGNORECASE | re.DOTALL,
)


def wrap_mailto_links(markup):
    """Put Cloudflare's email_off comments around every mailto: link.

    Cloudflare Email Obfuscation rewrites mailto: links into
    /cdn-cgi/l/email-protection#... URLs, which crawlers then request and
    report as 404. A link between the email_off comments is left as written.
    Links already inside such a region are not wrapped again, so applying
    this twice changes nothing. The link and the surrounding HTML are
    otherwise unchanged.
    """
    if markup is None:
        return ""
    text = str(markup)
    if "mailto:" not in text.lower():
        return text
    protected = [(m.start(), m.end()) for m in _EMAIL_OFF_REGION.finditer(text)]

    def replacer(match):
        if any(start <= match.start() < end for start, end in protected):
            return match.group(0)
        return _EMAIL_OFF_OPEN + match.group(0) + _EMAIL_OFF_CLOSE

    return _MAILTO_ANCHOR.sub(replacer, text)


def protect_mailto_links(response):
    """Apply wrap_mailto_links to an HTML response body.

    Static files, redirects without a body, and non-HTML responses are left
    alone.
    """
    if getattr(response, "direct_passthrough", False):
        return response
    if (response.mimetype or "").lower() not in ("text/html", "application/xhtml+xml"):
        return response
    body = response.get_data(as_text=True)
    wrapped = wrap_mailto_links(body)
    if wrapped != body:
        response.set_data(wrapped)
    return response
