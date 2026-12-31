"""Works out what the user pointed at: a folder, a default.xex, a disc image or a package.

Only headers are read here. The ReXGlue SDK does the real loading.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

GDFX_MAGIC = b"MICROSOFT*XBOX*MEDIA"
GDFX_OFFSETS = (0x0, 0xFB20, 0x20600, 0x2080000, 0xFD90000)
SECTOR = 0x800
PACKAGE_MAGIC = (b"CON ", b"LIVE", b"PIRS")
PROGRAM_MAGIC = (b"XEX2", b"XEX1")         # XEX1 is from the console's first months
XEX_EXECUTION_INFO = 0x00040006
PACKED = {b"PK\x03\x04": "ZIP", b"7z\xbc\xaf": "7-Zip", b"Rar!": "RAR", b"CISO": "CSO", b"CCIM": "CCI", b"\x28\xb5\x2f\xfd": "zstd"}
CONTENT_KINDS = {0x00000002: "dlc", 0x000B0000: "update"}     # packages that belong to another game


class GameFileError(Exception):
    """The chosen files are not something the recompiler can use."""


@dataclass
class GameSource:
    kind: str            # "folder", "disc" or "package"
    root: Path           # what the SDK mounts as the game
    entry: str = "default.xex"   # path of the executable inside root
    title_id: str = ""
    name: str = ""
    disc: str = ""
    media_id: str = ""
    version: str = ""
    digest: str = ""     # section digest of the executable, which names the exact build
    modules: list[str] = field(default_factory=list)   # DLL paths inside root

    @property
    def kind_label(self) -> str:
        return {"folder": "Game folder", "disc": "Disc image", "package": "Package"}[self.kind]


def _xex_info(read) -> dict:
    """Title ID and disc number. `read(offset, size)` reads from the XEX."""
    head = read(0, 0x18)
    if head[:4] not in PROGRAM_MAGIC:
        raise GameFileError("That executable is not an Xbox 360 program.")
    security, count = struct.unpack_from(">II", head, 0x10)
    digest = read(security + 0x114, 0x14).hex()
    digest = digest if head[:4] == b"XEX2" and len(digest) == 40 and digest.strip("0") else ""
    if count > 512:
        raise GameFileError("The executable's header is damaged.")
    table = read(0x18, count * 8)
    for i in range(len(table) // 8):
        key, value = struct.unpack_from(">II", table, i * 8)
        if key == XEX_EXECUTION_INFO:
            info = read(value, 0x18)
            if len(info) < 0x18:
                break
            disc, discs = info[0x12], info[0x13]
            media, packed = struct.unpack_from(">II", info, 0)
            return {
                "media_id": f"{media:08X}",
                "version": f"{packed >> 28}.{packed >> 24 & 15}.{packed >> 8 & 0xFFFF}.{packed & 255}",
                "title_id": f"{struct.unpack_from('>I', info, 0xC)[0]:08X}",
                "digest": digest,
                "disc": f"Disc {disc} of {discs}" if discs > 1 else "",
            }
    return {"title_id": "", "disc": "", "digest": digest}


def _file_reader(handle, base=0, limit=None):
    def read(offset, size):
        if limit is not None:
            size = max(0, min(size, limit - offset))
        handle.seek(base + offset)
        return handle.read(size)
    return read


def _is_xex(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            return f.read(4) in PROGRAM_MAGIC
    except OSError:
        return False


def _from_folder(folder: Path, entry: str | None = None) -> GameSource:
    if entry is None:
        candidates = [folder, *sorted(p for p in folder.iterdir() if p.is_dir())]
        for place in candidates:
            hit = next((p for p in place.iterdir() if p.name.lower() == "default.xex"), None)
            if hit:
                folder, entry = place, hit.name
                break
        else:
            return _only_game_in(folder)
    with (folder / entry).open("rb") as f:
        info = _xex_info(_file_reader(f))
    modules = sorted(
        p.relative_to(folder).as_posix()
        for p in folder.rglob("*")
        if p.suffix.lower() == ".dll" and p.is_file() and _is_xex(p)
    )
    return GameSource("folder", folder, entry, name=folder.name, modules=modules, **info)


def _only_game_in(folder: Path) -> GameSource:
    """A folder that holds one disc image, one package or one program under another name."""
    found = []
    for path in sorted(p for p in folder.iterdir() if p.is_file()):
        with path.open("rb") as f:
            magic = f.read(4)
        if magic in PROGRAM_MAGIC and path.suffix.lower() != ".dll" or magic in PACKAGE_MAGIC or path.suffix.lower() == ".iso":
            found.append(path)
    if len(found) == 1:
        return identify(found[0])
    if found:
        raise GameFileError(f"That folder holds {len(found)} possible games. Choose one of the files instead: "
                            + ", ".join(p.name for p in found[:6]) + ".")
    raise GameFileError("There is no default.xex in that folder or the folders directly inside it.")


def _main_program(names) -> str | None:
    """default.xex, or the only program there is."""
    programs = [name for name in names if name.lower().endswith(".xex")]
    return next((n for n in programs if n.lower() == "default.xex"), programs[0] if len(programs) == 1 else None)


def gdfx_files(handle) -> dict[str, tuple[int, int]]:
    """Every file of a disc image as path -> (byte offset, size)."""
    for base in GDFX_OFFSETS:
        handle.seek(base + 32 * SECTOR)
        volume = handle.read(28)
        if volume[:20] == GDFX_MAGIC:
            break
    else:
        raise GameFileError(
            "That file is not an Xbox 360 disc image or package. "
            "Choose an .iso, a package file, a default.xex or the folder that holds it."
        )
    root_sector, root_size = struct.unpack_from("<II", volume, 20)
    files: dict[str, tuple[int, int]] = {}
    folders = [("", root_sector, root_size)]
    seen_folders = set()
    while folders:
        prefix, sector, size = folders.pop()
        if sector in seen_folders or not 0 < size <= 32 << 20:
            continue
        seen_folders.add(sector)
        handle.seek(base + sector * SECTOR)
        table = handle.read(size)
        nodes, visited = [0], set()
        while nodes:
            at = nodes.pop()
            if at in visited or at + 14 > len(table):
                continue
            visited.add(at)
            left, right, start, length, attrs, name_len = struct.unpack_from("<HHIIBB", table, at)
            if left == 0xFFFF:
                continue
            name = table[at + 14:at + 14 + name_len].decode("latin-1")
            nodes += [n * 4 for n in (left, right) if n]
            if not name:
                continue
            if attrs & 0x10:
                folders.append((f"{prefix}{name}/", start, length))
            else:
                files[prefix + name] = (base + start * SECTOR, length)
    return files


def _from_disc(path: Path) -> GameSource:
    with path.open("rb") as f:
        files = gdfx_files(f)
        entry = _main_program(files)
        if entry is None:
            raise GameFileError("The disc image has no default.xex, so there is no game to recompile on it.")
        offset, size = files[entry]
        info = _xex_info(_file_reader(f, offset, size))
        modules = []
        for name, (offset, _) in sorted(files.items()):
            if name.lower().endswith(".dll"):
                f.seek(offset)
                if f.read(4) in PROGRAM_MAGIC:
                    modules.append(name)
    return GameSource("disc", path, entry, name=path.stem, modules=modules, **info)


def _from_package(path: Path) -> GameSource:
    with path.open("rb") as f:
        head = f.read(0x511)
    if len(head) < 0x511:
        raise GameFileError("The package file is cut short.")
    title_id = f"{struct.unpack_from('>I', head, 0x360)[0]:08X}"
    if kind := CONTENT_KINDS.get(struct.unpack_from(">I", head, 0x344)[0]):
        raise GameFileError(f"That file is {'a title update' if kind == 'update' else 'DLC'} (title ID {title_id}), not a game. "
                            "Add the game first, then add this on its Updates and DLC tab.")
    name = head[0x411:0x511].decode("utf-16-be", "ignore").split("\0")[0].strip()
    return GameSource("package", path, title_id=title_id, name=name or path.name)


def identify(path: Path) -> GameSource:
    path = Path(path).expanduser().resolve()
    if path.is_dir():
        return _from_folder(path)
    if not path.is_file():
        raise GameFileError("That file no longer exists.")
    with path.open("rb") as f:
        magic = f.read(4)
    if magic in PROGRAM_MAGIC:
        return _from_folder(path.parent, path.name)
    if magic in PACKAGE_MAGIC:
        return _from_package(path)
    if magic in PACKED:
        raise GameFileError(f"That is a compressed file ({PACKED[magic]}). Unpack it first, then add the .iso or folder that comes out.")
    if magic[:3] == b"XEX":
        raise GameFileError("That program is in the format of a developer console, which the recompiler cannot read.")
    return _from_disc(path)
