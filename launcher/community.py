"""Community patches for other games: cheats, 60 fps and more, from github.com/xenia-canary/game-patches.

They are written for the Xenia emulator, which overwrites the game's instructions. The launcher reads the file of the
exact disc, and turns every patch it fully understands into switches for the recompiled game. The files are not part
of the launcher: it downloads the one for a game when the player asks for it.
"""
from __future__ import annotations

import json
import re
import struct
import subprocess
import tomllib
import urllib.parse
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from . import net, ppc
from .content import DELTA_PATCH

PLACE = "https://raw.githubusercontent.com/xenia-canary/game-patches/main/patches/"
PAGE = "https://github.com/xenia-canary/game-patches"
LISTING = "https://api.github.com/repos/xenia-canary/game-patches/git/trees/main:patches"
INDEX = Path(__file__).parent / "data" / "patches.json"        # which file belongs to which disc. See packaging/make_data.py
UPDATE = re.compile(r"\bTU ?(\d+)\b")
OTHER_PROGRAM = re.compile(r"\((?:.*[; ,])?MP\)| MP\b|\.dll\)|\.exe\)|\.xex\)")       # multiplayer, and other programs on the disc
NAME = "# File: "                      # the first line of a stored file
CHEAT = re.compile(r"god|invinc|invulner|infinite|unlimited|bottomless|health|ammo|money|cheat|unlock (all|every)|max |no damage|"
                   r"one hit|hit kill|stamina|sprint|noclip|no.?clip|debug|never decrease|gold|always", re.I)
NOT_CHEAT = re.compile(r"rays|resolution|fps|bloom|blur|loop", re.I)


@dataclass(frozen=True)
class Write:
    address: int
    data: bytes


@dataclass(frozen=True)
class CommunityPatch:
    id: str
    name: str
    help: str
    author: str
    writes: tuple[Write, ...]

    @property
    def cheat(self) -> bool:
        return bool(CHEAT.search(self.name)) and not NOT_CHEAT.search(self.name)


@dataclass
class Sites:
    """The patches of one game, worked out against its code."""
    hooks: dict[int, list] = field(default_factory=dict)           # address -> [(patch id, step, original word)]
    data: list[tuple[str, int, bytes]] = field(default_factory=list)
    left_out: dict[str, str] = field(default_factory=dict)         # patch id -> why


@lru_cache(1)
def _index() -> dict:
    return json.loads(INDEX.read_text("utf-8"))


def game_name(title_id: str, media_id: str = "") -> str:
    """What a game is called, going by the IDs in its program. An empty string when the list does not have it."""
    files = _index()
    file = files.get(f"{title_id}/{media_id}") or next((f for key, f in files.items() if title_id and key.startswith(f"{title_id}/")), "")
    return re.sub(r"\s*\([^)]*\)", "", file.partition(" - ")[2].removesuffix(".patch.toml")).strip()


def update_number(name: str) -> int:
    """The title update a file was made for. 0 is the game as it is on the disc."""
    found = UPDATE.search(name)
    return int(found[1]) if found else 0


def _installed(game) -> int:
    """The number of the game's title update. -1 when it cannot be told."""
    if not game.update:
        return 0
    try:
        with (game.patched / (game.source.entry + "p")).open("rb") as f:
            count = struct.unpack(">I", f.read(0x18)[0x14:])[0]
            table = dict(struct.iter_unpack(">II", f.read(8 * min(count, 512))))
            f.seek(table[DELTA_PATCH] + 4)
            return struct.unpack(">I", f.read(4))[0] >> 8 & 0xFFFF or -1            # the version it turns the game into
    except (OSError, KeyError, struct.error):
        return -1


def key(title: str, media: str, number=0) -> str:
    return f"{title}/{media}".upper() + (f"/{number}" if number else "")


def file_for(game) -> str:
    """The patch file that is known to be made for exactly this disc and title update, which moves the addresses."""
    if not game.source.media_id.strip("0"):
        return ""
    return _index().get(key(game.source.title_id, game.source.media_id, _installed(game)), "")


def belongs(name: str, text: str, game) -> str:
    """Why a file is not for this game, or nothing. A patch in the wrong place would crash it."""
    head = text.partition("[[patch")[0]
    title = re.search(r'^title_id\s*=\s*"([0-9A-F]{8})"', head, re.M | re.I)
    if not title:
        return "It is not a patch file of the Xenia emulator."
    if title[1].upper() != game.source.title_id.upper():
        return "It is for another game."
    media = {m.upper() for m in re.findall(r'"([0-9A-Fa-f]{8})"', head[title.end():])}
    if not media:
        return "It does not say which edition of the game it is for."
    if game.source.media_id.upper() not in media:
        return "It is for another edition of this game."
    number, installed = update_number(name), _installed(game)
    if number != installed:
        return (f"It is for title update {number}. " if number else "It is for the game without a title update. ") + (
            "This game has none." if not installed else f"This game has update {installed}." if installed > 0 else "This game has one.")
    return ""


def stored(game) -> Path:
    return game.folder / "community.toml"


def _keep(game, name: str, text: str):
    temp = stored(game).with_suffix(".tmp")
    temp.write_text(f"{NAME}{name}\n{text}", "utf-8")
    temp.replace(stored(game))


def _listed(game) -> list[str]:
    """The files the database has for this game now, which can be more than when this launcher was made."""
    found = [item["path"] for item in json.loads(net.read(LISTING)).get("tree", []) if item.get("path", "").endswith(".patch.toml")]
    title = game.source.title_id.upper()
    return [name for name in found if name.upper().startswith(title) and not OTHER_PROGRAM.search(name)
            and update_number(name) == _installed(game)]


def fetch(game):
    """Gets the newest file for this game from the database."""
    known = file_for(game)
    names = [known] if known else []
    try:
        names += [name for name in _listed(game) if name != known]
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        if not known:
            raise ValueError("The database could not be reached. Check your internet connection and try again.") from None
    for name in names[:8]:
        text = net.read(PLACE + urllib.parse.quote(name), 1 << 20).decode("utf-8-sig")
        if not belongs(name, text, game) and parse(text):
            _keep(game, name, text)
            return
    raise LookupError("The database has nothing for " + ("this disc with the title update you installed." if game.update else "this disc.")
                      + " New files are added there all the time.")


def add(game, path: Path):
    """Takes a file the player already has."""
    if path.stat().st_size > 1 << 20:
        raise ValueError("It is too large for a patch file.")
    try:
        text = path.read_text("utf-8-sig")
        found = parse(text)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError):
        raise ValueError("It is not a patch file of the Xenia emulator.") from None
    if why := belongs(path.name, text, game):
        raise ValueError(why)
    if not found:
        raise ValueError("It has no patches the launcher can read.")
    _keep(game, path.name, text)


def patches(game) -> list[CommunityPatch]:
    try:
        text = stored(game).read_text("utf-8")
        first = text.partition("\n")[0]
        name = first.removeprefix(NAME) if first.startswith(NAME) else ""
        return [] if belongs(name, text, game) else parse(text)
    except (OSError, tomllib.TOMLDecodeError, ValueError):
        return []


SIZES = {"be8": ">B", "be16": ">H", "be32": ">I", "be64": ">Q", "f32": ">f", "f64": ">d"}


def _bytes(kind: str, value) -> bytes | None:
    try:
        if kind in SIZES:
            return struct.pack(SIZES[kind], value)
        if kind == "string":
            return str(value).encode("utf-8")
        if kind == "u16string":
            return str(value).encode("utf-16-be")
        if kind == "array":
            return bytes.fromhex(str(value).removeprefix("0x").replace(" ", ""))
    except (struct.error, ValueError, TypeError):
        pass
    return None


def parse(text: str) -> list[CommunityPatch]:
    found, used = [], set()
    for entry in tomllib.loads(text).get("patch", []):
        name = _plain(entry.get("name", ""), 80)
        writes = []
        for kind, items in entry.items():
            for item in items if isinstance(items, list) else ():
                data = _bytes(kind, item.get("value"))
                if not data or not isinstance(item.get("address"), int):
                    writes = None
                    break
                writes.append(Write(item["address"], data))
            if writes is None:
                break
        base = "x_" + (re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "patch")
        id_, number = base, 2
        while id_ in used:
            id_, number = f"{base}_{number}", number + 1
        used.add(id_)
        if name and writes:
            found.append(CommunityPatch(id_, name, _plain(entry.get("desc", ""), 400), _plain(entry.get("author", ""), 80), tuple(writes)))
    return found


def _plain(text, limit: int) -> str:
    return " ".join("".join(c for c in str(text) if c.isprintable() or c.isspace()).split())[:limit]


CODE = re.compile(r"#define REX_(CODE|IMAGE)_(BASE|SIZE) 0x([0-9A-Fa-f]+)")


def resolve(found: list[CommunityPatch], functions, header: str, taken=frozenset()) -> Sites:
    """Finds what each patch changes. `functions` is engine.functions of the code before any hook of these patches."""
    area = {f"{a}_{b}": int(n, 16) for a, b, n in CODE.findall(header)}
    code_from, code_to = area["CODE_BASE"], area["CODE_BASE"] + area["CODE_SIZE"]
    image_to = area["IMAGE_BASE"] + area["IMAGE_SIZE"]
    wanted = {(w.address + i) & ~3 for p in found for w in p.writes for i in range(0, len(w.data) + 3, 4)}
    wanted = {a for a in wanted if code_from <= a < code_to}
    text, inside, starts = {}, {}, set()
    for start, lines in functions:
        first = int(start, 16)
        starts.add(first)
        if any(first <= a < first + 4 * len(lines) for a in wanted):
            for number, line in enumerate(lines):
                text[first + 4 * number] = line.strip()
                inside[first + 4 * number] = (first, first + 4 * len(lines))
    out = Sites()
    for patch in found:
        hooks, data, why = {}, [], ""
        for write in patch.writes:
            if area["IMAGE_BASE"] <= write.address < image_to and not code_from <= write.address < code_to:
                if write.address + len(write.data) > image_to:
                    why = "it changes memory outside the game"
                    break
                data.append((patch.id, write.address, write.data))
                continue
            why = _instructions(write, text, inside, starts, hooks, taken)
            if why:
                break
        for address, (step, _) in hooks.items():                   # one place can jump to only one target
            others = [s for _, s, _ in out.hooks.get(address, [])]
            if not why and any((s.goes, s.target) != (step.goes, step.target) for s in others):
                why = "it changes the same place as another patch"
        if why:
            out.left_out[patch.id] = why
            continue
        for address, (step, original) in hooks.items():
            out.hooks.setdefault(address, []).append((patch.id, step, original))
        out.data += data
    return out


def _instructions(write, text, inside, starts, hooks, taken) -> str:
    """Adds the changed instructions to `hooks`. Returns why that is not possible, or nothing."""
    parts: dict[int, bytearray] = {}
    for number, byte in enumerate(write.data):
        address = write.address + number
        parts.setdefault(address & ~3, bytearray(8))[address & 3] = byte
        parts[address & ~3][4 + (address & 3)] = 1
    for address, piece in parts.items():
        if address not in text:
            return "it adds code of its own"
        if address in taken or address in hooks:
            return "this place already has a fix from the launcher"
        original = ppc.assemble(text[address], address)
        if all(piece[4:]):
            word = int.from_bytes(piece[:4], "big")
        elif original is None:
            return "it changes a part of an instruction the launcher cannot rewrite"
        else:
            old = original.to_bytes(4, "big")
            word = int.from_bytes(bytes(piece[i] if piece[4 + i] else old[i] for i in range(4)), "big")
        step = ppc.translate(word, address)
        if step is None:
            return "it uses an instruction the launcher does not translate"
        low, high = inside[address]
        if step.goes in ("jump", "test") and not low <= step.target < high:
            if step.goes == "test" or step.target not in starts:
                return "it jumps to code of its own"
            step = ppc.Step(f"Call(ctx, base, 0x{step.target:08X}u);", "return", step.target)
        elif step.goes == "next" and step.target and step.target not in starts:
            return "it calls code of its own"
        was = ppc.translate(original, address) if original is not None else None
        if step.goes == "test" and not (was and was.goes in ("test", "jump") and was.target == step.target):
            return "it turns another instruction into a condition"
        hooks[address] = (step, was if step.goes == "test" else None)
    return ""


def manifest(sites: Sites) -> str:
    out = ["# Written by the launcher from community patches for this exact disc."]
    for address, users in sorted(sites.hooks.items()):
        step = users[0][1]
        ending = {"next": [f"jump_address_on_true = 0x{address + 4:08X}"], "return": ["return_on_true = true"],
                  "jump": [f"jump_address_on_true = 0x{step.target:08X}"],
                  "test": [f"jump_address_on_true = 0x{step.target:08X}", f"jump_address_on_false = 0x{address + 4:08X}"]}[step.goes]
        out += ["", "[[midasm_hook]]", f"address = 0x{address:08X}", f'name = "launcher_x_{address:08X}"', 'registers = ["ctx"]', *ending]
    return "\n".join(out) + "\n"


def source(sites: Sites, number: dict[str, int]) -> str:
    """The hooks. `number` is the place of each patch in the list of switches."""
    out = []
    for address, users in sorted(sites.hooks.items()):
        body = []
        test = users[0][1].goes == "test"
        for id_, step, _ in users:
            body.append(f"  if (LauncherSwitch({number[id_]})) {{")
            if test:
                body.append(f"    return {step.code};")
            else:
                body += [f"    {step.code}"] if step.code else []
                body.append("    return true;")
            body.append("  }")
        was = users[0][2]
        rest = "false" if not test else was.code if was.goes == "test" else "true"
        uses = " ".join(step.code for _, step, _ in users)
        out += [f"bool launcher_x_{address:08X}(PPCContext& ctx) {{"]
        if "base" in uses:
            out.append("  u8* const base = LauncherMemory();")
        if "r1." in uses.replace("r11.", "").replace("r21.", "").replace("r31.", "") or "Call(" in uses:
            out.append("  const launcher_x::Stack stack(ctx);")
        out += [*body, f"  return {rest};", "}"]
    return "\n".join(out) + "\n" if out else ""


HELPERS = """
#include <bit>
#include <cstring>
#include <rex/kernel/title_runtime.h>
#include <rex/ppc/hook.h>

namespace launcher_x {

// A hook sees the stack pointer below the red zone. The instruction it stands for did not.
struct Stack {
  explicit Stack(PPCContext& context) : ctx(context) { ctx.r1.u64 += rex::ppc::kRedZone; }
  ~Stack() { ctx.r1.u64 -= rex::ppc::kRedZone; }
  PPCContext& ctx;
};

template <typename T>
T Load(const u8* base, u32 address) {
  T value;
  std::memcpy(&value, base + address, sizeof(T));
  if constexpr (sizeof(T) > 1) {
    value = std::byteswap(value);
  }
  return value;
}

template <typename T>
void Store(u8* base, u32 address, T value) {
  if constexpr (sizeof(T) > 1) {
    value = std::byteswap(value);
  }
  std::memcpy(base + address, &value, sizeof(T));
}

void Call(PPCContext& ctx, u8* base, u32 address) {
  rex::ppc::ResolveFunction(address)(ctx, base);
}

}  // namespace launcher_x

using launcher_x::Call;
using launcher_x::Load;
using launcher_x::Store;
"""
