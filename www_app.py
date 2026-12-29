"""ASGI front layer for the FamilyTrees portal.

``streamlit run www_app.py`` serves ``fTrees.py`` through ``st.App`` and
the middleware in ``portal_front.py``. ``streamlit run fTrees.py`` remains
the rollback entry and does not load this file.
"""
from pathlib import Path

import streamlit as st
from starlette.middleware import Middleware

from portal_front import PortalFrontMiddleware, load_portal_env

_ROOT = Path(__file__).resolve().parent
load_portal_env()

app = st.App(
    _ROOT / "fTrees.py",
    middleware=[Middleware(PortalFrontMiddleware)],
)
