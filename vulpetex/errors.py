"""Exceptions raised by Vulpetex.

Every error the package raises on purpose derives from ``VulpetexError``, so callers can catch
the whole family with one clause and let programming errors propagate. The message of each error
is written for the person using the program, already in the interface language.
"""

from __future__ import annotations


class VulpetexError(Exception):
    """Base class for every error Vulpetex raises on purpose."""


class UsageError(VulpetexError):
    """The command line or an argument is invalid."""


class DocumentError(VulpetexError):
    """A text file cannot be read, decoded, encoded or written."""


class ProjectError(VulpetexError):
    """A project operation is refused: bad name, path outside the project, name in use."""


class ArchiveError(ProjectError):
    """A ZIP archive cannot be imported or exported safely."""


class BuildError(VulpetexError):
    """A compilation cannot start: missing program, missing or unsupported root file."""


class InstallError(VulpetexError):
    """A TeX distribution cannot be downloaded or installed."""


class SyncTexError(VulpetexError):
    """The SyncTeX data of a PDF is missing or malformed."""


class DictionaryError(VulpetexError):
    """A spelling dictionary is missing or malformed."""
