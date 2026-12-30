"""Builds "Xeno360.exe" from Linux.

    python3 build_windows_exe.py PARTS OUT [--wine]

PARTS holds the original downloads: python/ (a relocatable Windows Python 3.13), the PySide6-Essentials and shiboken6
wheels for Windows, the SDK's win-amd64 zip, the CMake zip for Windows, ninja.exe and LLVM's win64 .exe. Needs
makensis and 7z. With --wine,
Python's own files are compiled ahead, so the first start is quicker.
"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from launcher import VERSION
from launcher.toolchain import SDK_SHA256, SDK_VERSION

QT_FILES = ("__init__.py", "_config.py", "_git_pyside_version.py", "QtCore.pyd", "QtGui.pyd", "QtWidgets.pyd", "Qt6Core.dll",
            "Qt6Gui.dll", "Qt6Widgets.dll", "Qt6Svg.dll", "plugins/platforms/qwindows.dll", "plugins/imageformats/qsvg.dll",
            "plugins/iconengines/qsvgicon.dll", "plugins/styles/qmodernwindowsstyle.dll")
LLVM_SHA256 = "16e5709785fef73c854646241c4a92c5cd574318d1b33c63330dd7721903e55c"
LLVM_FILES = ("clang.exe", "lld-link.exe", "llvm-ar.exe", "llvm-objcopy.exe", "llvm-objdump.exe", "llvm-nm.exe", "llvm-mt.exe",
              "clang-scan-deps.exe")
QT_STARTS = ("pyside6.abi3.dll", "msvcp", "vcruntime", "concrt", "support/")
PYTHON_SKIP = ("tcl", "include", "libs", "Scripts", "Lib/test", "Lib/tkinter", "Lib/idlelib", "Lib/ensurepip", "Lib/turtledemo",
               "Lib/turtle.py", "Lib/site-packages", "Lib/pydoc_data", "Lib/unittest", "Lib/venv", "Lib/lib2to3",
               "DLLs/_tkinter.pyd", "DLLs/_sqlite3.pyd", "DLLs/sqlite3.dll", "Lib/sqlite3")
PYTHON_SKIP_STARTS = ("DLLs/tcl", "DLLs/tk", "DLLs/_test", "DLLs/_ctypes_test", "DLLs/xxlimited")


def main():
    parts, out = Path(sys.argv[1]), Path(sys.argv[2]).resolve()
    with tempfile.TemporaryDirectory() as temp:
        stage = Path(temp) / "stage"
        app = stage / "app"
        python = app / "python"
        for path in (parts / "python").rglob("*"):
            inside = path.relative_to(parts / "python").as_posix()
            if (path.is_dir() or path.suffix == ".pdb" or "__pycache__" in inside or inside.startswith(PYTHON_SKIP_STARTS)
                    or any(inside == s or inside.startswith(s + "/") for s in PYTHON_SKIP)):
                continue
            copy(path, python / inside)
        packages = python / "Lib" / "site-packages"
        licenses = app / "licenses"
        for wheel in parts.glob("*.whl"):
            with zipfile.ZipFile(wheel) as z:
                for name in z.namelist():
                    folder, _, inside = name.partition("/")
                    if folder == "shiboken6" and not inside.endswith((".pyi", ".lib", ".h")) or folder == "PySide6" and (
                            inside in QT_FILES or inside.startswith(QT_STARTS)):
                        z.extract(name, packages)
                    elif "/licenses/" in name and not name.endswith("/"):
                        target = licenses / "qt" / Path(name).name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(z.read(name))
        missing = [name for name in QT_FILES if not (packages / "PySide6" / name).exists()]
        if missing:
            sys.exit(f"The PySide6 wheel has no {missing}")

        for name in ("run.py", "README.md", "launcher", "installers", "licenses"):
            source = ROOT / name
            for path in [source] if source.is_file() else source.rglob("*"):
                if path.is_file() and "__pycache__" not in path.parts:
                    copy(path, app / path.relative_to(ROOT))
        copy(HERE / "xeno360.ico", app / "xeno360.ico")
        copy(parts / "python" / "LICENSE.txt", licenses / "python.txt")
        (licenses / "bundled.txt").write_text(BUNDLED.replace("{SDK}", SDK_VERSION), "utf-8")

        archive = next(parts.glob("*rexglue*.zip"))
        if hashlib.sha256(archive.read_bytes()).hexdigest() != SDK_SHA256["win-amd64"]:
            sys.exit("The SDK zip is not the pinned one")
        with zipfile.ZipFile(archive) as z:                       # the debug symbols are 400 MB and optional
            z.extractall(stage / "sdk", [name for name in z.namelist() if not name.endswith(".pdb")])
        with zipfile.ZipFile(next(parts.glob("cmake-*.zip"))) as z:
            for item in z.infolist():
                inside = item.filename.partition("/")[2]
                if not item.is_dir() and (inside == "bin/cmake.exe" or inside.startswith("share/cmake-") and "/Help/" not in inside
                                          or "icense" in inside or "opyright" in inside):
                    target = stage / "cmake" / inside
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(z.read(item))
        copy(parts / "ninja.exe", stage / "ninja" / "ninja.exe")
        (app / "portable").write_text("The launcher keeps its data two folders up.\n", "utf-8")
        installer = next(parts.glob("LLVM-*.exe"))
        if hashlib.sha256(installer.read_bytes()).hexdigest() != LLVM_SHA256:
            sys.exit("The LLVM installer is not the pinned one")
        wanted = [f"bin/{name}" for name in LLVM_FILES] + ["lib/clang/22/include", "lib/clang/22/lib/windows/clang_rt.builtins-x86_64.lib"]
        subprocess.run(["7z", "x", "-y", "-bd", f"-o{stage / 'llvm'}", str(installer), *wanted], check=True, stdout=subprocess.DEVNULL)
        missing = [name for name in wanted if not (stage / "llvm" / name).exists()]
        if missing:
            sys.exit(f"The LLVM installer has no {missing}")
        copy(ROOT / "licenses" / "llvm.txt", stage / "llvm" / "LICENSE.txt")

        if "--wine" in sys.argv:
            env = {"HOME": os.environ.get("HOME", "/root"), "PATH": "/usr/bin:/bin", "WINEDEBUG": "-all",
                   "WINEPREFIX": str(Path(temp) / "wine")}
            subprocess.run(["/usr/lib/wine/wine64", str(python / "python.exe"), "-E", "-s", "-m", "compileall", "-q",
                            "--invalidation-mode", "unchecked-hash", str(python / "Lib"), str(app / "launcher")],
                           env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
            if not any((app / "launcher").rglob("*.pyc")):
                sys.exit("Python's files were not compiled ahead")

        digest = hashlib.sha256()
        for path in sorted(p for p in app.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
            digest.update(path.relative_to(app).as_posix().encode() + path.read_bytes())
        size = sum(p.stat().st_size for p in stage.rglob("*") if p.is_file()) >> 20
        out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["makensis", "-V2", "-NOCD", f"-DVERSION={VERSION}", f"-DBUILD={VERSION}-{digest.hexdigest()[:8]}",
                        f"-DSDK={SDK_VERSION}", f"-DSTAGE={stage}", f"-DOUT={out}",
                        str(HERE / "launcher.nsi")], check=True, cwd=HERE)
        print(f"{out}: {out.stat().st_size / 1e6:.0f} MB, {size} MB unpacked")


def copy(source: Path, target: Path):
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


BUNDLED = """Xeno360 includes these programs, each under its own license. Files the launcher does not use were left out:

Python                https://www.python.org                                 licenses/python.txt
Qt and PySide6        https://code.qt.io, https://www.qt.io (LGPL 3)         licenses/lgpl-3.0.txt and gpl-3.0.txt
ReXGlue SDK {SDK}    https://github.com/rexglue/rexglue-sdk                 sdk/{SDK}/win-amd64/licenses and bin
Clang and LLD         https://llvm.org (Apache 2.0 with LLVM exceptions)     licenses/llvm.txt
CMake                 https://cmake.org (BSD 3-Clause)                       tools/cmake
Ninja                 https://ninja-build.org (Apache 2.0)

The Qt libraries are separate files in python/Lib/site-packages/PySide6 and can be replaced with your own build.
The source code of every part is available at the addresses above.
"""

if __name__ == "__main__":
    main()
