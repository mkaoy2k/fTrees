"""Validate and classify the one link stored on a member.

Blank text and the historical ``https://`` placeholder are not links.
Only ``http`` and ``https`` URLs are kept. Classification is used when a
link is saved and again when it is shown.
"""
import re
from urllib.parse import parse_qs, urlparse, urlunparse

MEDIA_TYPES = ("youtube", "image", "social", "website", "video", "other")

_PLACEHOLDERS = frozenset({
    "http://",
    "https://",
    "http:///",
    "https:///",
})
_IMAGE_EXT = frozenset({".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".bmp"})
_VIDEO_EXT = frozenset({".mp4", ".webm", ".ogg", ".mov", ".m4v"})
_SOCIAL_HOSTS = (
    "facebook.com",
    "fb.com",
    "instagram.com",
    "threads.net",
    "x.com",
    "twitter.com",
    "linkedin.com",
    "tiktok.com",
)
_YOUTUBE_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


class InvalidMemberURL(ValueError):
    """A non-empty member link that is not an http or https URL."""


def is_placeholder_url(url) -> bool:
    """True for None, blank text, and a bare ``http://`` or ``https://``."""
    if url is None:
        return True
    if not isinstance(url, str):
        return False
    text = url.strip()
    return not text or text.lower() in _PLACEHOLDERS


def _hostname(netloc: str) -> str:
    host = netloc.rsplit("@", 1)[-1]
    if host.startswith("["):
        end = host.find("]")
        return host[1:end].lower() if end > 1 else ""
    return host.split(":", 1)[0].lower().rstrip(".")


def normalize_member_url(url):
    """Return a canonical http(s) URL, or None when there is no link.

    Raises ``InvalidMemberURL`` when the value is non-empty and not an
    http or https URL with a host. The historical placeholder is no link.
    """
    if is_placeholder_url(url):
        return None
    if not isinstance(url, str):
        raise InvalidMemberURL("URL must be text")
    text = url.strip()
    if any(ch.isspace() or ord(ch) < 32 for ch in text):
        raise InvalidMemberURL("URL must not contain spaces or control characters")
    if len(text) > 2000:
        raise InvalidMemberURL("URL is too long")
    parsed = urlparse(text)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise InvalidMemberURL("URL must start with http:// or https://")
    if parsed.username or parsed.password:
        raise InvalidMemberURL("URL must not include a username or password")
    host = _hostname(parsed.netloc)
    if not host:
        raise InvalidMemberURL("URL must include a host")
    port = parsed.port
    default_port = 80 if scheme == "http" else 443
    if ":" in host:
        netloc = f"[{host}]"
    else:
        netloc = host
    if port and port != default_port:
        netloc = f"{netloc}:{port}"
    return urlunparse((
        scheme,
        netloc,
        parsed.path or "",
        "",
        parsed.query,
        parsed.fragment,
    ))


def display_url(url):
    """URL safe to show as a link, or None when it should be blank."""
    try:
        return normalize_member_url(url)
    except InvalidMemberURL:
        return None


def _host_is(host: str, suffixes) -> bool:
    return any(host == item or host.endswith("." + item) for item in suffixes)


def youtube_id(url):
    """11-character YouTube id, or None when the URL is not a YouTube video."""
    try:
        normalized = normalize_member_url(url)
    except InvalidMemberURL:
        return None
    if not normalized:
        return None
    parsed = urlparse(normalized)
    host = _hostname(parsed.netloc)
    if host == "youtu.be" or host.endswith(".youtu.be"):
        part = parsed.path.strip("/").split("/", 1)[0]
        return part if _YOUTUBE_ID.fullmatch(part or "") else None
    if not _host_is(host, ("youtube.com", "youtube-nocookie.com")):
        return None
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) >= 2 and parts[0] in {"embed", "shorts", "live", "v"}:
        return parts[1] if _YOUTUBE_ID.fullmatch(parts[1]) else None
    video = (parse_qs(parsed.query).get("v") or [None])[0]
    if video and _YOUTUBE_ID.fullmatch(video):
        return video
    return None


def youtube_embed_url(url):
    """Privacy-enhanced embed URL, or None when there is no video id."""
    video = youtube_id(url)
    if not video:
        return None
    return f"https://www.youtube-nocookie.com/embed/{video}"


def _extension(path: str) -> str:
    name = path.rsplit("/", 1)[-1].lower()
    if "." not in name:
        return ""
    return "." + name.rsplit(".", 1)[-1]


def classify_media_url(url) -> str:
    """Return youtube, image, video, social, website, or none."""
    try:
        normalized = normalize_member_url(url)
    except InvalidMemberURL:
        return "none"
    if not normalized:
        return "none"
    if youtube_id(normalized):
        return "youtube"
    parsed = urlparse(normalized)
    ext = _extension(parsed.path)
    if ext in _IMAGE_EXT:
        return "image"
    if ext in _VIDEO_EXT:
        return "video"
    if _host_is(_hostname(parsed.netloc), _SOCIAL_HOSTS):
        return "social"
    return "website"


def coerce_media_type(value, url) -> str:
    """Use an explicit type, otherwise classify the URL."""
    if value in MEDIA_TYPES:
        return value
    kind = classify_media_url(url)
    if kind in MEDIA_TYPES:
        return kind
    return "website"
