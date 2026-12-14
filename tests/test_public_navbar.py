"""The public navbar is one Bootstrap 4 bar shared by layout.html."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

TOGGLER = (
    '<button class="navbar-toggler" type="button" '
    'data-toggle="collapse" data-target="#navbarToggle" '
    'aria-controls="navbarToggle" aria-expanded="false" '
    'aria-label="Toggle navigation">'
)

# Pages that render the shared bar. art_batch*.html and the email
# templates are separate documents and do not use this navbar.
PUBLIC_PAGES = [
    "about.html",
    "article.html",
    "articles.html",
    "contact.html",
    "faq.html",
    "feedback.html",
    "home.html",
    "privacy.html",
    "reset_password.html",
    "terms.html",
]


class PublicNavbarTests(unittest.TestCase):
    def test_layout_has_a_bootstrap4_toggler_before_the_collapse(self):
        layout = (ROOT / "templates" / "layout.html").read_text(encoding="utf-8")
        nav_at = layout.index('<nav class="navbar navbar-expand-md navbar-dark')
        button_at = layout.index(TOGGLER)
        icon_at = layout.index('<span class="navbar-toggler-icon"></span>')
        collapse_at = layout.index('<div class="collapse navbar-collapse" id="navbarToggle">')
        self.assertLess(nav_at, button_at)
        self.assertLess(button_at, icon_at)
        self.assertLess(icon_at, collapse_at)
        self.assertIn("navbar-dark", layout[nav_at:collapse_at])
        self.assertIn("jquery-3.2.1.slim.min.js", layout)
        self.assertIn("popper.min.js", layout)
        self.assertIn("bootstrap/4.0.0/js/bootstrap.min.js", layout)
        self.assertIn("bootstrap/4.0.0/css/bootstrap.min.css", layout)

    def test_public_pages_inherit_the_layout_navbar(self):
        templates = ROOT / "templates"
        extenders = []
        for path in sorted(templates.rglob("*.html")):
            if path.name == "layout.html":
                continue
            text = path.read_text(encoding="utf-8")
            extends_layout = 'extends "layout.html"' in text or "extends 'layout.html'" in text
            if extends_layout:
                extenders.append(path.name)
                self.assertNotIn("navbar-toggler", text)
                self.assertNotIn("navbar-collapse", text)
            elif "navbar-collapse" in text or "navbar-toggler" in text:
                self.fail(f"{path.relative_to(ROOT)} duplicates the public navbar")
        self.assertEqual(extenders, PUBLIC_PAGES)

    def test_articles_stays_inside_the_collapsible_menu_and_the_footer(self):
        menu = json.loads((ROOT / "ops_menu.json").read_text(encoding="utf-8"))
        self.assertEqual(
            set(menu),
            {
                "繁中", "简中", "日本語", "한국어",
                "Danish", "German", "French", "Lithuanian", "Polish", "Spanish", "US",
            },
        )
        for key, items in menu.items():
            endpoints = [item[0] for item in items]
            self.assertEqual(endpoints[0], "home", key)
            self.assertIn("articles", endpoints, key)
            self.assertEqual(len(items), 5, key)
        layout = (ROOT / "templates" / "layout.html").read_text(encoding="utf-8")
        button_at = layout.index(TOGGLER)
        collapse_at = layout.index('<div class="collapse navbar-collapse" id="navbarToggle">')
        loop_at = layout.index("{% for item in menu %}")
        nav_end = layout.index("</nav>")
        footer_at = layout.index("url_for('articles')")
        self.assertLess(button_at, collapse_at)
        self.assertLess(collapse_at, loop_at)
        self.assertLess(loop_at, nav_end)
        self.assertLess(nav_end, footer_at)
        self.assertIn("articles_link", layout)
