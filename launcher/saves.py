"""The saves of a game: what is there, backups of it, and saves brought from a console or the Xenia emulator.

The runtime keeps saves like the console: <player>/<title>/00000001/<name>/ with a small header that holds the name to show.
Settings and progress of the player are in <title>/profile. DLC lies in the same folder and is left alone here.

A backup is one ZIP file with all of a game's saves and a description. Nothing here replaces or deletes a save without
making a backup first, and a restore puts everything back when it cannot finish.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import struct
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .content import HEADER, SHARED, _dump
from .gamefiles import PACKAGE_MAGIC, GameFileError

SAVE_TYPE = "00000001"
NOT_SAVES = ("00000002", "000B0000")          # DLC and title updates
NOT_KEPT = ("cache", "console_history.txt")   # what the runtime can make again
PLAYER = "B13EBABEBABEBABE"                   # the runtime's own player, when no other has saves yet
ABOUT = "xeno360-saves.json"
KEEP = 10                                     # automatic backups for each game
LARGEST = 300 << 20                           # larger saves are only backed up when the player asks
MOST_FILES = 100_000
REASONS = {"played": "After playing", "before": "Before a change", "hand": "Your backup", "imported": "Imported"}
AUTOMATIC = ("played", "before")


@dataclass
class Save:
    """One line of the list: a save, or files that belong together."""
    name: str
    help: str = ""
    files: list[Path] = field(default_factory=list)
    size: int = 0
    changed: float = 0.0


@dataclass
class Backup:
    path: Path
    made: float
    why: str
    label: str
    state: str
    size: int = 0

    @property
    def automatic(self) -> bool:
        return self.why in AUTOMATIC

    @property
    def name(self) -> str:
        return self.label or REASONS.get(self.why, "Backup")


def root(game) -> Path:
    return game.folder / "saves"


def store(game) -> Path:
    return game.folder / "save backups"


# -- what is there ---------------------------------------------------------------------------------------------
def _kept(inside: str) -> bool:
    parts = inside.split("/")
    if parts[0].lower() in NOT_KEPT:
        return False
    kind = parts[3] if len(parts) > 3 and parts[2].lower() == "headers" else parts[2] if len(parts) > 2 else ""
    return not (len(parts[0]) == 16 and kind.upper() in NOT_SAVES)


def files(game) -> dict[str, Path]:
    """Path inside the saves folder -> file, without DLC."""
    top = root(game)
    found = {p.relative_to(top).as_posix(): p for p in sorted(top.rglob("*")) if p.is_file() and not p.is_symlink()} if top.is_dir() else {}
    return {inside: p for inside, p in found.items() if _kept(inside)}


def _shown_name(header: Path) -> str:
    try:
        return HEADER.unpack_from(header.read_bytes())[2].decode("utf-16-be", "ignore").split("\0")[0].strip()
    except (OSError, struct.error):
        return ""


def current(game) -> list[Save]:
    groups: dict[tuple, Save] = {}
    for inside, path in files(game).items():
        parts = inside.split("/")
        if len(parts) > 3 and len(parts[0]) == 16:
            headers = parts[2].lower() == "headers" and len(parts) > 4
            name = parts[4].removesuffix(".header") if headers else parts[3]
            key = ("save", parts[0].upper(), (parts[3] if headers else parts[2]).upper(), name.lower())
            save = groups.setdefault(key, Save(name))
            if headers and (shown := _shown_name(path)):
                save.name = shown
                save.help = name if name != shown else ""
        elif len(parts) > 2 and parts[1].lower() == "profile":
            save = groups.setdefault(("1",), Save("Player profile", "The game's settings, and in some games the progress."))
        elif parts[0].lower() == "achievements":
            save = groups.setdefault(("2",), Save("Achievements"))
        else:
            save = groups.setdefault(("3",), Save("Other files"))
        state = path.stat()
        save.files.append(path)
        save.size += state.st_size
        save.changed = max(save.changed, state.st_mtime)
    saves = sorted((s for k, s in groups.items() if k[0] == "save"), key=lambda s: -s.changed)
    return saves + [groups[k] for k in sorted(k for k in groups if k[0] != "save")]


def _state(found: dict[str, Path]) -> str:
    whole = hashlib.sha1()
    for inside, path in sorted(found.items()):
        whole.update(f"{inside}\0{hashlib.sha1(path.read_bytes()).hexdigest()}\n".encode())
    return whole.hexdigest()


# -- backups ---------------------------------------------------------------------------------------------------
def _about(package: zipfile.ZipFile) -> dict | None:
    try:
        about = json.loads(package.read(ABOUT))
        return about if isinstance(about, dict) else None
    except (KeyError, ValueError):
        return None


def _read(path: Path) -> Backup | None:
    try:
        with zipfile.ZipFile(path) as package:
            about = _about(package)
        if about:
            return Backup(path, float(about.get("made", 0)), str(about.get("why", "")), str(about.get("label", "")),
                          str(about.get("state", "")), path.stat().st_size)
    except (OSError, ValueError, TypeError, zipfile.BadZipFile):
        pass
    return None


def backups(game) -> list[Backup]:
    """Newest first."""
    return sorted(filter(None, map(_read, store(game).glob("*.zip"))), key=lambda b: (b.made, b.path.name), reverse=True)


def _free_name(place: Path, stem: str) -> Path:
    path, number = place / f"{stem}.zip", 2
    while path.exists():
        path, number = place / f"{stem}-{number}.zip", number + 1
    return path


def back_up(game, why="hand", label="") -> Backup | None:
    """None when the game has no saves."""
    found = files(game)
    if not found:
        return None
    now, place = time.time(), store(game)
    place.mkdir(parents=True, exist_ok=True)
    about = {"game": game.name, "title_id": game.source.title_id, "made": now, "why": why, "label": label, "state": _state(found)}
    path = _free_name(place, f"{time.strftime('%Y-%m-%d %H-%M-%S', time.localtime(now))} {why}")
    temp = path.with_suffix(".tmp")
    try:
        with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED, strict_timestamps=False) as package:
            package.writestr(ABOUT, json.dumps(about, ensure_ascii=False, indent=2))
            for inside, file in found.items():
                package.write(file, f"saves/{inside}")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    for old in [b for b in backups(game) if b.automatic][KEEP:]:
        old.path.unlink(missing_ok=True)
    return _read(path)


def keep(game) -> Backup | None:
    """An automatic backup, unless the newest one already holds the same."""
    found = files(game)
    if not found or sum(p.stat().st_size for p in found.values()) > LARGEST:
        return None
    newest = next(iter(backups(game)), None)
    return None if newest and newest.state == _state(found) else back_up(game, "played")


def _safe_copy(game):
    """Before something is replaced or deleted. Unlike `keep` it has no limit."""
    state = _state(files(game))
    if not any(b.state == state for b in backups(game)):
        back_up(game, "before")


def _held(package: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    """Path inside the saves folder -> member. Refuses names that lead out of it."""
    held = {}
    for member in package.infolist():
        if member.is_dir() or not member.filename.startswith("saves/"):
            continue
        inside = member.filename.removeprefix("saves/")
        if not _safe(inside):
            raise GameFileError(f"This backup holds a file with a bad name: {member.filename}")
        if _kept(inside):
            held[inside] = member
    return held


def _safe(inside: str) -> bool:
    parts = inside.split("/")
    return not PurePosixPath(inside).is_absolute() and all(
        p not in ("", ".", "..") and not re.search(r'[<>:"\\|?*\x00-\x1f]', p) and p == p.rstrip(". ") for p in parts)


def _clear_folders(top: Path):
    """Removes the folders that are empty now."""
    for place in sorted((p for p in top.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
        if not any(place.iterdir()):
            place.rmdir()


def _move_in(game, new: Path, replaced: dict[str, Path]):
    """Puts everything from the folder `new` into the saves folder in place of `replaced`. All of it or nothing."""
    top, old = root(game), new.with_name(new.name + "_old")
    done: list[tuple[Path, Path]] = []            # from, to

    def move(source: Path, target: Path):
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(source, target)
        done.append((source, target))
    try:
        for inside, path in replaced.items():
            move(path, old / inside)
        for path in sorted(p for p in new.rglob("*") if p.is_file()):
            move(path, top / path.relative_to(new))
    except OSError:
        for source, target in reversed(done):
            source.parent.mkdir(parents=True, exist_ok=True)
            os.replace(target, source)
        raise
    shutil.rmtree(old, ignore_errors=True)
    _clear_folders(top)


def restore(game, backup: Backup):
    """Replaces all saves with those of a backup. What was there gets a backup of its own."""
    with tempfile.TemporaryDirectory(prefix="saves_", dir=game.folder) as temp:
        new = Path(temp) / "new"
        with zipfile.ZipFile(backup.path) as package:
            about, held = _about(package), _held(package)
            if not about or not held:
                raise GameFileError("This backup holds no saves.")
            if about.get("title_id") != game.source.title_id:
                raise GameFileError(f"This backup is for another game: {about.get('game', '')}.")
            for inside, member in held.items():     # reading a member to its end also checks it
                target = new / inside
                target.parent.mkdir(parents=True, exist_ok=True)
                with package.open(member) as source, target.open("wb") as out:
                    shutil.copyfileobj(source, out, 1 << 20)
                when = time.mktime((*member.date_time, 0, 0, -1))
                os.utime(target, (when, when))
        _safe_copy(game)
        _move_in(game, new, files(game))


def delete(game, save: Save):
    """Deletes one save. It stays in a backup."""
    top = root(game).resolve()
    if any(not p.resolve().is_relative_to(top) for p in save.files):
        raise ValueError("refusing to delete outside the saves folder")
    _safe_copy(game)
    for path in save.files:
        path.unlink(missing_ok=True)
    _clear_folders(top)


def remove_backup(backup: Backup):
    backup.path.unlink(missing_ok=True)


def export(backup: Backup, target: Path):
    shutil.copyfile(backup.path, target)


# -- bringing saves in -----------------------------------------------------------------------------------------
@dataclass
class Found:
    """A save from somewhere else."""
    path: Path
    name: str
    title_id: str
    kind: str                                 # "package" from a console, "folder" or "profile" from Xenia or this launcher


def _package(path: Path) -> Found | None:
    try:
        with path.open("rb") as f:
            head = f.read(0x511)
    except OSError:
        return None
    if len(head) < 0x511 or head[:4] not in PACKAGE_MAGIC or struct.unpack_from(">I", head, 0x344)[0] != 1:
        return None
    name = head[0x411:0x511].decode("utf-16-be", "ignore").split("\0")[0].strip()
    return Found(path, name or path.name, f"{struct.unpack_from('>I', head, 0x360)[0]:08X}", "package")


def is_save(path) -> bool:
    """Whether a file is a save from a console, or a backup made here."""
    path = Path(path)
    return bool(_package(path) or path.suffix.lower() == ".zip" and _read(path))


def look(path: Path) -> list[Found]:
    """The saves in a file or a folder."""
    if path.is_file():
        return [found] if (found := _package(path)) else []
    result, number = [], 0
    for place, folders, names in os.walk(path):
        here = Path(place)
        number += len(names) + len(folders)
        if number > MOST_FILES:
            raise GameFileError("That folder holds too many files. Choose the folder with the saves in it.")
        title = here.parent.name.upper()
        if re.fullmatch(r"[0-9A-F]{8}", title):
            if here.name == SAVE_TYPE:
                for name in folders:
                    header = here.parent / "Headers" / SAVE_TYPE / f"{name}.header"
                    result.append(Found(here / name, _shown_name(header) or name, title, "folder"))
                folders.clear()
            elif here.name.lower() == "profile":
                result.append(Found(here, "Player profile", title, "profile"))
                folders.clear()
                continue
        result += filter(None, (_package(here / name) for name in sorted(names)))
    return result


def _player(game) -> str:
    top = root(game)
    known = [p.name for p in top.iterdir() if re.fullmatch(r"[0-9A-Fa-f]{16}", p.name) and p.name != SHARED] if top.is_dir() else []
    return next((p for p in known if p.upper() == PLAYER), known[0] if known else PLAYER)


def bring(game, found: list[Found], tools) -> int:
    """Copies saves from somewhere else into this game. One of the same name is replaced, and stays in a backup."""
    title = game.source.title_id
    if not title:
        raise GameFileError("This game has no title ID, so saves cannot be matched to it.")
    game.folder.mkdir(parents=True, exist_ok=True)
    player, replaced, now = _player(game), {}, files(game)
    with tempfile.TemporaryDirectory(prefix="saves_", dir=game.folder) as temp:
        new = Path(temp) / "new"
        for number, item in enumerate(found):
            if item.kind == "profile":
                place = f"{title}/profile"
                shutil.copytree(item.path, new / place, dirs_exist_ok=True)
                replaced.update({i: p for i, p in now.items() if (new / i).is_file()})
                continue
            # Games look saves up by file name, which the console limits to 42 characters.
            name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", item.path.name).encode("ascii", "replace").decode().replace("?", "_")[:42]
            name = name.rstrip(". ") or "save"
            place = f"{player}/{title}/{SAVE_TYPE}/{name}"
            if item.kind == "package":
                if not tools.rexglue.exists():
                    raise GameFileError("Finish Setup first. The SDK unpacks saves from a console.")
                _dump(tools, item.path, Path(temp) / f"unpacked{number}")
                shutil.copytree(Path(temp) / f"unpacked{number}", new / place, dirs_exist_ok=True)
            else:
                shutil.copytree(item.path, new / place, dirs_exist_ok=True)
            header = f"{player}/{title}/Headers/{SAVE_TYPE}/{name}.header"
            (new / header).parent.mkdir(parents=True, exist_ok=True)
            (new / header).write_bytes(HEADER.pack(1, int(SAVE_TYPE, 16), item.name.encode("utf-16-be")[:254], name.encode(),
                                                   int(player, 16), int(title, 16)))
            replaced.update({i: p for i, p in now.items() if i.lower() == header.lower() or i.lower().startswith(place.lower() + "/")})
        _safe_copy(game)
        _move_in(game, new, replaced)
    return len(found)


def add_backup(game, path: Path) -> Backup:
    """Copies a backup file that was saved somewhere else into this game's list."""
    with zipfile.ZipFile(path) as package:
        about = _about(package)
        if not about or not _held(package):
            raise GameFileError("That ZIP file is not a backup made by Xeno360. Unpack it first, then choose the folder.")
        if about.get("title_id") != game.source.title_id:
            raise GameFileError(f"That backup is for another game: {about.get('game', '')}.")
    if same := next((b for b in backups(game) if about.get("state") and b.state == about["state"]), None):
        return same
    store(game).mkdir(parents=True, exist_ok=True)
    target = _free_name(store(game), re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", path.stem)[:80].strip(". ") or "backup")
    about["why"] = "imported"                     # an automatic one would be cleared away later
    temp = target.with_suffix(".tmp")
    try:
        with zipfile.ZipFile(path) as source, zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as out:
            out.writestr(ABOUT, json.dumps(about, ensure_ascii=False, indent=2))
            for member in _held(source).values():
                copy = zipfile.ZipInfo(member.filename, member.date_time)
                copy.compress_type = zipfile.ZIP_DEFLATED
                with source.open(member) as f, out.open(copy, "w") as to:
                    shutil.copyfileobj(f, to, 1 << 20)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    return _read(target)


# -- words -----------------------------------------------------------------------------------------------------
def size_text(size: int) -> str:
    return f"{size} bytes" if size < 1024 else f"{size / 1024:.0f} KB" if size < 1 << 20 else f"{size / (1 << 20):.1f} MB"


def when_text(moment: float, now: float | None = None) -> str:
    then, today = time.localtime(moment), time.localtime(now)
    clock = f"{then.tm_hour % 12 or 12}:{then.tm_min:02} {'AM' if then.tm_hour < 12 else 'PM'}"
    if then[:3] == today[:3]:
        return f"Today {clock}"
    if then[:3] == time.localtime((now or time.time()) - 86400)[:3]:
        return f"Yesterday {clock}"
    return f"{then.tm_mday} {time.strftime('%b %Y', then)}, {clock}"
