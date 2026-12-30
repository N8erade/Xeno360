"""Finds or installs what a recompile needs: the ReXGlue SDK, Clang, CMake and Ninja."""
from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

WINDOWS = os.name == "nt"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Pinned on purpose. SDK releases change file formats and settings, so test before raising this.
SDK_VERSION = "0.16.1"
PLATFORM = "win-amd64" if WINDOWS else "linux-amd64"
SDK_SHA256 = {
    "win-amd64": "f836f889e7d566bf5930a5902f7a863b820a2bba1e056a3199c490fda673cd38",
    "linux-amd64": "6fd1ba0218ddcf4e086451ec32d7d0d17603aa5baea34a7e578865ee88e0db14",
}
SDK_URL = (
    f"https://github.com/rexglue/rexglue-sdk/releases/download/v{SDK_VERSION}/"
    f"rexglue-sdk-{SDK_VERSION}-{PLATFORM}.zip"
)
MIN_CLANG = 22 if WINDOWS else 20
MIN_CMAKE = (3, 25)


class Cancelled(Exception):
    pass


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


def supported_machine() -> bool:
    return sys.platform in ("win32", "linux") and platform.machine().lower() in ("amd64", "x86_64")


def _output(args, env=None) -> str:
    try:
        return subprocess.run(
            args, env=env, capture_output=True, text=True, errors="replace", timeout=60,
            creationflags=NO_WINDOW,
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _version(text: str) -> tuple[int, ...]:
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text)
    return tuple(int(g or 0) for g in match.groups()) if match else ()


class Toolchain:
    def __init__(self, home: Path):
        self.home = Path(home)
        self.sdk = self.home / "sdk" / SDK_VERSION / PLATFORM
        self._env: dict[str, str] | None = None

    @property
    def rexglue(self) -> Path:
        return self.sdk / "bin" / ("rexglue.exe" if WINDOWS else "rexglue")

    # -- environment ---------------------------------------------------------
    def env(self, refresh=False) -> dict[str, str]:
        """The environment that build commands run in."""
        if self._env is None or refresh:
            env = self._visual_studio_env() if WINDOWS else dict(os.environ)
            env["PATH"] = os.pathsep.join([str(self.rexglue.parent), env.get("PATH", "")])
            env["CMAKE_PREFIX_PATH"] = str(self.sdk)
            env["NO_COLOR"] = "1"
            self._env = env
        return dict(self._env)

    @staticmethod
    def visual_studio() -> Path | None:
        vswhere = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                       "Microsoft Visual Studio", "Installer", "vswhere.exe")
        if not vswhere.exists():
            return None
        # The SDK's libraries come from the 2026 tools (version 18), and older linkers cannot use them.
        found = _output([str(vswhere), "-latest", "-products", "*", "-version", "18.0", "-requires",
                         "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                         "-property", "installationPath", "-utf8"]).strip().splitlines()
        return Path(found[0]) if found else None

    def _visual_studio_env(self) -> dict[str, str]:
        env = {k.upper(): v for k, v in os.environ.items()}
        vs = self.visual_studio()
        extra = []
        if vs:
            script = vs / "Common7" / "Tools" / "VsDevCmd.bat"
            command = (f'cmd.exe /d /s /c "chcp 65001 >nul & call "{script}" -arch=amd64 -host_arch=amd64 '
                       f'-no_logo >nul & echo ===ENV=== & set"')
            try:
                raw = subprocess.run(command, capture_output=True, timeout=120,
                                     creationflags=NO_WINDOW).stdout.decode("utf-8", "replace")
            except (OSError, subprocess.TimeoutExpired):
                raw = ""
            env.update(parse_env(raw))
            extra = [vs / "VC" / "Tools" / "Llvm" / "x64" / "bin",
                     vs / "Common7" / "IDE" / "CommonExtensions" / "Microsoft" / "CMake" / "CMake" / "bin",
                     vs / "Common7" / "IDE" / "CommonExtensions" / "Microsoft" / "CMake" / "Ninja"]
        extra += [Path(os.environ.get("PROGRAMW6432") or os.environ.get("PROGRAMFILES", r"C:\Program Files"), "LLVM", "bin"),
                  self.home / "tools" / "llvm" / "bin", self.home / "tools" / "cmake" / "bin", self.home / "tools" / "ninja"]
        clangs = [p for p in extra if (p / "clang++.exe").exists()]
        own = self.home / "tools" / "llvm" / "bin"        # of equal versions, the one that came along wins
        clangs.sort(key=lambda p: (_version(_output([str(p / "clang++.exe"), "--version"])), p == own), reverse=True)
        ordered = clangs + [p for p in extra if p not in clangs and p.exists()]
        env["PATH"] = os.pathsep.join([*map(str, ordered), env.get("PATH", "")])
        return env

    # -- checks --------------------------------------------------------------
    def clang(self) -> str:
        """The C++ compiler to use, or an empty string."""
        path = self.env()["PATH"]
        names = ["clang++"] if WINDOWS else [*(f"clang++-{v}" for v in range(30, MIN_CLANG - 1, -1)), "clang++"]
        return next((hit for n in names if (hit := shutil.which(n, path=path))), "")

    def checks(self) -> list[Check]:
        env = self.env(refresh=True)
        path = env["PATH"]
        results = [Check("ReXGlue SDK", self.rexglue.exists(),
                         f"Version {SDK_VERSION}" if self.rexglue.exists() else "Not installed")]
        if WINDOWS:
            vs = self.visual_studio()
            results.append(Check(
                "Visual Studio 2026 C++ tools", vs is not None, str(vs) if vs else "Not found"))
        clang = self.clang()
        version = _version(_output([clang, "--version"], env)) if clang else ()
        results.append(Check(
            f"Clang {MIN_CLANG} or newer", bool(version) and version[0] >= MIN_CLANG,
            ("Version " + ".".join(map(str, version))) if version else "Not found",
            ))
        for name, exe, minimum in (("CMake 3.25 or newer", "cmake", MIN_CMAKE), ("Ninja", "ninja", (1, 10))):
            hit = shutil.which(exe, path=path)
            version = _version(_output([hit, "--version"], env)) if hit else ()
            results.append(Check(name, bool(version) and version >= minimum,
                                 ("Version " + ".".join(map(str, version))) if version else "Not found"))
        return results

    # -- SDK install ---------------------------------------------------------
    def install_sdk(self, progress=lambda done, total, text: None, cancelled=lambda: False):
        target = self.sdk.parent
        target.parent.mkdir(parents=True, exist_ok=True)
        archive = target.parent / f"rexglue-{SDK_VERSION}.zip.part"
        digest = hashlib.sha256()
        try:
            with urllib.request.urlopen(SDK_URL, timeout=60) as response, archive.open("wb") as out:
                total = int(response.headers.get("Content-Length") or 0)
                done = 0
                while chunk := response.read(1 << 20):
                    if cancelled():
                        raise Cancelled
                    out.write(chunk)
                    digest.update(chunk)
                    done += len(chunk)
                    progress(done, total, f"Downloading the SDK: {done >> 20} of {total >> 20} MB")
            if digest.hexdigest() != SDK_SHA256[PLATFORM]:
                raise RuntimeError("The downloaded SDK does not match the expected checksum, so it was discarded.")
            progress(0, 0, "Unpacking the SDK")
            unpack = target.with_name(target.name + ".tmp")
            shutil.rmtree(unpack, ignore_errors=True)
            safe_unzip(archive, unpack)
            shutil.rmtree(target, ignore_errors=True)
            unpack.rename(target)
        finally:
            archive.unlink(missing_ok=True)
        self._env = None


def parse_env(raw: str) -> dict[str, str]:
    """Reads the output of `set` after the ===ENV=== marker."""
    env = {}
    for line in raw.partition("===ENV===")[2].splitlines():
        key, eq, value = line.partition("=")
        if eq and key:
            env[key.upper()] = value
    return env


def safe_unzip(archive: Path, target: Path):
    target = target.resolve()
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            place = (target / item.filename).resolve()
            if not place.is_relative_to(target):
                raise RuntimeError("The SDK archive contains an unsafe path.")
            z.extract(item, target)
            mode = item.external_attr >> 16
            if mode and not item.is_dir() and not WINDOWS:
                place.chmod(stat.S_IMODE(mode) | stat.S_IRUSR | stat.S_IWUSR)


def installer_command(launcher_root: Path) -> list[str] | None:
    """The command that installs whatever is missing, or None when there is no way to show one."""
    if WINDOWS:
        command = ["powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass",
                   "-File", str(launcher_root / "installers" / "windows.ps1"), "-FromLauncher", "-Quiet"]
        bundled = launcher_root / "python" / "python.exe"
        return command + (["-Python", str(bundled)] if bundled.exists() else [])
    if shutil.which("pkexec") and shutil.which("apt-get"):
        return ["pkexec", "sh", str(launcher_root / "install-linux.sh"), "--system-only"]
    return None


def command_line(args: list[str]) -> int:
    """run.py --has-sdk, --install-sdk or --check, used by the installers."""
    from .project import default_home
    tools = Toolchain(default_home())
    if args == ["--has-sdk"]:
        return 0 if tools.rexglue.exists() else 1
    if args == ["--check"]:
        checks = tools.checks()
        for check in checks:
            print(f"{'ready  ' if check.ok else 'missing'}  {check.name}: {check.detail}")
        return 0 if all(c.ok for c in checks) else 1
    if args == ["--install-sdk"]:
        if tools.rexglue.exists():
            print(f"ReXGlue SDK {SDK_VERSION} is already installed.")
            return 0
        shown = -1

        def progress(done, total, text):
            nonlocal shown
            step = done * 10 // total if total else 10
            if step != shown:
                shown = step
                print("  " + text, flush=True)
        try:
            tools.install_sdk(progress)
        except (OSError, RuntimeError, zipfile.BadZipFile) as error:
            print(f"The SDK could not be installed: {error}")
            return 1
        return 0
    print("Usage: run.py [--check | --install-sdk | --has-sdk]")
    return 64
