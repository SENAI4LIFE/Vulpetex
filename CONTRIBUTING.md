# Contributing to Vulpetex

Vulpetex is a desktop editor that writes, compiles and organizes LaTeX documents, for people who
write them on Windows and Linux. It is written in Python with PySide6. This page has the commands,
the layout and the rules of the project; the [README](README.md) says what the program does.

## Commands

| Task                        | Command                                                        |
| --------------------------- | -------------------------------------------------------------- |
| Install                     | `python -m pip install -e ".[dev,package]"`                    |
| Test                        | `python -m pytest`                                             |
| Test with a real TeX        | `python -m pytest -m tex`                                      |
| Test the real installation  | `python -m pytest -m installation`, which changes the computer |
| Lint                        | `ruff check .`                                                 |
| Run                         | `python -m vulpetex PATH`                                      |
| Compile without a window    | `python -m vulpetex --build PATH`                              |
| Install TeX for the user    | `python -m vulpetex --install-tex`                             |
| Build the folder to deliver | `pyinstaller --noconfirm scripts/vulpetex.spec`                |
| Check that folder           | `python scripts/check_package.py dist/Vulpetex`                |
| Draw the icons again        | `python scripts/make_icons.py`                                 |
| Update the lock file        | `uv pip compile pyproject.toml --extra dev --extra package --universal --python-version 3.11 --generate-hashes --no-header -o requirements.txt` |

Run test and lint before every commit; both must pass. Run the tests marked `tex` after changing
`build.py`, `packages.py`, `logparser.py`, `synctex.py`, `vocabulary.py`, `symbols.py` or a
template. They need the TeX packages listed in `.github/workflows/ci.yml`. After changing
`installer.py`, `packages.py` or `toolchain.py`, start the CI workflow by hand (*Run workflow*): it
installs MiKTeX and TinyTeX and runs the same tests with them. The Package workflow started by
hand does the same with the packaged program. Do it before a release, which `README.md` describes.

## Layout

- `vulpetex/`: the logic. It never imports Qt, so it is tested without a display;
  `tests/test_texts.py` checks this.
- `vulpetex/ui/`: everything that draws or listens to the user. `workspace.py` holds the state and
  its signals; the widgets listen to it and do not talk to each other about the document.
- `vulpetex/assets/`: SVG master of the icon, interface icons, dictionaries and templates.
- `assets/`: icons and screenshots generated for the desktop and the README. The videos of the
  README are attachments uploaded to GitHub, which does not play a video of the repository.
- `scripts/`: icons, packaging and the check of the package.
- `tests/`: one file per module or group of modules. `test_build.py` replaces the TeX programs
  with a stand-in; `test_tex.py` runs the real ones.

The docstring of each module states its rules. Read it before changing the module.

## Rules of the code

- Every text shown to the user goes through `tr`, or `mark` at module level, and has a Portuguese
  entry in `translations_pt_br.py`. A test fails for a text without translation and for a
  translation without use.
- Positions in the text count characters, except inside `ui/editor.py`, where Qt counts UTF-16
  units. Convert at that border and nowhere else.
- Search LaTeX source in the text returned by `latex.mask`, so that comments and verbatim
  material are ignored and offsets stay valid.
- A project is untrusted input. Values read from `.vulpetex.json`, from auxiliary files and from
  ZIP archives are validated where they are read, and external programs, LuaLaTeX and settings
  of the TeX programs need the trust of the user.
- Start programs only through `process.py`, and open files and addresses only through
  `ui/desktop.py`. Both restore the library path that a packaged program changes.
- Only `installer.py` downloads, after the user asked for it, and it verifies the checksum of a
  file before using it. LaTeX packages come through the package manager of the distribution, which
  receives from a document only the plain names that `packages.py` accepts.
- File names must work on Windows and Linux: compare paths with `index.normalized`, and test
  names with spaces and accents.
- No shortcut uses Ctrl+Alt, because Windows reads it as AltGr, which types characters such as
  `/` and `?` on Brazilian keyboards.
- Use `ComboBox`, `CheckBox` and `SpinBox` of `ui/widgets.py` instead of the Qt classes, which
  lose their arrows and marks when a style sheet is applied.

## Before a change

- Do not edit `requirements.txt`, the icons in `assets/` or the dictionaries by hand: they are
  generated or come from other projects.
- Open an issue before working on a new dependency, on a change in the format of `.vulpetex.json`
  or of the personal settings, or on anything that gives documents access to external programs.
