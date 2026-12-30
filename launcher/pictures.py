"""The pictures a game brings along, for its cover.

Later discs have a file named nxeart: the artwork the console showed in its menus, in a small package of its own.
Packages carry a small picture in their header. Every game also has one inside its program, which the recompiled game
writes to `Game.picture` when it starts. See `ingame.py`.
"""
from __future__ import annotations

import shutil
import struct
import tempfile
from pathlib import Path

from .content import _dump
from .gamefiles import PACKAGE_MAGIC, GameFileError, gdfx_files

ARTWORK = "nxeart"
BEST = ("nxeslot", "nxebg", "background", "banner")          # names of the pictures in it, the one made for a tile first
SIZES, SMALL, GAME = 0x1712, 0x171A, 0x571A                   # in a package's header: two sizes, the package's picture, the game's
MOST = 32 << 20


def is_picture(data: bytes) -> bool:
    return data[:8] == b"\x89PNG\r\n\x1a\n" or data[:3] == b"\xff\xd8\xff"


def of_package(path: Path) -> bytes:
    """The game's small picture in the header of a package, such as a title update."""
    try:
        with Path(path).open("rb") as f:
            head = f.read(GAME + 0x4000)
    except OSError:
        return b""
    if head[:4] not in PACKAGE_MAGIC or len(head) < GAME + 0x4000:
        return b""
    own, game = struct.unpack_from(">II", head, SIZES)
    for at, size in ((GAME, game), (SMALL, own)):
        if 64 < size <= 0x4000 and is_picture(head[at:at + 8]):
            return head[at:at + size]
    return b""


def _artwork(source) -> bytes:
    """The nxeart file of a disc or an extracted folder."""
    if source.kind == "folder":
        found = next((p for p in source.root.iterdir() if p.name.lower() == ARTWORK and p.is_file()), None)
        return found.read_bytes() if found and found.stat().st_size <= MOST else b""
    if source.kind != "disc":
        return b""
    with source.root.open("rb") as f:
        for name, (offset, size) in gdfx_files(f).items():
            if name.lower() == ARTWORK and size <= MOST:
                f.seek(offset)
                return f.read(size)
    return b""


def look(game, tools) -> bool:
    """Finds the best picture in the game's files and keeps it in the game's folder. True when there is one."""
    try:
        art = _artwork(game.source)
        picture = of_package(game.source.root) if game.source.kind == "package" else b""
        if art:
            with tempfile.TemporaryDirectory(prefix="art_", dir=game.folder) as temp:
                package = Path(temp) / ARTWORK
                package.write_bytes(art)
                picture = of_package(package)
                try:
                    _dump(tools, package, Path(temp) / "files")
                    picture = _best(Path(temp) / "files") or picture
                except GameFileError:
                    pass
        if not picture:
            return False
        keep(picture, game.art)
        return True
    except (OSError, struct.error, GameFileError):
        return False


def _best(folder: Path) -> bytes:
    found = [p for p in folder.rglob("*") if p.is_file() and p.stat().st_size <= MOST]
    found = [p for p in found if is_picture(p.open("rb").read(8))]
    def rank(path):
        place = next((n for n, name in enumerate(BEST) if path.stem.lower().startswith(name)), len(BEST))
        return place, -path.stat().st_size
    return min(found, key=rank).read_bytes() if found else b""


def keep(picture: bytes, place: Path):
    temp = place.with_suffix(".tmp")
    temp.write_bytes(picture)
    shutil.move(temp, place)
