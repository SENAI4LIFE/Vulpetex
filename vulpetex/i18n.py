"""Interface texts in English and Brazilian Portuguese.

The English text written in the code is the key; ``translations_pt_br.TEXTS`` maps it to
Portuguese. A key without a translation falls back to English, so a missing entry never breaks
the interface; the test suite reports it instead.

Texts are looked up when ``tr`` runs, so modules must call it inside functions, never at import
time, or the text would keep the language that was active when the module was loaded.
"""

from __future__ import annotations

from collections.abc import Iterable

from .translations_pt_br import TEXTS as PT_BR

LANGUAGES = {"en": "English", "pt_BR": "Português (Brasil)"}
DEFAULT_LANGUAGE = "en"

_CATALOGS: dict[str, dict[str, str]] = {"en": {}, "pt_BR": PT_BR}
_active = DEFAULT_LANGUAGE


def match_language(names: Iterable[str]) -> str:
    """Return the supported language that best fits ``names``, in order of preference.

    Names come from the operating system in forms such as ``pt-BR``, ``pt_BR.UTF-8`` or ``en``.
    Every variant of Portuguese selects Brazilian Portuguese, the only one available.
    """
    for name in names:
        primary = name.replace("_", "-").split("-")[0].split(".")[0].lower()
        if primary == "pt":
            return "pt_BR"
        if primary == "en":
            return "en"
    return DEFAULT_LANGUAGE


def set_language(code: str) -> None:
    """Make ``code`` the active language; an unknown code selects English."""
    global _active
    _active = code if code in _CATALOGS else DEFAULT_LANGUAGE


def language() -> str:
    return _active


def tr(text: str, **values: object) -> str:
    """Return ``text`` in the active language with ``{name}`` fields filled from ``values``.

    Without ``values`` the text is returned as it is, so LaTeX braces need no escaping.
    """
    translated = translate(text, _active)
    return translated.format(**values) if values else translated


def translate(text: str, code: str) -> str:
    """Return ``text`` in the language ``code``, whatever the active language is."""
    return _CATALOGS.get(code, {}).get(text, text)


def plural(count: int, one: str, many: str, **values: object) -> str:
    """Return ``tr(one)`` when ``count`` is 1 and ``tr(many)`` otherwise, with ``{count}``."""
    return tr(one if count == 1 else many, count=count, **values)


def mark(text: str) -> str:
    """Return ``text`` unchanged; marks a text of a data table that ``tr`` receives later."""
    return text
