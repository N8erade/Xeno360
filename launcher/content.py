"""Title updates and downloadable content: reading the packages, unpacking them and keeping track of them.

An update is a patch for the executable plus replacement files. The patch needs a recompile, because it changes
the game's code. DLC is data only and is put where the runtime looks for downloaded content.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import struct
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .gamefiles import CONTENT_KINDS, PACKAGE_MAGIC, GameFileError, _file_reader, _xex_info, gdfx_files
from .toolchain import NO_WINDOW

SHARED = "0000000000000000"          # the owner of content that belongs to every profile
DLC_TYPE = "00000002"
HEADER = struct.Struct(">II256s42s6xQI4x")     # XCONTENT_AGGREGATE_DATA
DELTA_PATCH = 0x000005FF


@dataclass
class Item:
    path: Path
    kind: str                # "update" or "dlc"
    name: str
    title_id: str = ""
    media_id: str = ""
    version: str = ""
    license: int = 0
    loose: bool = False      # a bare .xexp instead of a package


def read(path: Path) -> Item | None:
    """What an update or DLC file is, or None for anything else."""
    path = Path(path)
    try:
        with path.open("rb") as f:
            head = f.read(0x511)
            if head[:4] == b"XEX2" and path.suffix.lower() == ".xexp":
                info = _xex_info(_file_reader(f))
                version = info.get("version", "")
                return Item(path, "update", f"Title update {version}".strip(), info["title_id"], info.get("media_id", ""),
                            version, loose=True)
    except (OSError, struct.error, GameFileError):
        return None
    if len(head) < 0x511 or head[:4] not in PACKAGE_MAGIC:
        return None
    kind = CONTENT_KINDS.get(struct.unpack_from(">I", head, 0x344)[0])
    if not kind:
        return None
    media, version, _, title = struct.unpack_from(">4I", head, 0x354)
    mask = 0
    for index in range(16):                      # the rights that the package itself grants
        bits, flags = struct.unpack_from(">II", head, 0x22C + index * 16 + 8)
        mask |= bits if flags else 0
    name = head[0x411:0x511].decode("utf-16-be", "ignore").split("\0")[0].strip()
    return Item(path, kind, name or path.name, f"{title:08X}", f"{media:08X}", _version(version), mask)


def _version(packed: int) -> str:
    return f"{packed >> 28}.{packed >> 24 & 15}.{packed >> 8 & 0xFFFF}.{packed & 255}"


def find(paths) -> list[Item]:
    """The updates and DLC among files and everything inside folders."""
    found = []
    for path in map(Path, paths):
        files = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]
        found += filter(None, map(read, files))
    return found


# -- what a game has -------------------------------------------------------------------------------------------
def dlc_root(game) -> Path:
    return game.folder / "saves" / SHARED / game.source.title_id / DLC_TYPE


def _header_path(game, name: str) -> Path:
    return game.folder / "saves" / SHARED / game.source.title_id / "Headers" / DLC_TYPE / f"{name}.header"


def installed_dlc(game) -> list[tuple[str, str]]:
    """(folder name, name to show) of each installed DLC."""
    root = dlc_root(game)
    if not game.source.title_id or not root.is_dir():
        return []
    found = []
    for place in sorted(p for p in root.iterdir() if p.is_dir()):
        try:
            title = HEADER.unpack_from(_header_path(game, place.name).read_bytes())[2].decode("utf-16-be", "ignore").split("\0")[0]
        except (OSError, struct.error):
            title = ""
        found.append((place.name, title.strip() or place.name))
    return found


def remove_dlc(game, name: str):
    place = dlc_root(game) / name
    if place.resolve().parent != dlc_root(game).resolve():
        raise ValueError("refusing to delete outside the DLC folder")
    shutil.rmtree(place)
    _header_path(game, name).unlink(missing_ok=True)


def remove_update(game):
    game.set_update({})
    for place in (game.update_folder, game.patched):
        shutil.rmtree(place, ignore_errors=True)


# -- installing ------------------------------------------------------------------------------------------------
def install(game, item: Item, tools) -> str:
    """Adds one item. Returns a warning for the player, or an empty string."""
    if game.source.title_id and item.title_id.strip("0") and item.title_id != game.source.title_id:
        raise GameFileError(f"{item.name} is for another game (title ID {item.title_id}, this one is {game.source.title_id}).")
    if not item.loose and not tools.rexglue.exists():
        raise GameFileError("Finish Setup first. The SDK unpacks these files.")
    game.folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="adding_", dir=game.folder) as temp:
        return (_install_update if item.kind == "update" else _install_dlc)(game, item, tools, Path(temp))


def _dump(tools, package: Path, place: Path):
    result = subprocess.run([str(tools.rexglue), "vfs", "dump", str(package), str(place)], stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    if result.returncode or not place.is_dir() or not any(place.iterdir()):
        lines = (result.stdout + result.stderr).strip().splitlines()
        raise GameFileError(f"{package.name} could not be unpacked. It may be incomplete. {lines[-1] if lines else ''}".strip())


def _replace(new: Path, place: Path):
    if place.exists():
        shutil.rmtree(place)
    place.parent.mkdir(parents=True, exist_ok=True)
    new.rename(place)


def _install_dlc(game, item: Item, tools, temp: Path) -> str:
    if not game.source.title_id:
        raise GameFileError("This game has no title ID, so its DLC cannot be matched to it.")
    # Games look packages up by file name, which the console limits to 42 characters.
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", item.path.name).encode("ascii", "replace").decode().replace("?", "_")[:42]
    name = name.rstrip(". ") or "content"
    _dump(tools, item.path, temp / "dlc")
    _replace(temp / "dlc", dlc_root(game) / name)
    header = HEADER.pack(1, int(DLC_TYPE, 16), item.name.encode("utf-16-be")[:254], name.encode(), 0,
                         int(game.source.title_id, 16))
    path = _header_path(game, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + (struct.pack("<I", item.license) if item.license else b""))
    return ""


def _install_update(game, item: Item, tools, temp: Path) -> str:
    from . import pictures                       # which uses this module
    unpacked = temp / "update"
    if item.loose:
        unpacked.mkdir()
        shutil.copyfile(item.path, unpacked / (game.source.entry.rsplit("/", 1)[-1] + "p"))
    else:
        _dump(tools, item.path, unpacked)
    files = {p.relative_to(unpacked).as_posix().lower(): p for p in unpacked.rglob("*") if p.is_file()}
    entry = game.source.entry
    if entry.lower() + "p" not in files:
        raise GameFileError(f"This update has no patch for {entry}, so it does not fit this game.")
    patched = temp / "patched"
    _copy_programs(game, tools, patched, temp)
    warning = ""
    for inside in (entry, *game.source.modules):
        if patch := files.get(inside.lower() + "p"):
            shutil.copyfile(patch, patched / (inside + "p"))
            if inside == entry and not _fits(patched / inside, patch):
                warning = ("This update names a different edition of the game. If the recompile fails, remove it and use the "
                           f"update for media ID {game.source.media_id or 'of your disc'}.")
    if not item.loose and not game.picture.exists() and (picture := pictures.of_package(item.path)):
        pictures.keep(picture, game.picture)
    _replace(unpacked, game.update_folder)
    _replace(patched, game.patched)
    digest = hashlib.sha1((game.patched / (entry + "p")).read_bytes()).hexdigest()
    game.set_update({"id": digest, "name": item.name, "version": item.version})
    return warning


def _copy_programs(game, tools, place: Path, temp: Path):
    """The executable and its DLLs. The SDK applies a patch only when it lies beside the original."""
    source = game.source
    wanted = (source.entry, *source.modules)
    if source.kind == "package":
        _dump(tools, source.root, temp / "game")
        root = temp / "game"
    else:
        root = source.root
    for inside in wanted:
        target = place / inside
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.kind != "disc":
            shutil.copyfile(root / inside, target)
    if source.kind == "disc":
        with source.root.open("rb") as f:
            files = gdfx_files(f)
            for inside in wanted:
                offset, size = files[inside]
                f.seek(offset)
                with (place / inside).open("wb") as out:
                    while size > 0 and (block := f.read(min(size, 1 << 20))):
                        out.write(block)
                        size -= len(block)


def _fits(program: Path, patch: Path) -> bool:
    """The patch names the signature of the executable it was made for."""
    try:
        with program.open("rb") as f:
            read = _file_reader(f)
            security = struct.unpack(">I", read(0x10, 4))[0]
            signature = hashlib.sha1(read(security + 8, 0x100)).digest()
        with patch.open("rb") as f:
            read = _file_reader(f)
            count = struct.unpack(">I", read(0x14, 4))[0]
            table = read(0x18, min(count, 512) * 8)
            for i in range(len(table) // 8):
                key, value = struct.unpack_from(">II", table, i * 8)
                if key == DELTA_PATCH:
                    return read(value + 12, 20) == signature
    except (OSError, struct.error):
        pass
    return False
