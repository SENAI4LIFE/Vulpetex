"""Tests for the changes that keep several files consistent, and for ZIP files."""

from __future__ import annotations

import os
import zipfile
from pathlib import Path

import pytest

from vulpetex import archive, refactor
from vulpetex.errors import ProjectError
from vulpetex.index import SourceIndex
from vulpetex.project import Project
from vulpetex.refactor import Edit

FILES = {
    "main.tex": (
        "\\documentclass{book}\n\\graphicspath{{img/}}\n\\begin{document}\n"
        "\\include{ch/one}\n\\input{ch/two.tex}\n\\includegraphics{fox}\n\\label{a}\n"
        "\\bibliography{refs}\n\\end{document}\n"
    ),
    "ch/one.tex": "\\includegraphics{fox}\n\\ref{a} \\ref{ab} % \\ref{a}\n\\cite{knuth, other}\n",
    "ch/two.tex": "\\includegraphics{img/fox.png}\n\\lstinputlisting{code/x.py}\n",
    "refs.bib": "@book{knuth, title={The TeXbook}}\n",
    "img/fox.png": "",
    "code/x.py": "",
}


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    for name, text in FILES.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def changed(folder: Path, edits: list[Edit]) -> dict[str, str]:
    """Return the text of each changed file, by its name."""
    names = {edit.path for edit in edits}
    return {
        path.relative_to(folder).as_posix(): refactor.apply(
            path.read_text("utf-8"), [edit for edit in edits if edit.path == path]
        )
        for path in names
    }


def test_renaming_a_label_leaves_similar_names_and_comments(folder: Path) -> None:
    index = SourceIndex()
    edits = refactor.label_edits(index.document(folder / "main.tex"), index, "a", "sec:a")
    found = changed(folder, edits)
    assert "\\label{sec:a}" in found["main.tex"]
    assert "\\ref{sec:a} \\ref{ab} % \\ref{a}" in found["ch/one.tex"]


def test_renaming_a_key_changes_the_database_and_the_citations(folder: Path) -> None:
    index = SourceIndex()
    edits = refactor.citation_edits(index.document(folder / "main.tex"), index, "knuth", "k84")
    found = changed(folder, edits)
    assert "\\cite{k84, other}" in found["ch/one.tex"]
    assert found["refs.bib"].startswith("@book{k84,")


def moved(folder: Path, old: str, new: str) -> dict[str, str]:
    files = [folder / name for name in FILES if name.endswith(".tex")]
    edits = refactor.move_edits(files, SourceIndex(), folder / old, folder / new, folder)
    return changed(folder, edits)


def test_moving_an_image_follows_the_style_of_each_path(folder: Path) -> None:
    found = moved(folder, "img/fox.png", "img/wolf.png")
    assert "\\includegraphics{wolf}" in found["main.tex"]
    assert "\\includegraphics{wolf}" in found["ch/one.tex"]
    assert "\\includegraphics{img/wolf.png}" in found["ch/two.tex"]


def test_moving_an_image_out_of_the_figures_folder(folder: Path) -> None:
    found = moved(folder, "img/fox.png", "code/fox.png")
    assert "\\includegraphics{code/fox}" in found["main.tex"]
    assert "\\includegraphics{code/fox.png}" in found["ch/two.tex"]


def test_moving_a_folder_changes_every_path_into_it(folder: Path) -> None:
    found = moved(folder, "ch", "parts/ch")
    assert found["main.tex"].count("{parts/ch/") == 2
    assert "\\input{parts/ch/two.tex}" in found["main.tex"]
    assert "ch/one.tex" not in found


def test_moving_other_files(folder: Path) -> None:
    assert "\\bibliography{db/refs}" in moved(folder, "refs.bib", "db/refs.bib")["main.tex"]
    assert "{src/x.py}" in moved(folder, "code", "src")["ch/two.tex"]


@pytest.mark.parametrize(
    ("source", "result"),
    [
        (
            "\\documentclass{article}\n\\usepackage{a}\n\\begin{document}\n\\usepackage{no}",
            "\\documentclass{article}\n\\usepackage{a}\n\\usepackage{x}\n\\begin{document}\n"
            "\\usepackage{no}",
        ),
        ("\\documentclass[a]{b}", "\\documentclass[a]{b}\n\\usepackage{x}"),
        ("Only text", None),
    ],
)
def test_a_package_goes_after_the_last_one(source: str, result: str | None) -> None:
    edit = refactor.package_edit(source, Path("main.tex"), "x")
    assert (refactor.apply(source, [edit]).rstrip("\n") if edit else None) == result


def test_a_project_survives_a_zip_round_trip(folder: Path, tmp_path_factory: object) -> None:
    (folder / "build").mkdir()
    (folder / "build" / "main.aux").write_text("x")
    (folder / "main.log").write_text("x")
    (folder / ".hidden").write_text("x")
    target = tmp_path_factory.mktemp("zip") / "project.zip"
    count = archive.export_project(Project(folder), target)
    assert count == len(FILES)
    result = archive.import_project(target, target.parent / "copy")
    names = {path.relative_to(result).as_posix() for path in result.rglob("*") if path.is_file()}
    assert names == set(FILES)


def test_a_zip_has_every_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The list of files leaves out what is very deep or comes after thousands of others."""
    monkeypatch.setattr("vulpetex.project.MAX_SCANNED_FILES", 1)
    folder = tmp_path / "work"
    deep = folder.joinpath(*"abcdefgh")
    deep.mkdir(parents=True)
    for path in (folder / "main.tex", folder / "other.tex", deep / "far.tex"):
        path.write_text("x")
    os.utime(folder / "other.tex", (0, 0))
    assert len(list(Project(folder).files())) == 1
    assert archive.export_project(Project(folder), tmp_path / "all.zip") == 3


def test_a_damaged_zip_is_explained(tmp_path: Path) -> None:
    source = tmp_path / "a.zip"
    with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as archive_file:
        archive_file.writestr("main.tex", "some text " * 200)
    data = bytearray(source.read_bytes())
    data[data.index(b"main.tex") + len("main.tex")] = 0xFF
    source.write_bytes(data)
    with pytest.raises(ProjectError, match="Could not read"):
        archive.import_project(source, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def write_zip(path: Path, names: list[str]) -> Path:
    with zipfile.ZipFile(path, "w") as archive_file:
        for name in names:
            archive_file.writestr(name, "x")
    return path


@pytest.mark.parametrize(
    "name", ["../evil.tex", "a/../../evil.tex", "/etc/evil", "C:/evil.tex", "a\\..\\..\\evil.tex"]
)
def test_a_zip_cannot_write_outside_its_folder(tmp_path: Path, name: str) -> None:
    source = write_zip(tmp_path / "bad.zip", ["main.tex", name])
    with pytest.raises(ProjectError):
        archive.import_project(source, tmp_path / "out")
    assert sorted(path.name for path in tmp_path.iterdir()) == ["bad.zip"]


def test_a_zip_bomb_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = write_zip(tmp_path / "big.zip", ["a.tex", "b.tex", "c.tex"])
    monkeypatch.setattr(archive, "MAX_TOTAL_BYTES", 2)
    with pytest.raises(ProjectError, match="too large"):
        archive.import_project(source, tmp_path / "out")
    monkeypatch.setattr(archive, "MAX_ENTRIES", 2)
    with pytest.raises(ProjectError):
        archive.import_project(source, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_the_single_folder_of_a_zip_is_dropped(tmp_path: Path) -> None:
    source = write_zip(tmp_path / "a.zip", ["paper/main.tex", "paper/img/x.png", "__MACOSX/._x"])
    folder = archive.import_project(source, tmp_path / "out")
    assert (folder / "main.tex").is_file()
    assert (folder / "img" / "x.png").is_file()


def test_other_files_are_not_a_zip(tmp_path: Path) -> None:
    (tmp_path / "a.zip").write_text("not a zip")
    with pytest.raises(ProjectError, match="Could not read"):
        archive.import_project(tmp_path / "a.zip", tmp_path / "out")
    write_zip(tmp_path / "empty.zip", [])
    with pytest.raises(ProjectError, match="empty"):
        archive.import_project(tmp_path / "empty.zip", tmp_path / "out")
    (tmp_path / "taken").mkdir()
    (tmp_path / "taken" / "x").write_text("x")
    with pytest.raises(ProjectError, match="already exists"):
        archive.import_project(write_zip(tmp_path / "b.zip", ["a.tex"]), tmp_path / "taken")
