"""Spelling with Hunspell dictionaries, the format of LibreOffice and Firefox.

This is a reader of the part of the format that decides whether a word exists: stems, prefixes,
suffixes with their conditions, forbidden words and break points. Rules for compound words, which
German and Hungarian need, are not implemented, so dictionaries that depend on them reject some
correct words.

Words with digits, words with capitals in the middle and words all in capitals are accepted
without a lookup: in technical documents they are units, names of programs and acronyms.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Container, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from . import userdirs
from .errors import DictionaryError
from .i18n import tr
from .latex import mask

BUNDLED_FOLDER = Path(__file__).parent / "assets" / "dictionaries"
SYSTEM_FOLDERS = (Path("/usr/share/hunspell"), Path("/usr/share/myspell/dicts"))
MAX_BREAK_DEPTH = 4
MAX_SUGGESTIONS = 8
BABEL_LANGUAGES = {
    "brazil": "pt_BR",
    "brazilian": "pt_BR",
    "portuguese": "pt_PT",
    "portuges": "pt_PT",
    "english": "en_US",
    "american": "en_US",
    "USenglish": "en_US",
    "british": "en_GB",
    "UKenglish": "en_GB",
    "spanish": "es_ES",
    "french": "fr_FR",
    "german": "de_DE",
    "ngerman": "de_DE",
    "italian": "it_IT",
}


@dataclass(frozen=True)
class _Rule:
    """One way to build a word: remove ``strip`` from a stem and attach ``add``."""

    flag: str
    crosses: bool
    strip: str
    add: str
    condition: re.Pattern[str] | None
    further: Container[str]

    def fits(self, stem: str) -> bool:
        """Tell whether ``stem`` satisfies the condition of the rule."""
        return self.condition is None or self.condition.search(stem) is not None


_Table = dict[str, dict[str, list[_Rule]]]


@dataclass
class _Affixes:
    """The content of an ``.aff`` file; rules are grouped by what they add, then strip."""

    encoding: str = "utf-8"
    flag_type: str = ""
    aliases: list[str] = field(default_factory=list)
    suffixes: _Table = field(default_factory=dict)
    prefixes: _Table = field(default_factory=dict)
    replacements: list[tuple[str, str]] = field(default_factory=list)
    related: list[str] = field(default_factory=list)
    letters: str = "abcdefghijklmnopqrstuvwxyz"
    breaks: list[str] = field(default_factory=list)
    conversions: list[tuple[str, str]] = field(default_factory=list)
    special: dict[str, str] = field(default_factory=dict)

    def flags(self, text: str) -> Container[str]:
        """Split a list of flags; single-character flags stay a string, which is a container."""
        if self.aliases and text.isdigit():
            number = int(text) - 1
            text = self.aliases[number] if 0 <= number < len(self.aliases) else ""
        if self.flag_type == "long":
            return frozenset(text[index : index + 2] for index in range(0, len(text), 2))
        if self.flag_type == "num":
            return frozenset(text.split(","))
        return text


_SPECIAL_FLAGS = ("FORBIDDENWORD", "NEEDAFFIX", "ONLYINCOMPOUND", "NOSUGGEST")


def _read_affixes(data: bytes) -> _Affixes:
    declared = re.search(rb"^\xef?\xbb?\xbf?SET\s+(\S+)", data, re.MULTILINE)
    affixes = _Affixes()
    if declared:
        affixes.encoding = declared[1].decode("ascii", "replace").replace("ISO8859", "iso-8859")
    try:
        text = data.decode(affixes.encoding, "replace").lstrip("\ufeff")
    except LookupError as error:
        raise DictionaryError(tr("Unknown encoding in the dictionary.")) from error
    crossing: dict[tuple[str, str], bool] = {}
    conditions: dict[str, re.Pattern[str] | None] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2 or parts[0].startswith("#"):
            continue
        name, value = parts[0], parts[1]
        if name in ("SFX", "PFX"):
            if (name, value) not in crossing:
                crossing[name, value] = parts[2] == "Y" if len(parts) > 2 else True
            elif len(parts) >= 4:
                _add_rule(affixes, conditions, parts, crossing[name, value])
        elif name == "FLAG":
            affixes.flag_type = value.lower() if value.lower() in ("long", "num") else ""
        elif name == "AF" and not (value.isdigit() and not affixes.aliases and len(parts) == 2):
            affixes.aliases.append(value)
        elif name == "REP" and len(parts) >= 3:
            affixes.replacements.append((value.replace("_", " "), parts[2].replace("_", " ")))
        elif name == "MAP" and not value.isdigit():
            affixes.related.append(value)
        elif name == "TRY":
            affixes.letters = "".join(dict.fromkeys(value.lower()))
        elif name == "BREAK" and not value.isdigit():
            affixes.breaks.append(value)
        elif name == "ICONV" and len(parts) >= 3:
            affixes.conversions.append((value, parts[2]))
        elif name in _SPECIAL_FLAGS:
            affixes.special[name] = value
    if not affixes.breaks:
        affixes.breaks = ["-", "^-", "-$"]
    return affixes


def _add_rule(
    affixes: _Affixes,
    conditions: dict[str, re.Pattern[str] | None],
    parts: list[str],
    crosses: bool,
) -> None:
    kind, flag, strip = parts[0], parts[1], parts[2]
    add, _, further = parts[3].partition("/")
    condition = parts[4] if len(parts) > 4 else "."
    is_suffix = kind == "SFX"
    key = kind + condition
    if key not in conditions:
        source = f"(?:{condition})$" if is_suffix else f"^(?:{condition})"
        try:
            conditions[key] = None if condition == "." else re.compile(source)
        except re.error:
            conditions[key] = None
    rule = _Rule(
        flag,
        crosses,
        "" if strip == "0" else strip,
        "" if add == "0" else add,
        conditions[key],
        affixes.flags(further),
    )
    table = affixes.suffixes if is_suffix else affixes.prefixes
    table.setdefault(rule.add, {}).setdefault(rule.strip, []).append(rule)


class Dictionary:
    """One language. Loading takes a fraction of a second, so it belongs in another thread."""

    def __init__(self, affix_file: Path, word_file: Path) -> None:
        try:
            self._affixes = _read_affixes(affix_file.read_bytes())
            text = word_file.read_bytes().decode(self._affixes.encoding, "replace")
        except OSError as error:
            raise DictionaryError(
                tr("Could not read the dictionary {name}.", name=affix_file.stem)
            ) from error
        self._words: dict[str, Container[str]] = {}
        self._load_words(text)
        self._longest_suffix = max((len(add) for add in self._affixes.suffixes), default=0)
        self._longest_prefix = max((len(add) for add in self._affixes.prefixes), default=0)
        self._continuing: _Table = {}
        for add, strips in self._affixes.suffixes.items():
            kept = {strip: [rule for rule in rules if rule.further] for strip, rules in strips.items()}
            kept = {strip: rules for strip, rules in kept.items() if rules}
            if kept:
                self._continuing[add] = kept
        self._continuing_ends = tuple(self._continuing)
        special = self._affixes.special
        self._forbidden = special.get("FORBIDDENWORD", "")
        self._incomplete = [
            special[name] for name in ("NEEDAFFIX", "ONLYINCOMPOUND") if name in special
        ]
        self._unsuggested = special.get("NOSUGGEST", "")

    def _load_words(self, text: str) -> None:
        shared: dict[str, Container[str]] = {}
        words = self._words
        for line in text.splitlines()[1:]:
            word, _, rest = line.partition("/")
            word, rest = word.split("\t")[0].strip(), rest.split("\t")[0].split(" ")[0].strip()
            if not word:
                continue
            if rest not in shared:
                shared[rest] = self._affixes.flags(rest)
            flags = shared[rest]
            known = words.get(word)
            if known:
                flags = _united(known, flags)
            words[word] = flags

    def __len__(self) -> int:
        return len(self._words)

    def check(self, word: str) -> bool:
        """Tell whether ``word`` is correct."""
        for written, meant in self._affixes.conversions:
            word = word.replace(written, meant)
        if len(word) < 2 or any(map(str.isdigit, word)):
            return True
        if word.isupper() or word[1:] != word[1:].lower():
            return True
        return self._accepts(word, 0)

    def _accepts(self, word: str, depth: int) -> bool:
        if self._known(word) or (word[:1].isupper() and self._known(word.lower())):
            return True
        if depth >= MAX_BREAK_DEPTH:
            return False
        return any(
            all(self._accepts(part, depth + 1) for part in parts) for parts in self._broken(word)
        )

    def _broken(self, word: str) -> Iterator[list[str]]:
        """Yield the ways to split ``word`` at the break points of the dictionary.

        ``^x`` and ``x$`` remove a mark from the start or the end; any other mark separates two
        words, as the hyphen does.
        """
        for pattern in self._affixes.breaks:
            if pattern.startswith("^"):
                parts = [word.removeprefix(pattern[1:])]
            elif pattern.endswith("$"):
                parts = [word.removesuffix(pattern[:-1])]
            else:
                parts = word.split(pattern, 1)
            if parts != [word] and all(parts):
                yield parts

    def _known(self, word: str) -> bool:
        flags = self._words.get(word)
        if flags is not None:
            if self._forbidden and self._forbidden in flags:
                return False
            if not any(flag in flags for flag in self._incomplete):
                return True
        if self._has_suffix(word):
            return True
        for stem, rules in self._without_prefix(word):
            flags = self._words.get(stem, "")
            for rule in rules:
                if not rule.fits(stem):
                    continue
                if rule.flag in flags or (rule.crosses and self._has_suffix(stem, rule.flag)):
                    return True
        return False

    def _has_suffix(self, word: str, prefix: str = "") -> bool:
        """Tell whether ``word`` is a stem plus a suffix that the stem accepts.

        With ``prefix`` the stem must also accept that prefix, and the suffix must allow one.
        """
        for stem, rules in self._without_suffix(word, self._affixes.suffixes):
            flags = self._words.get(stem)
            further = self._further(stem) if stem.endswith(self._continuing_ends) else ()
            if (flags is None and not further) or (prefix and prefix not in (flags or "")):
                continue
            for rule in rules:
                if prefix and not rule.crosses:
                    continue
                allowed = flags is not None and rule.flag in flags
                allowed = allowed or any(rule.flag in accepted for accepted in further)
                if allowed and rule.fits(stem):
                    return True
        return False

    def _further(self, word: str) -> list[Container[str]]:
        """List the suffixes ``word`` accepts because it already ends in a certain suffix."""
        return [
            rule.further
            for stem, rules in self._without_suffix(word, self._continuing)
            for rule in rules
            if rule.flag in self._words.get(stem, "") and rule.fits(stem)
        ]

    def _without_suffix(self, word: str, table: _Table) -> Iterator[tuple[str, list[_Rule]]]:
        """Yield each stem ``word`` could come from, with the rules of ``table`` that build it."""
        for length in range(min(self._longest_suffix, len(word) - 1) + 1):
            kept = len(word) - length
            for strip, rules in table.get(word[kept:], {}).items():
                yield word[:kept] + strip, rules

    def _without_prefix(self, word: str) -> Iterator[tuple[str, list[_Rule]]]:
        prefixes = self._affixes.prefixes
        for length in range(1, min(self._longest_prefix, len(word) - 1) + 1):
            for strip, rules in prefixes.get(word[:length], {}).items():
                yield strip + word[length:], rules

    def suggest(self, word: str) -> list[str]:
        """Return corrections, the most likely first.

        The order is: confusions the dictionary lists, missing or wrong accents, up to two in a
        word, both mistakes together, exchanged neighbours, a missing letter, a wrong letter, an
        extra letter and a missing space.
        """
        lowered = word.lower()
        capital = word[:1].isupper()
        found: dict[str, None] = {}
        for candidate in self._candidates(lowered):
            if candidate in found or candidate == lowered:
                continue
            parts = candidate.split(" ")
            if all(part and self._suggestible(part) for part in parts):
                found[candidate] = None
                if len(found) >= MAX_SUGGESTIONS:
                    break
        return [item[:1].upper() + item[1:] if capital else item for item in found]

    def _suggestible(self, word: str) -> bool:
        flags = self._words.get(word)
        if flags is not None and self._unsuggested and self._unsuggested in flags:
            return False
        return self._accepts(word, MAX_BREAK_DEPTH)

    def _candidates(self, word: str) -> Iterator[str]:
        replaced = list(self._replaced(word))
        yield from replaced
        yield from self._accent_variants(word, 2)
        for variant in replaced:
            yield from self._accent_variants(variant, 1)
        letters = self._affixes.letters
        for index in range(len(word) - 1):
            yield word[:index] + word[index + 1] + word[index] + word[index + 2 :]
        for index in range(len(word) + 1):
            for letter in letters:
                yield word[:index] + letter + word[index:]
        for index in range(len(word)):
            for letter in letters:
                yield word[:index] + letter + word[index + 1 :]
        for index in range(len(word)):
            yield word[:index] + word[index + 1 :]
        for index in range(2, len(word) - 1):
            yield word[:index] + " " + word[index:]

    def _replaced(self, word: str) -> Iterator[str]:
        """Yield ``word`` with each confusion listed by the dictionary undone once."""
        for wrong, right in self._affixes.replacements:
            start = word.find(wrong)
            while start >= 0:
                yield word[:start] + right + word[start + len(wrong) :]
                start = word.find(wrong, start + 1)

    def _accent_variants(self, word: str, places: int) -> Iterator[str]:
        """Exchange letters of the same family, such as ``aáãâ``, in one or two places."""
        families = [group.lower() for group in self._affixes.related]
        single = [
            (index, letter)
            for index, character in enumerate(word)
            for letter in dict.fromkeys("".join(group for group in families if character in group))
            if letter != character
        ]
        for index, letter in single:
            yield word[:index] + letter + word[index + 1 :]
        for position, (first, one) in enumerate(single if places > 1 else ()):
            for second, two in single[position + 1 :]:
                if second > first:
                    yield word[:first] + one + word[first + 1 : second] + two + word[second + 1 :]


def _united(first: Container[str], second: Container[str]) -> Container[str]:
    if isinstance(first, str) and isinstance(second, str):
        return first + second
    return frozenset([*first, *second])  # type: ignore[misc]


def available() -> dict[str, tuple[Path, Path]]:
    """Return the dictionaries found, by language code such as ``pt_BR``.

    Dictionaries added by the user win over the ones that come with the program, and those win
    over the ones of the system.
    """
    found: dict[str, tuple[Path, Path]] = {}
    for folder in (userdirs.data_dir() / "dictionaries", BUNDLED_FOLDER, *SYSTEM_FOLDERS):
        if not folder.is_dir():
            continue
        for affix_file in sorted(folder.glob("*.aff")):
            word_file = affix_file.with_suffix(".dic")
            if word_file.is_file():
                found.setdefault(affix_file.stem.replace("-", "_"), (affix_file, word_file))
    return found


def languages_for(
    options: Iterable[str], installed: Container[str], usual: Iterable[str]
) -> list[str]:
    """Return the dictionaries for a document that loads ``babel`` with ``options``.

    The first option is the main language: without a dictionary for it nothing is checked, or
    every word would look wrong. A document without a language gets the ``usual`` ones. A regional
    variant that is not installed is replaced by a close one: Portuguese by Brazilian Portuguese
    and British by American English.
    """
    close = {"pt_PT": "pt_BR", "en_GB": "en_US"}
    names = (option.strip().removeprefix("main=") for option in options)
    wanted = [BABEL_LANGUAGES[name] for name in names if name in BABEL_LANGUAGES] or list(usual)
    found = [code if code in installed else close.get(code, "") for code in wanted]
    if not found or found[0] not in installed:
        return []
    return list(dict.fromkeys(code for code in found if code in installed))


def document_languages(source: str) -> list[str]:
    """Return the languages a main file asks for, by their ``babel`` names, the main one first."""
    masked = mask(source)
    options: list[str] = []
    for command in ("usepackage", "documentclass"):
        for match in re.finditer(rf"\\{command}\s*\[([^\]]*)\]\s*\{{([^{{}}]*)\}}", masked):
            if command == "documentclass" or match[2].strip() == "babel":
                options += [option.strip() for option in match[1].split(",")]
    options += re.findall(r"\\set(?:default|other|main)languages?(?:\[[^\]]*\])?\{(\w+)\}", masked)
    known = [option for option in options if option.removeprefix("main=") in BABEL_LANGUAGES]
    main = [option for option in known if option.startswith("main=")]
    return list(dict.fromkeys(option.removeprefix("main=") for option in (*main, *known[::-1])))


class Speller:
    """The dictionaries in use together with the words the user added.

    A word is right when one of the dictionaries accepts it, because a document often mixes
    languages and nothing in the text tells where each one begins.
    """

    def __init__(self) -> None:
        self._loaded: dict[str, Dictionary] = {}
        self._active: list[Dictionary] = []
        self._personal: frozenset[str] = frozenset()
        self._checked: dict[str, bool] = {}

    def use(self, codes: Iterable[str], personal_words: Iterable[str]) -> None:
        """Load what is missing among ``codes`` and use only those dictionaries.

        A dictionary that cannot be read is skipped, so one damaged file does not turn the
        others off.
        """
        installed = available()
        active = []
        for code in codes:
            if code in installed and code not in self._loaded:
                with contextlib.suppress(DictionaryError):
                    self._loaded[code] = Dictionary(*installed[code])
            if code in self._loaded:
                active.append(self._loaded[code])
        self._active = active
        self._personal = frozenset(word.casefold() for word in personal_words)
        self._checked = {}

    @property
    def is_ready(self) -> bool:
        return bool(self._active)

    def is_misspelled(self, word: str) -> bool:
        known = self._checked.get(word)
        if known is None:
            known = word.casefold() in self._personal or any(
                dictionary.check(word) for dictionary in self._active
            )
            self._checked[word] = known
        return not known and bool(self._active)

    def suggest(self, word: str) -> list[str]:
        found = [item for dictionary in self._active for item in dictionary.suggest(word)[:5]]
        return list(dict.fromkeys(found))[:MAX_SUGGESTIONS]
