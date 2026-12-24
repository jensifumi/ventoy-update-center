"""Sprachen der Oberfläche. Im Quelltext stehen die deutschen Texte, translations.py enthält die Übersetzungen.
Die Sprache wird beim Programmstart festgelegt, eine Änderung gilt nach dem Neustart."""
import os

from . import store
from .translations import TEXTS

LANGS = {"de": "Deutsch", "en": "English", "fr": "Français", "zh": "中文（普通话）", "ja": "日本語"}
_INDEX = {"en": 0, "fr": 1, "zh": 2, "ja": 3}


def system_language():
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(var, "")
        if value:
            code = value.split(".")[0].split("_")[0].lower()
            return "de" if code in ("c", "posix") else code if code in LANGS else "en"
    return "de"


def _choose():
    wish = store.load_config().get("language")
    return wish if wish in LANGS else system_language()


LANG = _choose()


def tr(text, *args):
    """Übersetzt einen deutschen Text. Unbekanntes (z.B. Namen) bleibt unverändert. args füllen {0}, {1} …"""
    if LANG != "de":
        row = TEXTS.get(text)
        if row:
            text = row[_INDEX[LANG]]
    return text.format(*args) if args else text


def variants(text):
    """Der Text in allen Sprachen, egal in welcher er übergeben wird."""
    if text in TEXTS:
        return (text, *TEXTS[text])
    return next(((k, *row) for k, row in TEXTS.items() if text in row), (text,))


def dec(text):
    """Dezimalzeichen der Sprache: 1.5 -> 1,5."""
    return text.replace(".", ",") if LANG in ("de", "fr") else text


def thousands(text):
    """Tausendertrennzeichen der Sprache: 1,800 -> 1.800."""
    return text.replace(",", {"de": ".", "fr": "\u202f"}.get(LANG, ","))
