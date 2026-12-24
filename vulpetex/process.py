"""Running external programs.

Programs are started without a shell and with a list of arguments, so nothing in a file name is
interpreted. They get no input, because a TeX program that waits for an answer would hang, and
their whole process tree dies when a compilation is cancelled.

A packaged program carries its own libraries and announces them to child processes. The child
environment removes that, or TeX would load libraries meant for Vulpetex.

TeX programs start others by name, such as the converter of EPS figures. Windows looks for them in
the current folder first, which is the folder of the document, and a relative entry of ``PATH``
does the same anywhere. The child environment turns both off, because a downloaded project could
bring a program with one of those names. It adds the folder of the program itself, because a
distribution may not be in ``PATH``, or not yet when it has just been installed.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import signal
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path

WINDOWS = sys.platform == "win32"


def child_environment(
    extra: Mapping[str, str] | None = None, program: str | Path = ""
) -> dict[str, str]:
    """Return the environment for the external ``program``, with ``extra`` applied on top."""
    environment = dict(os.environ)
    folders = [
        folder
        for folder in environment.get("PATH", "").split(os.pathsep)
        if os.path.isabs(folder.strip('"')) and not _is_bundled(folder.strip('"'))
    ]
    own = os.path.dirname(program)
    if os.path.isabs(own) and own not in folders:
        folders.insert(0, own)
    environment["PATH"] = os.pathsep.join(folders)
    if WINDOWS:
        environment["NoDefaultCurrentDirectoryInExePath"] = "1"
    if getattr(sys, "frozen", False):
        for name in ("LD_LIBRARY_PATH", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH"):
            environment.pop(name, None)
        original = environment.pop("LD_LIBRARY_PATH_ORIG", None)
        if original:
            environment["LD_LIBRARY_PATH"] = original
    environment.update(extra or {})
    return environment


def _is_bundled(folder: str) -> bool:
    """Tell whether ``folder`` came with a packaged program, which also adds that of Qt."""
    bundle = getattr(sys, "_MEIPASS", None)
    return bundle is not None and Path(folder).is_relative_to(bundle)


@contextlib.contextmanager
def system_libraries() -> Iterator[None]:
    """Restore the default Windows library search while a child process starts."""
    folder = getattr(sys, "_MEIPASS", None)
    if not WINDOWS or folder is None:
        yield
        return
    kernel = ctypes.windll.kernel32  # type: ignore[attr-defined]
    kernel.SetDllDirectoryW(None)
    try:
        yield
    finally:
        kernel.SetDllDirectoryW(folder)


def _options() -> dict[str, object]:
    """Keep Windows from flashing a console and give the child its own process group."""
    if WINDOWS:
        return {"creationflags": subprocess.CREATE_NO_WINDOW}  # type: ignore[attr-defined]
    return {"start_new_session": True}


class Process:
    """One external program whose output is read line by line."""

    def __init__(
        self, command: Sequence[str | Path], cwd: Path, extra: Mapping[str, str] | None = None
    ) -> None:
        with system_libraries():
            self._popen = subprocess.Popen(
                [str(part) for part in command],
                cwd=cwd,
                env=child_environment(extra, command[0]),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                **_options(),
            )

    def wait(self, on_output: Callable[[str], None]) -> int:
        """Pass the output to ``on_output`` as it arrives and return the exit code."""
        stream = self._popen.stdout
        assert stream is not None
        with stream:
            for line in iter(stream.readline, b""):
                on_output(line.decode("utf-8", "replace"))
        return self._popen.wait()

    def kill(self) -> None:
        """Stop the program and everything it started."""
        if self._popen.poll() is not None:
            return
        if WINDOWS:
            taskkill = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "taskkill.exe")
            with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                subprocess.run(
                    [str(taskkill), "/F", "/T", "/PID", str(self._popen.pid)],
                    capture_output=True,
                    timeout=10,
                    check=False,
                    **_options(),
                )
        else:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self._popen.pid, signal.SIGKILL)
        with contextlib.suppress(OSError):
            self._popen.kill()


class Cancelled(Exception):
    """Unwinds a task whose programs the user stopped; it never reaches the interface."""


class Runner:
    """Runs programs one after the other; ``cancel`` may be called from another thread."""

    def __init__(self, start: Callable[..., Process] = Process) -> None:
        self._start = start
        self._cancelled = threading.Event()
        self._lock = threading.Lock()
        self._process: Process | None = None

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def check(self) -> None:
        """Raise ``Cancelled`` when the task was cancelled."""
        if self.cancelled:
            raise Cancelled

    def cancel(self) -> None:
        """Stop the running program and every later one."""
        self._cancelled.set()
        with self._lock:
            process = self._process
        if process is not None:
            process.kill()

    def run(
        self,
        command: Sequence[str | Path],
        cwd: Path,
        extra: Mapping[str, str] | None = None,
        on_output: Callable[[str], None] = lambda _line: None,
    ) -> int:
        """Run one program to its end and return its exit code.

        Raises ``Cancelled``, and ``OSError`` when the program cannot start.
        """
        self.check()
        process = self._start(command, cwd, extra)
        with self._lock:
            self._process = process
        if self.cancelled:
            process.kill()
        try:
            code = process.wait(on_output)
        finally:
            with self._lock:
                self._process = None
        self.check()
        return code


def capture(command: Sequence[str | Path], cwd: Path, timeout: float) -> str:
    """Return the output of a short command, or an empty string when it fails to run."""
    try:
        with system_libraries():
            result = subprocess.run(
                [str(part) for part in command],
                cwd=cwd,
                env=child_environment(program=command[0]),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                check=False,
                **_options(),
            )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.decode("utf-8", "replace")
