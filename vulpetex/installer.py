"""Installing a TeX distribution for the person who uses the computer.

Windows gets MiKTeX, through its own setup program, and Linux gets TinyTeX, a small TeX Live. Both
stay in a folder of the user, need no administrator and fetch the packages of a document when it
is compiled. Nothing is installed without being asked for, because it is a large download from
another project.

What is downloaded runs programs, so its checksum is verified. The setup program of MiKTeX has a
fixed version, whose checksum is here; TinyTeX is released every month, and GitHub publishes the
checksum of each file.

The servers of MiKTeX are run by volunteers and one of them may not answer, so its downloads are
tried again with another one.

A distribution that is cut short would look complete to ``toolchain``. TinyTeX is prepared in
another folder and moved when it is ready; what an interrupted MiKTeX leaves is deleted.
"""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import os
import platform
import re
import shutil
import ssl
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from .errors import InstallError
from .i18n import tr
from .process import WINDOWS, Process, Runner
from .toolchain import find_program, personal_folder, program_folders

MIKTEX_SERVERS = ("https://miktex.org/download/ctan", "https://mirrors.ctan.org")
MIKTEX_SETUP = "systems/win32/miktex/setup/windows-x64/miktexsetup-5.5.0+1763023-x64.zip"
MIKTEX_SHA256 = "0571e90f6d94353089b4f189fd82a532f9fe559a388c7e7f1102b14b3c1ae27d"
TINYTEX_RELEASE = "https://api.github.com/repos/rstudio/tinytex-releases/releases/latest"
TINYTEX_FILES = "https://github.com/rstudio/tinytex-releases/releases/download/"
TINYTEX_SYSTEMS = {"x86_64": "linux-x86_64", "aarch64": "linux-arm64"}
CERTIFICATES = (
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/ca-bundle.pem",
    "/etc/ssl/cert.pem",
)
TIMEOUT_SECONDS = 30
DOWNLOAD_ATTEMPTS = 3
BLOCK_BYTES = 1 << 18
REMOVAL_ATTEMPTS = 10

_TOTAL_BYTES = re.compile(r"going to download (\d+) bytes")
_DOWNLOADED = re.compile(r"^([\d.]+) MB, [\d.]+ Mbit/s")
_TOTAL_PACKAGES = re.compile(r"going to install .*\((\d+) package")
_EXTRACTED = re.compile(r"^extracting files from ")


@dataclass(frozen=True)
class Distribution:
    """What can be installed here: its name, its page, and its size in megabytes.

    ``download`` is what comes through the network and ``space`` what the disk needs meanwhile.
    """

    name: str
    page: str
    download: int
    space: int


MIKTEX = Distribution("MiKTeX", "https://miktex.org", 215, 1500)
TINYTEX = Distribution("TinyTeX", "https://yihui.org/tinytex", 55, 600)


def distribution() -> Distribution | None:
    """Return the distribution for this computer, or ``None`` when there is none."""
    machine = platform.machine()
    if WINDOWS:
        return MIKTEX if machine.lower() in ("amd64", "x86_64", "arm64") else None
    return TINYTEX if platform.system() == "Linux" and machine in TINYTEX_SYSTEMS else None


def _ignore(_value: object) -> None:
    """Default listener."""


class Installer:
    """Installs the distribution of this computer; ``cancel`` may be called from another thread.

    ``on_step`` receives what is being done, ``on_output`` every line the programs print, and
    ``on_progress`` how much of the step is done, from 0 to 1, or ``None`` when nobody knows.
    They are called from the thread that runs ``install``.
    """

    def __init__(
        self,
        on_step: Callable[[str], None] = _ignore,
        on_output: Callable[[str], None] = _ignore,
        on_progress: Callable[[float | None], None] = _ignore,
        start: Callable[..., Process] = Process,
    ) -> None:
        self.on_step = on_step
        self.on_output = on_output
        self.on_progress = on_progress
        self._runner = Runner(start)
        self._shown: int | None = None

    def cancel(self) -> None:
        self._runner.cancel()

    def install(self) -> None:
        """Install the distribution.

        Raises ``InstallError`` when it fails and ``Cancelled`` when it was cancelled.
        """
        chosen, target = distribution(), personal_folder()
        if chosen is None:
            raise InstallError(tr("Vulpetex cannot install TeX on this kind of computer."))
        try:
            if target.exists() and any(target.iterdir()):
                message = tr("The folder {path} already exists. Rename it and try again.", path=target)
                raise InstallError(message)
            target.parent.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(target.parent).free < chosen.space * 1_000_000:
                message = tr("There is not enough free space: {size} MB are needed.", size=chosen.space)
                raise InstallError(message)
            if chosen is MIKTEX:
                self._install_miktex(target)
            else:
                self._install_tinytex(target)
        except (OSError, ValueError, http.client.HTTPException, tarfile.TarError) as error:
            reason = getattr(error, "reason", error)
            raise InstallError(tr("The installation failed: {reason}", reason=reason)) from error
        if not find_program("pdflatex", program_folders(target)):
            raise InstallError(tr("The installation ended without a program that compiles."))

    def _install_miktex(self, target: Path) -> None:
        with (
            tempfile.TemporaryDirectory(prefix="vulpetex-", ignore_cleanup_errors=True) as name,
            _removed_after_failure(target),
        ):
            folder = Path(name)
            self._begin(tr("Downloading {name}…", name=MIKTEX.name))
            setup = self._miktex_setup(folder)
            options = [
                "--verbose",
                "--shared=no",
                "--package-set=basic",
                f"--local-package-repository={folder / 'packages'}",
            ]
            download = [setup, *options, "download"]
            self._run_one_of([download] * DOWNLOAD_ATTEMPTS, folder, self._downloaded())
            self._begin(tr("Installing {name}…", name=MIKTEX.name))
            self._run([setup, *options, "install"], folder, self._extracted())
            self._begin(tr("Preparing {name}…", name=MIKTEX.name))
            programs = target / "miktex" / "bin" / "x64"
            automatic = ["--enable-installer", "--set-config-value=[MPM]AutoInstall=t"]
            self._run([programs / "initexmf.exe", *automatic], programs, required=False)
            update = ["packages", "update-package-database"]
            self._run([programs / "miktex.exe", *update], programs, required=False)

    def _miktex_setup(self, folder: Path) -> Path:
        """Download the setup program of MiKTeX with the program that Windows has for that.

        It uses the certificates of Windows, which fetches the ones it lacks. Python only knows
        those that are already there.
        """
        archive = folder / "setup.zip"
        curl = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "curl.exe")
        options = ["--fail", "--location", "--silent", "--show-error", "--retry", "1"]
        command = [curl, *options, "--connect-timeout", "15", "--output", archive]
        servers = [[*command, f"{server}/{MIKTEX_SETUP}"] for server in MIKTEX_SERVERS]
        self._run_one_of(servers, folder)
        _verify(archive, MIKTEX_SHA256)
        program = folder / "miktexsetup_standalone.exe"
        with zipfile.ZipFile(archive) as content:
            program.write_bytes(content.read(program.name))
        return program

    def _install_tinytex(self, target: Path) -> None:
        if shutil.which("perl") is None:
            raise InstallError(
                tr("TinyTeX needs Perl. Install Perl with the program manager of the system.")
            )
        with tempfile.TemporaryDirectory(prefix=".vulpetex-", dir=target.parent) as name:
            folder = Path(name)
            self._begin(tr("Downloading {name}…", name=TINYTEX.name))
            address, size, checksum = _tinytex_file()
            archive = folder / "tinytex.tar.xz"
            self._download(address, archive, size)
            _verify(archive, checksum)
            self._begin(tr("Installing {name}…", name=TINYTEX.name))
            root = self._extract(archive, folder / "content")
            self._runner.check()
            root.rename(target)
        self._begin(tr("Preparing {name}…", name=TINYTEX.name))
        manager = find_program("tlmgr", program_folders(target))
        if manager is not None:
            script = ["postaction", "install", "script", "xetex"]
            self._run([manager, *script], manager.parent, required=False)

    def _download(self, address: str, target: Path, size: int) -> None:
        done = 0
        with _open(address) as answer, target.open("wb") as file:
            while block := answer.read(BLOCK_BYTES):
                self._runner.check()
                file.write(block)
                done += len(block)
                self._progress(done, size)

    def _extract(self, archive: Path, folder: Path) -> Path:
        """Unpack a TeX Live and return its root, whatever the archive calls it."""
        size = archive.stat().st_size
        with archive.open("rb") as file, tarfile.open(fileobj=file, mode="r:xz") as content:
            content.extraction_filter = getattr(tarfile, "data_filter", None)
            for member in content:
                self._runner.check()
                content.extract(member, folder)
                self._progress(file.tell(), size)
        for database in folder.glob("*/tlpkg/texlive.tlpdb"):
            return database.parent.parent
        raise InstallError(tr("The installation ended without a program that compiles."))

    def _downloaded(self) -> Callable[[str], None]:
        """Return a listener that follows how much the setup program of MiKTeX downloaded."""
        total = done = 0.0

        def listen(line: str) -> None:
            nonlocal total, done
            if found := _TOTAL_BYTES.search(line):
                total, done = float(found[1]), 0.0
            elif found := _DOWNLOADED.search(line):
                done += float(found[1]) * 1_000_000
                self._progress(done, total)

        return listen

    def _extracted(self) -> Callable[[str], None]:
        """Return a listener that follows how many packages of MiKTeX were installed."""
        total = done = 0

        def listen(line: str) -> None:
            nonlocal total, done
            if found := _TOTAL_PACKAGES.search(line):
                total = int(found[1])
            elif _EXTRACTED.search(line):
                done += 1
                self._progress(done, total)

        return listen

    def _begin(self, step: str) -> None:
        self._runner.check()
        self._shown = None
        self.on_step(step)
        self.on_progress(None)

    def _progress(self, done: float, total: float) -> None:
        percent = min(int(100 * done / total), 100) if total else None
        if percent != self._shown:
            self._shown = percent
            self.on_progress(None if percent is None else percent / 100)

    def _run_one_of(
        self,
        commands: Sequence[Sequence[str | Path]],
        folder: Path,
        listen: Callable[[str], None] = _ignore,
    ) -> None:
        """Run the first of ``commands`` that works; raises ``InstallError`` when none does."""
        *others, last = commands
        if not any(self._run(command, folder, listen, required=False) for command in others):
            self._run(last, folder, listen)

    def _run(
        self,
        command: Sequence[str | Path],
        folder: Path,
        listen: Callable[[str], None] = _ignore,
        *,
        required: bool = True,
    ) -> bool:
        """Run one program and tell whether it worked.

        Raises ``InstallError`` when it is ``required`` and fails.
        """
        name, last = Path(command[0]).name, ""

        def on_output(line: str) -> None:
            nonlocal last
            last = line.strip() or last
            listen(line.strip())
            self.on_output(line)

        self.on_output(f"$ {name} {' '.join(str(part) for part in command[1:])}\n")
        code = self._runner.run(command, folder, on_output=on_output)
        if code and required:
            reason = last or tr("code {code}", code=code)
            raise InstallError(tr("{name} failed: {reason}", name=name, reason=reason))
        return not code


@contextlib.contextmanager
def _removed_after_failure(target: Path) -> Iterator[None]:
    """Delete an unfinished ``target``; Windows takes a moment to release the files in use."""
    is_complete = False
    try:
        yield
        is_complete = True
    finally:
        attempts = 0 if is_complete else REMOVAL_ATTEMPTS
        while attempts and target.exists():
            shutil.rmtree(target, ignore_errors=True)
            attempts -= 1
            time.sleep(1 if target.exists() else 0)


def _tinytex_file() -> tuple[str, int, str]:
    """Return the address, the size and the checksum of the newest TinyTeX for this computer."""
    with _open(TINYTEX_RELEASE) as answer:
        release = json.load(answer)
    pattern = re.compile(
        rf"TinyTeX-1-{re.escape(TINYTEX_SYSTEMS[platform.machine()])}-v[\d.]+\.tar\.xz"
    )
    for item in release.get("assets", ()):
        name, address = item.get("name", ""), item.get("browser_download_url", "")
        checksum = item.get("digest") or ""
        is_official = address.startswith(TINYTEX_FILES) and checksum.startswith("sha256:")
        if pattern.fullmatch(name) and is_official:
            return address, item.get("size", 0), checksum.removeprefix("sha256:")
    raise InstallError(tr("The newest TinyTeX has no file for this computer."))


def _open(address: str) -> http.client.HTTPResponse:
    """Open an address, with the certificates of the system.

    A packaged program carries the OpenSSL of the system where it was built, which may look for
    them in another folder.
    """
    context = ssl.create_default_context()
    if not context.cert_store_stats()["x509_ca"]:
        for bundle in CERTIFICATES:
            if Path(bundle).is_file():
                context.load_verify_locations(bundle)
                break
    request = urllib.request.Request(address, headers={"User-Agent": "Vulpetex"})
    return urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS, context=context)


def _verify(file: Path, checksum: str) -> None:
    with file.open("rb") as content:
        found = hashlib.file_digest(content, "sha256").hexdigest()
    if found != checksum:
        raise InstallError(tr("The downloaded file is not the expected one, so it was not used."))
