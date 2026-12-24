"""PyInstaller recipe: a folder with the program, Python and Qt that needs no installation.

Run it from the root of the repository; the result is ``dist/Vulpetex``:
``pyinstaller --noconfirm scripts/vulpetex.spec``

Two parts of Qt are left out because the program does not use them: the software version of
OpenGL and the translations to other languages. The licenses of Qt and Python require their text
to travel with the program, so the folder ``licenses`` holds them.
"""

import re
import sys
import sysconfig
from pathlib import Path

ROOT = Path(SPECPATH).parent
ASSETS = ROOT / "vulpetex" / "assets"
PYTHON_FOLDERS = (Path(sys.base_prefix), Path(sysconfig.get_path("stdlib")))
LICENSES = [
    (ROOT / "LICENSE", "licenses/vulpetex"),
    (ROOT / "scripts" / "licenses" / "LGPL-3.0.txt", "licenses/qt"),
    (ROOT / "scripts" / "licenses" / "GPL-3.0.txt", "licenses/qt"),
    *[
        (folder / "LICENSE.txt", "licenses/python")
        for folder in PYTHON_FOLDERS
        if (folder / "LICENSE.txt").is_file()
    ],
]

analysis = Analysis(
    [str(ROOT / "vulpetex" / "__main__.py")],
    pathex=[str(ROOT)],
    datas=[(str(ASSETS), "vulpetex/assets"), *[(str(path), to) for path, to in LICENSES]],
    excludes=["tkinter"],
)


def is_used(name: str) -> bool:
    path = Path(name)
    is_translation = path.parent.name == "translations"
    return path.name != "opengl32sw.dll" and (not is_translation or path.stem == "qtbase_pt_BR")


def version_information() -> object:
    """Return what Windows shows in the properties of the program and in the Task Manager."""
    if sys.platform != "win32":
        return None
    from PyInstaller.utils.win32 import versioninfo

    source = (ROOT / "vulpetex" / "__init__.py").read_text("utf-8")
    version = re.search(r'^__version__ = "(.+)"$', source, re.MULTILINE)[1]
    numbers = (*map(int, version.split(".")), 0)
    texts = {
        "FileDescription": "Vulpetex",
        "FileVersion": version,
        "LegalCopyright": "Vulpetex contributors, MIT license",
        "OriginalFilename": "Vulpetex.exe",
        "ProductName": "Vulpetex",
        "ProductVersion": version,
    }
    strings = [versioninfo.StringStruct(name, text) for name, text in texts.items()]
    return versioninfo.VSVersionInfo(
        ffi=versioninfo.FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[
            versioninfo.StringFileInfo([versioninfo.StringTable("040904B0", strings)]),
            versioninfo.VarFileInfo([versioninfo.VarStruct("Translation", [0x0409, 0x04B0])]),
        ],
    )


program = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    name="Vulpetex",
    icon=str(ROOT / "assets" / "vulpetex.ico"),
    version=version_information(),
    console=False,
    exclude_binaries=True,
)
COLLECT(
    program,
    [item for item in analysis.binaries if is_used(item[0])],
    [item for item in analysis.datas if is_used(item[0])],
    name="Vulpetex",
)
