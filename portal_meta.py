"""Browser title and sidebar state for the Streamlit portal.

``st.set_page_config`` has to run before any other Streamlit call, so this
module reads the language files itself and does not touch a session.
"""
import json
import os
from pathlib import Path

import funcUtils as fu

_ROOT = Path(__file__).resolve().parent


def portal_sidebar_state(authenticated):
    """Collapsed on the login screen so the sidebar does not cover the form.

    Streamlit applies this on the first load. That load is the anonymous
    portal. A signed-in session uses the expanded sidebar.
    """
    return "expanded" if authenticated else "collapsed"


def forgot_password_requested(value):
    """True when the portal URL asks for the existing reset form."""
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _portal_catalogs():
    index_name = os.getenv("L10N_FILE", "L10N.json")
    index_path = Path(index_name)
    if not index_path.is_absolute():
        index_path = _ROOT / index_path
    with index_path.open(encoding="utf-8") as handle:
        listing = json.load(handle)
    catalogs = {}
    for key, filename in listing.items():
        path = Path(filename)
        if not path.is_absolute():
            path = _ROOT / path
        with path.open(encoding="utf-8") as handle:
            catalogs[key] = json.load(handle)
    return catalogs


def portal_page_title(app_name=None, language=None, catalogs=None):
    """Tab title: the app name plus the catalog's family-tree phrase.

    An empty ``APP_NAME`` used to become a blank title, which the browser
    shows as Streamlit. The family-tree phrase is already translated in
    every catalog.
    """
    if app_name is None:
        app_name = os.getenv("APP_NAME", "")
    brand = str(app_name or "").strip() or "FamilyTrees"
    lang = language if language is not None else (os.getenv("L10N") or "US")
    try:
        data = catalogs if catalogs is not None else _portal_catalogs()
        texts = fu.texts_for(data, lang)
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        texts = {}
    tree = str((texts or {}).get("family_tree") or "").strip()
    if tree and tree.casefold() not in brand.casefold():
        return f"{brand} — {tree}"
    return brand
