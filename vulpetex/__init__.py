"""Vulpetex - desktop editor that writes, compiles and organizes LaTeX documents.

The modules of this package hold the logic and never import Qt, so they can be tested and
reused without a display. Everything that draws or listens to the user lives in ``vulpetex.ui``.
"""

from __future__ import annotations

__version__ = "0.1.0"

from .errors import VulpetexError

__all__ = ["VulpetexError", "__version__"]
