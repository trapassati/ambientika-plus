"""Every language must have the same texts and placeholders."""

from __future__ import annotations

import json
from pathlib import Path
import re
from unittest import TestCase

FOLDER = (
    Path(__file__).parent.parent / "custom_components" / "ambientika" / "translations"
)


def _flat(texts: dict, prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    for key, value in texts.items():
        if isinstance(value, dict):
            flat |= _flat(value, f"{prefix}{key}.")
        else:
            flat[prefix + key] = value
    return flat


class TranslationsTest(TestCase):
    """Compare the languages with English."""

    def test_languages_are_complete(self) -> None:
        """No text is missing and no placeholder is lost."""
        languages = {
            path.stem: _flat(json.loads(path.read_text(encoding="utf-8")))
            for path in FOLDER.glob("*.json")
        }
        english = languages["en"]
        self.assertEqual(len(languages), 11)
        for language, texts in languages.items():
            with self.subTest(language=language):
                self.assertLessEqual(english.keys(), texts.keys())
                for key, text in english.items():
                    self.assertEqual(
                        set(re.findall(r"{\w+}", text)),
                        set(re.findall(r"{\w+}", texts[key])),
                        key,
                    )
