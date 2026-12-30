"""A game in the library, and the steps that turn it into a PC program."""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path

from .gamefiles import GameFileError, GameSource, identify
from .known_games import KNOWN, CodEngine, KnownGame, lookup, patch_manifest, patch_source
from . import cheats, community, engine, ingame, pacing, pad, pcinput, repairs, shaders, wide
from .settings import SettingsFile
from .toolchain import NO_WINDOW, PLATFORM, SDK_VERSION, WINDOWS, Cancelled, Toolchain

UNRESOLVED = re.compile(r"(0x[0-9A-Fa-f]{8}) from (0x[0-9A-Fa-f]{8}): (bl?) \S+ from \S+ has a target in no function")
MISSED_CALL = re.compile(r"Call to invalid or unregistered function at guest address 0x([0-9A-Fa-f]{8})")
CODE_RANGE = re.compile(r"#define REX_CODE_(?:BASE|SIZE) 0x([0-9A-Fa-f]+)")
FAILED_BINARY = re.compile(r"Analysis failed for '([^']+)'")
NINJA = re.compile(r"^\[(\d+)/(\d+)\]")
PHASE = re.compile(r"^\s*phase\s+(.+)$")
MAX_REPAIRS = 25
STEPS = ("Set up", "Translate PowerPC to C++", "Configure", "Compile for PC")


LOCKED = ("The old copy of this game is still running, so it cannot be replaced. Close it, or end it in "
          "Task Manager, then recompile again.")

CRASH_ADVICE = (
    ("over the title memory budget",
     "The game ran out of its memory limit and closed. The launcher has removed the limit. Press Play again."),
    ("Failed to create a scaled resolve buffer",
     "Your graphics driver cannot use this render resolution with Vulkan. Choose 2× or lower under Display, "
     "or Direct3D 12 under Detail if you are on Windows. Show every setting has both."),
)


class BuildError(Exception):
    """A step failed. The message is written for the person using the launcher."""


def portable_home() -> Path | None:
    """The data folder beside the .exe, when the launcher runs from inside it: <data>/app/<version>/launcher."""
    app = Path(__file__).resolve().parent.parent
    return app.parent.parent if (app / "portable").exists() and app.parent.name == "app" else None


def default_home() -> Path:
    if place := portable_home():
        return place
    override = os.environ.get("XENO360_HOME")
    if override:
        return Path(override)
    if WINDOWS:   # short on purpose: Windows build tools still trip over long paths
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Recomp"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "recomp-launcher"


def slug(name: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:24].strip("_") or "game"
    return text if text[0].isalpha() else f"g_{text}"


def toml_string(text) -> str:
    return json.dumps(str(text).replace("\\", "/"), ensure_ascii=False)


@dataclass
class Game:
    id: str
    name: str
    folder: Path
    source: GameSource
    built: float = 0.0
    built_with: str = ""
    built_fixes: int = 0
    repairs: dict = field(default_factory=dict)        # what repairs.scan found
    learned: bool = False                              # functions were found while playing, not yet built in
    options: dict[str, bool] = field(default_factory=dict)   # patch id -> on
    jobs: int = 0
    force: bool = False
    fixes: dict[str, dict[str, str]] = field(default_factory=dict)   # binary -> address -> "bl", "b" or "run"
    update: dict = field(default_factory=dict)         # the installed title update: id, name, version
    built_update: str = ""                             # id of the update that was recompiled
    built_switches: dict[str, str] = field(default_factory=dict)       # cheats and patches in the program: id -> kind
    built_cheats: str = ""                             # cheats.signature of that program
    left_out: dict[str, str] = field(default_factory=dict)             # community patches that do not fit, and why
    rating: str = ""                                   # how well it runs, one of compat.RATINGS
    played: float = 0.0                                # seconds
    looked: int = 0                                    # the version of pictures.look that searched the game's files

    # -- storage -------------------------------------------------------------
    def save(self):
        data = asdict(self)
        data["folder"] = None
        data["source"]["root"] = self._relative(self.source.root)
        self.folder.mkdir(parents=True, exist_ok=True)
        temp = self.folder / "game.json.tmp"
        temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), "utf-8")
        os.replace(temp, self.folder / "game.json")

    @classmethod
    def load(cls, folder: Path) -> "Game":
        data = json.loads((folder / "game.json").read_text("utf-8"))
        source = data.pop("source")
        data.pop("folder")
        # A relative path starts at the folder that holds the launcher's own. An absolute one replaces it.
        root = Path(os.path.normpath(folder.parent.parent.parent / source["root"]))
        known = {f.name for f in fields(cls)}              # a file from a newer launcher can hold more
        return cls(folder=folder, source=GameSource(**{**source, "root": root}), **{k: v for k, v in data.items() if k in known})

    def _relative(self, path: Path) -> str:
        """Game files that are kept beside the launcher stay found when everything moves, or the drive letter changes."""
        base = self.folder.parent.parent.parent
        try:
            return Path(path).relative_to(base).as_posix()
        except ValueError:
            return str(path)

    # -- paths ---------------------------------------------------------------
    @property
    def project(self) -> Path:
        return self.folder / "project"

    @property
    def manifest(self) -> Path:
        return self.project / f"{self.id}_manifest.toml"

    @property
    def program(self) -> Path:
        exe = self.id + (".exe" if WINDOWS else "")
        return self.project / "out" / "build" / PLATFORM / "Release" / exe

    @property
    def settings(self) -> SettingsFile:
        return SettingsFile(self.folder / "settings.toml", {"mouse_mode": not self.native_mouse, **self.known.settings})

    @property
    def known(self) -> KnownGame:
        # An update changes the code, so fixes for the exact build of the disc no longer apply.
        return lookup(replace(self.source, digest="", version="") if self.update else self.source)

    @property
    def update_folder(self) -> Path:
        """Everything the title update holds. The game sees it as update:."""
        return self.folder / "update"

    @property
    def patched(self) -> Path:
        """The original executable with the update's patch beside it."""
        return self.folder / "patched"

    @property
    def supports(self) -> set[str]:
        """What the launcher found in this game's code: aim, pacing, wide, weapon, pc."""
        return {kind for kind in ("aim", "pacing", "wide") if self.repairs.get(kind)} | ({"weapon"} if self.has_weapon else set()) | (
            {"pc"} if self.has_pc_input else {"no pc"}) | (
            {f"no {kind}" for kind in ("pacing", "wide") if not self.repairs.get(kind)})

    @property
    def has_weapon(self) -> bool:
        """The game tells what the player's weapon does, for the PS5 controller."""
        return bool(self.repairs.get("events") and self.repairs.get("pacing") and self.cod and self.cod.events)

    @property
    def has_pc_input(self) -> bool:
        """The PC version's own keyboard and mouse code is in the game and was found. See pcinput.py."""
        return bool(self.repairs.get("pc") and self.repairs.get("pacing"))

    @property
    def picture(self) -> Path:
        """The small picture inside the game's program. The game puts it here when it starts."""
        return self.folder / "icon.png"

    @property
    def art(self) -> Path:
        """Artwork from the disc, which not every game has. See pictures.py."""
        return self.folder / "art.img"

    def cover(self) -> Path | None:
        """The player's own choice, the artwork of the disc, or the small picture of the program."""
        return next((p for p in (self.folder / "cover.png", self.art, self.picture) if p.is_file()), None)

    def set_update(self, update: dict):
        self.update = update
        self.repairs, self.fixes, self.learned = {}, {}, False      # their addresses belong to the old code
        self.save()

    @property
    def native_mouse(self) -> bool:
        """The mouse turns the view itself, instead of standing in for the right stick."""
        return bool(self.repairs.get("aim"))

    @property
    def outdated(self) -> bool:
        """Recompiled before the launcher had its current fixes for this game."""
        return self.built > 0 and (self.learned or self.built_fixes != self.known.version
                                   or self.built_update != self.update.get("id", ""))

    def read_digest(self):
        """Fills in what an earlier launcher version did not record."""
        if not self.source.version and self.source.kind != "package":
            try:
                found = identify(self.source.root if self.source.kind == "disc" else self.source.root / self.source.entry)
            except (GameFileError, OSError):
                return
            source = self.source
            source.digest, source.media_id, source.version = found.digest, found.media_id, found.version
            self.save()

    def forget_old_build(self, clang: Path):
        """CMake refuses a build folder that was made in another place, and one of another compiler starts over anyway.
        The finished program stays, so the game can still be played if this recompile fails."""
        build = self.project / "out" / "build" / PLATFORM
        try:
            cache = (build / "CMakeCache.txt").read_text("utf-8", "replace")
        except OSError:
            return
        def value(name):
            match = re.search(rf"^{name}:\w+=(.*)$", cache, re.M)
            return os.path.normcase(os.path.normpath(match[1])) if match else ""
        if (value("CMAKE_HOME_DIRECTORY") == os.path.normcase(os.path.normpath(self.project))
                and value("CMAKE_CXX_COMPILER") == os.path.normcase(os.path.normpath(clang))):
            return
        for name in ("CMakeCache.txt", "build.ninja", ".ninja_deps", ".ninja_log"):
            (build / name).unlink(missing_ok=True)
        shutil.rmtree(build / "CMakeFiles", ignore_errors=True)

    def relocate(self, path: Path):
        """Follows the game files to a new place. They have to be the same build."""
        found = identify(path)
        same = (found.title_id, found.media_id, found.version, found.digest, found.entry.lower())
        if same != (self.source.title_id, self.source.media_id, self.source.version, self.source.digest, self.source.entry.lower()):
            raise GameFileError("That is a different game or a different version of it. Add it as a new game instead.")
        self.source = found
        self.save()

    # -- cheats and patches --------------------------------------------------
    @property
    def exact(self) -> bool:
        """This is the very build that the launcher's fixes were written for."""
        return not self.update and self.source.digest in KNOWN

    @property
    def cod(self) -> CodEngine | None:
        """Where this build keeps the player. None until a recompile has looked, unless the build is known."""
        known = self.known.cod
        if not known or self.exact:
            return known
        return replace(known, **found) if (found := self.repairs.get("cod")) else None

    def patch_on(self, patch) -> bool:
        return self.options.get(patch.id, patch.default)

    def play_env(self) -> dict[str, str]:
        """What the game's own fixes read when they start. The rest is in the settings, so it can change while playing."""
        return {**os.environ, **{f"RECOMP_PATCH_{p.id.upper()}": "1" if self.patch_on(p) else "0"
                                 for p in self.known.patches}, "XENO360_PICTURE": str(self.picture)}

    def switch_defaults(self) -> dict[str, float]:
        return {p.id: float(self.patch_on(p)) for p in self.known.patches if p.sites}

    def switch_values(self) -> dict[str, float]:
        """The cheats and patches as they are set now, by the launcher or by the menu in the game."""
        chosen = cheats.read(self.settings.flat.get(cheats.SETTING, ""))
        return {s.id: chosen.get(s.id, self.switch_defaults().get(s.id, s.normal)) for s in cheats.switches(self) if s.kind != "button"}

    def set_switch(self, id_: str, value: float):
        settings = self.settings
        settings.flat[cheats.SETTING] = cheats.write({**cheats.read(settings.flat.get(cheats.SETTING, "")), id_: float(value)})
        settings.save()

    def clear_switches(self):
        settings = self.settings
        settings.flat[cheats.SETTING] = cheats.write({s.id: s.normal for s in cheats.switches(self) if s.kind != "button"})
        settings.save()

    @property
    def needs_cheats(self) -> bool:
        """The program has other cheats than the launcher offers for it. It plays anyway."""
        return self.ready and self.built_cheats != cheats.signature(self)

    def _community(self) -> community.Sites:
        """Where the community patches go in this game's code. Known only once the code has been translated."""
        found = community.patches(self)
        header = self.project / f"generated/default/{self.id}_pch.h"
        if not found or not header.exists():
            return community.Sites()
        taken = frozenset(site[0] for p in self.known.patches for site in p.sites) | {
            int(a, 16) for a in self.repairs.get("jumps", [])}
        return community.resolve(found, engine.functions(header.parent), header.read_text("utf-8"), taken)

    def _switches(self, sites) -> tuple:
        """Those that really go into the program."""
        there = {id_ for users in sites.hooks.values() for id_, _, _ in users} | {id_ for id_, _, _ in sites.data}
        return tuple(s for s in cheats.switches(self) if not s.group.startswith("Community") or s.id in there)

    def locate_patches(self) -> bool:
        """Works out the community patches again. True when that changes what has to be translated."""
        before, self.sites = self.sites, self._community()
        return community.manifest(before) != community.manifest(self.sites)

    def learn_from_crash(self) -> str:
        """Records a function the game called but the recompiler had missed. Returns what to tell the player."""
        hits = MISSED_CALL.findall(self.log_tail(5000))
        if not hits:
            return ""
        address = int(hits[-1], 16)
        try:
            pch = (self.project / f"generated/default/{self.id}_pch.h").read_text("utf-8")
            base, size = (int(n, 16) for n in CODE_RANGE.findall(pch)[:2])
        except (OSError, ValueError):
            return ""
        key = f"0x{address:08X}"
        table = self.fixes.setdefault("default", {})
        known = key in table or key[2:] in self.known.functions
        if address % 4 or not base <= address < base + size or known:
            return f"The game jumped to {key}, which is not a function the launcher can add. This needs a fix made for the game."
        table[key] = "run"
        self.learned = True
        self.save()
        return ("The game called a function the recompiler had missed. The launcher has added it. "
                "Recompile and play again. Some games need this several times.")

    @property
    def ready(self) -> bool:
        return self.built > 0 and not self.outdated and self.program.exists()

    # -- still running -------------------------------------------------------
    @property
    def locked(self) -> bool:
        """True when Windows will not let the program be replaced, usually because it is running."""
        try:
            with self.program.open("r+b"):
                return False
        except FileNotFoundError:
            return False
        except OSError:
            return True

    def close_running(self, wait=10.0) -> bool:
        """Ends copies of this exact program. Returns True once its file is free."""
        if WINDOWS:
            script = ("Get-Process -Name $env:RECOMP_NAME -ErrorAction SilentlyContinue | "
                      "Where-Object { $_.Path -eq $env:RECOMP_EXE } | Stop-Process -Force")
            subprocess.run(["powershell.exe", "-NoLogo", "-NoProfile", "-Command", script],
                           env={**os.environ, "RECOMP_NAME": self.program.stem, "RECOMP_EXE": str(self.program)},
                           capture_output=True, creationflags=NO_WINDOW)
        end = time.monotonic() + wait
        while self.locked and time.monotonic() < end:
            time.sleep(0.2)
        return not self.locked

    # -- playing -------------------------------------------------------------
    def play_command(self) -> list[str]:
        command = [
            str(self.program),
            f"--title.game_root={self.source.root}",
            f"--app.config_file={self.folder / 'settings.toml'}",
            f"--app.user_root={self.folder / 'saves'}",
            f"--app.log_root={self.folder / 'logs'}",
            f"--app.cache_root={shaders.place(self)}",
        ]
        if self.has_pc_input:                           # the runtime's own way would press buttons at the same time
            command.append("--hid.mnk_mode=false")
        if self.source.entry.lower() != "default.xex":
            command.append(f"--title.entry={self.source.entry}")
        if self.update:
            command += [f"--title.game_vfs_overlay={self.patched}", f"--title.update_root={self.update_folder}"]
        return command

    def log_tail(self, lines=60) -> str:
        logs = sorted((self.folder / "logs").glob("*.log"), key=lambda p: p.stat().st_mtime)
        if not logs:
            return "The game wrote no log."
        return "\n".join(logs[-1].read_text("utf-8", "replace").splitlines()[-lines:])

    def crash_reason(self) -> str:
        """Plain advice for failures the runtime names in its log, or an empty string."""
        log = self.log_tail(400)
        for text, advice in CRASH_ADVICE:
            if text in log:
                if text.endswith("memory budget"):
                    settings = self.settings
                    if settings.get("memory") == 0:
                        continue
                    settings.set("memory", 0)
                return advice
        return ""

    # -- manifest ------------------------------------------------------------
    def binaries(self) -> list[tuple[str, str, str]]:
        """(name, path inside the game, guest path) for the executable and each DLL."""
        found = [("default", self.source.entry, "")]
        for module in self.source.modules:
            name = re.sub(r"[. ]", "_", module.rsplit("/", 1)[-1].rsplit(".", 1)[0]).lower()
            found.append((name, module, module.lower()))
        return found

    def _host_path(self, inside: str) -> str:
        # The SDK resolves names inside an image itself and needs real paths for a folder.
        if self.update:
            return (self.patched / inside).as_posix()
        return inside if self.source.kind != "folder" else (self.source.root / inside).as_posix()

    @property
    def sites(self) -> community.Sites:
        return getattr(self, "_sites", None) or community.Sites()

    @sites.setter
    def sites(self, value):
        self._sites = value

    def write_manifest(self):
        out = [
            "# Written by the launcher before each recompile. Put your own functions, jump tables and",
            "# hooks in custom.toml next to this file. The launcher never changes that file.",
            "",
            "[project]",
            f"name = {toml_string(self.id)}",
            f"sdk_version = {toml_string(SDK_VERSION)}",
            f"game_root = {toml_string(self.patched if self.update else self.source.root)}",
            'hook_sources = ["src"]',
        ]
        for name, inside, guest in self.binaries():
            fixes = self.project / f"found_{name}.toml"
            lines = ["# Functions the analysis missed. bl = called directly, b = jumped to (best guess), run = found while playing.", "[functions]"]
            lines += [f"{address} = {{}}  # {how}" for address, how in sorted(self.fixes.get(name, {}).items())]
            _write_if_changed(fixes, "\n".join(lines) + "\n")
            includes = [fixes.name]
            if guest:
                out += ["", "[[modules]]", f"guest_path = {toml_string(guest)}"]
            else:
                out += ["", "[entrypoint]"]
                custom = self.project / "custom.toml"
                if not custom.exists():
                    custom.write_text(
                        "# Your own entries for the main executable, for example:\n"
                        '# [functions]\n# 0x82001234 = { name = "LoadConfig" }\n', "utf-8")
                if self.known.functions or any(p.sites for p in self.known.patches):
                    _write_if_changed(self.project / "known.toml", patch_manifest(self.known))
                    includes.append("known.toml")
                if self.sites.hooks:
                    _write_if_changed(self.project / "community.toml", community.manifest(self.sites))
                    includes.append("community.toml")
                if self._jumps():
                    _write_if_changed(self.project / "repairs.toml", repairs.manifest(self._jumps()))
                    includes.append("repairs.toml")
                includes.append(custom.name)
            out += [
                f"file_path = {toml_string(self._host_path(inside))}",
                f"out_directory_path = {toml_string(f'generated/{name}')}",
                f"includes = [{', '.join(map(toml_string, includes))}]",
            ]
            if not guest:
                out += self.known.manifest
                if "setjmp" in self.repairs and not any("setjmp" in key for key in self.known.manifest):
                    out += [f"setjmp_address = 0x{self.repairs['setjmp']}", f"longjmp_address = 0x{self.repairs['longjmp']}"]
        _write_if_changed(self.manifest, "\n".join(out) + "\n")
        self._write_source()

    def _jumps(self) -> dict:
        """The table jumps to repair, without those a fix for this game already replaces."""
        code = self._replacements()
        handled = {int(a, 16) for a in re.findall(r"REX_HOOK_RAW\(sub_([0-9A-F]{8})\)", code)
                   if f"__imp__sub_{a}" not in code}
        jumps = [j for j in self.repairs.get("jumps", []) if not any(0 <= int(j, 16) - h < 0x200 for h in handled)]
        functions = self.repairs.get("functions", [])
        return {"jumps": jumps, "functions": functions} if jumps or functions else {}

    def _replacements(self) -> str:
        """C++ for the functions this game needs changed, at the places they have in this build."""
        known, shapes = self.known, self.repairs.get("shapes", {})
        out = known.source
        for part in known.parts:
            # Before the first translation nothing is located yet. The exact build is known without looking.
            exact = part.address if self.exact else ""
            if address := shapes.get(part.address, exact):
                out += part.source.replace(part.address, address)
        aim = self.repairs.get("aim")
        if aim and f"REX_HOOK_RAW(sub_{aim['address']})" not in out:
            out += engine.aim_source(aim)
        if self.repairs.get("pacing"):
            out += pacing.source(self.repairs["pacing"])
        if self.has_pc_input:
            out += pcinput.source(self.repairs["pc"])
        if self.repairs.get("wide"):
            out += wide.source(self.repairs["wide"])
        return out + (pad.source(self.cod, self.repairs["events"]) if self.has_weapon else pad.NO_SOURCE)

    def _write_source(self):
        """Adds the launcher's replacement functions to the program. Your own hooks file is not touched."""
        name = "src/launcher_fixes.cpp"
        header = f'#include "generated/default/{self.id}_funcs.h"\n'
        items = self._switches(self.sites)
        number = {s.id: place for place, s in enumerate(items)}
        patches = community.source(self.sites, number)
        _write_if_changed(self.project / "src/launcher_cheats.h", cheats.HEADER)
        _write_if_changed(self.project / name, "// Written by the launcher for this exact game.\n\n" + header
                          + '#include "launcher_cheats.h"\n' + self._replacements() + patch_source(self.known.patches, number)
                          + (community.HELPERS + patches if patches else "") + repairs.source(self._jumps()))
        cmake = self.project / "CMakeLists.txt"
        text = cmake.read_text("utf-8")
        hooks = f"src/{self.id}_hooks.cpp"
        if name not in text:
            if hooks not in text:
                raise BuildError("CMakeLists.txt in the project folder was changed, so the launcher cannot add its fixes. "
                                 f"Add {name} next to your own source files and try again.")
            text = text.replace(hooks, f"{hooks} {name}", 1)
        menu, system, switches = "src/launcher_menu.cpp", "src/launcher_system.cpp", "src/launcher_cheats.cpp"
        _write_if_changed(self.project / switches, f'#include "generated/default/{self.id}_pch.h"\n'
                          + cheats.source(items, self.cod if cheats.in_house(self) else None, self.switch_defaults(), self.sites.data))
        _write_if_changed(self.project / menu, f'#include "generated/default/{self.id}_pch.h"\n'
                          + ingame.source(self.name, self.supports))
        _write_if_changed(self.project / system, pacing.SYSTEM_SOURCE)
        controller = "src/launcher_pad.cpp"
        _write_if_changed(self.project / controller, pad.CODE if self.has_weapon else pad.NO_CODE)
        for extra in (menu, system, switches, controller):
            if extra not in text:
                text = text.replace(name, f"{name} {extra}", 1)
        if "SDL3::SDL3" not in text:                    # the controller code talks to it. It comes with the SDK
            text += (f"\n# Added by the launcher for src/launcher_pad.cpp.\ntarget_link_libraries({self.id}_common PRIVATE SDL3::SDL3)\n"
                     f"target_link_libraries({self.id} PRIVATE SDL3::SDL3)\n")
        _write_if_changed(cmake, text)
        main = self.project / "src/main.cpp"
        _write_if_changed(main, ingame.add_to_main(main.read_text("utf-8")))


def _write_if_changed(path: Path, text: str):
    if not path.exists() or path.read_text("utf-8") != text:
        path.write_text(text, "utf-8")


class Library:
    def __init__(self, home: Path | None = None):
        self.home = Path(home or default_home())
        self.root = self.home / "games"
        self.root.mkdir(parents=True, exist_ok=True)
        self.games: list[Game] = []
        self.reload()

    def reload(self):
        self.games.clear()
        for place in sorted(self.root.iterdir()):
            if (place / "game.json").exists():
                try:
                    game = Game.load(place)
                    game.read_digest()
                    self.games.append(game)
                except (ValueError, TypeError, KeyError, OSError):
                    continue
        self._sort()

    def _sort(self):
        self.games.sort(key=lambda g: g.name.lower())

    def add(self, path: Path, name: str | None = None) -> Game:
        source = identify(path)
        for game in self.games:
            if game.source.root == source.root and game.source.entry == source.entry:
                return game
        name = (name or source.name).strip() or "Xbox 360 game"
        base = game_id = slug(name)
        number = 2
        while (self.root / game_id).exists():
            game_id, number = f"{base}_{number}", number + 1
        game = Game(game_id, name, self.root / game_id, source)
        game.save()
        self.games.append(game)
        self._sort()
        return game

    def remove(self, game: Game):
        """Deletes the launcher's own folder for the game. The game files are elsewhere and stay."""
        if game.folder.resolve().parent != self.root.resolve():
            raise ValueError("refusing to delete outside the library")
        shutil.rmtree(game.folder)
        self.games.remove(game)


def suggested_jobs() -> int:
    """Clang needs around 1.5 GB for each big generated file, so memory limits this too."""
    cores = os.cpu_count() or 4
    memory = 0
    try:
        if WINDOWS:
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (n, ctypes.c_ulonglong) for n in ("total", "free", "a", "b", "c", "d", "e")]
            status = Status(length=ctypes.sizeof(Status))
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            memory = status.total
        else:
            memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (OSError, ValueError, AttributeError):
        pass
    return max(1, min(cores, int(memory / 1.5e9))) if memory else max(1, cores // 2)


class Builder:
    """Runs the recompile. Call run() on a worker thread and cancel() from any thread."""

    def __init__(self, game: Game, tools: Toolchain, on_log=print,
                 on_step=lambda index, text: None, on_progress=lambda done, total: None):
        self.game, self.tools = game, tools
        self.on_log, self.on_step, self.on_progress = on_log, on_step, on_progress
        self._process: subprocess.Popen | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def cancel(self):
        self._stop.set()
        with self._lock:
            process = self._process
        if process and process.poll() is None:
            if WINDOWS:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],
                               capture_output=True, creationflags=NO_WINDOW)
            else:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass

    def _run(self, args, cwd) -> tuple[int, list[str]]:
        if self._stop.is_set():
            raise Cancelled
        self.on_log("> " + " ".join(map(str, args)))
        env = self.tools.env()
        # Windows would search the launcher's own PATH, not the one from Visual Studio.
        program = shutil.which(str(args[0]), path=env["PATH"])
        if not program:
            raise BuildError(f"{args[0]} was not found. Open the Setup page to see what is missing.")
        args = [program, *args[1:]]
        with self._lock:
            self._process = subprocess.Popen(
                list(map(str, args)), cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                errors="replace", creationflags=NO_WINDOW, start_new_session=not WINDOWS)
        lines = []
        process = self._process
        for line in process.stdout:
            line = line.rstrip()
            lines.append(line)
            self.on_log(line)
            if match := NINJA.match(line):
                self.on_progress(int(match[1]), int(match[2]))
            elif match := PHASE.match(line):
                self.on_step(1, match[1])
        process.stdout.close()
        code = process.wait()
        if self._stop.is_set():
            raise Cancelled
        return code, lines

    def run(self):
        game = self.game
        started = time.time()
        game.project.mkdir(parents=True, exist_ok=True)
        if not game.source.root.exists():
            raise BuildError(f"The game files are no longer at {game.source.root}. Use More > Game files have moved.")

        if game.update and not (game.patched / (game.source.entry + "p")).exists():
            raise BuildError("The files of the title update are gone. Remove the update on the Updates and DLC tab, or add it again.")
        if game.locked:
            raise BuildError(LOCKED)
        self.on_step(0, "")
        if not (game.project / "CMakeLists.txt").exists():
            code, _ = self._run([self.tools.rexglue, "init", "--project-name", game.id,
                                 "--project-root", game.project], game.project)
            if code:
                raise BuildError("The SDK could not create the project. The log has the reason.")
        game.locate_patches()
        game.write_manifest()

        self.on_step(1, "")
        self._translate()
        generated = game.project / "generated" / "default"
        found = repairs.scan(generated)
        located = engine.scan(generated, {part.address: part.shape for part in game.known.parts})
        located = {"aim": {}, "pacing": {}, "cod": {}, "events": "", "wide": {}, "pc": {}, **located}
        for part in game.known.parts:
            if part.address not in located["shapes"] and not game.exact:
                self.on_log(f"Launcher: the function at {part.address} was not found in this version, so its fix is left out.")
        for kind in ("jumps", "functions"):              # repaired ones no longer show, so keep them
            found[kind] = sorted({*game.repairs.get(kind, []), *found.get(kind, [])})
        merged = {**game.repairs, **found, **located}
        if bool(located["aim"]) != game.native_mouse:
            game.settings.set("mouse_mode", not located["aim"])
        if merged != game.repairs:
            before = (game.manifest.read_text("utf-8"), game._jumps())
            game.repairs = merged
            game.save()
            game.write_manifest()
            if located["pacing"]:
                self.on_log("Launcher: found how this game shows its frames, so it can pace them evenly.")
            if located["wide"]:
                self.on_log("Launcher: found where this game notes the shape of the screen, for ultrawide pictures.")
            if game.has_pc_input:
                self.on_log("Launcher: found the PC version's keyboard and mouse code in this game.")
            if game.known.cod:
                self.on_log("Launcher: found the player in the game's memory, for the cheats." if game.cod else
                            "Launcher: did not find the player in this version of the game, so it has no cheats.")
            if located["aim"]:
                self.on_log("Launcher: found how this game turns the view, so the mouse can aim directly.")
            if before != (game.manifest.read_text("utf-8"), game._jumps()):
                parts = (["script error recovery"] if "setjmp" in merged else []) + (
                    [f"{len(merged['jumps'])} table jump(s)"] if merged["jumps"] else [])
                self.on_log(f"Launcher: repairing {' and '.join(parts)}, then translating again.")
                self._translate()
        if game.locate_patches():
            self.on_log("Launcher: adding the community patches, then translating again.")
            game.write_manifest()
            self._translate()
        game.left_out = dict(game.sites.left_out)
        game.write_manifest()

        self.on_step(2, "")
        clang = Path(self.tools.clang() or "clang++")
        game.forget_old_build(clang)
        compiler_c = clang.with_name(clang.name.replace("clang++", "clang"))
        code, lines = self._run(["cmake", "--preset", PLATFORM,
                                 f"-DCMAKE_PREFIX_PATH={self.tools.sdk.as_posix()}",
                                 f"-DCMAKE_C_COMPILER={compiler_c.as_posix()}",
                                 f"-DCMAKE_CXX_COMPILER={clang.as_posix()}"], game.project)
        if code:
            raise BuildError("CMake could not configure the project. Check the Setup page, then read the log.")

        self.on_step(3, "")
        code, lines = self._run(["cmake", "--build", "--preset", f"{PLATFORM}-release",
                                 "--parallel", game.jobs or suggested_jobs()], game.project)
        if code:
            text = "\n".join(lines[-400:]).lower()
            if "out of memory" in text or "killed" in text:
                raise BuildError("The compiler ran out of memory. Set fewer compile jobs on this page and try again.")
            if "no space left" in text or "not enough space" in text:
                raise BuildError("The disk is full. A large game can need 20 GB or more while it compiles.")
            if "failed to write output" in text:
                raise BuildError(LOCKED)
            raise BuildError("The generated code did not compile. The first line with “error:” in the log is the cause.")
        if not game.program.exists():
            raise BuildError("The compile finished but made no program. The log has the details.")
        game.built, game.built_with, game.built_fixes = time.time(), SDK_VERSION, game.known.version
        game.learned, game.built_update = False, game.update.get("id", "")
        game.built_cheats = cheats.signature(game)
        game.built_switches = {s.id: s.kind for s in game._switches(game.sites)}
        game.save()
        self.on_log(f"Done in {time.time() - started:.0f} seconds: {game.program}")

    def _translate(self):
        game = self.game
        for attempt in range(MAX_REPAIRS + 1):
            args = [self.tools.rexglue, "codegen", game.manifest]
            code, lines = self._run(args, game.project)
            if code == 0:
                return
            added = self._learn(lines)
            if not added:
                break
            game.save()
            game.write_manifest()
            self.on_log(f"Launcher: the analysis missed {added} function(s). Added them and trying again.")
        if game.force:
            self.on_log("Launcher: continuing past the remaining errors, as you asked. The game may crash.")
            code, _ = self._run([*args, "--force"], game.project)
            if code == 0:
                return
        text = "\n".join(lines)
        if "ANALYSIS ERRORS" in text:
            raise BuildError(
                "The recompiler could not work out part of this game's code. It needs entries added by hand in "
                "custom.toml (see the README). You can also turn on “Continue past analysis errors” and try again.")
        if game.update and "patch" in text.lower():
            raise BuildError("The title update could not be applied to your copy of the game. It is probably for another "
                             f"edition. Remove it, or use the one for media ID {game.source.media_id}.")
        raise BuildError("The recompiler could not read this game. The log has the reason.")

    def _learn(self, lines: list[str]) -> int:
        """Records functions named in analysis errors. Returns how many are new."""
        known = [name for name, _, _ in self.game.binaries()]
        pending: dict[str, str] = {}
        added = 0

        def store(name):
            nonlocal added
            table = self.game.fixes.setdefault(name if name in known else "default", {})
            for address, how in pending.items():
                if address not in table:
                    table[address] = how
                    added += 1
            pending.clear()

        for line in lines:
            if match := UNRESOLVED.search(line):
                pending.setdefault(match[1], match[3])
            elif match := FAILED_BINARY.search(line):
                store(match[1].lower())
        store("default")
        return added
