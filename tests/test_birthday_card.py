"""The birthday card is loaded from templates/ regardless of the working directory."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import email_utils


class BirthdayCardTests(unittest.TestCase):
    def test_card_loads_from_templates_not_the_working_directory(self):
        previous = os.getcwd()
        with tempfile.TemporaryDirectory() as empty:
            try:
                os.chdir(empty)
                path = email_utils.birthday_card_path()
                self.assertTrue(os.path.isabs(path))
                self.assertEqual(Path(path).resolve(), (ROOT / "templates" / "bday.html").resolve())
                self.assertFalse((Path(empty) / "bday.html").exists())
                html = email_utils.load_birthday_card()
            finally:
                os.chdir(previous)

        self.assertIn("<!DOCTYPE html>", html)
        self.assertIn("birthday-card", html)
        self.assertIn("Happy Birthday!", html)
        self.assertFalse((ROOT / "bday.html").exists())

        page = (ROOT / "pages" / "9_birthday.py").read_text(encoding="utf-8")
        self.assertIn("eu.birthday_card_path()", page)
        self.assertIn("eu.load_birthday_card()", page)
        self.assertNotIn('dirname(__file__)), "bday.html"', page)

        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("│   ├── bday.html", readme)
        self.assertNotIn("\n├── bday.html", readme)
