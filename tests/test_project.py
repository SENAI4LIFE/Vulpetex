"""Tests for projects, settings, templates and the other things stored on disk."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from vulpetex import recovery, settings, templates
from vulpetex.errors import ProjectError
from vulpetex.index import SourceIndex
from vulpetex.library import Library, clean_tags
from vulpetex.project import Project, check_name, folder_of
from vulpetex.settings import Settings


def write(folder: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return folder


DOCUMENT = "\\documentclass{article}\\begin{document}\\input{part}\\end{document}"


@pytest.fixture
def project(tmp_path: Path) -> Project:
    files = {
        "paper.tex": DOCUMENT,
        "part.tex": "Text",
        "notes/idea.tex": "\\documentclass{article}",
        "build/paper.aux": "x",
        "paper.log": "x",
        ".git/config": "x",
    }
    return Project(write(tmp_path / "work", files))


def names(project: Project) -> list[str]:
    return [project.relative(path) for path, _ in project.items()]


def test_only_the_files_of_the_user_are_shown(project: Project) -> None:
    assert sorted(names(project)) == ["notes", "notes/idea.tex", "paper.tex", "part.tex"]


def test_the_main_file_follows_what_is_being_edited(project: Project) -> None:
    index, folder = SourceIndex(), project.folder
    assert project.main_file(None, index) == folder / "paper.tex"
    assert project.main_file(folder / "part.tex", index) == folder / "paper.tex"
    assert project.main_file(folder / "notes" / "idea.tex", index) == folder / "notes" / "idea.tex"
    project.settings.main = "notes/idea.tex"
    assert project.main_file(folder / "part.tex", index) == folder / "notes" / "idea.tex"
    (folder / "part.tex").write_text("% !TEX root = paper.tex\nText")
    assert project.main_file(folder / "part.tex", index) == folder / "paper.tex"


@pytest.mark.parametrize(
    ("source", "chosen", "engine"),
    [
        ("\\documentclass{article}", "", "pdflatex"),
        ("\\documentclass{article}", "lualatex", "lualatex"),
        ("\\documentclass{article}\\usepackage{fontspec}", "", "xelatex"),
        ("\\documentclass{article}\\usepackage{luacode}", "", "lualatex"),
        ("% !TEX program = lualatex\n\\documentclass{article}", "xelatex", "lualatex"),
        ("% !TEX TS-program = xelatex\n\\documentclass{article}", "", "xelatex"),
    ],
)
def test_the_engine_is_chosen_from_the_document(
    tmp_path: Path, source: str, chosen: str, engine: str
) -> None:
    project = Project(write(tmp_path, {"main.tex": source}))
    project.settings.engine = chosen
    request = project.request(tmp_path / "main.tex", SourceIndex(), Settings())
    assert request.engine == engine


def test_project_settings_are_stored_and_checked(project: Project) -> None:
    project.settings.engine = "xelatex"
    project.settings.output = "out"
    project.save_settings()
    again = Project(project.folder)
    assert (again.settings.engine, again.output) == ("xelatex", "out")
    hostile = {"main": "../../x.tex", "engine": "rm", "output": "../..", "latexmk": "yes", "a": 1}
    (project.folder / ".vulpetex.json").write_text(json.dumps(hostile))
    checked = Project(project.folder)
    assert (checked.settings.main, checked.settings.engine) == ("", "")
    assert checked.output == "build"
    assert checked.settings.latexmk is None


@pytest.mark.parametrize("name", ["", "a/b", "a\\b", "a:b", "con", "NUL.tex", "a.", "..", "a|b"])
def test_names_must_work_on_every_system(name: str) -> None:
    with pytest.raises(ProjectError):
        check_name(name)


def test_items_are_created_moved_and_copied(project: Project, tmp_path: Path) -> None:
    folder = project.folder
    created = project.create_file(folder / "notes", "new.tex", "ação")
    assert created.read_text("utf-8") == "ação"
    with pytest.raises(ProjectError, match="already exists"):
        project.create_file(folder / "notes", "new.tex")
    with pytest.raises(ProjectError, match="outside"):
        project.create_file(tmp_path, "new.tex")
    assert project.move(created, folder, "New.tex") == folder / "New.tex"
    assert project.move(folder / "New.tex", folder, "NEW.tex").name == "NEW.tex"
    with pytest.raises(ProjectError, match="into itself"):
        project.move(folder / "notes", folder / "notes")
    (tmp_path / "part.tex").write_text("other")
    assert project.add_copy(tmp_path / "part.tex", folder).name == "part-2.tex"
    assert (folder / "part.tex").read_text() == "Text"


def test_moving_the_main_file_updates_the_setting(project: Project) -> None:
    project.settings.main = "notes/idea.tex"
    project.move(project.folder / "notes", project.folder, "drafts")
    assert Project(project.folder).settings.main == "drafts/idea.tex"


def test_deleting_needs_the_trash(project: Project) -> None:
    with pytest.raises(ProjectError, match="could not be moved to the trash"):
        project.delete(project.folder / "part.tex", lambda _path: False)
    assert (project.folder / "part.tex").exists()
    with pytest.raises(ProjectError):
        project.delete(project.folder, lambda _path: True)


def test_generated_files_do_not_include_work(project: Project) -> None:
    write(project.folder, {"paper.bbl": "x", "paper.pdf": "x", "alone.log": "x"})
    found = {project.relative(path) for path in project.generated_files()}
    assert "build/paper.aux" in found
    assert "paper.log" in found
    assert not found & {"paper.bbl", "paper.pdf", "paper.tex"}


def test_a_chapter_finds_the_folder_of_its_document(tmp_path: Path) -> None:
    write(tmp_path, {"book/main.tex": DOCUMENT.replace("part", "ch/one"), "book/ch/one.tex": "x"})
    assert folder_of(tmp_path / "book" / "ch" / "one.tex") == tmp_path / "book"
    assert folder_of(tmp_path / "book" / "main.tex") == tmp_path / "book"


def test_settings_survive_damage(home: Path) -> None:
    personal = settings.load()
    personal.author = "José"
    personal.font_size = 14
    settings.save(personal)
    assert settings.load() == personal
    path = settings.settings_path()
    assert home in path.parents
    path.write_text(json.dumps({"font_size": 900, "theme": 3, "author": "Ana", "new": 1}))
    loaded = settings.load()
    assert (loaded.font_size, loaded.theme, loaded.author) == (11, "system", "Ana")
    path.write_text("{ not json")
    assert settings.load() == Settings()
    assert path.with_name("settings.json.damaged").read_text() == "{ not json"


def test_the_library_orders_searches_and_forgets(tmp_path: Path) -> None:
    library = Library()
    for name in ("alpha", "beta", "gama"):
        (tmp_path / name).mkdir()
        library.opened(tmp_path / name)
    library.update(tmp_path / "alpha", pinned=True, tags=["física", "2026"])
    assert [entry.name for entry in library.search()][0] == "alpha"
    assert [entry.name for entry in library.search("FISICA")] == ["alpha"]
    assert [entry.name for entry in library.search(tag="2026")] == ["alpha"]
    assert library.tags() == ["2026", "física"]
    library.forget(tmp_path / "beta")
    assert {entry.name for entry in Library().search()} == {"alpha", "gama"}
    assert (tmp_path / "beta").is_dir()
    assert clean_tags([" b", "a", "b ", ""]) == ["a", "b"]


def test_unsaved_text_is_recovered(tmp_path: Path) -> None:
    path = tmp_path / "main.tex"
    assert recovery.find(path) is None
    recovery.keep(path, "ação")
    assert recovery.find(path).text == "ação"
    assert recovery.find(tmp_path / "other.tex") is None
    recovery.discard(path)
    assert recovery.find(path) is None


@pytest.mark.parametrize("language", ["en", "pt_BR"])
def test_every_template_makes_a_complete_document(tmp_path: Path, language: str) -> None:
    for number, template in enumerate(templates.available()):
        folder = templates.create(template, tmp_path / str(number), "A & B", "Zé 100%", language)
        texts = [path.read_text("utf-8") for path in folder.rglob("*.tex")]
        assert not any("<<" in text for text in texts), template.name
        assert not any("A & B" in text or "100%" in text for text in texts), template.name
        project, index = Project(folder), SourceIndex()
        document = index.document(project.main_file(None, index))
        assert document.missing == [], template.name


def test_a_project_becomes_a_template(project: Project, tmp_path: Path) -> None:
    (project.folder / "paper.tex").write_text(DOCUMENT + "<<Introduction>> <<title>>")
    templates.save_personal(project, "Mine")
    template = templates.available()[-1]
    assert (template.name, template.is_personal) == ("Mine", True)
    folder = templates.create(template, tmp_path / "copy", "T", "A", "pt_BR")
    assert (folder / "paper.tex").read_text("utf-8").endswith("<<Introduction>> T")
    assert not (folder / "paper.log").exists()
    with pytest.raises(ProjectError, match="already exists"):
        templates.create(template, folder, "T", "A", "en")
