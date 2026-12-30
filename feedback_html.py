"""Sanitize feedback article bodies for storage and the admin notice.

Approved articles are rendered with ``|safe``. Content used to be escaped
in full (PR #35, 2026-12-14). HTML articles then showed literal tags.
This module changes that 12/14 decision for the content field only:
HTML submissions go through nh3 with an allowlist. Other fields stay
escaped by the caller.

HTML versus plain text
----------------------
After CRLF and CR are normalized to LF, a submission is HTML when an
HTML parser sees a start tag, end tag, or empty tag whose name is in
``ALLOWED_TAGS``. ``<3``, ``a < b``, and ``AT&T`` are not those tags, so
they stay plain text. A note that contains only disallowed tags such as
``<script>`` is plain text and is escaped. Either path is safe: the HTML
path strips those tags, and the plain-text path stores them as visible
text.

Block and break tags are ``p``, ``br``, ``ul``, ``ol``, ``li``, ``h2``,
``h3``, ``h4``, ``blockquote``, and ``div``. Inline tags are ``strong``,
``em``, ``b``, ``i``, and ``a``.

- Plain text is escaped and keeps line breaks as ``<br>``.
- HTML with any block or break tag keeps allowed markup and does not get
  a ``<br>`` after every line.
- HTML with only inline tags is sanitized, then remaining newlines become
  ``<br>``, so ``line1\\nline2 <b>bold</b>`` keeps its line break.

Limits: a typed ``<br>`` or ``<p>`` counts as a block or break tag, so
the rest of that note does not get a ``<br>`` per line. Inline markup
mixed with a block tag follows the block rule.

If nh3 cannot be imported, HTML is not stored raw. The same full escape
used for plain text is applied, and the failure is logged.
"""
from html.parser import HTMLParser
import html
import logging
from urllib.parse import urlparse

log = logging.getLogger("feedback_html")

ALLOWED_TAGS = frozenset({
    "p", "br", "strong", "em", "b", "i", "ul", "ol", "li",
    "h2", "h3", "h4", "blockquote", "a", "div",
})
BLOCK_OR_BREAK_TAGS = frozenset({
    "p", "br", "ul", "ol", "li", "h2", "h3", "h4", "blockquote", "div",
})
CLEAN_CONTENT_TAGS = frozenset({
    "script", "style", "noscript", "iframe", "textarea", "title",
    "xmp", "noembed", "noframes", "template",
})
LINK_REL = "noopener noreferrer"
CONCLUSION_CLASS = "conclusion"

try:
    import nh3
except ImportError:  # pragma: no cover - exercised by tests that hide nh3
    nh3 = None


def normalize_newlines(value):
    """Turn CRLF and CR into LF. None becomes an empty string."""
    if value is None:
        return ""
    return str(value).replace("\r\n", "\n").replace("\r", "\n")


def escape_feedback(value):
    """Escape one value for HTML. None becomes an empty string."""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def escape_plain_feedback(value):
    """Escape text, then keep line breaks as ``<br>``.

    This is the PR #35 transform: ``html.escape``, then each LF becomes
    ``<br>\\n``. Repair of articles 253-256 reverses this exact sequence.
    """
    escaped = escape_feedback(normalize_newlines(value))
    return escaped.replace("\n", "<br>\n")


def reverse_escaped_feedback(stored):
    """Undo ``escape_plain_feedback`` on a stored content value."""
    text = "" if stored is None else str(stored)
    return html.unescape(text.replace("<br>\n", "\n"))


def matches_escaped_feedback(stored):
    """True when ``stored`` is exactly the PR #35 transform of some text."""
    if stored is None:
        return False
    text = str(stored)
    return escape_plain_feedback(reverse_escaped_feedback(text)) == text


class _AllowedTagFinder(HTMLParser):
    """Record allowed HTML tags, including block and break tags."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found = False
        self.found_block = False

    def _note(self, tag):
        name = (tag or "").lower()
        if name in ALLOWED_TAGS:
            self.found = True
        if name in BLOCK_OR_BREAK_TAGS:
            self.found_block = True

    def handle_starttag(self, tag, attrs):
        self._note(tag)

    def handle_endtag(self, tag):
        self._note(tag)

    def handle_startendtag(self, tag, attrs):
        self._note(tag)


def _scan_allowed_tags(value):
    """Return (has allowed tag, has block or break tag)."""
    finder = _AllowedTagFinder()
    try:
        finder.feed(normalize_newlines(value))
        finder.close()
    except Exception:
        return False, False
    return finder.found, finder.found_block


def looks_like_html(value):
    """True when the submission contains a real allowed HTML tag."""
    found, _found_block = _scan_allowed_tags(value)
    return found


def has_block_or_break_tag(value):
    """True when the submission contains an allowed block or break tag."""
    _found, found_block = _scan_allowed_tags(value)
    return found_block


def _absolute_http_url(value):
    """Keep an absolute http(s) URL. Drop every other href."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in text):
        return None
    try:
        parsed = urlparse(text)
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    if parsed.username or parsed.password:
        return None
    return text


def _attribute_filter(tag, attr, value):
    """Keep href and class only when they meet the allowlist."""
    name = (attr or "").lower()
    element = (tag or "").lower()
    if name.startswith("on") or name == "style":
        return None
    if element == "a" and name == "href":
        return _absolute_http_url(value)
    if element == "div" and name == "class":
        if value == CONCLUSION_CLASS:
            return CONCLUSION_CLASS
        return None
    if name in {"href", "class", "src"}:
        return None
    # nh3 adds rel through link_rel. Leave that attribute alone.
    return value


def sanitize_html(value):
    """Return allowlisted HTML. Raises RuntimeError when nh3 is missing."""
    if nh3 is None:
        raise RuntimeError("nh3 is required to sanitize feedback HTML")
    cleaned = nh3.clean(
        normalize_newlines(value),
        tags=set(ALLOWED_TAGS),
        clean_content_tags=set(CLEAN_CONTENT_TAGS),
        attributes={"a": {"href"}, "div": {"class"}},
        attribute_filter=_attribute_filter,
        strip_comments=True,
        link_rel=LINK_REL,
        url_schemes={"http", "https"},
        url_relative="deny",
    )
    return cleaned


def prepare_feedback_content(value):
    """Store-ready content for one feedback submission.

    HTML goes through nh3. Inline-only HTML keeps line breaks as ``<br>``.
    HTML with a block or break tag does not get a ``<br>`` per line.
    Plain text is escaped and keeps ``<br>``. Missing nh3 never returns
    unsanitized HTML.
    """
    text = normalize_newlines(value)
    found, found_block = _scan_allowed_tags(text)
    if found:
        if nh3 is None:
            log.error(
                "nh3 is not installed; escaping feedback HTML instead of sanitizing"
            )
            return escape_plain_feedback(text)
        cleaned = sanitize_html(text)
        if not found_block:
            cleaned = cleaned.replace("\n", "<br>\n")
        return cleaned
    return escape_plain_feedback(text)
