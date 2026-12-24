"""Plain explanations for the LaTeX messages that people meet most often.

LaTeX says what stopped it, not what to change. Each entry pairs a pattern of the message with
the usual cause and the fix. The first match wins, so specific patterns come first.
"""

from __future__ import annotations

import re

from .i18n import mark, tr

_ADVICE: tuple[tuple[str, str], ...] = (
    (
        r"-eps-converted-to\.pdf' not found|[Ii]mage inclusion failed",
        mark(
            "This figure could not be converted. EPS files need Ghostscript and epstopdf; install "
            "them, or save the figure as PDF."
        ),
    ),
    (
        r"File `[^']+\.(?:sty|cls|def|fd|ldf|clo)' not found",
        mark(
            "This package or class is not installed. In TeX Live install it with “tlmgr install”; "
            "in MiKTeX use the MiKTeX Console; on Debian and Ubuntu look for a texlive package."
        ),
    ),
    (
        r"File `[^']+' not found|Unable to load picture|Cannot find image file",
        mark(
            "Check the name, the folder and the extension of the file. Linux treats upper and "
            "lower case letters as different; Windows does not."
        ),
    ),
    (
        r"I can't write on file",
        mark(
            "The output file cannot be written. If the PDF is open in another program, close it "
            "there and compile again."
        ),
    ),
    (
        r"requires (?:either )?(?:XeTeX|LuaTeX|Xe|Lua)|fontspec.*(?:XeTeX|LuaTeX)|"
        r"cannot-use-pdftex",
        mark("This document needs another compiler. Choose XeLaTeX or LuaLaTeX and compile again."),
    ),
    (
        r"shell[- ]escape",
        mark(
            "This package runs external programs, which is off for safety. If you trust this "
            "project, allow external programs in the project settings."
        ),
    ),
    (
        r"Unicode character|Invalid UTF-8|not set up for use with LaTeX",
        mark(
            "pdfLaTeX does not know this character. Replace it with a LaTeX command, or choose "
            "XeLaTeX or LuaLaTeX. If accents fail, save the file as UTF-8."
        ),
    ),
    (
        r"Missing character: There is no",
        mark("The current font does not have this character. Choose another font or symbol."),
    ),
    (
        r"Font \S+ at \d+ not found|Metric \(TFM\) file",
        mark(
            "A font of this document is not installed. Load the package lmodern, or install "
            "cm-super in the TeX distribution."
        ),
    ),
    (
        r"Undefined control sequence",
        mark(
            "LaTeX does not know this command. Check its spelling, or load the package that "
            "defines it with \\usepackage."
        ),
    ),
    (
        r"Environment \S+ undefined",
        mark(
            "LaTeX does not know this environment. Check its spelling, or load the package that "
            "defines it with \\usepackage."
        ),
    ),
    (
        r"\\begin\{.*\} on input line \d+ ended by \\end|\\begin\{document\} ended by",
        mark("Environments must be closed in the opposite order in which they were opened."),
    ),
    (
        r"Missing \$ inserted|allowed only in math mode",
        mark(
            "A mathematical command or an underscore is outside a formula. Put the formula "
            "between $ signs, or write \\_ for a plain underscore."
        ),
    ),
    (
        r"File ended while scanning|Paragraph ended before|Runaway argument",
        mark(
            "A brace { was opened and not closed, or the argument of a command contains a blank "
            "line. The mistake is usually before the reported line."
        ),
    ),
    (
        r"Too many }'s|Extra }, or forgotten|Missing } inserted|Missing \{ inserted",
        mark("The braces do not match: there is one too many, or one is missing nearby."),
    ),
    (
        r"Extra alignment tab",
        mark(
            "This row has more columns than the table declares. Remove an & or add a column to "
            "the table definition; also check that the previous row ends with \\\\."
        ),
    ),
    (
        r"Misplaced alignment tab",
        mark("The character & separates table columns. Write \\& to print it."),
    ),
    (
        r"Misplaced \\noalign|Misplaced \\omit",
        mark("A line such as \\hline must come right after \\\\ or at the start of the table."),
    ),
    (
        r"Missing \\begin\{document\}",
        mark("There is text before \\begin{document}, or a command in the preamble is broken."),
    ),
    (
        r"Option clash for package",
        mark(
            "The package is loaded twice with different options. Keep a single \\usepackage, "
            "or pass the options before the class loads it."
        ),
    ),
    (
        r"already defined",
        mark("This name is taken. Choose another one, or use \\renewcommand to replace it."),
    ),
    (
        r"Double superscript|Double subscript",
        mark("Group repeated indices with braces, as in x_{a_b} or {x^a}^b."),
    ),
    (
        r"perhaps a missing \\item|Lonely \\item",
        mark("Lists only accept text after an \\item, and \\item only works inside a list."),
    ),
    (
        r"Missing number, treated as zero|Illegal unit of measure",
        mark("A number or a length such as 2cm or 0.8\\textwidth is expected here."),
    ),
    (
        r"There's no line here to end",
        mark("Remove the \\\\ after a blank line; use \\vspace to add vertical space."),
    ),
    (
        r"no legal \\end found|Emergency stop",
        mark("The compiler stopped early. Check that the document ends with \\end{document}."),
    ),
    (
        r"TeX capacity exceeded",
        mark("Something repeats without end, usually a command that uses itself."),
    ),
    (
        r"Unknown option|Unknown language|babel Error",
        mark(
            "The language is misspelled or its files are not installed. In TeX Live the "
            "packages are named collection-lang followed by the language."
        ),
    ),
    (
        r"Citation .* undefined|didn't find a database entry",
        mark("No entry of the bibliography files has this key. Check its spelling."),
    ),
    (
        r"Reference .* undefined",
        mark("No \\label has this name. Check its spelling."),
    ),
    (
        r"multiply defined",
        mark("Two \\label commands use the same name, so references may point to the wrong one."),
    ),
    (
        r"couldn't open (?:auxiliary|database) file .*[^\x00-\x7f]",
        mark(
            "BibTeX may not open a file whose name has accents. Rename it with plain letters, "
            "digits and hyphens."
        ),
    ),
    (
        r"couldn't open database file|Cannot find '.*\.bib'",
        mark("Check the name and the folder of the .bib file in the bibliography command."),
    ),
    (
        r"^Overfull \\hbox",
        mark(
            "The content goes beyond the margin. Rephrase the sentence, allow a break with \\-, "
            "or make the figure or table narrower."
        ),
    ),
    (
        r"Float too large|Too many unprocessed floats",
        mark("A figure or table does not fit on the page. Make it smaller or add \\clearpage."),
    ),
)
_COMPILED = tuple((re.compile(pattern), text) for pattern, text in _ADVICE)


def advice_for(message: str) -> str:
    """Return the explanation for ``message`` in the interface language, or an empty string."""
    for pattern, text in _COMPILED:
        if pattern.search(message):
            return tr(text)
    return ""
