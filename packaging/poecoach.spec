# PyInstaller one-folder build: poe-coach.exe (the app) and poecoach.exe (command line, PoB worker).
# Run it through packaging/build.ps1, which keeps the output outside the repo.
import re
import shutil
import subprocess
import sys
from importlib import metadata, util
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

from poecoach import __version__

HERE = Path(SPECPATH)
ROOT = HERE.parent

icon = Path(workpath) / "poe-coach.ico"
subprocess.run([sys.executable, str(HERE / "make_icon.py"), str(icon)], check=True)


def version_info(exe, description):
    numbers = ([int(n) for n in re.findall(r"\d+", __version__)] + [0] * 4)[:4]
    strings = {
        "CompanyName": "poe-coach",
        "FileDescription": description,
        "FileVersion": __version__,
        "InternalName": exe,
        "LegalCopyright": "Copyright (c) 2026 Tayler Luke, MIT licence",
        "OriginalFilename": exe,
        "ProductName": "poe-coach",
        "ProductVersion": __version__,
    }
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=tuple(numbers), prodvers=tuple(numbers)),
        kids=[
            StringFileInfo([StringTable("080904B0", [StringStruct(*s) for s in strings.items()])]),
            VarFileInfo([VarStruct("Translation", [0x0809, 1200])]),
        ],
    )


datas = collect_data_files("poecoach")
hidden = collect_submodules("poecoach")
if util.find_spec("mcp"):  # the optional extra behind `poecoach mcp`
    hidden.append("mcp.server")
    datas += copy_metadata("mcp")

a = Analysis(
    [str(HERE / "app_entry.py"), str(HERE / "cli_entry.py")],
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "pytest", "_pytest", "PyInstaller", "setuptools", "IPython", "numpy"],
)

# Qt plugins and libraries the widgets app never loads; the plugins drag in QML, Quick and Pdf.
UNUSED = re.compile(
    r"PySide6[\\/](translations[\\/]|opengl32sw\.dll|Qt6(Qml|Quick|Pdf|VirtualKeyboard|OpenGL)"
    r"|plugins[\\/](platforminputcontexts|imageformats[\\/]qpdf|generic|platforms[\\/]q(minimal|direct2d)))",
    re.IGNORECASE,
)
a.binaries = [t for t in a.binaries if not UNUSED.match(t[0])]
a.datas = [t for t in a.datas if not UNUSED.match(t[0])]

pyz = PYZ(a.pure)


def exe(name, entry, other, description, console):
    return EXE(
        pyz,
        [s for s in a.scripts if s[0] != other],
        exclude_binaries=True,
        name=name,
        console=console,
        icon=str(icon),
        version=version_info(f"{name}.exe", description),
        upx=False,  # packed exes get flagged by antivirus
    )


app = exe("poe-coach", "app_entry", "cli_entry", "poe-coach", console=False)
cli = exe("poecoach", "cli_entry", "app_entry", "poe-coach command line", console=True)
COLLECT(app, cli, a.binaries, a.datas, name="poe-coach", upx=False)

# -- licences, next to the exes where people look for them -------------------------------------

out = Path(DISTPATH) / "poe-coach"
shutil.copyfile(ROOT / "LICENSE", out / "LICENSE.txt")
shutil.copyfile(ROOT / "NOTICE", out / "NOTICE.txt")
licences = out / "licences"
shutil.copytree(HERE / "licences", licences)
shutil.copyfile(ROOT / "src/poecoach/ui/fonts/OFL-vollkorn.txt", licences / "Vollkorn-OFL.txt")

python = [Path(sys.base_prefix) / n for n in ("LICENSE.txt", "LICENSE", "Lib/LICENSE.txt")]
if not (found := next((p for p in python if p.is_file()), None)):
    raise SystemExit("Python's own licence file was not found, and the build must carry it")
shutil.copyfile(found, licences / "Python.txt")

owners = metadata.packages_distributions()
modules = {re.split(r"[.\\/]", t[0])[0] for t in (*a.pure, *a.binaries)}
bundled = {d for m in modules for d in owners.get(m, ())}
for name in sorted(bundled - {"poecoach"}, key=str.lower):
    if name.lower().startswith(("pyside6", "shiboken6")):
        continue  # the wheel only names the commercial licence; see PySide6-and-Qt.txt
    texts = [
        f
        for f in metadata.files(name) or ()
        if ".dist-info" in str(f) and re.match(r"(LICEN[CS]E|COPYING|NOTICE)", f.name, re.I)
    ]
    if not texts:
        raise SystemExit(f"{name} is in the build but has no licence file to ship")
    for i, f in enumerate(texts):
        shutil.copyfile(f.locate(), licences / f"{name}{f'-{i + 1}' if i else ''}.txt")
