"""Tests for the installation of TeX, with the network and the setup programs replaced."""

from __future__ import annotations

import hashlib
import io
import json
import platform
import shutil
import subprocess
import tarfile
import zipfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest

from vulpetex import installer, process, toolchain
from vulpetex.build import Builder, BuildRequest, Status
from vulpetex.errors import InstallError
from vulpetex.installer import MIKTEX, TINYTEX, Installer
from vulpetex.process import Cancelled, Process

SUFFIX = ".exe" if process.WINDOWS else ""
NAME = "TinyTeX-1-linux-x86_64-v2026.12.tar.xz"
NOBODY = "https://localhost:9/"
ANYBODY = ""


@pytest.fixture
def target(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return where the distribution goes, inside the folder of the test."""
    folder = tmp_path / "user" / "TeX"
    monkeypatch.setattr(installer, "personal_folder", lambda: folder)
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: SimpleNamespace(free=9e12))
    return folder


class Programs:
    """Stands in for the programs of an installation; ``acts`` gives what each one does."""

    def __init__(self, **acts: Callable[[list[str]], tuple[int, str]]) -> None:
        self.acts = acts
        self.commands: list[list[str]] = []

    def __call__(self, command: Sequence, _cwd: Path, _extra: Mapping | None) -> Programs:
        self.commands.append([Path(command[0]).stem, *map(str, command[1:])])
        return self

    def wait(self, on_output: Callable[[str], None]) -> int:
        name, *arguments = self.commands[-1]
        code, output = self.acts.get(name, lambda _arguments: (0, ""))(arguments)
        for line in output.splitlines(keepends=True):
            on_output(line)
        return code

    def kill(self) -> None:
        pass


def tinytex_archive() -> bytes:
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:xz") as archive:
        for name in ("pdflatex", "tlmgr"):
            member = tarfile.TarInfo(f".TinyTeX/bin/x86_64-linux/{name}{SUFFIX}")
            member.mode, member.size = 0o755, 4
            archive.addfile(member, io.BytesIO(b"tex\n"))
        archive.addfile(tarfile.TarInfo(".TinyTeX/tlpkg/texlive.tlpdb"))
    return data.getvalue()


@pytest.fixture
def network(target: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """Serve a release of TinyTeX; the values may be changed before the installation."""
    archive = tinytex_archive()
    served = {
        "archive": archive,
        "assets": [
            {
                "name": NAME,
                "browser_download_url": installer.TINYTEX_FILES + NAME,
                "size": len(archive),
                "digest": "sha256:" + hashlib.sha256(archive).hexdigest(),
            }
        ],
    }

    def answer(address: str) -> io.BytesIO:
        if address == installer.TINYTEX_RELEASE:
            return io.BytesIO(json.dumps({"assets": served["assets"]}).encode())
        assert address == installer.TINYTEX_FILES + NAME
        return io.BytesIO(served["archive"])

    monkeypatch.setattr(installer, "distribution", lambda: TINYTEX)
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(installer, "_open", answer)
    return served


def test_tinytex_is_installed_and_found(target: Path, network: dict[str, object]) -> None:
    steps, fractions, programs = [], [], Programs()
    Installer(steps.append, on_progress=fractions.append, start=programs).install()
    assert steps == ["Downloading TinyTeX…", "Installing TinyTeX…", "Preparing TinyTeX…"]
    assert fractions.count(None) == 3
    assert 1.0 in fractions
    assert programs.commands == [["tlmgr", "postaction", "install", "script", "xetex"]]
    folders = toolchain.program_folders(target)
    assert toolchain.find_program("pdflatex", folders).is_relative_to(target)
    assert [path.name for path in target.parent.iterdir()] == ["TeX"]


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"archive": b"something else"}, "not the expected one"),
        ({"assets": []}, "no file for this computer"),
        ({"assets": [{"name": NAME, "browser_download_url": "https://example.org/x"}]}, "no file"),
    ],
)
def test_a_file_that_is_not_the_official_one_is_refused(
    target: Path, network: dict[str, object], change: dict[str, object], reason: str
) -> None:
    network.update(change)
    with pytest.raises(InstallError, match=reason):
        Installer(start=Programs()).install()
    assert list(target.parent.iterdir()) == []


def test_a_failed_download_is_explained(
    target: Path, network: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(_address: str) -> None:
        raise OSError("Name or service not known")

    monkeypatch.setattr(installer, "_open", fail)
    with pytest.raises(InstallError, match="Name or service not known"):
        Installer(start=Programs()).install()


def test_a_cancelled_download_leaves_nothing(target: Path, network: dict[str, object]) -> None:
    job = Installer(on_progress=lambda fraction: fraction and job.cancel(), start=Programs())
    with pytest.raises(Cancelled):
        job.install()
    assert list(target.parent.iterdir()) == []


def test_nothing_is_replaced(target: Path, network: dict[str, object]) -> None:
    target.mkdir(parents=True)
    (target / "mine.txt").touch()
    with pytest.raises(InstallError, match="already exists"):
        Installer(start=Programs()).install()
    assert (target / "mine.txt").exists()


def test_the_free_space_is_checked_first(
    target: Path, network: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: SimpleNamespace(free=1))
    with pytest.raises(InstallError, match="600 MB"):
        Installer(start=Programs()).install()


class Miktex(Programs):
    """The programs that install MiKTeX: curl, its setup program and the ones it installs."""

    def __init__(self, target: Path) -> None:
        super().__init__(curl=self.curl, miktexsetup_standalone=self.setup)
        self.target = target
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("miktexsetup_standalone.exe", b"setup")
        self.archive = data.getvalue()
        self.code = 0
        self.silent_servers = 0
        self.failed_downloads = 0

    def curl(self, arguments: list[str]) -> tuple[int, str]:
        if self.silent_servers:
            self.silent_servers -= 1
            return 28, "curl: (28) Could not connect to server\n"
        Path(arguments[-2]).write_bytes(self.archive)
        return 0, ""

    def setup(self, arguments: list[str]) -> tuple[int, str]:
        if arguments[-1] == "download":
            if self.failed_downloads:
                self.failed_downloads -= 1
                return 1, "going to download 8000000 bytes\n4.00 MB, 9.00 Mbit/s\nno answer\n"
            return 0, "going to download 4000000 bytes\n1.00 MB, 9.00 Mbit/s\n3.00 MB, 9.00 Mbit/s\n"
        programs = self.target / "miktex" / "bin" / "x64"
        programs.mkdir(parents=True)
        for name in ("pdflatex", "initexmf", "miktex"):
            path = programs / f"{name}{SUFFIX}"
            path.touch()
            path.chmod(0o755)
        lines = ["going to install 9 file(s) (2 package(s))", "extracting files from a.tar.lzma..."]
        return self.code, "\n".join([*lines, "extracting files from b.tar.lzma...", "the end"])


@pytest.fixture
def miktex(target: Path, monkeypatch: pytest.MonkeyPatch) -> Miktex:
    programs = Miktex(target)
    monkeypatch.setattr(installer, "distribution", lambda: MIKTEX)
    digest = hashlib.sha256(programs.archive).hexdigest()
    monkeypatch.setattr(installer, "MIKTEX_SHA256", digest)
    return programs


def test_miktex_is_installed_by_its_own_program(target: Path, miktex: Miktex) -> None:
    steps, fractions = [], []
    Installer(steps.append, on_progress=fractions.append, start=miktex).install()
    assert steps == ["Downloading MiKTeX…", "Installing MiKTeX…", "Preparing MiKTeX…"]
    assert fractions == [None, 0.25, 1.0, None, 0.5, 1.0, None]
    names = [command[0] for command in miktex.commands]
    assert names == ["curl", *["miktexsetup_standalone"] * 2, "initexmf", "miktex"]
    assert [command[-1] for command in miktex.commands[1:3]] == ["download", "install"]
    assert "--shared=no" in miktex.commands[1]
    assert toolchain.find_program("pdflatex", toolchain.program_folders(target))


def test_another_server_is_used_when_one_of_miktex_does_not_answer(
    target: Path, miktex: Miktex
) -> None:
    miktex.silent_servers, miktex.failed_downloads, fractions = 1, 2, []
    Installer(on_progress=fractions.append, start=miktex).install()
    assert fractions == [None, 0.5, 0.25, 1.0, None, 0.5, 1.0, None]
    downloads = [command[-1] for command in miktex.commands if command[0] == "curl"]
    assert [address.partition("/systems/")[0] for address in downloads] == [
        "https://miktex.org/download/ctan",
        "https://mirrors.ctan.org",
    ]
    names = [command[-1] for command in miktex.commands if command[0] != "curl"]
    assert names[:4] == ["download", "download", "download", "install"]


def test_the_last_server_that_fails_is_explained(target: Path, miktex: Miktex) -> None:
    miktex.silent_servers = 9
    with pytest.raises(InstallError, match="Could not connect to server"):
        Installer(start=miktex).install()
    assert len(miktex.commands) == len(installer.MIKTEX_SERVERS)
    miktex.silent_servers, miktex.failed_downloads = 0, 9
    with pytest.raises(InstallError, match="no answer"):
        Installer(start=miktex).install()
    assert not target.exists()


def test_the_setup_program_of_miktex_must_be_the_known_one(target: Path, miktex: Miktex) -> None:
    miktex.archive += b"changed"
    with pytest.raises(InstallError, match="not the expected one"):
        Installer(start=miktex).install()
    assert [command[0] for command in miktex.commands] == ["curl"]


def test_an_unfinished_miktex_is_deleted(target: Path, miktex: Miktex) -> None:
    miktex.code = 1
    with pytest.raises(InstallError, match="failed: the end"):
        Installer(start=miktex).install()
    assert not target.exists()


def test_each_system_gets_its_distribution(monkeypatch: pytest.MonkeyPatch) -> None:
    cases = [
        (True, "Windows", "AMD64", MIKTEX),
        (False, "Linux", "x86_64", TINYTEX),
        (False, "Linux", "aarch64", TINYTEX),
        (False, "Linux", "riscv64", None),
        (False, "Darwin", "arm64", None),
    ]
    for windows, system, machine, expected in cases:
        monkeypatch.setattr(installer, "WINDOWS", windows)
        monkeypatch.setattr(platform, "system", lambda name=system: name)
        monkeypatch.setattr(platform, "machine", lambda name=machine: name)
        assert installer.distribution() is expected


@pytest.mark.installation
def test_the_real_distribution() -> None:
    """Change the computer that runs it: what other projects publish and print may change too."""
    fractions: dict[str, list[float]] = {}

    def advance(fraction: float | None) -> None:
        if fraction is not None:
            fractions[list(fractions)[-1]].append(fraction)

    Installer(
        lambda step: fractions.setdefault(step, []), lambda line: print(line, end=""), advance
    ).install()
    folder = toolchain.personal_folder()
    size = sum(path.stat().st_size for path in folder.rglob("*") if path.is_file()) / 1_000_000
    found = toolchain.detect()
    print(f"{found.name}: {size:.0f} MB in {folder}\n{fractions}\n{sorted(found.programs)}")
    assert {"pdflatex", "xelatex", "lualatex", "bibtex"} <= set(found.programs)
    assert size < installer.distribution().space
    downloaded, extracted, _ = fractions.values()
    for values in (downloaded, extracted):
        assert values == sorted(values)
        assert len(values) > 9
        assert values[-1] > 0.9


@pytest.mark.installation
@pytest.mark.skipif(not process.WINDOWS, reason="only MiKTeX installs packages by itself")
@pytest.mark.parametrize(("cut", "status"), [(99, Status.FAILED), (1, Status.SUCCESS)])
def test_a_server_of_miktex_that_does_not_answer(tmp_path: Path, cut: int, status: Status) -> None:
    """Cut the server of the first ``cut`` programs, which fails as one without the package."""
    tools, names = toolchain.detect(), []
    settings = tools.programs["pdflatex"].with_name("initexmf.exe")

    def use(server: str) -> None:
        subprocess.run([settings, f"--set-config-value=[MPM]RemoteRepository={server}"], check=True)

    def start(command: Sequence, folder: Path, extra: Mapping[str, str]) -> Process:
        names.append(Path(command[0]).stem)
        use(NOBODY if len(names) <= cut else ANYBODY)
        return Process(command, folder, extra)

    main = tmp_path / "main.tex"
    main.write_text("\\documentclass{article}\\usepackage{lipsum}\\begin{document}a\\end{document}")
    builder = Builder(tools, on_output=lambda line: print(line, end=""), start=start)
    try:
        result = builder.build(BuildRequest(main, install_packages=True))
    finally:
        use(ANYBODY)
    print(names, *result.problems, sep="\n")
    assert result.status is status
    assert names[:2] == ["pdflatex", "miktex"]
    is_told = any("could not be installed" in problem.message for problem in result.problems)
    assert is_told == (status is Status.FAILED)
