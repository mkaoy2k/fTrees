"""Public hostnames for the three FamilyTrees services.

Cloudflare Tunnel publishes each local listener on the owner's domain.
The listeners stay on localhost:

- FamilyTrees portal (Streamlit) listens on http://127.0.0.1:8501
- FamilyTreesOps journal listens on http://127.0.0.1:5566
- Article editor listens on http://127.0.0.1:8502

``FT_SVR``, ``OPS_URL`` / ``OPS_SVR``, and ``ART_HTTP_URL`` are the public
URLs. Set one of them to another host, including an ngrok host, to run
somewhere else. Password-reset mail rewrites an https ngrok host to http
so Safari can open it. ``https://*.ftrees.app`` stays https.
"""
import os
from urllib.parse import urlparse

# FamilyTrees portal (Streamlit). Cloudflare Tunnel -> www.ftrees.app
DEFAULT_PORTAL_URL = "https://www.ftrees.app"
# FamilyTreesOps journal. Cloudflare Tunnel -> owon.ftrees.app
DEFAULT_OPS_URL = "https://owon.ftrees.app"
# Article editor. Cloudflare Tunnel -> db.ftrees.app
DEFAULT_EDITOR_URL = "https://db.ftrees.app"
# Confirmation-mail scheme when OPS_URL is unset. A local server is http.
LOCAL_OPS_URL = "http://localhost:5566"


def _configured(name, default):
    raw = os.getenv(name, "")
    text = raw.strip() if isinstance(raw, str) else ""
    if not text:
        return default
    return text.rstrip("/")


def _from_raw(raw, default):
    text = raw.strip() if isinstance(raw, str) else ""
    if not text:
        return default
    return text.rstrip("/")


def portal_url(raw=None):
    """Public FamilyTrees portal (``FT_SVR``).

    ``raw`` skips the environment (tests). An empty value uses
    ``https://www.ftrees.app``.
    """
    if raw is None:
        return _configured("FT_SVR", DEFAULT_PORTAL_URL)
    return _from_raw(raw, DEFAULT_PORTAL_URL)


def password_reset_base_url(raw=None):
    """Portal base written into a password-reset link.

    Safari rejects the certificate on ngrok's free tier. An https URL
    whose hostname contains ``ngrok`` is rewritten to http; ngrok redirects
    that request onward. Cloudflare Tunnel serves a normal certificate, so
    ``https://*.ftrees.app`` is not rewritten. The check is the hostname
    only, so a path or query that contains the letters ngrok does not
    change the scheme. Any other host, including ``http://127.0.0.1:8501``,
    is left as given.
    """
    base = portal_url(raw)
    parsed = urlparse(base)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https" and "ngrok" in host:
        return "http://" + base.split("://", 1)[1]
    return base


def ops_public_url(raw=None):
    """Public journal URL (``OPS_URL``).

    Unset stays on the local listener so confirmation links generated
    without this variable keep the http scheme. Production sets
    ``OPS_URL`` to ``https://owon.ftrees.app``.
    """
    if raw is None:
        return _configured("OPS_URL", LOCAL_OPS_URL)
    return _from_raw(raw, LOCAL_OPS_URL)


def journal_public_url(raw=None):
    """Origin written into the journal's canonical URL, sitemap, and social tags.

    ``OPS_SVR`` is the address readers open (newsletter links use it).
    When it is unset, ``OPS_URL`` from :func:`ops_public_url` is used.
    ``raw`` skips the environment, the same way the other helpers do.
    """
    if raw is not None:
        return _from_raw(raw, ops_public_url())
    configured = os.getenv("OPS_SVR", "")
    text = configured.strip() if isinstance(configured, str) else ""
    if text:
        return text.rstrip("/")
    return ops_public_url()


def editor_public_url(raw=None):
    """Public article-editor URL (``ART_HTTP_URL``).

    The process still binds to ``ART_HTTP_HOST`` and ``ART_HTTP_PORT``.
    This is the hostname Cloudflare Tunnel publishes. Unset uses
    ``https://db.ftrees.app``.
    """
    if raw is None:
        return _configured("ART_HTTP_URL", DEFAULT_EDITOR_URL)
    return _from_raw(raw, DEFAULT_EDITOR_URL)
