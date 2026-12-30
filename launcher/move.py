"""Brings over what an earlier version of the launcher kept in the user's AppData folder, and removes the rest of it."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

LEFTOVERS = ("app", "sdk", "tools", "downloads", "setup.log", "launcher-error.log")
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\RecompLauncher"
SHORTCUT = "Recomp Launcher.lnk"


def old_home() -> Path | None:
    place = os.environ.get("LOCALAPPDATA")
    return Path(place) / "Recomp" if place else None


def leftovers(home: Path, old: Path | None) -> list[Path]:
    """What the old place still holds, or nothing when there is none."""
    if not old or not old.is_dir() or old.resolve() == Path(home).resolve():
        return []
    # The new launcher may have been put inside the old place. Then nothing there is safe to call old.
    if Path(home).resolve().is_relative_to(old.resolve()):
        return []
    return [p for name in ("games", "shader-cache", *LEFTOVERS) if (p := old / name).exists()]


def games(old: Path) -> list[Path]:
    root = old / "games"
    return sorted(p for p in root.iterdir() if (p / "game.json").is_file()) if root.is_dir() else []


def _size(place: Path) -> int:
    return sum(p.stat().st_size for p in place.rglob("*") if p.is_file())


def _bring(source: Path, target: Path, on_bytes):
    """Moves a folder. The original goes away only after a complete copy, or by a plain rename on the same drive."""
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(source, target)
        return
    except OSError as error:
        if error.errno != 18 and getattr(error, "winerror", 0) != 17:       # anything but "another drive" is a real problem
            raise
    part = target.with_name(target.name + ".moving")
    shutil.rmtree(part, ignore_errors=True)

    def copy(a, b):
        shutil.copy2(a, b)
        on_bytes(os.path.getsize(b))
    try:
        shutil.copytree(source, part, copy_function=copy)
        if _size(part) != _size(source):
            raise OSError(f"{source.name} was not copied completely")
        os.rename(part, target)
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    shutil.rmtree(source)


def move(home: Path, old: Path, progress=lambda done, total, text: None) -> list[str]:
    """Moves games and saved shaders, then clears the old place. Returns what stayed behind and why."""
    home, problems = Path(home), []
    work = [(p, home / "games" / p.name) for p in games(old)]
    shaders = old / "shader-cache"
    work += [(p, home / "shader-cache" / p.name) for p in (sorted(shaders.iterdir()) if shaders.is_dir() else []) if p.is_dir()]
    home.mkdir(parents=True, exist_ok=True)
    other_drive = os.stat(old).st_dev != os.stat(home).st_dev
    total = sum(_size(a) for a, _ in work) if other_drive else 0
    if other_drive and shutil.disk_usage(home).free < total + (1 << 30):
        return [f"The new place needs {(total >> 30) + 1} GB of free space for your games. Nothing was moved."]
    done = 0
    for source, target in work:
        progress(done, total, f"Moving {source.name}")
        if target.exists():
            problems.append(f"{source.name} stayed, because the new place already has one.")
            continue

        def on_bytes(count, name=source.name):
            nonlocal done
            done += count
            progress(done, total, f"Moving {name}")
        try:
            _bring(source, target, on_bytes)
        except OSError as error:
            problems.append(f"{source.name} stayed: {error}")
    progress(0, 0, "Removing the old launcher")
    for name in LEFTOVERS:                              # only what the launcher itself had put there
        place = old / name
        try:
            if place.is_dir():
                shutil.rmtree(place)
            else:
                place.unlink(missing_ok=True)
        except OSError as error:
            problems.append(f"The old {name} could not be removed: {error}")
    for place in (old / "games", shaders, old):         # only when nothing is left in them
        try:
            place.rmdir()
        except OSError:
            pass
    if sys.platform == "win32":
        _forget_installation()
    return problems


def _forget_installation():
    """The shortcuts and the entry under Apps that the version before this one made."""
    import ctypes
    import winreg
    for folder in (0x10, 0x02):                         # the desktop, and the programs in the start menu
        path = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, folder, None, 0, path) == 0:
            Path(path.value, SHORTCUT).unlink(missing_ok=True)
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
    except OSError:
        pass
