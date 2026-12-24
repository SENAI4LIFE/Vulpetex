<p align="center">
  <img src="assets/vulpetex-256.png" width="96" alt="Vulpetex icon: a white fox head on an orange tile">
</p>

# Vulpetex

A desktop editor that writes, compiles and organizes LaTeX documents on Windows and Linux.

[![CI](https://github.com/SENAI4LIFE/Vulpetex/actions/workflows/ci.yml/badge.svg)](https://github.com/SENAI4LIFE/Vulpetex/actions/workflows/ci.yml)
[![Package](https://github.com/SENAI4LIFE/Vulpetex/actions/workflows/package.yml/badge.svg)](https://github.com/SENAI4LIFE/Vulpetex/actions/workflows/package.yml)
[![Python](https://img.shields.io/badge/python-3.11%E2%80%933.15-3776ab.svg)](https://www.python.org/downloads/)
[![Lint: Ruff](https://img.shields.io/badge/lint-ruff-000000.svg)](https://github.com/astral-sh/ruff)
[![Platforms](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-lightgrey.svg)](#requirements)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/screenshot-dark.png">
  <img src="assets/screenshot-light.png" alt="The Vulpetex window: the structure of a document on the left, its source in the middle and the PDF on the right">
</picture>

A LaTeX document is a folder of chapters, figures, references and auxiliary files, and the
compiler reports mistakes in a long log. Vulpetex opens the folder as a project, runs the
programs a document needs in the right order, and turns the log into a list of problems with
their file, line and usual cause.

- **Write**: completion of commands, labels, citation keys and file names; spelling in English
  and Brazilian Portuguese that skips commands and formulas; dialogs for figures and tables,
  which accept images and cells pasted from other programs; a palette of symbols.
- **Compile**: pdfLaTeX, XeLaTeX or LuaLaTeX, repeated only while references change, with
  BibTeX, Biber and makeindex when the document uses them. The PDF opens beside the source, and
  each one leads to the matching place in the other.
- **Install**: on a computer without TeX, the program offers to install it for your user only.
  The LaTeX packages that a document uses and the computer lacks are installed while it compiles.
- **Organize**: templates for articles, reports, books, ABNT academic works, presentations,
  letters and exercise lists; pins and tags for projects; renaming a file, a label or a citation
  key also changes the files that mention it; search and replace in the whole project; import
  and export as ZIP.
- **Check**: labels, citations and files that do not exist, repeated labels and environments
  left open are marked while you type, before compiling.

The interface is in English and Brazilian Portuguese, with a light and a dark theme.

Vulpetex does not synchronize files and does not let several people edit at the same time. It uses
the internet only to install TeX and LaTeX packages; your documents stay on the computer.

A new article, from the template to the PDF, with an equation written with the suggestions:

https://github.com/user-attachments/assets/8df16d80-e777-4c00-8b84-82030f3c961a

[Usage](#usage) has four shorter videos.

## Screenshots

<table>
<tr>
<td width="50%" valign="top">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/screenshot-completion-dark.png">
  <img src="assets/screenshot-completion-light.png" alt="The source of an article with a list below the cursor: three references, each with its key, authors, year and title">
</picture>
<br>Suggestions while typing; for a citation, they show the author, the year and the title
</td>
<td width="50%" valign="top">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/screenshot-problems-dark.png">
  <img src="assets/screenshot-problems-light.png" alt="The source above and two problems below, an unknown command and a label that does not exist, with an explanation of the first one">
</picture>
<br>Problems with their file, line and usual cause
</td>
</tr>
<tr>
<td width="50%" valign="top">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/screenshot-figure-dark.png">
  <img src="assets/screenshot-figure-light.png" alt="The window that inserts a figure: a preview of the image, its width, the caption and the label">
</picture>
<br>Figures, with a preview of the image
</td>
<td width="50%" valign="top">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/screenshot-symbols-dark.png">
  <img src="assets/screenshot-symbols-light.png" alt="A palette of Greek letters beside the source of an equation">
</picture>
<br>A palette of symbols, inserted with a click
</td>
</tr>
<tr>
<td width="50%" valign="top">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/screenshot-install-tex-dark.png">
  <img src="assets/screenshot-install-tex-light.png" alt="The offer to install TeX over the first screen, with the size of the download">
</picture>
<br>The offer to install TeX, on a computer without it
</td>
<td width="50%" valign="top">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/screenshot-portuguese-dark.png">
  <img src="assets/screenshot-portuguese-light.png" alt="The window in Brazilian Portuguese: the chapters of an academic work on the left and the introduction on the right">
</picture>
<br>The interface in Brazilian Portuguese, with the template for ABNT academic works
</td>
</tr>
</table>

## Requirements

- Windows 10 (version 1809) or newer, 64-bit, or a 64-bit Linux desktop
- A TeX distribution, [MiKTeX](https://miktex.org/download) or
  [TeX Live](https://tug.org/texlive/); without one, the program offers to
  [install it](#tex-and-latex-packages)
- Python 3.11 to 3.15, only when installing from the source

## Installation

### Windows

Ready to run: download `Vulpetex-windows-x64.zip` from the
[latest release](https://github.com/SENAI4LIFE/Vulpetex/releases/latest), extract it and start
`Vulpetex.exe`. The program is not signed, so Windows may ask for confirmation the first time.

From the source, with [pipx](https://pipx.pypa.io/):

```
git clone https://github.com/SENAI4LIFE/Vulpetex.git
cd Vulpetex
pipx install .
vulpetexw
```

`vulpetexw` opens the window without a console and is the command to use in a shortcut.

### Linux

Ready to run: download `Vulpetex-linux-x64.tar.gz` from the
[latest release](https://github.com/SENAI4LIFE/Vulpetex/releases/latest), extract it and start
`Vulpetex/Vulpetex`. It runs on systems at least as recent as Ubuntu 24.04 (glibc 2.39).

From the source, with a menu entry for the desktop:

```
sudo apt install git pipx libxcb-cursor0
git clone https://github.com/SENAI4LIFE/Vulpetex.git
cd Vulpetex
pipx install .
install -Dm644 assets/vulpetex.desktop ~/.local/share/applications/vulpetex.desktop
install -Dm644 vulpetex/assets/icon.svg ~/.local/share/icons/hicolor/scalable/apps/vulpetex.svg
vulpetex
```

### TeX and LaTeX packages

When the computer has no TeX, a window offers to install it, without administrator rights:

| System  | Distribution                                                                       | Folder                           | Download |
| ------- | ---------------------------------------------------------------------------------- | -------------------------------- | -------- |
| Windows | [MiKTeX](https://miktex.org/)                                                      | `%LOCALAPPDATA%\Programs\MiKTeX` | 215 MB   |
| Linux   | [TinyTeX](https://yihui.org/tinytex/), a small [TeX Live](https://tug.org/texlive/) | `~/.TinyTeX`                     | 55 MB    |

`vulpetex --install-tex` does the same without a window. TinyTeX needs Perl.

LaTeX packages that are missing are installed while a document compiles, with MiKTeX and with any
TeX Live in a folder of your user. *Settings > Compilation* turns this off. A TeX Live of the
system is left to its package manager; on Debian and Ubuntu, these packages cover every template
of the program:

```
sudo apt install biber latexmk lmodern tex-gyre texlive-bibtex-extra \
  texlive-fonts-recommended texlive-lang-portuguese texlive-latex-extra texlive-luatex \
  texlive-plain-generic texlive-publishers texlive-science texlive-xetex
```

Figures in EPS also need `ghostscript` and `texlive-font-utils`.

## Usage

```
vulpetex                 open the window with the last project
vulpetex PATH            open a project folder or a .tex file
vulpetex --build PATH    compile without a window; the exit code is 0 when there is no error
vulpetex --install-tex   install TeX for the current user, unless the computer has one
```

`--build --trust` also compiles documents that need the permission described in
[Projects from other people](#projects-from-other-people).

On the first screen, create a document from a template or open a folder that already has `.tex`
files. Nothing is converted: the files stay plain LaTeX and other editors keep working with
them.

<table>
<tr>
<td width="50%" valign="top">

**Find and fix problems**

https://github.com/user-attachments/assets/d9e4c1d5-70f5-496b-abef-e05085a62898

A label that does not exist is marked while typing. Compiling finds the unknown command, and `F8` goes from one problem to the next.

</td>
<td width="50%" valign="top">

**Between the PDF and the source**

https://github.com/user-attachments/assets/73a59c6a-b328-48cf-985a-67e58c256064

A double click on the PDF opens its source, and `F6` shows the place of the cursor in the PDF.

</td>
</tr>
<tr>
<td width="50%" valign="top">

**A table from a spreadsheet**

https://github.com/user-attachments/assets/78eeb0c0-5c72-47ce-acc6-a457227e0d40

The copied cells become a LaTeX table, with the numbers aligned, a caption and a label.

</td>
<td width="50%" valign="top">

**Rename a label in every file**

https://github.com/user-attachments/assets/5ed839d2-34ea-45c0-8c52-938af8a18bd3

The new name goes to the five places, in four files, that mention the label.

</td>
</tr>
</table>

| Action                                       | Keys                                  |
| -------------------------------------------- | ------------------------------------- |
| Compile, stop                                | `F5`, `Shift+F5`                      |
| Go from the source to the PDF                | `F6`                                  |
| Go from the PDF to the source                | double click                          |
| Next problem, previous problem               | `F8`, `Shift+F8`                      |
| Suggestions                                  | `Ctrl+Space`                          |
| Insert a figure, a table                     | `Ctrl+Shift+G`, `Ctrl+Shift+T`        |
| Insert a reference, a citation               | `Ctrl+Shift+R`, `Ctrl+Shift+C`        |
| Search in the project                        | `Ctrl+Shift+F`                        |
| Go to a file, run any command                | `Ctrl+P`, `Ctrl+Shift+P`              |

Files that the program writes:

| Place                                                      | Content                                  |
| ---------------------------------------------------------- | ---------------------------------------- |
| `build` in the project                                     | the PDF and the auxiliary files          |
| `.vulpetex.json` in the project                            | project settings, after the first change |
| `%APPDATA%\Vulpetex`, `~/.config/vulpetex`                 | personal settings and list of projects   |
| `%LOCALAPPDATA%\Vulpetex`, `~/.local/share/vulpetex`       | recovery copies, own templates           |

`VULPETEX_HOME` moves the last two to a folder of your choice, for example on a USB drive.
Hunspell dictionaries (`.aff` and `.dic`) placed in the `dictionaries` folder of the last row add
languages to the spelling checker.

### Projects from other people

A LaTeX document can run programs and change files. Until you trust a project, in its settings or
when the program asks:

- external programs stay disabled (`-shell-escape` is not used);
- LuaLaTeX does not run, because the Lua code of a document can change and delete your files;
- a `latexmkrc` or a `biber.conf` in the project is ignored.

Programs inside a project are not started in the place of the TeX programs.

### Limits

- The word count is an estimate: text produced by macros is not counted.
- Only the first 5000 files of a project are listed and searched.
- Dictionaries that depend on rules for compound words, such as German, reject correct words.

## Development

```
python -m pip install -e ".[dev]"
python -m pytest
ruff check .
```

[CONTRIBUTING.md](CONTRIBUTING.md) has the other commands, the layout of the code and its rules.
`python -m pytest -m tex` also compiles real documents and needs a TeX distribution. The folder
that runs without Python is built by PyInstaller:

```
python -m pip install -e ".[package]"
pyinstaller --noconfirm scripts/vulpetex.spec
```

To publish a release, change `__version__` in `vulpetex/__init__.py`, push it to `main` and, when
its checks pass, push a tag with the same number. The message of the tag becomes the text of the
release:

```
git tag -a v0.2.0
git push origin v0.2.0
```

The [Package workflow](https://github.com/SENAI4LIFE/Vulpetex/actions/workflows/package.yml) then
builds the program for Windows and Linux, starts it, and attaches both packages. A release that is
created on the page of GitHub gets them in the same way.

## License

MIT. See [LICENSE](LICENSE).

The program also includes the Portuguese dictionary VERO (LGPL 3 or MPL), the English dictionary
of SCOWL and icons from Lucide (ISC), each with its license in `vulpetex/assets`, and uses Qt
through PySide6 (LGPL 3).
