"""python -m unittest discover tests

The full recompile tests run only when the SDK and compilers are installed.
"""
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

import make_test_xex as maker
from unittest import mock

from launcher import VERSION, cheats, community, compat, content, engine, gamefiles, ingame, known_games, mend, missing, move, pacing, pad, pcinput, pictures, ppc, repairs, saves, settings, shaders, toolchain, update, wide
from launcher.project import BuildError, Builder, Library, default_home, slug, portable_home
from launcher.toolchain import Cancelled, Toolchain

TOOLS = Toolchain(default_home())
READY = toolchain.supported_machine() and all(c.ok for c in TOOLS.checks())


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name).resolve()


class GameFiles(Base):
    def test_folder_xex_and_nested(self):
        inner = self.dir / "My Game" / "disc"
        inner.mkdir(parents=True)
        (inner / "Default.XEX").write_bytes(maker.xex(0x12345678))
        (inner / "native.dll").write_bytes(b"MZ not a console module")
        (inner / "Engine.dll").write_bytes(maker.xex(dll=True))
        for path in (inner, self.dir / "My Game", inner / "Default.XEX"):
            source = gamefiles.identify(path)
            self.assertEqual((source.root, source.entry, source.title_id, source.modules),
                             (inner, "Default.XEX", "12345678", ["Engine.dll"]))

    def test_disc_image(self):
        iso = self.dir / "a.iso"
        iso.write_bytes(maker.gdfx([("Engine.dll", maker.xex(dll=True)), ("default.xex", maker.xex(0xABCD0001))]))
        source = gamefiles.identify(iso)
        self.assertEqual((source.kind, source.title_id, source.modules), ("disc", "ABCD0001", ["Engine.dll"]))

    def test_program_under_another_name(self):
        iso = self.dir / "a" / "game.iso"
        iso.parent.mkdir()
        iso.write_bytes(maker.gdfx([("readme.txt", b"x"), ("Main.xex", maker.xex(0xABCD0002))]))
        source = gamefiles.identify(iso.parent)                    # a folder that holds just the disc image
        self.assertEqual((source.kind, source.entry, source.title_id), ("disc", "Main.xex", "ABCD0002"))
        other = self.dir / "b"
        other.mkdir()
        (other / "Game.xex").write_bytes(maker.xex())
        self.assertEqual(gamefiles.identify(other).entry, "Game.xex")
        (other / "Second.xex").write_bytes(maker.xex())
        with self.assertRaisesRegex(gamefiles.GameFileError, "2 possible games"):
            gamefiles.identify(other)
        (self.dir / "x.zip").write_bytes(b"PK\x03\x04" + bytes(100))
        with self.assertRaisesRegex(gamefiles.GameFileError, "Unpack it"):
            gamefiles.identify(self.dir / "x.zip")

    def test_rejects_other_files(self):
        (self.dir / "x.iso").write_bytes(b"\0" * 100000)
        for path in (self.dir / "x.iso", self.dir, self.dir / "missing"):
            with self.assertRaises(gamefiles.GameFileError):
                gamefiles.identify(path)


class Settings(Base):
    def test_every_option_round_trips_and_other_keys_survive(self):
        path = self.dir / "settings.toml"
        path.write_text('[ui.bind]\nconsole = "F9"\n[hid]\nkeybind_a = "J"\n')
        s = settings.SettingsFile(path)
        for o in settings.OPTIONS:
            for value in [v for _, v in o.choices] or [o.default]:
                s.set(o.id, value)
                self.assertEqual(settings.SettingsFile(path).get(o.id), value, o.id)
        data = tomllib.loads(path.read_text())
        self.assertEqual((data["ui"]["bind"]["console"], data["hid"]["keybind_a"]), ("F9", "J"))
        self.assertEqual(data["hid"]["keybind_right_trigger"], "LMB")

    def test_keys(self):
        s = settings.SettingsFile(self.dir / "s.toml")
        s.bind("keybind_x", "Space")
        again = settings.SettingsFile(s.path)
        self.assertEqual((again.keys("keybind_x"), again.keys("keybind_a")), (["Space"], ["Return"]))
        s.reset_keys()
        self.assertEqual(settings.SettingsFile(s.path).keys("keybind_x"), ["R", "F"])

    def test_presets(self):
        s = settings.SettingsFile(self.dir / "s.toml")
        for name in settings.PRESETS:
            s.apply_preset(name)
            self.assertEqual(s.preset(), name)
        s.set("aa", "fxaa")
        self.assertEqual(s.preset(), "Custom")


class KnownGames(Base):
    def test_digest_is_read_and_settings_apply(self):
        digest = bytes.fromhex(next(iter(known_games.KNOWN)))
        iso = self.dir / "mw3.iso"
        iso.write_bytes(maker.gdfx([("default.xex", maker.xex(0x415608CB, digest=digest))]))
        game = Library(self.dir / "home").add(iso)
        self.assertEqual(game.known.settings, {"memory": 0})
        s = game.settings
        self.assertEqual(s.get("memory"), 0)
        s.save()
        self.assertEqual(tomllib.loads(s.path.read_text())["runtime"]["title_memory_mb"], 0)
        s.set("memory", 480)
        self.assertEqual(game.settings.get("memory"), 480)      # the player's own choice wins

    def test_renamed_disc_image_is_found(self):
        games = self.dir / "Games"
        (games / "Old").mkdir(parents=True)
        (games / "Other").mkdir()
        (games / "Other" / "a.iso").write_bytes(maker.gdfx([("default.xex", maker.xex(0x45410924))]))
        (games / "Old" / "wrong.iso").write_bytes(maker.gdfx([("default.xex", maker.xex(0x45410923))]))
        game = Library(self.dir / "Data").add(games / "Old" / "wrong.iso")
        (games / "Old").rename(games / "Syndicate")
        self.assertFalse(game.source.root.exists())
        (games / "Syndicate" / "wrong.iso").rename(games / "Syndicate" / "Syndicate.iso")
        self.assertTrue(game.find_files())
        self.assertEqual(Library(self.dir / "Data").games[0].source.root, games / "Syndicate" / "Syndicate.iso")
        (games / "Syndicate" / "Syndicate.iso").unlink()
        self.assertFalse(game.find_files())

    def test_the_disc_decides_the_name(self):
        (self.dir / "Gears of War Judgement.iso").write_bytes(maker.gdfx([("default.xex", maker.xex(0x45410923, media=0x66BB25D9))]))
        library = Library(self.dir / "home")
        game = library.add(self.dir / "Gears of War Judgement.iso")
        self.assertEqual((game.name, game.settings.get("memory")), ("Syndicate", 0))
        game.name = game.source.name                               # as an older launcher named it
        game.save()
        self.assertEqual(Library(self.dir / "home").games[0].name, "Syndicate")
        game.name = "My favorite"                                  # the player's own name stays
        game.save()
        self.assertEqual(Library(self.dir / "home").games[0].name, "My favorite")

    def test_gears3_is_recognized_only_as_that_disc(self):
        for version, known in ((11, True), (12, False)):
            place = self.dir / str(version)
            place.mkdir()
            (place / "default.xex").write_bytes(maker.xex(0x4D5308AB, media=0x58122AD6, version=version))
            game = Library(self.dir / f"home{version}").add(place)
            self.assertEqual(game.source.version, f"0.0.0.{version}")
            self.assertEqual(bool(game.known.patches), known)

    def test_function_found_while_playing(self):
        (self.dir / "default.xex").write_bytes(maker.xex())
        game = Library(self.dir / "home").add(self.dir)
        generated = game.project / "generated/default"
        generated.mkdir(parents=True)
        (generated / f"{game.id}_pch.h").write_text("#define REX_CODE_BASE 0x82001000ull\n#define REX_CODE_SIZE 0x200ull\n")
        (game.folder / "logs").mkdir()
        log = game.folder / "logs" / "a.log"
        text = "C cpu Call to invalid or unregistered function at guest address 0x{}\n"
        log.write_text(text.format("82001010"))
        self.assertIn("added it", game.learn_from_crash())
        self.assertTrue(game.learned)
        self.assertEqual(game.fixes["default"], {"0x82001010": "run"})
        self.assertIn("not a function", game.learn_from_crash())      # the same one again
        log.write_text(text.format("00000000"))
        self.assertIn("not a function", game.learn_from_crash())

    def test_other_builds_get_nothing(self):
        (self.dir / "default.xex").write_bytes(maker.xex(0x415608CC, digest=b"x" * 20))
        self.assertIs(Library(self.dir / "home").add(self.dir).known, known_games.NONE)

    def test_library_from_an_earlier_version(self):
        digest = bytes.fromhex(next(iter(known_games.KNOWN)))
        (self.dir / "default.xex").write_bytes(maker.xex(digest=digest))
        game = Library(self.dir / "home").add(self.dir)
        path = game.folder / "game.json"
        data = json.loads(path.read_text())
        for key in ("digest", "media_id", "version"):
            del data["source"][key]
        del data["built_fixes"], data["learned"], data["options"]
        data["built"] = 1.0
        path.write_text(json.dumps(data))
        again = Library(self.dir / "home").games[0]
        self.assertTrue(again.known.version and again.outdated and not again.ready)

    def test_running_copy_blocks_a_recompile(self):
        (self.dir / "default.xex").write_bytes(maker.xex())
        game = Library(self.dir / "home").add(self.dir)
        self.assertFalse(game.locked)
        with mock.patch.object(type(game), "locked", True), self.assertRaisesRegex(BuildError, "still running"):
            Builder(game, TOOLS, lambda s: None).run()

    def test_closing_itself_is_explained(self):
        (self.dir / "default.xex").write_bytes(maker.xex())
        game = Library(self.dir / "home").add(self.dir)
        (game.folder / "logs").mkdir()
        (game.folder / "logs" / "a.log").write_text("W system BaseHeap::AllocFixed over the title memory budget\n")
        self.assertEqual(game.crash_reason(), "")               # there is no limit unless the player wants one
        game.settings.set("memory", 480)
        self.assertIn("removed the limit", game.crash_reason())
        self.assertEqual(game.settings.get("memory"), 0)


class Content(Base):
    def setUp(self):
        super().setUp()
        (self.dir / "default.xex").write_bytes(maker.xex(0x4156081C, digest=bytes.fromhex(list(known_games.KNOWN)[1])))
        self.game = Library(self.dir / "home").add(self.dir)
        self.box = self.dir / "usb"
        self.box.mkdir()

    def write(self, name, *args, **kwargs):
        path = self.box / name
        path.write_bytes(maker.package(*args, **kwargs))
        return path

    def test_files_are_told_apart(self):
        dlc = self.write("A" * 42, [("a.bin", b"1")], 2, 0x4156081C, "Map Pack 1", rights=5)
        update = self.write("tu1", [("default.xexp", b"1")], 0xB0000, 0x4156081C, "Update 7", version=7)
        self.write("save", [("a.bin", b"1")], 1, 0x4156081C, "A save")
        (self.box / "notes.txt").write_text("hello")
        found = {i.path.name: i for i in content.find([self.box])}
        self.assertEqual(sorted(found), sorted([dlc.name, "tu1"]))
        self.assertEqual((found[dlc.name].kind, found[dlc.name].name, found[dlc.name].license), ("dlc", "Map Pack 1", 5))
        self.assertEqual((found["tu1"].kind, found["tu1"].version, found["tu1"].title_id), ("update", "0.0.0.7", "4156081C"))
        for path in (dlc, update):
            with self.assertRaisesRegex(gamefiles.GameFileError, "Updates and DLC"):
                gamefiles.identify(path)
        with self.assertRaisesRegex(gamefiles.GameFileError, "another game"):
            content.install(self.game, content.read(self.write("x", [("a", b"1")], 2, 0x12345678, "Other")), TOOLS)

    def test_loose_patch_and_undo(self):
        self.assertTrue(self.game.known.parts and self.game.known.version == 8)
        self.game.repairs, self.game.fixes = {"jumps": ["82000000"]}, {"default": {"0x82000000": "bl"}}
        patch = self.box / "default.xexp"
        patch.write_bytes(maker.xexp((self.dir / "default.xex").read_bytes(), 9))
        self.assertEqual(content.install(self.game, content.read(patch), TOOLS), "")
        self.assertEqual((self.game.repairs, self.game.fixes, self.game.update["version"]), ({}, {}, "0.0.0.9"))
        self.assertEqual(self.game.known.version, 6)              # fixes for the disc's exact code no longer apply
        self.assertTrue(self.game.known.patches)                  # but the ones that can move do
        self.assertEqual(sorted(p.name for p in self.game.patched.iterdir()), ["default.xex", "default.xexp"])
        self.assertIn(f"--title.game_vfs_overlay={self.game.patched}", self.game.play_command())
        self.assertEqual(Library(self.dir / "home").games[0].update, self.game.update)
        content.remove_update(self.game)
        self.assertEqual((self.game.known.version, self.game.patched.exists(), len(self.game.play_command())), (8, False, 7))

    def test_patch_for_another_edition_is_reported(self):
        patch = self.box / "default.xexp"
        other = bytearray(maker.xex(0x4156081C))
        other[int.from_bytes(other[0x10:0x14], "big") + 20] = 1
        patch.write_bytes(maker.xexp(bytes(other)))
        self.assertIn("different edition", content.install(self.game, content.read(patch), TOOLS))

    @unittest.skipUnless(TOOLS.rexglue.exists(), "the SDK is not installed")
    def test_dlc_is_unpacked_where_the_game_looks(self):
        data = bytes(range(256)) * 40
        path = self.write("Zombies & Maps", [("maps.ff", data), ("info.txt", b"x")], 2, 0x4156081C, "Map Pack 1", rights=1)
        content.install(self.game, content.read(path), TOOLS)
        place = self.game.folder / "saves/0000000000000000/4156081C/00000002/Zombies & Maps"
        self.assertEqual((place / "maps.ff").read_bytes(), data)
        header = (self.game.folder / "saves/0000000000000000/4156081C/Headers/00000002/Zombies & Maps.header").read_bytes()
        self.assertEqual((len(header), header[-4:], header[8:18].decode("utf-16-be")), (0x14C, b"\1\0\0\0", "Map P"))
        self.assertEqual(content.installed_dlc(self.game), [("Zombies & Maps", "Map Pack 1")])
        content.remove_dlc(self.game, "Zombies & Maps")
        self.assertEqual(content.installed_dlc(self.game), [])
        with self.assertRaises(ValueError):
            content.remove_dlc(self.game, "..")


class Saves(Base):
    PLAYER = "B13EBABEBABEBABE"

    def setUp(self):
        super().setUp()
        iso = self.dir / "World.iso"
        iso.write_bytes(maker.gdfx([("default.xex", maker.xex(0x4156081C))]))
        self.game = Library(self.dir / "home").add(iso)
        self.top = self.game.folder / "saves"
        self.save("SLOT1", "Chapter 3", b"three")
        self.put("4156081C/profile/User/63E83FFF", b"progress")
        self.put("achievements/4156081C.toml", b"done")
        self.put("0000000000000000/4156081C/00000002/map/maps.ff", b"a map")
        self.put("0000000000000000/4156081C/Headers/00000002/map.header", b"about it")
        self.put("cache/x", b"not a save")

    def put(self, inside, data, top=None):
        path = (top or self.top) / inside
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def save(self, name, shown, data, top=None, title="4156081C"):
        self.put(f"{self.PLAYER}/{title}/00000001/{name}/data.bin", data, top)
        self.put(f"{self.PLAYER}/{title}/Headers/00000001/{name}.header", content.HEADER.pack(
            1, 1, shown.encode("utf-16-be"), name.encode(), int(self.PLAYER, 16), int(title, 16)), top)

    def everything(self):
        return {p.relative_to(self.top).as_posix(): p.read_bytes() for p in self.top.rglob("*") if p.is_file()}

    def test_the_list_has_saves_but_no_dlc(self):
        self.assertEqual([(s.name, s.help) for s in saves.current(self.game)][:1], [("Chapter 3", "SLOT1")])
        self.assertEqual([s.name for s in saves.current(self.game)][1:], ["Player profile", "Achievements"])

    def test_restore_brings_back_exactly_what_was_there(self):
        before = self.everything()
        backup = saves.back_up(self.game, "hand", "Before the boss")
        self.save("SLOT1", "Chapter 9", b"nine")
        self.save("SLOT2", "New", b"new")
        after = self.everything()
        saves.restore(self.game, backup)
        self.assertEqual(self.everything(), before)
        self.assertFalse((self.top / self.PLAYER / "4156081C/00000001/SLOT2").exists())
        newest = saves.backups(self.game)[0]          # and what was replaced can come back too
        self.assertEqual(newest.why, "before")
        saves.restore(self.game, newest)
        self.assertEqual(self.everything(), after)
        self.assertEqual([p.name for p in self.game.folder.glob("saves_*")], [])

    def test_a_restore_that_fails_changes_nothing(self):
        backup = saves.back_up(self.game)
        self.save("SLOT1", "Chapter 9", b"nine")
        before, real, calls = self.everything(), os.replace, []

        def fails(a, b):
            calls.append(a)
            if len(calls) == 6 and not str(a).endswith(".tmp"):
                raise PermissionError("in use")
            real(a, b)
        with mock.patch("launcher.saves.os.replace", fails), self.assertRaises(PermissionError):
            saves.restore(self.game, backup)
        self.assertEqual(self.everything(), before)

    def test_a_damaged_backup_changes_nothing(self):
        backup, before = saves.back_up(self.game), self.everything()
        data = bytearray(backup.path.read_bytes())
        at = data.index(b"saves/achievements/4156081C.toml") + len("saves/achievements/4156081C.toml")
        data[at] ^= 0xFF
        backup.path.write_bytes(data)
        with self.assertRaises((zipfile.BadZipFile, OSError, zipfile.zlib.error)):
            saves.restore(self.game, backup)
        self.assertEqual(self.everything(), before)

    def test_automatic_backups_only_when_something_changed(self):
        self.assertTrue(saves.keep(self.game))
        self.assertIsNone(saves.keep(self.game))
        mine = saves.back_up(self.game)
        for number in range(saves.KEEP + 4):
            self.save("SLOT1", "Chapter", str(number).encode())
            self.assertTrue(saves.keep(self.game))
        kept = saves.backups(self.game)
        self.assertEqual(sum(b.automatic for b in kept), saves.KEEP)
        self.assertIn(mine.path, [b.path for b in kept])

    def test_a_deleted_save_stays_in_a_backup(self):
        before = self.everything()
        saves.delete(self.game, saves.current(self.game)[0])
        self.assertEqual([s.name for s in saves.current(self.game)], ["Player profile", "Achievements"])
        self.assertIn("0000000000000000/4156081C/00000002/map/maps.ff", self.everything())
        saves.restore(self.game, saves.backups(self.game)[0])
        self.assertEqual(self.everything(), before)

    def test_backup_files_can_be_shared_but_not_mixed_up(self):
        out = self.dir / "copy.zip"
        backup = saves.back_up(self.game)
        saves.export(backup, out)
        self.assertEqual(saves.add_backup(self.game, out).path, backup.path)        # it is there already
        saves.remove_backup(backup)
        added = saves.add_backup(self.game, out)
        self.assertEqual((added.why, added.made), ("imported", backup.made))
        before = self.everything()
        saves.restore(self.game, added)
        self.assertEqual(self.everything(), before)
        self.game.source.title_id = "11111111"
        for action in (lambda: saves.add_backup(self.game, out), lambda: saves.restore(self.game, added)):
            with self.assertRaisesRegex(gamefiles.GameFileError, "another game"):
                action()

    def test_a_backup_cannot_write_outside_the_saves(self):
        for name in ("saves/../../evil.txt", "saves//etc/x", "saves/a\\..\\b", "saves/C:/x"):
            path = self.dir / "evil.zip"
            with zipfile.ZipFile(path, "w") as z:
                z.writestr(saves.ABOUT, json.dumps({"title_id": "4156081C"}))
                z.writestr(name, "x")
            with self.assertRaises(gamefiles.GameFileError):
                saves.add_backup(self.game, path)

    def test_saves_from_xenia(self):
        there = self.dir / "content"
        self.save("SLOT1", "Chapter 7", b"seven", there)
        self.save("OTHER", "Other game", b"x", there, "11111111")
        self.put("4156081C/profile/User/63E83FFF", b"far", there)
        found = saves.look(self.dir / "content")
        self.assertEqual({f.title_id for f in found}, {"4156081C", "11111111"})
        saves.bring(self.game, [f for f in found if f.title_id == "4156081C"], TOOLS)
        now = self.everything()
        self.assertEqual(now[f"{self.PLAYER}/4156081C/00000001/SLOT1/data.bin"], b"seven")
        self.assertEqual(now["4156081C/profile/User/63E83FFF"], b"far")
        self.assertIn("achievements/4156081C.toml", now)
        self.assertEqual(saves.current(self.game)[0].name, "Chapter 7")

    @unittest.skipUnless(TOOLS.rexglue.exists(), "the SDK is not installed")
    def test_a_save_from_a_console(self):
        path = self.dir / "usb" / "SLOT5"
        path.parent.mkdir()
        path.write_bytes(maker.package([("data.bin", b"five" * 5000)], 1, 0x4156081C, "Chapter 5", magic=b"CON "))
        self.assertTrue(saves.is_save(path))
        saves.bring(self.game, saves.look(path.parent), TOOLS)
        self.assertEqual(self.everything()[f"{self.PLAYER}/4156081C/00000001/SLOT5/data.bin"], b"five" * 5000)
        self.assertIn("Chapter 5", [s.name for s in saves.current(self.game)])


class Preload(Base):
    MAIN = """
struct FakeClock { using time_point = std::chrono::steady_clock::time_point; static time_point t; static time_point now() { return t; } };
FakeClock::time_point FakeClock::t{std::chrono::hours(1)};
"""
    RUN = """
#include <cstdio>
bool LauncherUnprotect(uint32_t, uint32_t) { return true; }
void LauncherNote(const std::string&) {}
int main(int, char** v) {                      // argument: seconds a level takes to load. 0 when the commands do nothing
  const double load = std::atof(v[1]); double at = 0, sent = -1; std::string log;
  for (; at < 3000; at += 0.05) {
    FakeClock::t += std::chrono::milliseconds(50);
    const bool playing = sent >= 0 && load > 0 && at - sent > load;
    if (const char* text = LauncherTourStep(playing)) { std::printf("%d %s\\n", int(at), text); sent = at; }
  }
}
"""

    @unittest.skipUnless(READY, "no compiler")
    def test_the_levels_are_visited_one_by_one(self):
        code = cheats.source((), None, {}, (), (("One", "map one"), ("Two", "map two"), ("Three", "map three")))
        start = code.index("namespace {")
        code = code[:start].replace('#include "launcher_cheats.h"', cheats.HEADER.replace("#pragma once", "")) + self.MAIN \
            + code[start:].replace("std::chrono::steady_clock", "FakeClock") + self.RUN
        (self.dir / "tour.cpp").write_text(code)
        subprocess.run([TOOLS.clang(), "-std=c++23", "-o", str(self.dir / "tour"), str(self.dir / "tour.cpp")], check=True, env=TOOLS.env())
        note = self.dir / "preload ü.txt"

        def run(load):
            result = subprocess.run([str(self.dir / "tour"), str(load)], env={**os.environ, "XENO360_PRELOAD": str(note)}, capture_output=True, text=True)
            return result.stdout.splitlines(), note.read_text("utf-8").splitlines()
        self.assertEqual(run(10), (["15 map one", "35 map two", "54 map three"], ["4", "3", "3", "done"]))
        self.assertEqual(run(500)[1][2:], ["0", "failed"])
        self.assertEqual(run(0)[0], ["15 map one", "125 map two"])
        result = subprocess.run([str(self.dir / "tour"), "10"], env={k: v for k, v in os.environ.items() if k != "XENO360_PRELOAD"}, capture_output=True)
        self.assertEqual(result.stdout, b"")   # someone who plays never gets sent anywhere

    def test_the_run_keeps_away_from_the_saves(self):
        from launcher import syndicate
        iso = self.dir / "Syndicate.iso"
        digest = next(d for d, k in known_games.KNOWN.items() if k.own)
        iso.write_bytes(maker.gdfx([("default.xex", maker.xex(0x45410923, digest=bytes.fromhex(digest)))]))
        game = Library(self.dir / "home").add(iso)
        self.assertEqual(cheats.stops(game), syndicate.STOPS)
        self.assertIn(f"--app.user_root={game.folder / 'saves'}", game.play_command())
        self.assertNotIn(f"--app.user_root={game.folder / 'saves'}", game.tour_command())
        self.assertIn("--log.categories.gpu=critical", game.play_command())
        self.assertNotIn("--hid.mnk_mode=true", game.tour_command())           # it has a list of levels, so nothing presses its buttons
        (game.folder / "preload").mkdir()
        game.tour_note.write_text("2\n22\n1\nTraining 2\n")
        self.assertEqual(game.tour_state(), (2, 22, 1, "Training 2"))
        game.end_tour()
        self.assertIsNone(game.tour_state())
        self.assertFalse((game.folder / "preload").exists())

    def test_a_game_without_a_list_of_levels_gets_its_buttons_pressed(self):
        iso = self.dir / "Other.iso"
        iso.write_bytes(maker.gdfx([("default.xex", maker.xex(0x41560817))]))
        game = Library(self.dir / "home").add(iso)
        self.assertEqual(cheats.stops(game), ())
        command = game.tour_command()
        for wanted in ("--hid.mnk_mode=true", "--hid.keybind_a=A", "--hid.keybind_start=S", "--hid.keybind_back=", "--ui.fullscreen=false",
                       f"--app.user_root={game.folder / 'preload'}"):
            self.assertIn(wanted, command)
        self.assertEqual(len([c for c in command if c.startswith("--hid.mnk_mode")]), 1)
        self.assertNotIn("XENO360_PRELOAD", game.play_env())
        self.assertEqual(game.tour_env()["XENO360_PRELOAD"], str(game.tour_note))
        code = ingame.source("Other", set())
        self.assertNotRegex(code, r"@[A-Z]+@")
        self.assertIn("press('S');", code)
        names = [name for name, *_ in ingame.KEYS]
        self.assertTrue(all(name in names for _, name, _ in ingame.AUTOPILOT))

    def test_when_a_preload_has_done_enough(self):
        from launcher.app import Preload
        run = Preload(100, False)
        start = run.began
        self.assertFalse(run.over(0, None, start + 200))
        self.assertFalse(run.over(50, None, start + 240))
        self.assertFalse(run.over(50, None, start + 380))
        self.assertTrue(run.over(50, None, start + 400))       # nothing new for two and a half minutes
        run = Preload(0, False)
        self.assertFalse(any(run.over(i, None, run.began + i) for i in range(600)))
        self.assertTrue(run.over(601, None, run.began + 601))
        run = Preload(0, True)
        self.assertFalse(run.over(5, (3, 22, 2, "Three"), run.began + 900))
        self.assertTrue(run.over(5, (23, 22, 22, "done"), run.began + 901))

    def test_the_launcher_remembers_each_choice(self):
        update.choose(self.dir / "Data", auto_preload=True)
        update.set_automatic(self.dir / "Data", False)
        self.assertEqual(update.choices(self.dir / "Data"), {"auto_preload": True, "auto_update": False})


class Pacing(Base):
    SIMULATION = """#include <cstdio>
#include <cstdlib>
%s
// Shows frames that take `need` ms on a 165 Hz screen, one at each refresh, and prints the rate it settles on.
int main(int, char** v) {
  Governor g; g.Configure(165, std::atoi(v[1]), std::atof(v[2]));
  const double need = std::atof(v[3]) / 1000; double t = 0, beat = 0; int late = 0, frames = 0;
  while (t < 60) {
    const double p = 1 / g.Rate(); double shown = std::max(t + need, beat + p);
    if (!std::atoi(v[1])) shown = std::ceil(shown * 165 - 1e-6) / 165;
    beat = shown; if (t > 5) { late += shown - t > p * 1.3; ++frames; }
    g.Frame(shown - t); t = shown;
  }
  std::printf("%%.1f %%d", g.Rate(), late * 100 / frames);
}
"""

    @unittest.skipUnless(TOOLS.clang(), "Clang is not installed")
    def test_settles_on_a_rate_the_pc_can_hold(self):
        source, program = self.dir / "g.cpp", self.dir / "g.exe"
        source.write_text(self.SIMULATION % pacing.GOVERNOR)
        subprocess.run([TOOLS.clang(), "-std=c++23", "-O2", source, "-o", program], check=True, env=TOOLS.env())
        for adaptive, cap, need, rate in ((0, 0, 4, 165.0), (0, 0, 7, 82.5), (0, 0, 14, 55.0), (1, 0, 4, 157.4), (1, 0, 9.5, 100.0),
                                          (0, 60, 4, 55.0), (1, 60, 4, 60.0)):
            out = subprocess.run([program, str(adaptive), str(cap), str(need)], capture_output=True, text=True, check=True).stdout.split()
            self.assertEqual(float(out[0]), rate, (adaptive, cap, need))
            self.assertLessEqual(int(out[1]), 5)


class Shaders(Base):
    def test_cache_survives_removing_the_game(self):
        (self.dir / "default.xex").write_bytes(maker.xex(0x4156081C))
        library = Library(self.dir / "home")
        game = library.add(self.dir)
        old = game.folder / "saves/cache/shaders/shareable"
        old.mkdir(parents=True)
        one = struct.pack("<QI", 1, 0x80000002) + bytes(8)
        (old / "4156081C.xsh").write_bytes(b"XESH\0\0\0\0" + one * 3 + one[:15])        # the last one was cut off
        self.assertEqual(shaders.count(game), 3)
        shaders.adopt(game)
        library.remove(game)
        game = library.add(self.dir)
        self.assertEqual(shaders.count(game), 3)
        self.assertIn(f"--app.cache_root={shaders.place(game)}", game.play_command())
        shaders.clear(game)
        self.assertEqual(shaders.count(game), 0)

    def test_moved_game_files(self):
        first, second = self.dir / "a.iso", self.dir / "b.iso"
        for path in (first, second):
            path.write_bytes(maker.gdfx([("default.xex", maker.xex(0x4156081C, digest=b"y" * 20))]))
        game = Library(self.dir / "home").add(first)
        game.relocate(second)
        self.assertEqual(Library(self.dir / "home").games[0].source.root, second)
        first.write_bytes(maker.gdfx([("default.xex", maker.xex(0x4156081C, digest=b"z" * 20))]))
        with self.assertRaisesRegex(gamefiles.GameFileError, "different"):
            game.relocate(first)


class Repairs(Base):
    @staticmethod
    def function(address, lines, tail=""):
        return f"DEFINE_REX_FUNC(sub_{address}) {{\n" + "".join(f"\t// {x}\n" for x in lines) + tail + "}\n\n"

    def test_scan(self):
        text = (self.function("82000000", ["mfcr r4", "stfd f14,0(r3)", "stfd f31,136(r3)", "blr "])
                + self.function("82000100", ["mflr r0", "lfd f14,0(r7)", "lfd f31,136(r7)", "bctr "]))
        (self.dir / "x_recomp.0.cpp").write_text(text)
        self.assertEqual(repairs.scan(self.dir), {"setjmp": "82000000", "longjmp": "82000100"})
        (self.dir / "x_recomp.1.cpp").write_text(text.replace("82000100", "82000200"))         # two of them are a guess
        self.assertEqual(repairs.scan(self.dir), {})

    def mended(self, functions, extra=()):
        """The code after the repair, for functions given as (address, lines)."""
        place = self.dir / "project" / "generated" / "default"
        place.mkdir(parents=True, exist_ok=True)
        path = place / "x_recomp.0.cpp"
        path.write_text('#include "x_funcs.0.h"\n\n' + "".join(f"DEFINE_REX_FUNC(sub_{a}) {{\n\tREX_FUNC_PROLOGUE();\n{body}}}\n\n" for a, body in functions))
        (place / "x_register.cpp").write_text("\nvoid x() {\n" + "".join(f"  registrar->SetFunction(0x{a}, sub_{a});\n" for a, _ in functions) + "}\n")
        report = mend.mend(place, extra)
        return path, report

    def test_a_plain_switch_is_left_alone(self):
        # Gears of War: Judgment. An unrelated lis r11 above made this look like the address of a table.
        body = ("\t// lis r11,-32242\n\t// blr \n\treturn;\nloc_82000008:\n\t// addi r11,r11,-347\n\t// cmplwi cr6,r11,44\n"
                "\t// bgt cr6,0x82000024\n\t// lis r12,-32186\n\t// rlwinm r0,r11,2,0,29\n\t// addi r12,r12,-25496\n\t// lwzx r0,r12,r0\n"
                "\t// mtctr r0\n\t// bctr \n\tswitch (ctx.r11.u32) {\n\tcase 0:\n\t\tgoto loc_82000008;\n"
                "\tdefault:\n\t\t__builtin_trap(); // Switch case out of range\n\t}\n")
        path, report = self.mended([("82000000", body)])
        self.assertFalse(report)
        self.assertIn("switch (ctx.r11.u32)", path.read_text())
        self.assertFalse((self.dir / "project" / "original").exists())

    def test_unclear_jumps_go_by_address(self):
        null = "\t\t__builtin_trap(); // ERROR - detected jump to null value\n"
        body = ("\t// addi r9,r11,12288\n\t// lwzx r8,r10,r9\n\t// mtctr r8\n\t// bctr \n\tswitch (ctx.r9.u32) {\n"
                f"\tcase 0:\n\t\tgoto loc_82000010;\n\tcase 1:\n{null}\tcase 2:\n\t\tREX_MUSTTAIL return sub_82000100(ctx, base);\n"
                "\tcase 3:\n\t\tgoto loc_82000010;\n"
                "\tdefault:\n\t\t__builtin_trap(); // Switch case out of range\n\t}\nloc_82000010:\n\t// blr \n\treturn;\n")
        path, report = self.mended([("82000000", body), ("82000100", "\t// blr \n\treturn;\n")])
        text = path.read_text()
        self.assertEqual((report.switches, report.missing), (1, []))
        self.assertIn("switch (ctx.ctr.u32) {\n\tcase 0x82000010:\n\t\tgoto loc_82000010;\n\tcase 0x82000100:\n\t\tREX_MUSTTAIL", text)
        self.assertEqual(text.count("case "), 2)
        self.assertNotIn("__builtin_trap", text)

    def test_branches_into_other_functions(self):
        first = ("\t// bdnz 0x82000104\n\tif (ctx.ctr.u32 != 0) { /* branch to 0x82000104 outside function */ return; }\n"
                 "\t// bdz 0x82000100\n\tif (ctx.ctr.u32 == 0) goto loc_82000100;\n"
                 "\t// beq cr6,0x82000104\n\tif (ctx.cr6.eq) REXCPU_FATAL(\"Unresolved branch from 0x82000008 to 0x82000104\");\n"
                 "\t// b 0x82000400\n\tREXCPU_FATAL(\"Unresolved call from 0x8200000C to 0x82000400\");\n\treturn;\n")
        second = "\t// li r3,1\n\tctx.r3.s64 = 1;\n\t// blr \n\treturn;\n"
        path, report = self.mended([("82000000", first), ("82000100", second)], extra=[0x82000004])
        text = path.read_text()
        self.assertEqual((report.branches, report.entries, report.missing), (4, [0x82000004, 0x82000104], [0x82000400]))
        self.assertIn("if (ctx.ctr.u32 != 0) {\n\t\tlauncher_at_82000104(ctx, base);\n\t\treturn;\n\t}", text)
        self.assertIn("if (ctx.ctr.u32 == 0) {\n\t\tsub_82000100(ctx, base);\n\t\treturn;\n\t}", text)
        self.assertIn("\tREX_CALL_INDIRECT_FUNC(0x82000400u);\n\treturn;", text)
        self.assertIn("\nloc_82000104:\n\t// blr", text)
        self.assertNotIn("REXCPU_FATAL", text)
        self.assertIn("SetFunction(0x82000004, launcher_at_82000004);", (path.parent / "x_register.cpp").read_text())
        # Again, once as it is and once after the SDK wrote its own version. Neither may cause a new compile.
        before, original = path.stat().st_mtime_ns, (self.dir / "project/original/default/x_recomp.0.cpp").read_text()
        mend.mend(path.parent, [0x82000004])
        self.assertEqual((path.read_text(), path.stat().st_mtime_ns), (text, before))
        path.write_text(original)
        mend.mend(path.parent, [0x82000004])
        self.assertEqual((path.read_text(), path.stat().st_mtime_ns), (text, before))
        self.assertEqual([len(lines) for _, lines in engine.functions(path.parent)], [4, 2])       # the copies are not searched

    def test_missing_console_functions(self):
        lines = ["lld-link: error: undefined symbol: __imp__XamNew", ">>> referenced by x.obj", "ld.lld: error: undefined symbol: __imp__XamNew",
                 "a.obj : error LNK2019: unresolved external symbol sub_82001000 referenced in function f", "undefined symbol: std::foo"]
        self.assertEqual(missing.names(lines), ["__imp__XamNew", "sub_82001000"])
        self.assertIn("REX_EXTERN(__imp__XamNew) {", missing.source(["__imp__XamNew"]))

    def test_a_moved_function_is_found_again(self):
        def body(shift):
            return ["mflr r12", f"bl 0x{0x8244B03C + shift:x}", "stwu r1,-112(r1)", f"lis r11,{-32180 + shift // 65536}",
                    f"addi r29,r11,{-9712 + shift % 4096}", "lwz r3,44(r31)", "blr "]
        print_ = engine.fingerprint(body(0))
        (self.dir / "x_recomp.0.cpp").write_text(self.function("82500100", body(0x31234)) + self.function("82500200", ["blr "]))
        self.assertEqual(engine.scan(self.dir, {"82396FB0": print_})["shapes"], {"82396FB0": "82500100"})
        (self.dir / "x_recomp.1.cpp").write_text(self.function("82600100", body(0x100)))       # two hits are a guess
        self.assertEqual(engine.scan(self.dir, {"82396FB0": print_})["shapes"], {})


class Tools(Base):
    def test_visual_studio_environment(self):
        env = toolchain.parse_env("noise=1\r\n===ENV=== \r\nPath=C:\\vs;C:\\w\r\nLIB=C:\\l=x\r\n")
        self.assertEqual(env, {"PATH": "C:\\vs;C:\\w", "LIB": "C:\\l=x"})

    def test_zip_cannot_escape(self):
        archive = self.dir / "a.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("../evil", "x")
        with self.assertRaises(RuntimeError):
            toolchain.safe_unzip(archive, self.dir / "out")

    def test_slug(self):
        for name, expected in (("Night Harbor: II!", "night_harbor_ii"), ("007 日本", "g_007"), ("日本", "game")):
            self.assertEqual(slug(name), expected)


class Portable(Base):
    def old_place(self):
        """What the version in AppData left: a finished game, shaders and the launcher itself."""
        old = self.dir / "AppData" / "Recomp"
        disc = self.dir / "discs" / "game.iso"
        disc.parent.mkdir()
        disc.write_bytes(maker.gdfx([("default.xex", maker.xex(0x4156081C))]))
        game = Library(old).add(disc)
        (game.folder / "saves").mkdir()
        (game.folder / "saves" / "save0").write_bytes(b"progress")
        for inside in ("shader-cache/4156081C/shaders/a.xsh", "app/1.0.0/run.py", "sdk/x", "tools/y", "mine.txt"):
            (old / inside).parent.mkdir(parents=True, exist_ok=True)
            (old / inside).write_text("x")
        return old, game

    def test_everything_moves_together(self):
        old, game = self.old_place()
        home = self.dir / "Games" / "Xeno360 Data"
        self.assertEqual(len(move.leftovers(home, old)), 5)
        self.assertEqual(move.move(home, old), [])
        moved = Library(home).games[0]
        self.assertEqual((moved.id, moved.source), (game.id, game.source))
        self.assertEqual((moved.folder / "saves/save0").read_bytes(), b"progress")
        self.assertTrue((home / "shader-cache/4156081C/shaders/a.xsh").exists())
        self.assertEqual([p.name for p in old.iterdir()], ["mine.txt"])          # not the launcher's, so it stays
        self.assertEqual(move.leftovers(home, old), [])

    def test_another_drive_and_a_name_that_is_taken(self):
        old, game = self.old_place()
        home = self.dir / "Xeno360 Data"
        taken = home / "shader-cache" / "4156081C"
        taken.mkdir(parents=True)
        def other_drive(source, target, rename=os.rename):
            if str(old) in str(source):
                raise OSError(18, "another drive")
            rename(source, target)
        with mock.patch("os.rename", other_drive):
            problems = move.move(home, old)
        self.assertEqual(len(problems), 1)
        self.assertIn("4156081C stayed", problems[0])
        self.assertTrue((old / "shader-cache/4156081C/shaders/a.xsh").exists())
        self.assertEqual((Library(home).games[0].folder / "saves/save0").read_bytes(), b"progress")
        self.assertFalse((old / "games").exists())

    def test_a_failed_copy_loses_nothing(self):
        old, game = self.old_place()
        with mock.patch("os.rename", side_effect=OSError(18, "another drive")), \
                mock.patch("launcher.move._size", side_effect=lambda p: 1 if p.name.endswith(".moving") else 2):
            problems = move.move(self.dir / "Xeno360 Data", old)
        self.assertTrue(problems)
        self.assertEqual((game.folder / "saves/save0").read_bytes(), b"progress")
        self.assertEqual(list((self.dir / "Xeno360 Data/games").iterdir()), [])

    def test_nothing_is_called_old_inside_the_new_place(self):
        old, _ = self.old_place()
        self.assertEqual(move.leftovers(old, old), [])
        self.assertEqual(move.leftovers(old / "Xeno360 Data", old), [])

    def test_disc_image_beside_the_launcher_moves_along(self):
        first = self.dir / "first"
        (first / "discs").mkdir(parents=True)
        (first / "discs/game.iso").write_bytes(maker.gdfx([("default.xex", maker.xex())]))
        Library(first / "Xeno360 Data").add(first / "discs/game.iso")
        second = self.dir / "second"
        first.rename(second)
        self.assertEqual(Library(second / "Xeno360 Data").games[0].source.root, second / "discs/game.iso")

    def test_build_folder_from_another_place(self):
        (self.dir / "default.xex").write_bytes(maker.xex())
        game = Library(self.dir / "home").add(self.dir)
        build = game.program.parent.parent
        (build / "CMakeFiles").mkdir(parents=True)
        game.program.parent.mkdir()
        game.program.write_text("the finished game")
        cache = build / "CMakeCache.txt"
        for project, kept in ((game.project, True), ("/somewhere/else", False)):
            cache.write_text(f"CMAKE_HOME_DIRECTORY:INTERNAL={project}\nCMAKE_CXX_COMPILER:UNINITIALIZED=/usr/bin/clang++\n")
            game.forget_old_build(Path("/usr/bin/clang++"))
            self.assertEqual((cache.exists(), (build / "CMakeFiles").exists()), (kept, kept))
        self.assertTrue(game.program.exists())

    def test_finds_its_data_beside_the_exe(self):
        app = self.dir / "Xeno360 Data" / "app" / "1.0"
        with mock.patch("launcher.project.__file__", str(app / "launcher" / "project.py")):
            self.assertIsNone(portable_home())
            app.mkdir(parents=True)
            (app / "portable").write_text("")
            self.assertEqual(portable_home(), self.dir / "Xeno360 Data")


class SetupPage(Base):
    def test_installer_progress_and_failure(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from launcher import app
        script = self.dir / "fake.py"
        script.write_text("import sys\nprint('Checking')\nprint('@@step 1 of 2: Clang')\nprint('@@step 2 of 2: CMake')\n"
                          "if len(sys.argv) > 1: print('@@failed CMake'); sys.exit(1)\n")
        qt = app.make_app()
        window = app.Window(Library(self.dir), toolchain.Toolchain(self.dir))
        self.assertEqual(window.run_windows_installer([sys.executable, str(script)], self.dir), "")
        self.assertIn("Not finished: CMake", window.run_windows_installer([sys.executable, str(script), "x"], self.dir))
        self.assertIn("@@step 2 of 2", (self.dir / "setup.log").read_text())
        window.close()
        qt.processEvents()


class Update(Base):
    """Against a small server on this PC, in place of GitHub."""
    def setUp(self):
        super().setUp()
        import http.server
        self.new = b"MZ" + os.urandom(700_000)
        self.answer = {"tag_name": "v99.10.0", "assets": [
            {"name": update.FILE, "size": len(self.new), "digest": "sha256:" + hashlib.sha256(self.new).hexdigest()}]}
        test = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps(test.answer).encode() if self.path == "/latest" else test.new
                self.send_response(200 if test.answer else 404)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        root = f"http://127.0.0.1:{server.server_port}/"
        self.answer["assets"][0]["browser_download_url"] = root + "get/v99.10.0/" + update.FILE
        self.exe = self.dir / "Xeno360.exe"
        self.exe.write_bytes(b"old")
        for change in (mock.patch.object(update, "LATEST", root + "latest"), mock.patch.object(update, "DOWNLOADS", root + "get/"),
                       mock.patch.dict(os.environ, {update.EXE: str(self.exe)})):
            change.start()
            self.addCleanup(change.stop)

    def window(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from launcher import app
        self.qt = app.make_app()
        window = app.Window(Library(self.dir / "Data"), Toolchain(self.dir / "Data"))
        self.addCleanup(window.close)
        return window

    def wait(self, window, state):
        end = time.time() + 20
        while window.update_state != state and time.time() < end:
            self.qt.processEvents()
            time.sleep(0.01)
        self.assertEqual(window.update_state, state, window.update_note.text())

    def test_versions(self):
        release = update.Release("1.10.0", "", 1, "")
        self.assertTrue(update.newer(release, "1.9.2"))
        for same_or_later in ("1.10.0", "1.10", "1.10.1", "2.0"):
            self.assertFalse(update.newer(release, same_or_later))
        self.assertFalse(update.newer(update.Release("nightly", "", 1, ""), "1.0"))
        self.assertFalse(update.newer(None))

    def test_only_a_checked_file_of_this_project(self):
        self.assertEqual(update.latest().version, "99.10.0")
        asset = self.answer["assets"][0]
        for key, value in (("browser_download_url", "https://example.com/Xeno360.exe"), ("digest", None), ("name", "Other.exe")):
            with mock.patch.dict(asset, {key: value}):
                self.assertIsNone(update.latest())
        with mock.patch.dict(self.answer, prerelease=True):
            self.assertIsNone(update.latest())
        with mock.patch.dict(self.answer, clear=True):                 # nothing released yet
            self.assertIsNone(update.latest())

    def test_updates_by_itself(self):
        window = self.window()
        window.check_update()
        self.wait(window, "ready")
        self.assertEqual(self.exe.read_bytes(), self.new)
        self.assertFalse((self.dir / "Data" / "update").exists())
        self.assertFalse(window.banner.isHidden())
        window.building = "some_game"                                  # never cut a recompile off
        with mock.patch("launcher.app.subprocess.Popen") as opened:
            window.update_action()
            opened.assert_not_called()
            window.building = ""
            window.update_action()
            opened.assert_called_once()

    def test_asks_when_switched_off(self):
        update.set_automatic(self.dir / "Data", False)
        window = self.window()
        window.check_update()
        self.wait(window, "available")
        self.assertEqual(self.exe.read_bytes(), b"old")
        window.update_action()
        self.wait(window, "ready")
        self.assertEqual(self.exe.read_bytes(), self.new)

    def test_damaged_download_changes_nothing(self):
        self.new = self.new[:-1] + b"?"
        self.answer["assets"][0]["digest"] = "sha256:" + "0" * 64
        window = self.window()
        window.check_update()
        self.wait(window, "failed")
        self.assertEqual(self.exe.read_bytes(), b"old")
        self.assertEqual(list((self.dir / "Data" / "update").iterdir()), [])

    def test_nothing_newer_and_no_network(self):
        window = self.window()
        self.answer["tag_name"] = "v" + VERSION
        window.check_update()
        self.wait(window, "current")
        with mock.patch.object(update, "LATEST", "http://127.0.0.1:9/"):
            window.check_update()
            self.wait(window, "failed")
        self.assertTrue(window.banner.isHidden())


HEADER = ("#define REX_IMAGE_BASE 0x82000000ull\n#define REX_IMAGE_SIZE 0x10000ull\n"
          "#define REX_CODE_BASE 0x82001000ull\n#define REX_CODE_SIZE 0x1000ull\n")
CODE = [("82001000", ["li r3,1", "beq cr6,0x8200100c", "bl 0x82001100", "rlwinm r5,r6,2,0,29", "blr"]), ("82001100", ["lfs f0,8(r3)", "blr"])]


def patch_file(*entries) -> str:
    """entries: (name, [(kind, address, value)])"""
    out = ['title_id = "54455354"', 'media_id = "1234ABCD"']
    for name, writes in entries:
        out += ["[[patch]]", f'name = "{name}"', 'author = "someone"']
        for kind, address, value in writes:
            out += [f"[[patch.{kind}]]", f"address = 0x{address:08X}", f"value = {value}"]
    return "\n".join(out) + "\n"


class Patches(Base):
    def resolve(self, *entries, taken=frozenset()):
        found = community.parse(patch_file(*entries))
        return found, community.resolve(found, CODE, HEADER, taken)

    def test_instructions_survive_the_round_trip(self):
        for text in ("li r3,-5", "lis r11,-32253", "addi r5,r6,-16", "ori r5,r6,4660", "cmpwi cr6,r11,-1", "cmplwi r4,7", "lwz r5,-8(r6)",
                     "stfs f13,40(r31)", "beq cr6,0x82001020", "bne 0x82000ff0", "bl 0x82001100", "nop", "blr"):
            word = ppc.assemble(text, 0x82001000)
            self.assertIsNotNone(word, text)
            self.assertIsNotNone(ppc.translate(word, 0x82001000), text)
        self.assertEqual(ppc.translate(0x38600005, 0).code, "ctx.r3.s64 = 5;")
        self.assertEqual(ppc.translate(0x419A0010, 0x82001000), ppc.Step("ctx.cr6.eq", "test", 0x82001010))
        for unknown in (0x7C0802A6, 0x4E800421, 0x44000002, 0x54C5003F, 0x42000010, 0x00000000):      # mflr, bctrl, sc, clrrwi., bdnz, data
            self.assertIsNone(ppc.translate(unknown, 0x82001000), hex(unknown))

    def test_what_fits_is_converted(self):
        found, sites = self.resolve(
            ("Infinite Ammo", [("be32", 0x82001008, "0x60000000"), ("be8", 0x82004000, 7)]),
            ("Lives", [("be16", 0x82001002, 99)]), ("Skip", [("be16", 0x82001004, "0x4800")]), ("Early out", [("be32", 0x82001100, "0x4E800020")]))
        self.assertEqual(sites.left_out, {})
        self.assertEqual({a: users[0][1] for a, users in sites.hooks.items()}, {
            0x82001008: ppc.Step(""), 0x82001000: ppc.Step("ctx.r3.s64 = 99;"), 0x82001004: ppc.Step("", "jump", 0x8200100C),
            0x82001100: ppc.Step("", "return")})
        self.assertEqual(sites.data, [("x_infinite_ammo", 0x82004000, b"\x07")])
        self.assertTrue(found[0].cheat)
        self.assertIn("jump_address_on_true = 0x8200100C", community.manifest(sites))

    def test_what_does_not_fit_is_left_out_whole(self):
        _, sites = self.resolve(
            ("Cave", [("be32", 0x82004000, 1), ("be32", 0x82001000, "0x48000F00")]), ("Own code", [("be32", 0x82001800, "0x60000000")]),
            ("Outside", [("be32", 0x90000000, 1)]), ("Part of a rotate", [("be8", 0x8200100F, 1)]), ("New test", [("be32", 0x82001000, "0x419A0008")]),
            ("Odd", [("be32", 0x82001000, "0x7C0802A6")]), ("Fine", [("be32", 0x82001000, "0x60000000")]))
        self.assertEqual(len(sites.left_out), 6)
        self.assertEqual((list(sites.hooks), sites.data), ([0x82001000], []))
        self.assertIn("x_fine", self.resolve(("Fine", [("be32", 0x82001000, "0x60000000")]), taken={0x82001000})[1].left_out)

    def test_file_is_only_for_the_exact_disc(self):
        game = Library(self.dir / "home").add(self.folder(media=0x1234ABCD))
        with mock.patch.object(community, "_index", lambda: {"54455354/1234ABCD": "Some Game.patch.toml"}):
            text = patch_file(("60 FPS", [("be32", 0x82001000, "0x60000000")]))
            asked = []

            def answer(url, limit=0, body=text, names=()):
                asked.append(url)
                return (json.dumps({"tree": [{"path": n} for n in names]}) if url == community.LISTING else body).encode()
            with mock.patch("launcher.net.read", answer):
                community.fetch(game)
            self.assertEqual([s.group for s in cheats.switches(game)], ["Community patches"])
            with mock.patch("launcher.net.read", lambda url, limit=0: answer(url, body=text.replace("54455354", "11111111"))):
                self.assertRaisesRegex(LookupError, "nothing for this disc", community.fetch, game)
            # A title update moves the addresses, so its own file is needed. The list on the internet can have new ones.
            game.patched.mkdir()
            (game.patched / "default.xexp").write_bytes(maker.xexp((game.source.root / "default.xex").read_bytes(), 0x308))
            game.update = {"id": "x", "name": "TU3"}
            self.assertEqual((community.patches(game), community.file_for(game)), ([], ""))
            names = ["54455354 - Some Game.patch.toml", "54455354 - Some Game MP (TU3).patch.toml", "54455354 - Some Game (TU3).patch.toml",
                     "11111111 - Other (TU3).patch.toml"]
            asked.clear()
            with mock.patch("launcher.net.read", lambda url, limit=0: answer(url, names=names)):
                community.fetch(game)
            self.assertEqual([u.rpartition("/")[2] for u in asked[1:]], ["54455354%20-%20Some%20Game%20%28TU3%29.patch.toml"])
            self.assertEqual(len(community.patches(game)), 1)
        self.assertGreater(len(community._index()), 500)

    def test_a_file_of_the_player_has_to_fit(self):
        game = Library(self.dir / "home").add(self.folder(media=0x1234ABCD))
        path = self.dir / "mine.patch.toml"
        text = patch_file(("60 FPS", [("be32", 0x82001000, "0x60000000")]))
        for wrong, why in ((text.replace("1234ABCD", "00000001"), "another edition"), (text.replace("54455354", "11111111"), "another game"),
                           ("hello", "not a patch file"), ("a = 1", "not a patch file")):
            path.write_text(wrong)
            with self.assertRaisesRegex(ValueError, why):
                community.add(game, path)
        path.write_text(text)
        community.add(game, path)
        self.assertEqual(len(community.patches(game)), 1)
        other = path.rename(self.dir / "mine (TU2).patch.toml")
        with self.assertRaisesRegex(ValueError, "title update 2. This game has none"):
            community.add(game, other)

    def folder(self, **kind) -> Path:
        place = self.dir / "Some Game"
        place.mkdir()
        (place / "default.xex").write_bytes(maker.xex(**kind))
        return place

    def test_switches_are_kept_in_the_settings(self):
        game = Library(self.dir / "home").add(self.folder(title_id=0x4156081C, digest=bytes.fromhex("4344dd3ba37eab7a4f2156c036f7d3a57b460505")))
        self.assertGreater(len(cheats.in_house(game)), 30)             # shown before the first recompile too
        game.repairs = {"pacing": {}}
        self.assertEqual(cheats.in_house(game), ())                    # they need the place where the game shows its frames
        game.repairs = {"pacing": {"present": "82000000"}}
        self.assertEqual(game.switch_values()["fov"], 65)
        game.set_switch("god", 1)
        game.set_switch("speed", 0.5)
        self.assertEqual(game.settings.flat["launcher.cheats"], "god=1;speed=0.5")
        game.settings.set("volume", 0.5)                               # another setting keeps them
        self.assertEqual((game.switch_values()["god"], game.switch_values()["speed"]), (1, 0.5))
        game.clear_switches()
        self.assertEqual((game.switch_values()["god"], game.switch_values()["speed"]), (0, 1))
        self.assertEqual(cheats.read("a=1;b;=3;c=x;d=2"), {"a": 1, "d": 2})


class Updated(Base):
    """A title update moves everything the cheats and the PS5 controller need."""
    def code(self, entity=0x8293A280, value=16):
        high, low = (entity + 0x8000) >> 16, (entity + 0x8000 & 0xFFFF) - 0x8000
        address = 0x82000000
        for _ in range(300):
            yield f"{address:08X}", [f"lis r10,{high - 0x10000}", "li r9,888", f"addi r8,r10,{low}", "lis r11,-32085", "lwz r11,25260(r11)",
                                     f"lbz r10,{value}(r11)", "blr"]
            address += 0x20
        yield "820F1DE8", ["mr r11,r4", "mr r5,r3", "li r4,0", "mr r3,r11", "b 0x820efc08"]

    def found(self, code):
        places = engine.Engine()
        for address, lines in code:
            places.read(address, lines, engine.fingerprint(lines))
        return places

    def test_the_player_is_found_again(self):
        places = self.found(self.code())
        self.assertEqual((places.found()["entity"], places.found()["value"], places.events), (0x8293A280, 16, ["820EFC08"]))
        self.assertEqual(self.found([*self.code(), *self.code(0x82AAAAA0, 20)]).found(), {})          # two answers are none

    def test_the_shape_of_the_screen_is_found(self):
        lines = ["lis r10,-31563", "lwz r11,8(r30)", "addi r31,r10,25228", "stfs f0,32(r31)", "blr"]
        shape = engine.fingerprint(lines)
        with (mock.patch.dict(wide.WINDOWS, {shape: 32}), mock.patch.object(engine, "functions", lambda path: [("82415080", lines)])):
            found = engine.scan(self.dir, {})["wide"]
        self.assertEqual(found, {"function": "82415080", "record": 0x84B5628C, "shape": 32})
        source = wide.source(found)
        self.assertIn("REX_HOOK_RAW(sub_82415080)", source)
        self.assertIn(f"{0x84B5628C}u + 32u", source)
        self.assertNotIn("@", source)

    def test_cheats_and_controller_follow(self):
        place = self.dir / "w"
        place.mkdir()
        (place / "default.xex").write_bytes(maker.xex(0x4156081C, digest=bytes.fromhex(list(known_games.KNOWN)[1])))
        game = Library(self.dir / "home").add(place)
        self.assertEqual(game.cod, known_games.WAW_COD)
        game.set_update({"id": "x", "name": "TU7"})
        self.assertIsNone(game.cod)
        self.assertGreater(len(cheats.in_house(game)), 30)             # what to expect after the recompile
        game.repairs = {"pacing": {"present": "8237A730"}, "events": "820EFC08",
                        "cod": {"entity": 0x8293A280, "value": 16, "noclip": 0, "points": 8380, "commands": True}}
        self.assertEqual((game.cod.entity, game.cod.client, game.cod.points), (0x8293A280, 384, 8380))
        self.assertNotIn("noclip", {s.id for s in cheats.in_house(game)})
        self.assertIn("weapon", game.supports)
        source = pad.source(game.cod, "820EFC08")
        self.assertIn("REX_HOOK_RAW(sub_820EFC08)", source)
        self.assertIn(f"case 18: LauncherPadEvent({pad.ROLES.index('reload_empty')}, time)", source)
        self.assertNotIn("@", source)
        game.repairs["cod"] = {}
        self.assertEqual((cheats.in_house(game), "weapon" in game.supports), ((), False))


PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(200))


class Pictures(Base):
    def package(self, *args, picture=PNG) -> bytes:
        data = bytearray(maker.package(*args))
        struct.pack_into(">II", data, pictures.SIZES, 0, len(picture))
        data[pictures.GAME:pictures.GAME + len(picture)] = picture
        return bytes(data)

    def test_header_of_a_package(self):
        path = self.dir / "tu"
        path.write_bytes(self.package([("a", b"1")], 0xB0000, 0x54455354, "Update"))
        self.assertEqual(pictures.of_package(path), PNG)
        path.write_bytes(self.package([("a", b"1")], 0xB0000, 0x54455354, "Update", picture=b"no picture, but long enough to look like one" * 3))
        self.assertEqual(pictures.of_package(path), b"")

    @unittest.skipUnless(TOOLS.rexglue.exists(), "the SDK is not installed")
    def test_artwork_on_a_disc(self):
        jpg = b"\xff\xd8\xff" + bytes(5000)
        art = self.package([("nxebg.jpg", b"\xff\xd8\xff" + bytes(9000)), ("nxeslot.jpg", jpg), ("readme", b"x")], 1, 0x54455354, "Art")
        disc = self.dir / "Game.iso"
        disc.write_bytes(maker.gdfx([("default.xex", maker.xex()), ("nxeart", art)]))
        game = Library(self.dir / "home").add(disc)
        self.assertIsNone(game.cover())
        self.assertTrue(pictures.look(game, TOOLS))
        self.assertEqual((game.cover(), game.art.read_bytes()), (game.art, jpg))
        (game.folder / "cover.png").write_bytes(PNG)                  # the player's own choice comes first
        self.assertEqual(game.cover().name, "cover.png")

    def test_a_disc_without_artwork(self):
        disc = self.dir / "Game.iso"
        disc.write_bytes(maker.gdfx([("default.xex", maker.xex())]))
        game = Library(self.dir / "home").add(disc)
        self.assertFalse(pictures.look(game, TOOLS))
        game.picture.write_bytes(PNG)                                  # the game itself writes this one
        self.assertEqual((game.cover(), game.play_env()["XENO360_PICTURE"]), (game.picture, str(game.picture)))


class PcInput(Base):
    def test_keys_are_a_list_of_their_own(self):
        s = settings.SettingsFile(self.dir / "settings.toml")
        self.assertEqual((s.keys("launcher.key_reload"), s.keys("launcher.key_use"), s.keys("keybind_x")), (["R"], ["F"], ["R", "F"]))
        s.bind("launcher.key_melee", "F")
        again = settings.SettingsFile(s.path)
        self.assertEqual((again.keys("launcher.key_melee"), again.keys("launcher.key_use"), again.keys("keybind_x")), (["F"], [], ["R", "F"]))
        s.reset_keys(pc=True)
        self.assertEqual(settings.SettingsFile(s.path).keys("launcher.key_melee"), ["V", "MMB"])
        self.assertEqual(len({a.id for a in pcinput.ACTIONS}), len(pcinput.ACTIONS))
        used = [key for a in pcinput.ACTIONS for key in a.keys.split(",") if key]
        self.assertEqual(len(used), len(set(used)))                    # no key does two things

    def test_settings_follow_the_game(self):
        with_pc, without = {"pc", "pacing", "aim", "wide"}, {"no pc", "aim", "no pacing", "no wide"}
        def shown(supports): return {o.id for o in settings.OPTIONS if o.fits(supports)}
        self.assertLessEqual({"pc_input", "pc_sensitivity", "mouse_invert"}, shown(with_pc))
        self.assertFalse({"mnk", "mouse", "mouse_mode"} & shown(with_pc))
        self.assertLessEqual({"mnk", "mouse", "mouse_mode"}, shown(without))
        self.assertFalse({"pc_input", "pc_sensitivity"} & shown(without))
        self.assertIn('"launcher.key_lean_left"', ingame.source("x", with_pc))
        self.assertNotIn('"hid.keybind_x"', ingame.source("x", with_pc))
        self.assertIn('"hid.keybind_x"', ingame.source("x", without))

    def test_both_forms_are_complete(self):
        first = {n: f"8200{i:04X}" for i, n in enumerate((*pcinput.SHAPES, "menus", "clock"))}
        later = {n: f"8200{i:04X}" for i, n in enumerate(pcinput.LATER)}
        numbers = {"players": 0x84000000, "index": 20, "dx": 1, "dy": 3}
        for found in ({"form": 1, **first, **numbers}, {"form": 2, **later, **numbers, "menus": 0x83000000, "place": 0x82700000}):
            source = pcinput.source(found)
            self.assertNotRegex(source, "@[A-Z_]+@")
            self.assertIn('{"+leanleft", {"+leanleft"}}', source)
        self.assertEqual(pcinput.locate({"1 frame": [("82000000", ["blr"])]}), {})


class Compatibility(Base):
    def test_reports_are_counted_once_for_each_person(self):
        def issue(who, title):
            return {"title": title, "user": {"login": who}}
        good = "Compatibility: Some Game [54455354] "
        votes = compat.reports([issue("a", good + "Great"), issue("a", good + "Does not work"), issue("b", good + "Playable"),
                                issue("c", good + "Playable"), issue("d", "It crashes"), issue("e", "Compatibility: X [zz] Great")])
        self.assertEqual(votes, {"54455354": {"name": "Some Game", "rating": "good", "reports": 3}})

    def test_list_and_own_result(self):
        place = self.dir / "Night Harbor"
        place.mkdir()
        (place / "default.xex").write_bytes(maker.xex())
        library = Library(self.dir / "home")
        game = library.add(place)
        listed = compat.entries(library.home, library.games)
        self.assertEqual([e.title_id for e in listed[:2]], ["415608CB", "4156081C"])
        self.assertGreater(sum(e.source == "port" for e in listed), 80)
        self.assertIsNone(compat.for_game(game, library.home))
        game.rating = "starts"
        self.assertEqual((compat.for_game(game, library.home).label, compat.for_game(game, library.home).source), ("Starts", "here"))
        link = compat.report_link(game)
        self.assertTrue(link.startswith("https://github.com/N8erade/Xeno360/issues/new?title=Compatibility%3A%20Night%20Harbor%20%5B54455354%5D%20Starts"))

    def test_refresh_keeps_what_cannot_be_reached(self):
        rows = [{"game": "New Game", "console": "Xbox 360", "stage": "Beta", "method": "Static recompilation", "project": "P", "url": "https://x.y",
                 "platforms": ["Windows"], "note": "ReXGlue"}, {"game": "Bad", "console": "Xbox 360", "stage": "Taken down"}]

        def read(url, limit=0):
            if url == compat.PORTS:
                return json.dumps(rows).encode()
            raise OSError("offline")
        with mock.patch("launcher.net.read", read):
            compat.refresh(self.dir)
        listed = compat.entries(self.dir)
        self.assertEqual([e.name for e in listed if e.source == "port"], ["New Game"])
        self.assertEqual(len([e for e in listed if e.source == "players"]), 2)
        self.assertFalse(compat.stale(self.dir))
        with mock.patch("launcher.net.read", mock.Mock(side_effect=OSError("offline"))):
            self.assertRaises(OSError, compat.refresh, self.dir)


class Pages(Base):
    def test_every_page_opens(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from launcher import app
        from PySide6.QtCore import QEvent, QObject
        qt = app.make_app()
        strays = []

        class Watch(QObject):                      # a widget that is shown before it is in a page becomes a window
            def eventFilter(self, thing, event):
                if event.type() == QEvent.Show and getattr(thing, "isWindow", lambda: False)() and thing is not window:
                    strays.append(f"{type(thing).__name__} {getattr(thing, 'text', str)()}")
                return False
        window, watch = None, Watch()
        qt.installEventFilter(watch)
        self.addCleanup(qt.removeEventFilter, watch)
        home = self.dir / "home"
        window = app.Window(Library(home), Toolchain(home))
        window.show()
        self.assertTrue(window.start.isVisible())
        place = self.dir / "World at War"
        place.mkdir()
        (place / "default.xex").write_bytes(maker.xex(title_id=0x4156081C, digest=bytes.fromhex("4344dd3ba37eab7a4f2156c036f7d3a57b460505")))
        window.add_path(str(place))
        game = window.game
        self.assertEqual(window.pages.currentIndex(), app.GAME)
        game.repairs = {"pacing": {"present": "82000000"}}
        game.built, game.built_fixes = time.time(), game.known.version
        game.program.parent.mkdir(parents=True)
        game.program.write_bytes(b"x")
        window.open_game(game.id)
        self.assertTrue(game.needs_cheats)                             # and it can still be played
        self.assertEqual(window.main_button.text(), "Play")
        window.open_tab("Cheats")
        window.rate("good")
        self.assertEqual(Library(home).games[0].rating, "good")
        few = sum(not line.isHidden() for line in window.rows.values())
        window.toggle_all()
        self.assertGreater(sum(not line.isHidden() for line in window.rows.values()), few + 10)
        window.show_library()
        self.assertEqual(len(window.cards.cards), 1)
        with mock.patch("launcher.compat.refresh"):
            window.show_compat()
            window.compat_search.setText("world at war")
            self.assertEqual(window.compat_box.count(), 2)              # one game, and the space below it
            end = time.time() + 5
            while window.reading and time.time() < end:
                qt.processEvents()
        self.assertEqual(strays, [])
        window.close()
        qt.processEvents()


@unittest.skipUnless(READY, "SDK or compilers are not installed")
class FullRecompile(Base):
    def make(self, first_call=None, dll=False):
        game = self.dir / "Game's Folder"
        game.mkdir()
        (game / "default.xex").write_bytes(maker.xex(first_call=first_call))
        if dll:
            (game / "Engine.dll").write_bytes(maker.xex(base=0x83000000, dll=True))
        return Library(self.dir / "home").add(game)

    def test_folder_with_dll(self):
        game = self.make(dll=True)
        Builder(game, TOOLS, lambda s: None).run()
        self.assertTrue(game.ready)
        self.assertTrue(Library(self.dir / "home").games[0].ready)

    def test_missed_function_is_repaired(self):
        game = self.make(first_call=0x48005000)
        Builder(game, TOOLS, lambda s: None).run()
        self.assertEqual(game.fixes, {"default": {"0x82006010": "b"}})
        self.assertTrue(game.ready)

    def test_syndicate_has_its_own_features(self):
        from launcher import cheats, known_games, syndicate
        from launcher.project import VERSION
        digest = next(d for d, k in known_games.KNOWN.items() if k.own)
        iso = self.dir / "Syndicate.iso"
        iso.write_bytes(maker.gdfx([("default.xex", maker.xex(0x45410923, digest=bytes.fromhex(digest)))]))
        game = Library(self.dir / "home").add(iso)
        self.assertEqual(game.known.name, "Syndicate")
        self.assertLessEqual({"aim", "pacing", "wide", "weapon", "no pc"}, game.supports)
        self.assertNotIn("no wide", game.supports)
        self.assertTrue(game.native_mouse)
        items = cheats.in_house(game)
        self.assertEqual(len(items), len({s.id for s in items}))
        code = syndicate.source({s.id: n for n, s in enumerate(items)})
        self.assertNotRegex(code, r"@[A-Z_]+@")
        for number, item in enumerate(items):
            if item.kind == "button":
                self.assertIn(f'    {{{number}, "', code)
        self.assertIn("launcher_syndicate_middle", known_games.patch_manifest(game.known))
        self.assertLessEqual(set(syndicate.BUTTONS), {name for name, *_ in settings.KEYS})
        game.plain = VERSION                                    # it did not compile, so the game goes without
        self.assertIsNone(game.own)
        self.assertNotIn("wide", game.supports)

    def test_known_fixes_are_built_in(self):
        game = self.make()
        Builder(game, TOOLS, lambda s: None).run()               # an earlier build without fixes
        fixes = known_games.KnownGame(
            "Test", 7, manifest=("setjmp_address = 0x82001024", "longjmp_address = 0x82001100"),
            source=known_games.MW3_SOURCE, functions=("82001028",), patches=(
                known_games.Patch("skip", "", "", True, ((0x82001028, "", 0), (0x8200100C, "r3", 4))),))
        with mock.patch("launcher.project.lookup", lambda source: fixes):
            self.assertTrue(game.outdated and not game.ready)
            Builder(game, TOOLS, lambda s: None).run()
            self.assertTrue(game.ready)
        code = (game.project / "generated/default" / f"{game.id}_recomp.0.cpp").read_text()
        self.assertIn("ppc_setjmp", code)
        self.assertIn("launcher_skip_0", code)
        self.assertIn("launcher_skip_1(ctx.r3)", code)
        self.assertTrue(any((game.project / "out").rglob("launcher_fixes.cpp.o*")))

    def test_repairs_are_built_in(self):
        game = self.make()
        log = []
        with mock.patch("launcher.repairs.scan", lambda path: {"setjmp": "82001024", "longjmp": "82001100"}):
            Builder(game, TOOLS, log.append).run()
        self.assertTrue(game.ready)
        self.assertEqual(sum(" codegen " in line and line.startswith(">") for line in log), 2)
        self.assertIn("ppc_setjmp", (game.project / "generated/default" / f"{game.id}_recomp.0.cpp").read_text())
        self.assertIn("Done in", game.last_log()[-1])

    def test_code_that_enters_functions_in_the_middle(self):
        place = self.dir / "tangled"
        place.mkdir()
        (place / "default.xex").write_bytes(maker.xex(tangled=True))
        game = Library(self.dir / "home").add(place)
        game.repairs = {"jumps": ["820010F0"], "functions": ["820010F8"]}         # what an older launcher noted
        Builder(game, TOOLS, lambda s: None).run()
        self.assertTrue(game.ready)
        self.assertNotIn("jumps", game.repairs)
        self.assertEqual(game.fixes["default"], {"0x820010B0": "data"})           # only a pointer leads there
        generated = game.project / "generated/default"
        code = (generated / f"{game.id}_recomp.0.cpp").read_text()
        self.assertNotIn("REXCPU_FATAL", code)
        self.assertNotIn("outside function", code)
        self.assertIn("switch (ctx.ctr.u32) {\n\tcase 0x820010F8:", code)
        self.assertEqual(code.count("\t\tlauncher_at_820010A8(ctx, base);"), 2)
        built = {p: p.stat().st_mtime_ns for p in (game.project / "out").rglob("*_recomp.*.o*")}
        Builder(game, TOOLS, lambda s: None).run()                # nothing changed, so nothing is compiled again
        self.assertEqual({p: p.stat().st_mtime_ns for p in built}, built)

    def test_console_function_the_sdk_does_not_have(self):
        game = self.make()
        Builder(game, TOOLS, lambda s: None).run()
        hooks = game.project / f"src/{game.id}_hooks.cpp"
        hooks.write_text(hooks.read_text() + "\nREX_EXTERN(__imp__XamNoSuchThing);\nvoid Use(PPCContext& c, u8* b) { __imp__XamNoSuchThing(c, b); }\n"
                         "void (*volatile use)(PPCContext&, u8*) = Use;\n")
        Builder(game, TOOLS, lambda s: None).run()
        self.assertEqual((game.absent, game.ready, game.plain), (["__imp__XamNoSuchThing"], True, ""))

    def test_extras_that_do_not_compile_are_left_out(self):
        game = self.make()
        with mock.patch("launcher.engine.scan", lambda *a: {"shapes": {}, "wide": {"x": 1}}), \
                mock.patch("launcher.wide.source", lambda found: "\nthis is not C++\n"):
            Builder(game, TOOLS, lambda s: None).run()
        self.assertEqual((game.ready, game.plain, game.repairs["wide"]), (True, VERSION, {}))

    def test_world_at_war_audio_wrapper_compiles(self):
        place = self.dir / "audio"
        place.mkdir()
        (place / "default.xex").write_bytes(maker.xex(processor=True))
        game = Library(self.dir / "home").add(place)
        fixes = known_games.KnownGame("Test", 1, source=known_games.WAW_SOURCE.replace("82396FB0", "82001024"))
        with mock.patch("launcher.project.lookup", lambda source: fixes):
            Builder(game, TOOLS, lambda s: None).run()
            self.assertTrue(game.ready)

    def test_zombies_switches_compile(self):
        place = self.dir / "zombies"
        place.mkdir()
        (place / "default.xex").write_bytes(maker.xex(command=b"splitscreencontrols\n"))
        game = Library(self.dir / "home").add(place)
        source = "#include <rex/ppc/hook.h>\n" + known_games.WAW_ZOMBIES_SOURCE.replace("82238978", "82001024")
        fixes = known_games.KnownGame("Test", 1, source=source, patches=known_games.WAW_PATCHES)
        with mock.patch("launcher.project.lookup", lambda source: fixes):
            Builder(game, TOOLS, lambda s: None).run()
            self.assertTrue(game.ready)
            self.assertEqual((game.play_env()["RECOMP_PATCH_UNLOCK_ZOMBIES"], game.play_env()["RECOMP_PATCH_START_ZOMBIES"]),
                             ("1", "0"))

    def test_title_update_is_recompiled(self):
        for kind in ("folder", "disc"):
            with self.subTest(kind):
                place = self.dir / kind
                place.mkdir()
                base = maker.xex()
                source = place / "default.xex" if kind == "folder" else place / "game.iso"
                source.write_bytes(base if kind == "folder" else maker.gdfx([("default.xex", base)]))
                game = Library(self.dir / f"home_{kind}").add(source)
                package = self.dir / f"tu_{kind}"
                package.write_bytes(maker.package([("default.xexp", maker.xexp(base)), ("patch.ff", b"new")], 0xB0000, 0x54455354, "Update 1"))
                content.install(game, content.read(package), TOOLS)
                Builder(game, TOOLS, lambda s: None).run()
                self.assertTrue(game.ready)
                code = (game.project / "generated/default" / f"{game.id}_recomp.0.cpp").read_text()
                self.assertEqual((code.count("// add r4,r4,r3"), code.count("// addi r3,r3,-1")), (2, 0))
                self.assertEqual((game.update_folder / "patch.ff").read_bytes(), b"new")
                content.remove_update(game)
                self.assertTrue(game.outdated)

    def test_mouse_turns_the_view(self):
        place = self.dir / "view"
        place.mkdir()
        (place / "default.xex").write_bytes(maker.xex(view=True))
        game = Library(self.dir / "home").add(place)
        self.assertTrue(game.settings.get("mouse_mode"))
        Builder(game, TOOLS, lambda s: None).run()
        self.assertTrue(game.ready and game.native_mouse)
        self.assertEqual(game.repairs["aim"], {"address": "82001040", "zoom": 96, "client": 40, "state": "82003100", "stride": 512})
        self.assertFalse(game.settings.get("mouse_mode"))
        self.assertIn("LauncherAddMenu(GetUI())", (game.project / "src/main.cpp").read_text())

    def test_pacing_compiles(self):
        place = self.dir / "paced"
        place.mkdir()
        (place / "default.xex").write_bytes(maker.xex(view=True))
        game = Library(self.dir / "home").add(place)
        real = engine.scan
        found = {"present": "82001040", "interval": 64, "commands": "82001100"}
        with mock.patch("launcher.engine.scan", lambda *a: {**real(*a), "aim": {}, "pacing": found}):
            Builder(game, TOOLS, lambda s: None).run()
        self.assertTrue(game.ready)
        self.assertEqual(game.supports, {"pacing", "no wide", "no pc"})

    def test_cheats_and_community_patches_compile(self):
        place = self.dir / "cheats"
        place.mkdir()
        (place / "default.xex").write_bytes(maker.xex(view=True, media=0x1234ABCD))
        game = Library(self.dir / "home").add(place)
        real = engine.scan
        found = {"present": "82001040", "interval": 64, "commands": "82001100"}
        known = known_games.KnownGame("Test", 1, cod=known_games.CodEngine(
            12, 10, 0x82003200, 8, 12, 16, 20, True, 32, 64, 72, {"dry": 13, "reload": 17, "shot": 28}, (("First", "one"),)))
        moved = {"entity": 0x82003300, "value": 16, "noclip": 24, "points": 28, "commands": True}
        community.stored(game).write_text(patch_file(
            ("Steps", [("be32", 0x82001104, "0x90610040"), ("be32", 0x82001108, "0xC0AB0060"), ("be32", 0x8200110C, "0x48000011"),
                       ("be8", 0x82003104, 7)]),
            ("Out", [("be32", 0x82001100, "0x4E800020")]), ("Jump", [("be16", 0x82001088, "0x4800")])))
        with (mock.patch("launcher.engine.scan", lambda *a: {**real(*a), "aim": {}, "pacing": found, "cod": moved, "events": "82001100"}),
              mock.patch("launcher.project.lookup", lambda source: known),
              mock.patch.object(community, "_index", lambda: {"54455354/1234ABCD": "x"})):
            Builder(game, TOOLS, lambda s: None).run()
            self.assertTrue(game.ready)
            self.assertEqual(game.left_out, {"x_steps": "it calls code of its own"})
            self.assertFalse(game.needs_cheats)
            self.assertLessEqual({"god", "noclip", "refill", "go_one", "fov", "x_out", "x_jump"}, set(game.built_switches))
            self.assertIn("kEntity = 2181051136u", (game.project / "src/launcher_cheats.cpp").read_text())
            self.assertIn("SDL_SendGamepadEffect", (game.project / "src/launcher_pad.cpp").read_text())
            self.assertIn("weapon", game.supports)
            self.assertIn("launcher_x_82001088(ctx)", next((game.project / "generated/default").glob("*_recomp.0.cpp")).read_text())
            community.stored(game).unlink()
            self.assertTrue(game.needs_cheats)

    def test_menu_of_an_older_launcher_is_replaced(self):
        new = ingame.add_to_main("#include <x>\n\nclass App : TitleApp {\n  App() : TitleApp(\"a\", " + ingame.OLD_CLASS)
        self.assertIn("LauncherChecking", new)
        checked = new.replace(ingame.NEW_CLASS, ingame.CHECKED_CLASS).replace("bool LauncherPreloading();\n", "")
        unchecked = checked.replace(ingame.CHECKED_CLASS, ingame.UNCHECKED_CLASS).replace("bool LauncherChecking();\n", "")
        old = unchecked.replace(ingame.UNCHECKED_CLASS, ingame.LAST_CLASS).replace("void LauncherStartCheats(rex::kernel::TitleRuntime& title);\n", "")
        self.assertNotIn("LauncherChecking", unchecked)
        self.assertNotIn("LauncherStartCheats", old)
        for before in (checked, unchecked, old):
            self.assertIn("LauncherAddMenu", before)
            self.assertEqual(ingame.add_to_main(before), new)

    def test_cancel_then_resume(self):
        game = self.make()
        builder = Builder(game, TOOLS, lambda s: None, on_progress=lambda d, t: d == 2 and builder.cancel())
        started = time.monotonic()
        with self.assertRaises(Cancelled):
            builder.run()
        self.assertLess(time.monotonic() - started, 30)
        self.assertFalse(game.ready)
        Builder(game, TOOLS, lambda s: None).run()
        self.assertTrue(game.ready)


if __name__ == "__main__":
    unittest.main()
