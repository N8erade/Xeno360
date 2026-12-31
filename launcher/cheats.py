"""Cheats and other switches that can be flipped while a game runs.

The cheats for Call of Duty games are the launcher's own. The engine keeps its settings as named variables, so the
launcher finds each one by its name while the game runs, checks that it really is one, and changes its value. Only
the player's own state (god mode, no-clip, points) uses fixed places, and those only in the exact builds they were
read from. Community patches, and the launcher's older switches for single instructions, use the same list.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from . import community
from .known_games import CodEngine, Patch

SETTING = "launcher.cheats"            # one line of text in settings.toml, such as "god=1;speed=0.5"


@dataclass(frozen=True)
class Switch:
    id: str
    group: str
    label: str
    help: str = ""
    kind: str = "toggle"               # toggle, slider, button
    span: tuple = (0.0, 1.0, 1.0)      # slider minimum, maximum, step
    normal: float = 0.0                # the value that changes nothing
    unit: str = ""


@dataclass(frozen=True)
class Variable:
    """A named setting of the engine that a cheat changes."""
    switch: str
    names: tuple[str, ...]             # the same thing under the names different games use
    kind: str                          # bool, int, float
    value: float = 1.0                 # for a toggle
    times: bool = False                # a slider that multiplies the game's own value
    either: bool = False               # one of several ways to do the same: the game has at least one of them


CHEATS, WORLD, CAMERA, LEVELS = "Cheats", "The world", "Camera", "Go to a level"
COD_SWITCHES = (
    Switch("god", CHEATS, "God mode", "Nothing hurts you. Falling out of the level still can."),
    Switch("ammo", CHEATS, "Endless ammo", "Firing does not empty the magazine."),
    Switch("sprint", CHEATS, "Endless sprint", "You never run out of breath."),
    Switch("unseen", CHEATS, "Enemies ignore you", "They do not see or attack you. Some scripted scenes wait for a fight, so turn it off there."),
    Switch("points", CHEATS, "Endless Zombies points", "Keeps you at 50,000 points or more. The number on screen follows when you next earn or spend points."),
    Switch("noclip", CHEATS, "Fly through walls", "Move with the left stick, in the direction you look. Turn it off above solid ground."),
    Switch("no_fall", CHEATS, "No fall damage", "Jump from any height."),
    Switch("refill", CHEATS, "Refill ammo", "Fills up every weapon you carry.", "button"),
    Switch("weapons", CHEATS, "Give every weapon", "All weapons the level has loaded.", "button"),
    Switch("speed", WORLD, "Game speed", "Slow motion below 1, fast forward above it.", "slider", (0.25, 3.0, 0.05), 1.0, "×"),
    Switch("run", WORLD, "Running speed", "", "slider", (1.0, 3.0, 0.1), 1.0, "×"),
    Switch("jump", WORLD, "Jump height", "High jumps hurt when you land, unless No fall damage is on.", "slider", (1.0, 10.0, 0.5), 1.0, "×"),
    Switch("gravity", WORLD, "Gravity", "Lower means longer jumps.", "slider", (0.1, 1.0, 0.05), 1.0, "×"),
    Switch("reach", WORLD, "Knife reach", "", "slider", (1.0, 10.0, 0.5), 1.0, "×"),
    Switch("fov", CAMERA, "Field of view", "Shows more to the sides. 65 is the game's own.", "slider", (65.0, 110.0, 1.0), 65.0, "°"),
    Switch("third", CAMERA, "Third person", "Puts the camera behind you. The aim can be off."),
    Switch("laser", CAMERA, "Laser sight", "Draws a laser from the weapon."),
    Switch("no_gun", CAMERA, "Hide the weapon", "For screenshots."),
    Switch("bright", CAMERA, "Full brightness", "No shadows or lighting. Helps in dark levels."),
)
COD_VARIABLES = (
    Variable("ammo", ("player_sustainAmmo",), "bool"),
    Variable("sprint", ("player_sprintUnlimited",), "bool", either=True),
    Variable("sprint", ("player_sprintTime",), "float", 3600.0, either=True),         # seconds
    Variable("no_fall", ("bg_fallDamageMinHeight",), "float", 99998.0),
    Variable("no_fall", ("bg_fallDamageMaxHeight",), "float", 99999.0),
    Variable("speed", ("timescale", "com_timescale"), "float", times=True),
    Variable("run", ("g_speed",), "int", times=True),
    Variable("jump", ("jump_height",), "float", times=True),
    Variable("gravity", ("g_gravity", "bg_gravity"), "float", times=True),
    Variable("reach", ("player_meleeRange",), "float", times=True),
    Variable("fov", ("cg_fov",), "float"),
    Variable("third", ("cg_thirdPerson",), "bool", either=True),
    Variable("third", ("cg_thirdPerson",), "int", either=True),
    Variable("laser", ("cg_laserForceOn",), "bool"),
    Variable("no_gun", ("cg_drawGun",), "bool", 0.0),
    Variable("bright", ("r_fullbright",), "bool"),
    Variable("", ("sv_cheats",), "bool"),          # the engine's own permission, needed only while a command runs
)
COMMANDS = {"refill": "give ammo", "weapons": "give all"}
KINDS = {"bool": 0, "float": 1, "int": 5}           # the engine's own numbers for them


def in_house(game) -> tuple[Switch, ...]:
    """The launcher's own cheats this game can have. They run once in every frame, so that place must be known.
    Before the first recompile nobody has looked for it, and the list shows what to expect."""
    if game.own:
        return game.own.switches()
    cod = game.cod if game.exact or "cod" in game.repairs else game.known.cod
    if not cod or not game.repairs.get("pacing", True):
        return ()
    missing = {name for name, there in (("god", cod.entity), ("unseen", cod.entity), ("noclip", cod.noclip), ("points", cod.points),
                                        ("refill", cod.commands), ("weapons", cod.commands)) if not there}
    return tuple(s for s in COD_SWITCHES if s.id not in missing) + (
        tuple(Switch(f"go_{level}", LEVELS, name, "", "button") for name, level in cod.levels) if cod.commands else ())


def of_patches(patches: tuple[Patch, ...]) -> tuple[Switch, ...]:
    return tuple(Switch(p.id, "This game", p.label, p.help) for p in patches if p.sites)


def of_community(game) -> tuple[Switch, ...]:
    """Every patch in the file, also those that turn out not to fit. The tab tells which are in the program."""
    return tuple(Switch(p.id, "Community cheats" if p.cheat else "Community patches", p.name,
                        " ".join(filter(None, (p.help, f"By {p.author}." if p.author else ""))))
                 for p in community.patches(game))


def switches(game) -> tuple[Switch, ...]:
    return in_house(game) + of_patches(game.known.patches) + of_community(game)


def signature(game) -> str:
    """Changes when a recompile would give the game other switches than it has."""
    parts = [(s.id, s.kind) for s in switches(game)]
    return hashlib.sha1((json.dumps(parts) + CPP + COD).encode()).hexdigest()[:12] if parts else ""


def read(text: str) -> dict[str, float]:
    values = {}
    for part in str(text).split(";"):
        name, _, value = part.partition("=")
        try:
            values[name.strip()] = float(value)
        except ValueError:
            continue
    values.pop("", None)
    return values


def write(values: dict[str, float]) -> str:
    return ";".join(f"{name}={value:g}" for name, value in sorted(values.items()))


def _quote(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def stops(game) -> tuple[tuple[str, str], ...]:
    """(name, command) of the levels the game can visit by itself to save their shaders."""
    there = {s.id for s in in_house(game)}
    if game.own:
        return game.own.STOPS
    cod = game.cod
    if not cod or not cod.entity:
        return ()
    return tuple((name, f"devmap {level}\n") for name, level in cod.levels if f"go_{level}" in there and "needs its DLC" not in name)


def source(items: tuple[Switch, ...], cod: CodEngine | None, defaults: dict[str, float], data=(), stops=()) -> str:
    """The C++ of launcher_cheats.cpp. Every game gets it, and most have an empty list."""
    place = {s.id: number for number, s in enumerate(items)}
    rows = [f"    {{{_quote(s.id)}, {_quote(s.group)}, {_quote(s.label)}, {_quote(s.help)}, {('toggle', 'slider', 'button').index(s.kind)}, "
            f"{float(s.span[0])}f, {float(s.span[1])}f, {float(s.normal)}f, {_quote(s.unit)}, {float(defaults.get(s.id, s.normal))}f}}," for s in items]
    text = CPP.replace("@SWITCHES@", "\n".join(rows)).replace("@COUNT@", str(len(items)))
    text = text.replace("@STOP_COUNT@", str(len(stops))).replace("@STOPS@", "\n".join(
        f"    {{{_quote(name)}, {_quote(command)}}}," for name, command in stops))
    writes = [f"    {{{place[id_]}, 0x{address:08X}u, {len(piece)}, {{{', '.join(f'0x{b:02X}' for b in piece)}}}}},"
              for id_, address, whole in data for address, piece in _pieces(address, whole)]
    text = text.replace("@WRITES@", "\n".join(writes)).replace("@WRITE_COUNT@", str(len(writes)))
    if cod and "speed" in place:
        variables = [v for v in COD_VARIABLES if not v.switch or v.switch in place]
        rows = [f"    {{{place.get(v.switch, -1)}, {_quote('|'.join(v.names))}, {KINDS[v.kind]}, {float(v.value)}f, "
                f"{str(v.times).lower()}, {str(v.either).lower()}}}," for v in variables]
        orders = [(place[id_], text, True) for id_, text in COMMANDS.items() if id_ in place] + [
            (place[f"go_{level}"], f"devmap {level}", False) for _, level in cod.levels if f"go_{level}" in place]
        orders = [f'    {{{number}, {_quote(text + chr(10))}, {str(asks).lower()}}},' for number, text, asks in orders]
        engine = COD
        for mark, value in (("VARIABLES", "\n".join(rows)), ("VARIABLE_COUNT", len(variables)), ("PERMISSION", len(variables) - 1),
                            ("ORDERS", "\n".join(orders)), ("ORDER_COUNT", len(orders)),
                            ("VALUE", cod.value), ("TYPE", cod.type), ("ENTITY", cod.entity), ("CLIENT", cod.client), ("FLAGS", cod.flags),
                            ("NOCLIP", cod.noclip), ("POINTS", cod.points),
                            *((f"IS_{name.upper()}", place.get(name, -1)) for name in ("god", "unseen", "noclip", "points"))):
            engine = engine.replace(f"@{mark}@", str(value))
        text = text.replace("@ENGINE@", engine)
    else:
        text = text.replace("@ENGINE@", NO_COD)
    return text


def _pieces(address: int, data: bytes, size=16):
    for start in range(0, len(data), size):
        yield address + start, data[start:start + size]


# Shared by the generated files.
HEADER = """#pragma once
// Written by the launcher before each recompile.
#include <atomic>
#include <cstdint>
#include <string>
#include <string_view>

struct LauncherCheat {
  const char *id, *group, *label, *help;
  int kind;                                    // 0 switch, 1 slider, 2 button
  float low, high, normal;
  const char* unit;
  std::atomic<float> value;
  std::atomic<int> state{1};                   // 1 works, 0 still looking for it, -1 not in this game
};

int LauncherCheatCount();
LauncherCheat& LauncherCheatAt(int index);
void LauncherCheatSet(int index, float value);
std::string LauncherCheatText();               // the list as it is kept in the settings
void LauncherCheatRead(std::string_view text);
bool LauncherSwitch(int index);
uint8_t* LauncherMemory();
void LauncherCheatsLaunch(uint8_t* memory);    // the game is loaded and has not run yet
using LauncherCommand = void (*)(void* context, uint8_t* memory, const char* text);
void LauncherCheatsFrame(void* context, uint8_t* memory, LauncherCommand command);
void LauncherCheatsShown();                    // the menu shows the list
bool LauncherUnprotect(uint32_t address, uint32_t size);    // in launcher_menu.cpp
void LauncherNote(const std::string& text);
// The launcher can let the game visit all levels by itself, so that it saves their shaders.
bool LauncherTourRuns();
const char* LauncherTourStep(bool playing);    // once in every frame. Gives the command for the next level when it is time
float LauncherTourTurn(bool playing);          // how far the view turns since the last call, in degrees
"""

CPP = r"""// Written by the launcher before each recompile.
#include "launcher_cheats.h"

#include <algorithm>
#include <array>
#include <bit>
#include <charconv>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <mutex>
#include <thread>
#include <vector>

namespace {

constexpr int kCount = @COUNT@;
LauncherCheat cheats[kCount + 1] = {
@SWITCHES@
};

struct Write {
  int cheat;
  uint32_t address;
  int size;
  uint8_t bytes[16];
};
constexpr int kWrites = @WRITE_COUNT@;
const Write writes[kWrites + 1] = {
@WRITES@
};
uint8_t kept[kWrites + 1][16];
bool written[kWrites + 1];
std::mutex writing;
std::atomic<uint8_t*> game_memory{nullptr};

uint32_t Load32(const uint8_t* memory, uint32_t address) {
  uint32_t value;
  std::memcpy(&value, memory + address, 4);
  return std::byteswap(value);
}

void Store32(uint8_t* memory, uint32_t address, uint32_t value) {
  value = std::byteswap(value);
  std::memcpy(memory + address, &value, 4);
}

bool On(int index) {
  return index >= 0 && cheats[index].value != cheats[index].normal;
}

// Values in the game's own data that a patch replaces. The old ones come back when it is switched off.
void ApplyWrites() {
  uint8_t* const memory = game_memory;
  if (!memory) {
    return;
  }
  const std::scoped_lock lock(writing);
  bool same = true;
  for (int i = 0; i < kWrites; ++i) {
    same = same && On(writes[i].cheat) == written[i];
  }
  if (same) {
    return;
  }
  // Everything is taken back in reverse and then done again, so that two patches of one place work together.
  for (int i = kWrites - 1; i >= 0; --i) {
    if (written[i]) {
      std::memcpy(memory + writes[i].address, kept[i], static_cast<size_t>(writes[i].size));
      written[i] = false;
    }
  }
  for (int i = 0; i < kWrites; ++i) {
    const Write& write = writes[i];
    if (!On(write.cheat)) {
      continue;
    }
    if (!LauncherUnprotect(write.address, static_cast<uint32_t>(write.size))) {
      cheats[write.cheat].state = -1;
      continue;
    }
    std::memcpy(kept[i], memory + write.address, static_cast<size_t>(write.size));
    std::memcpy(memory + write.address, write.bytes, static_cast<size_t>(write.size));
    written[i] = true;
  }
}

}  // namespace

namespace {

struct Stop {
  const char *name, *command;
};
constexpr int kStops = @STOP_COUNT@;
constexpr Stop stops[kStops + 1] = {
@STOPS@
};

// Each level gets the time to load, then some seconds in which the view turns around once. The launcher reads how far it is.
class Tour {
 public:
  Tour() {
    const char* const place = std::getenv("XENO360_PRELOAD");
    if (place && *place && kStops > 0) {
      place_ = std::filesystem::path(std::u8string(reinterpret_cast<const char8_t*>(place)));
      runs_ = true;
    }
  }

  bool Runs() const { return runs_; }

  const char* Step(bool playing) {
    using Clock = std::chrono::steady_clock;
    const Clock::time_point now = Clock::now();
    if (!runs_ || at_ >= kStops) {
      return nullptr;
    }
    if (at_ < 0) {
      if (began_ == Clock::time_point{}) {
        began_ = now;
        Report("start");
      }
      return now - began_ > std::chrono::seconds(15) ? Next(now) : nullptr;      // the game shows its logos first
    }
    const float passed = std::min(std::chrono::duration<float>(now - last_).count(), 0.25f);
    last_ = now;
    if (playing && now - began_ > std::chrono::seconds(4)) {       // the level before it may still run for a moment
      stayed_ += passed;
    }
    if (stayed_ >= 10.0f) {
      ++reached_;
      return Next(now);
    }
    if (now - began_ > std::chrono::seconds(110)) {
      if (reached_ == 0 && at_ >= 1) {         // the game does not take the commands
        at_ = kStops;
        Report("failed");
        return nullptr;
      }
      return Next(now);
    }
    return nullptr;
  }

 private:
  const char* Next(std::chrono::steady_clock::time_point now) {
    ++at_;
    began_ = last_ = now;
    stayed_ = 0.0f;
    if (at_ >= kStops) {
      Report("done");
      return nullptr;
    }
    Report(stops[at_].name);
    return stops[at_].command;
  }

  void Report(const char* text) const {
    std::ofstream(place_, std::ios::binary | std::ios::trunc) << at_ + 1 << "\n" << kStops << "\n" << reached_ << "\n" << text << "\n";
  }

  std::filesystem::path place_;
  std::chrono::steady_clock::time_point began_{}, last_{};
  float stayed_ = 0.0f;
  int at_ = -1, reached_ = 0;
  bool runs_ = false;
};

Tour& TheTour() {
  static Tour tour;
  return tour;
}

}  // namespace

bool LauncherTourRuns() {
  return TheTour().Runs();
}

const char* LauncherTourStep(bool playing) {
  return TheTour().Step(playing);
}

float LauncherTourTurn(bool playing) {
  if (!playing || !LauncherTourRuns()) {
    return 0.0f;
  }
  static auto last = std::chrono::steady_clock::now();
  const auto now = std::chrono::steady_clock::now();
  const float passed = std::min(std::chrono::duration<float>(now - last).count(), 0.1f);
  last = now;
  return passed * 40.0f;
}

int LauncherCheatCount() {
  return kCount;
}

LauncherCheat& LauncherCheatAt(int index) {
  return cheats[index];
}

bool LauncherSwitch(int index) {
  return cheats[index].value.load(std::memory_order_relaxed) != 0.0f;
}

uint8_t* LauncherMemory() {
  return game_memory.load(std::memory_order_relaxed);
}

void LauncherCheatSet(int index, float value) {
  LauncherCheat& cheat = cheats[index];
  cheat.value = std::isfinite(value) ? (cheat.kind == 1 ? std::clamp(value, cheat.low, cheat.high) : value != 0.0f ? 1.0f : 0.0f)
                                     : cheat.normal;
  if (kWrites > 0) {
    ApplyWrites();
  }
}

std::string LauncherCheatText() {
  std::string text;
  for (int i = 0; i < kCount; ++i) {
    if (cheats[i].kind == 2) {
      continue;
    }
    char number[32];
    const auto end = std::to_chars(number, number + sizeof(number), cheats[i].value.load());
    text += (text.empty() ? "" : ";") + std::string(cheats[i].id) + "=" + std::string(number, end.ptr);
  }
  return text;
}

void LauncherCheatRead(std::string_view text) {
  while (!text.empty()) {
    const size_t end = std::min(text.find(';'), text.size());
    const std::string_view part = text.substr(0, end);
    text.remove_prefix(std::min(end + 1, text.size()));
    const size_t equals = part.find('=');
    float value = 0.0f;
    if (equals == std::string_view::npos ||
        std::from_chars(part.data() + equals + 1, part.data() + part.size(), value).ec != std::errc{}) {
      continue;
    }
    for (int i = 0; i < kCount; ++i) {
      if (cheats[i].kind != 2 && part.substr(0, equals) == cheats[i].id) {
        LauncherCheatSet(i, value);
      }
    }
  }
}
@ENGINE@
"""

NO_COD = r"""
void LauncherCheatsLaunch(uint8_t* memory) {
  game_memory = memory;
  ApplyWrites();
}

void LauncherCheatsFrame(void*, uint8_t*, LauncherCommand) {}

void LauncherCheatsShown() {}
"""

COD = r"""
namespace {

// The engine's variables. Each one starts with a pointer to its name, and has its type and its value at fixed places.
struct Variable {
  int cheat;
  const char* names;                           // separated by |
  int type;                                    // the engine's number: 0 yes or no, 1 a fraction, 5 a whole number
  float value;                                 // what a switch sets
  bool times;                                  // a slider multiplies the game's own value
  bool either;                                 // another one can do the same
};
struct Order {                                 // a button that sends a command to the game
  int cheat;
  const char* text;
  bool asks;                                   // the engine allows it only with its own permission
};
constexpr int kVariables = @VARIABLE_COUNT@, kPermission = @PERMISSION@;
constexpr uint32_t kValue = @VALUE@, kType = @TYPE@;
constexpr uint32_t kEntity = @ENTITY@u, kClient = @CLIENT@, kFlags = @FLAGS@, kNoclip = @NOCLIP@, kPoints = @POINTS@;
constexpr int kGod = @IS_GOD@, kUnseen = @IS_UNSEEN@, kFly = @IS_NOCLIP@, kRich = @IS_POINTS@, kOrders = @ORDER_COUNT@;
const Variable variables[kVariables] = {
@VARIABLES@
};
const Order orders[kOrders + 1] = {
@ORDERS@
};
#ifndef LAUNCHER_IMAGE_FROM
#define LAUNCHER_IMAGE_FROM REX_IMAGE_BASE
#define LAUNCHER_IMAGE_TO (REX_IMAGE_BASE + REX_IMAGE_SIZE)
#endif
constexpr uint32_t kFrom = static_cast<uint32_t>(LAUNCHER_IMAGE_FROM), kTo = static_cast<uint32_t>(LAUNCHER_IMAGE_TO);

uint32_t places[kVariables];                   // written by the search, read once `found` is set
std::atomic<bool> found{false}, searching{false}, wanted{false};

uint32_t LoadValue(const uint8_t* memory, int i) {
  const uint32_t at = places[i] + kValue;
  return variables[i].type == 0 ? memory[at] : Load32(memory, at);
}

void StoreValue(uint8_t* memory, int i, uint32_t value) {
  const uint32_t at = places[i] + kValue;
  if (variables[i].type == 0) {
    memory[at] = static_cast<uint8_t>(value);
  } else {
    Store32(memory, at, value);
  }
}

bool IsVariable(const uint8_t* memory, uint32_t at, int type) {
  if (at + kValue + 16 > kTo || memory[at + kType] != type || memory[at + kType + 1] > 1) {
    return false;
  }
  const uint32_t value = Load32(memory, at + kValue);
  if (type == 0) {
    return memory[at + kValue] <= 1;
  }
  if (type == 1) {
    const float number = std::bit_cast<float>(value);
    return std::isfinite(number) && std::abs(number) < 1.0e7f;
  }
  return static_cast<int32_t>(value) > -10000000 && static_cast<int32_t>(value) < 10000000;
}

// Reads the whole program once, from a thread of its own, so the game does not stop for it.
void Search(const uint8_t* memory) {
  struct Name {
    std::string text;
    int variable;
    uint32_t address = 0;
  };
  std::vector<Name> names;
  std::array<bool, 256> first{};
  for (int i = 0; i < kVariables; ++i) {
    std::string_view rest = variables[i].names;
    while (!rest.empty()) {
      const size_t end = std::min(rest.find('|'), rest.size());
      names.push_back({std::string(rest.substr(0, end)), i});
      first[static_cast<uint8_t>(rest.front())] = true;
      rest.remove_prefix(std::min(end + 1, rest.size()));
    }
  }
  for (uint32_t at = kFrom + 1; at + 64 < kTo; ++at) {
    if (memory[at - 1] != 0 || !first[memory[at]]) {
      continue;
    }
    for (Name& name : names) {
      if (name.address == 0 && std::memcmp(memory + at, name.text.c_str(), name.text.size() + 1) == 0) {
        name.address = at;
      }
    }
  }
  std::vector<int> number(names.size());
  std::vector<uint32_t> first_place(names.size());
  for (uint32_t at = kFrom; at + 4 <= kTo; at += 4) {
    const uint32_t word = Load32(memory, at);
    if (word < kFrom || word >= kTo) {
      continue;
    }
    for (size_t i = 0; i < names.size(); ++i) {
      if (names[i].address == word && IsVariable(memory, at, variables[names[i].variable].type) && number[i]++ == 0) {
        first_place[i] = at;
      }
    }
  }
  std::vector<int> seen(kVariables);
  for (int i = 0; i < kVariables; ++i) {
    for (size_t n = 0; n < names.size(); ++n) {
      if (names[n].variable == i) {
        seen[static_cast<size_t>(i)] += number[n];
        if (number[n] == 1 && places[i] == 0) {                  // two of them means that one is something else, so leave both alone
          places[i] = first_place[n];
        }
      }
    }
  }
  std::string missing;
  for (int i = 0; i < kVariables; ++i) {
    bool other = false;                        // the same cheat works in another way
    for (int j = 0; j < kVariables; ++j) {
      other = other || (variables[i].either && variables[j].cheat == variables[i].cheat && places[j] != 0);
    }
    if (places[i] == 0 && !other) {
      missing += std::string(missing.empty() ? "" : ", ") + variables[i].names + " (" + std::to_string(seen[static_cast<size_t>(i)]) + ")";
    }
  }
  LauncherNote(missing.empty() ? "Launcher cheats: found everything" : "Launcher cheats: not found: " + missing);
}

void Settle() {
  for (int i = 0; i < kVariables; ++i) {
    const int cheat = variables[i].cheat;
    if (cheat < 0) {
      continue;
    }
    bool works = variables[i].either ? false : true;
    for (int j = 0; j < kVariables; ++j) {
      if (variables[j].cheat == cheat) {
        works = variables[i].either ? works || places[j] != 0 : works && places[j] != 0;
      }
    }
    cheats[cheat].state = works ? 1 : -1;
  }
  for (int i = 0; i < kOrders; ++i) {
    if (orders[i].asks) {
      cheats[orders[i].cheat].state = places[kPermission] ? 1 : -1;
    }
  }
}

class Engine {
 public:
  void Frame(void* context, uint8_t* memory, LauncherCommand command) {
    ++frames_;
    Player(memory);
    if (kEntity != 0 && command && LauncherTourRuns()) {
      const uint32_t client = Load32(memory, kEntity + kClient);
      if (const char* const text = LauncherTourStep(client >= 0x40000000u && client < 0xC0000000u)) {
        command(context, memory, text);
      }
    }
    Buttons(context, memory, command);
    if (!found) {
      bool needed = wanted;
      for (const Variable& variable : variables) {
        needed = needed || On(variable.cheat);
      }
      for (int i = 0; i < kOrders; ++i) {
        needed = needed || (orders[i].asks && On(orders[i].cheat));
      }
      if (needed && frames_ > 300 && !searching.exchange(true)) {      // the engine makes its variables while it starts
        std::thread([memory] {
          Search(memory);
          Settle();
          found = true;
        }).detach();
      }
      return;
    }
    for (int i = 0; i < kVariables; ++i) {
      if (places[i] && variables[i].cheat >= 0) {
        Hold(memory, i, On(variables[i].cheat));
      }
    }
  }

 private:
  float Wanted(int i) const {
    const Variable& variable = variables[i];
    const LauncherCheat& cheat = cheats[variable.cheat];
    if (cheat.kind != 1) {
      return variable.value;
    }
    if (!variable.times) {
      return cheat.value;
    }
    const float own = variable.type == 1 ? std::bit_cast<float>(own_[i]) : static_cast<float>(static_cast<int32_t>(own_[i]));
    return own * cheat.value;
  }

  // Keeps a value, and puts the game's own one back afterwards. When the game itself sets a new one meanwhile, such as
  // slow motion in a scene, that becomes its own value.
  void Hold(uint8_t* memory, int i, bool on) {
    const uint32_t now = LoadValue(memory, i);
    if (on) {
      if (!held_[i] || now != set_[i]) {
        own_[i] = now;
      }
      const float value = Wanted(i);
      const int type = variables[i].type;
      const uint32_t raw = type == 0 ? (value != 0.0f ? 1u : 0u)
                           : type == 1 ? std::bit_cast<uint32_t>(value)
                                       : static_cast<uint32_t>(static_cast<int32_t>(std::lround(value)));
      if (now != raw) {
        StoreValue(memory, i, raw);
      }
      set_[i] = raw;
      held_[i] = true;
    } else if (held_[i]) {
      if (now == set_[i]) {
        StoreValue(memory, i, own_[i]);
      }
      held_[i] = false;
    }
  }

  void Player(uint8_t* memory) {
    if constexpr (kEntity != 0) {
      const uint32_t client = Load32(memory, kEntity + kClient);
      if (client < 0x40000000u || client >= 0xC0000000u || client % 4 != 0) {
        return;                                // no level is loaded
      }
      const uint32_t bits = (On(kGod) || LauncherTourRuns() ? 1u : 0u) | (On(kUnseen) ? 4u : 0u);
      const uint32_t flags = Load32(memory, kEntity + kFlags);
      const uint32_t next = (flags & ~(flags_ & ~bits)) | bits;
      if (next != flags) {
        Store32(memory, kEntity + kFlags, next);
      }
      flags_ = bits;
      if constexpr (kNoclip != 0) {
        const bool fly = On(kFly);
        if (fly || flying_) {
          Store32(memory, client + kNoclip, fly ? 1u : 0u);
        }
        flying_ = fly;
      }
      if constexpr (kPoints != 0) {
        const auto points = static_cast<int32_t>(Load32(memory, client + kPoints));
        if (On(kRich) && points >= 0 && points < 50000) {
          Store32(memory, client + kPoints, 50000u);
        }
      }
    }
  }

  void Buttons(void* context, uint8_t* memory, LauncherCommand command) {
    if (permission_ > 0 && --permission_ == 0) {
      StoreValue(memory, kPermission, own_[kPermission]);
    }
    for (int i = 0; i < kOrders && command; ++i) {
      const Order& order = orders[i];
      if (!On(order.cheat) || (order.asks && !found)) {
        continue;
      }
      cheats[order.cheat].value = 0.0f;
      if (order.asks) {
        if (!places[kPermission]) {
          continue;
        }
        if (permission_ == 0) {
          own_[kPermission] = LoadValue(memory, kPermission);
        }
        StoreValue(memory, kPermission, 1);
        permission_ = 120;                     // the game runs the command in one of its next frames
      }
      command(context, memory, order.text);
    }
  }

  uint32_t own_[kVariables]{}, set_[kVariables]{};
  bool held_[kVariables]{};
  uint64_t frames_ = 0;
  uint32_t flags_ = 0;
  int permission_ = 0;
  bool flying_ = false;
};

}  // namespace

void LauncherCheatsLaunch(uint8_t* memory) {
  game_memory = memory;
  for (const Variable& variable : variables) {
    if (variable.cheat >= 0) {
      cheats[variable.cheat].state = 0;
    }
  }
  for (int i = 0; i < kOrders; ++i) {
    if (orders[i].asks) {
      cheats[orders[i].cheat].state = 0;
    }
  }
  ApplyWrites();
}

void LauncherCheatsFrame(void* context, uint8_t* memory, LauncherCommand command) {
  static Engine engine;                        // only the thread that shows frames gets here
  engine.Frame(context, memory, command);
}

void LauncherCheatsShown() {
  wanted = true;
}
"""
