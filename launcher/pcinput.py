"""Keyboard and mouse the way the PC version of the game has them, for World at War and Modern Warfare 3.

The console version of the engine still holds the PC's own input code, which nothing calls there: the commands behind the
keys, looking around with the mouse, and menus that take a pointer. The code below feeds them.

- In a level a key sends the game the command that the PC version binds to it, such as `+leanleft`. The motion of the mouse
  goes into the buffer that the engine's own mouse code reads, so sensitivity, scopes and mounted guns work as on the PC.
- In a menu there is a pointer. The engine's own functions tell which line it is on and select that line.
- Where the game names a button, such as "Press X to reload", it gets the name of the key while the keyboard is in use.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Action:
    """Something the player can do. The commands are the ones of the PC version's own list of keys."""
    id: str
    label: str
    command: str               # "+x" is held as long as the key, others are sent once
    keys: str                  # what the launcher starts with
    names: tuple[str, ...] = ()        # other commands the game's messages use for the same thing


ACTIONS = (
    Action("forward", "Move forward", "+forward", "W"),
    Action("back", "Move back", "+back", "S"),
    Action("left", "Move left", "+moveleft", "A"),
    Action("right", "Move right", "+moveright", "D"),
    Action("attack", "Fire", "+attack", "LMB"),
    Action("aim", "Aim down the sights, while held", "+speed_throw", "RMB", ("+throw", "+toggleads_throw", "toggleads")),
    Action("aim_toggle", "Aim down the sights, on and off", "+toggleads_throw", ""),
    Action("reload", "Reload", "+reload", "R"),
    Action("use", "Use, pick up, open", "+activate", "F", ("+usereload",)),
    Action("jump", "Jump, stand up", "+gostand", "Space", ("+moveup",)),
    Action("crouch", "Crouch", "togglecrouch", "C", ("gocrouch", "raisestance", "+stance")),
    Action("prone", "Lie down", "toggleprone", "LCtrl", ("goprone", "lowerstance", "+prone")),
    Action("sprint", "Sprint, hold your breath", "+breath_sprint", "LShift", ("+sprint", "+holdbreath")),
    Action("melee", "Melee", "+melee", "V,MMB", ("+melee_breath",)),
    Action("frag", "Grenade", "+frag", "G"),
    Action("smoke", "Special grenade", "+smoke", "4,Mouse4"),
    Action("lean_left", "Lean left", "+leanleft", "Q"),
    Action("lean_right", "Lean right", "+leanright", "E"),
    Action("next", "Next weapon", "weapnext", "1,WheelDown"),
    Action("previous", "Previous weapon", "weapprev", "2,WheelUp"),
    Action("slot3", "Equipment, left on the D-pad", "+actionslot 3", "5"),
    Action("slot4", "Equipment, right on the D-pad", "+actionslot 4", "6"),
    Action("slot2", "Equipment, down on the D-pad", "+actionslot 2", "7"),
    Action("slot1", "Equipment, up on the D-pad", "+actionslot 1", "N"),
    Action("scores", "Objectives, scores", "+scores", "Tab", ("togglescores",)),
)

# Functions of the engine by shape, see engine.fingerprint. The first two changed with the last title update.
SHAPES = {
    "frame": ("f820a81f31c448af41cd60ddccd555a1275f6c17", "79c82c0d5628a107678cd5a3c1e00210ea90831e"),     # reads the controllers
    "event": ("c366ddedf495495e29f24dc9fa5fd241eb1523cc", "366b8b676b3b3cad42cbd4be9839e05577c84a12"),     # a button went down or up
    "look": ("b62bd756de37e1f0c2231c99e2ac8377db8d10e7",),              # turns the view by the mouse
    "motion": ("d1d102582b25381369e297ae00ec994e9aeee09e",),            # takes the motion out of its buffer
    "catcher": ("19d7f2ab1f79952429f0a9ae167fffbb26aefb40",),           # who gets the keys: the level or a menu
    "menu": ("b6a0a6a10e6ab91abf7be3e58017941de03960c7",),              # the menu in front
    "focus": ("044846d10c451d229fe656620100ce342429db18",),             # selects a line
    "inside": ("318a40ee272272bdbbaadf1e7fb6d49fcdab6c4e",),            # whether a point is inside a rectangle
    "usable": ("2df7fb6599ea25ab07538de99e1ec1dfb1ec7a71",),            # whether a line can be selected now
    "row": ("b68409402e570bfecd3497e091f10eaa5ab74b87",),               # draws a row, and asks for the menus of a player first
    "pick": ("",),                                                      # selects a row of a list, see `locate`
    "hint": ("2e61f146324a86a27aa045675e8f91a796ef1fec",),              # the name of the button for a command
}
# Modern Warfare 3 has the same functions in a later form. It reads the controllers with the same code.
LATER = {
    "frame": SHAPES["frame"],
    "event": ("6cf7eddc8e65d216a691c6597a019883c7c37857",),
    "look": ("747e7e2dff97e55e46d8b925f04db7f1edf07bb6",),
    "motion": ("482d21d4d9966f9ce7ab50a1c2d99958eae3c089",),
    "catcher": ("7c8e672a342d3167c1225c0465103168891d1aa8",),
    "menu": ("66f812c6345e0d2718043d5caf8eeaff91134d71",),
    "focus": ("410de6e7350cffcdaa7c1a98fe30eee83a5df2e6",),
    "usable": ("df41af9e91a373c6c8078dbd8968017d7d438313",),
    "pick": ("9477d74e8e42d2c03db23abf3735ab141ac93699",),
    "clock": ("4f1d862e872481c2b4db203b51a2a102aa5d9784",),
    "layout": ("f55b4b13bebf91dd37e5f85b77025afc8faf1152",),            # puts a rectangle where it belongs on the screen
    "places": ("",),                                                    # keeps the screen's own size for it, see `locate`
    "keyed": ("d030507c15c20bb419039659b071e163ab79222b",),             # hands a key to the menus
    "hint": ("",),
}
NAMES = {shape: name for name, shapes in SHAPES.items() for shape in shapes if shape}
LATER_NAMES = {shape: name for name, shapes in LATER.items() for shape in shapes if shape}
CALL = re.compile(r"^bl 0x([0-9a-fA-F]+)$")


def _calls(code: list[str]) -> list[str]:
    return [m[1].upper() for line in code if (m := CALL.match(line))]


def _pair(code: list[str], first: str, second: str) -> int:
    """The number made by a `lis` and the `ori`, `addi` or load after it that uses it."""
    high = {}
    for line in code:
        name, _, operands = line.partition(" ")
        parts = operands.split(",")
        if name == "lis":
            high[parts[0]] = int(parts[1]) << 16
        elif name == second and second == "ori" and parts[1] in high and parts[0] == first:
            return (high[parts[1]] | int(parts[2])) & 0xFFFFFFFF
        elif name == second and second == "addi" and parts[1] in high and parts[0] == first:
            return (high[parts[1]] + int(parts[2])) & 0xFFFFFFFF
        elif name == second and second == "lwz" and (m := re.match(r"(-?\d+)\((r\d+)\)$", parts[1])) and m[2] in high and parts[0] == first:
            return (high[m[2]] + int(m[1])) & 0xFFFFFFFF
    return 0


def is_pick(lines: list[str]) -> bool:
    """Item_ListBox_SetCursorPos(player, item, rows that fit, row). Small, and it keeps the row at item + (player + 96) * 4."""
    code = [line.strip() for line in lines]
    return (35 > len(code) > 20 and "mr r31,r6" in code and "mr r29,r4" in code and "addi r11,r30,96" in code
            and "stwx r31,r10,r29" in code and "lfs f1,380(r29)" in code)


def name(shape: str, lines: list[str]) -> list[str]:
    """What a function is, in either game."""
    names = [f"1 {NAMES[shape]}"] if shape in NAMES else ["1 pick"] if is_pick(lines) else []
    return names + ([f"2 {LATER_NAMES[shape]}"] if shape in LATER_NAMES else ["2 hint"] if _is_text(lines) else
                    ["2 places"] if _is_places(lines) else [])


def _is_text(lines: list[str]) -> bool:
    """Key_GetBindingText(player, command, two texts of 128 characters, ...)."""
    code = [line.strip() for line in lines]
    return 55 > len(code) > 35 and "mr r28,r6" in code and "stb r11,128(r31)" in code and "addi r29,r31,128" in code


def _is_places(lines: list[str]) -> bool:
    """Sets up the picture of each player: records of 108 bytes, two of them."""
    code = [line.strip() for line in lines]
    return len(code) < 45 and "addi r31,r31,108" in code and "addi r9,r29,216" in code


def locate(found: dict[str, list[tuple[str, list[str]]]]) -> dict:
    """`found` holds the functions of each name. All of them have to be there exactly once."""
    for number, shapes, finish in ((1, SHAPES, _first), (2, LATER, _later)):
        parts = {n: found.get(f"{number} {n}", ()) for n in shapes}
        if all(len(hits) == 1 for hits in parts.values()):
            code = {n: [line.strip() for line in hits[0][1]] for n, hits in parts.items()}
            result = {"form": number, **finish({n: hits[0][0] for n, hits in parts.items()}, code)}
            return result if all(result.values()) else {}
    return {}


def _first(places: dict, code: dict) -> dict:
    result = {n: address for n, address in places.items() if n not in ("motion", "row")}
    row, frame = _calls(code["row"]), _calls(code["frame"])
    result["menus"], result["clock"] = row[2] if len(row) > 2 else "", frame[2] if len(frame) > 2 else ""
    result["players"] = _pair(code["look"], "r11", "lwz")
    result["index"], result["dx"], result["dy"] = (_pair(code["motion"], register, "ori") for register in ("r9", "r10", "r11"))
    return result


def _later(places: dict, code: dict) -> dict:
    result = {n: address for n, address in places.items() if n not in ("motion", "places", "keyed")}
    result["menus"] = _pair(code["keyed"], "r29", "addi")
    result["place"] = _pair(code["places"], "r29", "addi")
    result["players"] = _pair(code["look"], "r28", "addi")
    result["index"], result["dx"], result["dy"] = 20, 1, 3               # the start of the record, as the shape of `motion` says
    return result


def key_settings() -> list[tuple[str, str, str, str]]:
    """(name of the setting, what it does, a remark, the keys) as settings.KEYS has them."""
    return [(f"launcher.key_{a.id}", a.label, "", a.keys) for a in ACTIONS]


def declarations() -> str:
    """The settings, for the class in ingame.py."""
    return "\n".join(f'  REX_SETTING(std::string, key_{a.id}, {json.dumps(a.keys)}, {json.dumps(a.label)});' for a in ACTIONS)


def getters() -> str:
    lines = "\n".join(f"    case {number}: return Settings().key_{a.id}.Get();" for number, a in enumerate(ACTIONS))
    return "std::string LauncherKeys(int action) {\n  switch (action) {\n" + lines + "\n    default: return {};\n  }\n}\n"


def source(found: dict) -> str:
    rows = "\n".join(f"    {{{json.dumps(a.command)}, {{{', '.join(json.dumps(n) for n in (a.command, *a.names))}}}}}," for a in ACTIONS)
    text = SOURCE.replace("@ACTIONS@", rows).replace("@COUNT@", str(len(ACTIONS)))
    for mark, piece in PIECES[found["form"]].items():
        text = text.replace(f"@{mark}@", piece)
    for key, value in found.items():
        text = text.replace(f"@{key.upper()}@", str(value))
    return text


SOURCE = r"""
#include <algorithm>
#include <atomic>
#include <bit>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <optional>
#include <string>
#include <string_view>
#include <vector>
#include <rex/hid/input_system.h>
#include <rex/logging/log_category.h>
#include <rex/ppc/hook.h>
#include <rex/ui/ui_event.h>
#include <rex/ui/ui_system.h>
#include <rex/utility.h>

REX_EXTERN(__imp__sub_@FRAME@);
REX_EXTERN(__imp__sub_@LOOK@);
REX_EXTERN(__imp__sub_@HINT@);
REX_EXTERN(sub_@EVENT@);
REX_EXTERN(sub_@CATCHER@);
REX_EXTERN(sub_@MENU@);
REX_EXTERN(sub_@FOCUS@);
@MORE_FUNCTIONS@
REX_EXTERN(sub_@USABLE@);
REX_EXTERN(sub_@PICK@);
REX_EXTERN(sub_@CLOCK@);
std::string LauncherKeys(int action);          // in launcher_menu.cpp
std::string LauncherKeyShown(const std::string& key);
bool LauncherPcInput();
bool LauncherPcHints();
bool LauncherInvertsMouse();
double LauncherPcSensitivity();
double LauncherShownShape();                   // of the picture, 0 when it fills the window

namespace launcher_pc {

using Clock = std::chrono::steady_clock;
using Function = void (*)(PPCContext&, u8*);

struct Action {
  const char* command;
  std::vector<const char*> names;              // what the game's messages call it
};
const std::vector<Action>& Actions() {
  static const std::vector<Action> actions = {
@ACTIONS@
  };
  return actions;
}
constexpr int kActions = @COUNT@;

// The buttons of a controller, by the engine's own numbers for keys.
enum Key { kA = 1, kB = 2, kX = 3, kY = 4, kLeftShoulder = 5, kRightShoulder = 6, kStart = 14, kUp = 20, kDown = 21, kLeft = 22, kRight = 23,
           kPrevious = 156, kNext = 157 };
// A line of a menu and what it holds, by the engine's own layout.
@OFFSETS@
constexpr u32 kList = 6, kSlider = 10, kYesNo = 11, kMulti = 12, kChoice = 13;
constexpr u32 kFocused = 2, kHorizontal = 0x200000;
constexpr u32 kKeyNumber = 200;                // above every real button, so a controller and a key do not release each other

bool Guest(u32 address) { return address >= 0x40000000u && address < 0xC0000000u && address % 4 == 0; }

struct Bound {                                 // one key of the keyboard or the mouse
  rex::VirtualKey key = rex::VirtualKey::kNone;
  rex::MouseButton button = rex::MouseButton::kNone;
  int wheel = 0;
};

Bound Parse(const rex::hid::IInputSystem& input, std::string_view name) {
  constexpr std::pair<const char*, rex::MouseButton> kButtons[] = {
      {"LMB", rex::MouseButton::kLeft}, {"RMB", rex::MouseButton::kRight}, {"MMB", rex::MouseButton::kMiddle},
      {"Mouse4", rex::MouseButton::kX1}, {"Mouse5", rex::MouseButton::kX2}};
  Bound bound;
  for (const auto& [text, button] : kButtons) {
    if (name == text) {
      bound.button = button;
      return bound;
    }
  }
  if (name == "WheelUp" || name == "WheelDown") {
    bound.wheel = name == "WheelUp" ? 1 : -1;
    return bound;
  }
  bound.key = input.ParseVirtualKey(name);
  return bound;
}

std::atomic<bool> by_keyboard{false};          // what the player touched last
std::atomic<i64> looked{0};                    // when the game last asked where the player looks

i64 Now() { return std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now().time_since_epoch()).count(); }

// A quick click can begin and end between two frames. The window tells of every one, so none is lost.
class Taps final : public rex::ui::IUIEventListener {
 public:
  void OnUIEvent(const rex::ui::UIEvent&) override {}
  void OnInputEvent(rex::InputEvent& event) override {
    if (event.handled) {
      return;
    }
    if (event.type == rex::InputEvent::Type::kKeyDown && !event.repeat && static_cast<size_t>(event.key) < 256) {
      keys_[static_cast<size_t>(event.key)] = true;
    } else if (event.type == rex::InputEvent::Type::kButtonDown && static_cast<size_t>(event.button) < 5) {
      buttons_[static_cast<size_t>(event.button)] = true;
    }
  }
  // What went down since the last frame.
  void Take() {
    for (size_t i = 0; i < 256; ++i) {
      key[i] = keys_[i].exchange(false);
    }
    for (size_t i = 0; i < 5; ++i) {
      button[i] = buttons_[i].exchange(false);
    }
  }
  bool key[256]{}, button[5]{};

 private:
  std::atomic<bool> keys_[256]{}, buttons_[5]{};
};

class Input {
 public:
  void Frame(PPCContext& ctx, u8* base) {
    auto* const input = REX_INPUT();
    auto* const ui = REX_UI();
    if (!input || !ui) {
      return;
    }
    if (!taps_) {
      taps_ = new Taps;                        // both live as long as the program
      new rex::ScopeGuard(ui->AddEventListener(*taps_));
    }
    taps_->Take();
    const PPCContext saved = ctx;
    ctx.r1.u64 = (saved.r1.u32 - 0xC00) & ~u32{15};
    stack_ = ctx.r1.u32;
    const bool on = LauncherPcInput();
    const bool blocked = !on || !ui->IsFocused() || ui->IsExclusiveInputActive();
    const bool was_menu = menu_;
    menu_ = !blocked && Call(sub_@CATCHER@, ctx, base, 0, 16) != 0;
    if (on) {
      Settings(ctx, base, *input);
    }
    Device(*input, blocked);
    Mode(*input, on, blocked);
    const i32 wheel = blocked ? 0 : input->TakeWheel();
    if (menu_ != was_menu) {                   // Escape that opened the menu must not close it as well
      ReleaseMenu(ctx, base);
      fresh_ = true;
    }
    if (blocked) {
      Release(ctx, base);
      ReleaseMenu(ctx, base);
      fresh_ = true;                           // what is held now was pressed for something else
    } else if (menu_) {
      Release(ctx, base);
      Menu(ctx, base, *input, wheel);
    } else {
      menu_shown_ = 0;
      Play(ctx, base, *input, wheel);
    }
    ctx = saved;
  }

  // The motion since the last frame goes where the engine's own window code put it on a PC.
  void Look(PPCContext& ctx, u8* base) {
    const i64 now = Now();
    const bool resumed = now - looked > 250;
    looked = now;
    auto* const input = REX_INPUT();
    if (!input || @SECOND_PLAYER@ || !LauncherPcInput() || menu_) {
      return;
    }
    const auto motion = input->TakeMotion();
    const auto* const ui = REX_UI();
    const u32 player = @PLAYER@;
    if (resumed || !Guest(player) || !ui || ui->IsExclusiveInputActive() || !ui->IsFocused()) {
      rest_x_ = rest_y_ = 0.0f;
      return;                                  // what the mouse did in a menu does not turn the view
    }
    rest_x_ += motion.dx;
    rest_y_ += LauncherInvertsMouse() ? -motion.dy : motion.dy;
    const auto x = static_cast<i32>(rest_x_), y = static_cast<i32>(rest_y_);
    rest_x_ -= static_cast<f32>(x);
    rest_y_ -= static_cast<f32>(y);
    const u32 side = REX_LOAD_U32(player + @INDEX@u) & 1;
    const u32 dx = player + (@DX@u + side) * 4, dy = player + (@DY@u + side) * 4;
    REX_STORE_U32(dx, REX_LOAD_U32(dx) + static_cast<u32>(x));
    REX_STORE_U32(dy, REX_LOAD_U32(dy) + static_cast<u32>(y));
  }

  // The name of the key for a command, for the game's own messages.
  static std::string Name(std::string_view command) {
    if (!LauncherPcInput() || !LauncherPcHints() || !by_keyboard) {
      return {};
    }
    for (int i = 0; i < kActions; ++i) {
      for (const char* name : Actions()[static_cast<size_t>(i)].names) {
        if (command == name) {
          const std::string keys = LauncherKeys(i);
          const std::string first = keys.substr(0, keys.find(','));
          if (!first.empty()) {
            return LauncherKeyShown(first);
          }
        }
      }
    }
    return {};
  }

 private:
  static u32 Call(Function function, PPCContext& ctx, u8* base, u32 a = 0, u32 b = 0, u32 c = 0, u32 d = 0, u32 e = 0, u32 f = 0, u32 g = 0,
                  f64 x = 0.0, f64 y = 0.0) {
    const PPCContext before = ctx;
    ctx.r3.u64 = a;
    ctx.r4.u64 = b;
    ctx.r5.u64 = c;
    ctx.r6.u64 = d;
    ctx.r7.u64 = e;
    ctx.r8.u64 = f;
    ctx.r9.u64 = g;
    ctx.f1.f64 = x;
    ctx.f2.f64 = y;
    function(ctx, base);
    const u32 result = ctx.r3.u32;
    ctx = before;
    return result;
  }

  void Command(PPCContext& ctx, u8* base, std::string_view text) {
    const PPCContext before = ctx;
    launcher_pacing::Command(ctx, base, text);
    ctx = before;
  }

  // Keys can change while the game runs. They are read again now and then.
  void Settings(PPCContext& ctx, u8* base, rex::hid::IInputSystem& input) {
    const i64 now = Now();
    if (now < next_read_) {
      return;
    }
    next_read_ = now + 500;
    for (int i = 0; i < kActions; ++i) {
      std::string text = LauncherKeys(i);
      if (text == texts_[i] && read_) {
        continue;
      }
      texts_[i] = text;
      bound_[i].clear();
      std::string_view rest = texts_[i];
      while (!rest.empty()) {
        const size_t end = std::min(rest.find(','), rest.size());
        if (end > 0) {
          bound_[i].push_back(Parse(input, rest.substr(0, end)));
        }
        rest.remove_prefix(std::min(end + 1, rest.size()));
      }
    }
    read_ = true;
    // The game's own mouse settings, once a level runs. Its profile can hold others.
    const double sensitivity = LauncherPcSensitivity();
    if (now - looked < 250 && (sensitivity != sent_sensitivity_ || now > next_send_)) {
      char text[64];
      std::snprintf(text, sizeof(text), "sensitivity %.2f\n", sensitivity);
      Command(ctx, base, text);
      Command(ctx, base, "m_filter 0\n");
      sent_sensitivity_ = sensitivity;
      next_send_ = now + 60000;
    }
  }

  bool Held(const rex::hid::IInputSystem& input, rex::VirtualKey key) const {
    return input.IsKeyDown(key) || (static_cast<size_t>(key) < 256 && taps_->key[static_cast<size_t>(key)]);
  }
  bool Held(const rex::hid::IInputSystem& input, rex::MouseButton button) const {
    return input.IsButtonDown(button) || (static_cast<size_t>(button) < 5 && taps_->button[static_cast<size_t>(button)]);
  }
  bool Down(const rex::hid::IInputSystem& input, const Bound& bound) const {
    return bound.button != rex::MouseButton::kNone ? Held(input, bound.button) : bound.key != rex::VirtualKey::kNone && Held(input, bound.key);
  }

  // Which of the two the player uses. The messages and the pointer follow it.
  void Device(rex::hid::IInputSystem& input, bool blocked) {
    if (blocked) {
      return;
    }
    if (input.IsAnyKeyDown() || input.IsAnyButtonDown() || input.TakePointerMoved() || std::abs(input.PeekMotion().dx) + std::abs(input.PeekMotion().dy) > 3.0f) {
      by_keyboard = true;
      return;
    }
    if (const auto pad = input.GetState(0)) {
      const rex::hid::PadState& state = pad->state;
      constexpr int kMoved = 12000;
      if (static_cast<u32>(state.buttons) != 0 || state.left_trigger > 60 || state.right_trigger > 60 || std::abs(static_cast<int>(state.thumb_lx)) > kMoved ||
          std::abs(static_cast<int>(state.thumb_ly)) > kMoved || std::abs(static_cast<int>(state.thumb_rx)) > kMoved || std::abs(static_cast<int>(state.thumb_ry)) > kMoved) {
        by_keyboard = false;
      }
    }
  }

  void Mode(rex::hid::IInputSystem& input, bool on, bool blocked) {
    const auto wanted = !on || blocked ? rex::PointerMode::kFree
                        : !menu_       ? (Now() - looked < 250 ? rex::PointerMode::kLocked : rex::PointerMode::kHidden)
                        : by_keyboard  ? rex::PointerMode::kFree
                                       : rex::PointerMode::kHidden;
    if (!mode_ || *mode_ != wanted) {
      mode_ = wanted;
      input.SetPointerMode(wanted);
    }
  }

  // -- in a level ---------------------------------------------------------------------------------------------------
  void Send(PPCContext& ctx, u8* base, int action, bool down) {
    const char* const command = Actions()[static_cast<size_t>(action)].command;
    char text[128];
    if (command[0] == '+') {                   // as the engine writes it: the command, a key, the time
      const u32 time = Call(sub_@CLOCK@, ctx, base);
      std::snprintf(text, sizeof(text), "%c%s %d %u 0.000\n", down ? '+' : '-', command + 1, static_cast<int>(kKeyNumber) + action, time);
    } else if (down) {
      std::snprintf(text, sizeof(text), "%s\n", command);
    } else {
      return;
    }
    Command(ctx, base, text);
  }

  void Play(PPCContext& ctx, u8* base, rex::hid::IInputSystem& input, i32 wheel) {
    const bool level = Now() - looked < 250;
    const bool any = Held(input, rex::VirtualKey::kEscape) || Held(input, rex::VirtualKey::kReturn) || Held(input, rex::VirtualKey::kSpace) ||
                     Held(input, rex::MouseButton::kLeft);
    wait_ = any && (fresh_ || wait_);          // until everything from before is up
    Button(ctx, base, kStart, !wait_ && Held(input, rex::VirtualKey::kEscape));
    // Logos, films and the title wait for a button.
    const bool go_on = !level && !wait_ && (Held(input, rex::VirtualKey::kReturn) || Held(input, rex::VirtualKey::kSpace) ||
                                  Held(input, rex::MouseButton::kLeft));
    Button(ctx, base, kA, go_on);
    for (int i = 0; i < kActions; ++i) {
      bool down = false;
      int turns = 0;
      for (const Bound& bound : bound_[i]) {
        down = down || Down(input, bound);
        turns += bound.wheel != 0 && wheel * bound.wheel > 0 ? std::abs(wheel) : 0;
      }
      if (fresh_) {
        ignored_[i] = down;
      }
      ignored_[i] = ignored_[i] && down;       // counts again once it was up
      down = down && !ignored_[i] && level;
      if (down != held_[i]) {
        held_[i] = down;
        Send(ctx, base, i, down);
      }
      for (int turn = 0; turn < std::min(turns, 3) && level; ++turn) {
        Send(ctx, base, i, true);
        Send(ctx, base, i, false);
      }
    }
    fresh_ = false;
  }

  void Release(PPCContext& ctx, u8* base) {
    for (int i = 0; i < kActions; ++i) {
      if (held_[i]) {
        held_[i] = false;
        Send(ctx, base, i, false);
      }
    }
  }

  // -- in a menu ----------------------------------------------------------------------------------------------------
  // Hands the engine a button of the controller, which every menu understands.
  void Button(PPCContext& ctx, u8* base, int key, bool down) {
    const auto place = std::ranges::find(buttons_, key);
    if (down == (place != buttons_.end())) {
      return;
    }
    if (down) {
      buttons_.push_back(key);
    } else {
      buttons_.erase(place);
    }
    Call(sub_@EVENT@, ctx, base, 0, 0, static_cast<u32>(key), down ? 1 : 0, Call(sub_@CLOCK@, ctx, base));
  }

  void Tap(PPCContext& ctx, u8* base, int key) {
    Button(ctx, base, key, true);
    Button(ctx, base, key, false);
  }

  void ReleaseMenu(PPCContext& ctx, u8* base) {
    while (!buttons_.empty()) {
      Button(ctx, base, buttons_.back(), false);
    }
  }

  static bool Points(const rex::PointerState& pointer, f32& x, f32& y) {
    if (!pointer.has_position || pointer.window_width == 0 || pointer.window_height == 0) {
      return false;
    }
    const auto width = static_cast<f32>(pointer.window_width), height = static_cast<f32>(pointer.window_height);
    f32 left = 0.0f, top = 0.0f, wide = width, high = height;
    if (const auto shape = static_cast<f32>(LauncherShownShape()); shape > 0.0f) {          // there can be black bars
      wide = std::min(width, height * shape);
      high = std::min(height, width / shape);
      left = (width - wide) / 2;
      top = (height - high) / 2;
    }
    x = std::clamp((pointer.x - left) / wide, 0.0f, 1.0f) * 640.0f;                         // the size every menu is laid out for
    y = std::clamp((pointer.y - top) / high, 0.0f, 1.0f) * 480.0f;
    return true;
  }

  bool Inside(PPCContext& ctx, u8* base, u32 rect, f32 x, f32 y) {
@INSIDE_BODY@
  }

  // The line under the pointer. The smallest one wins when several lie on top of each other.
  u32 Under(PPCContext& ctx, u8* base, u32 menu, f32 x, f32 y) {
    const u32 count = REX_LOAD_U32(menu + kItemCount), items = REX_LOAD_U32(menu + kItems);
    usable_ = 0;
    u32 best = 0;
    f32 smallest = 1.0e9f;
    if (count > 1024 || !Guest(items)) {
      return 0;
    }
    for (u32 i = 0; i < count; ++i) {
      const u32 item = REX_LOAD_U32(items + i * 4);
      if (!Guest(item) || Call(sub_@USABLE@, ctx, base, 0, item) == 0) {
        continue;
      }
      ++usable_;
      const f32 size = std::bit_cast<f32>(REX_LOAD_U32(item + kRect + 8)) * std::bit_cast<f32>(REX_LOAD_U32(item + kRect + 12));
      if (size > 0.0f && size < smallest && Inside(ctx, base, item + kRect, x, y)) {
        smallest = size;
        best = item;
      }
    }
    return best;
  }

  // The row of a list under the pointer, or -1.
  int Row(PPCContext& ctx, u8* base, u32 item, f32 x, f32 y, u32& fits) {
    const u32 list = REX_LOAD_U32(item + kData);
    if (!Guest(list)) {
      return -1;
    }
    const bool across = (REX_LOAD_U32(item + kStaticFlags) & kHorizontal) != 0;
    const f32 step = std::bit_cast<f32>(REX_LOAD_U32(list + (across ? 36 : 40)));
    const f32 length = std::bit_cast<f32>(REX_LOAD_U32(item + kRect + (across ? 8 : 12)));
    if (!(step > 1.0f) || !(length > 0.0f)) {
      return -1;
    }
    fits = static_cast<u32>(std::clamp(length / step, 1.0f, 200.0f));
    const u32 rect = stack_ + 0x100;           // a copy that is as large as one row
    for (u32 i = 0; i < 6; ++i) {
      REX_STORE_U32(rect + i * 4, REX_LOAD_U32(item + kRect + i * 4));
    }
    const f32 start = std::bit_cast<f32>(REX_LOAD_U32(rect + (across ? 0 : 4)));
    REX_STORE_U32(rect + (across ? 8 : 12), std::bit_cast<u32>(step));
    for (u32 i = 0; i < fits; ++i) {
      REX_STORE_U32(rect + (across ? 0 : 4), std::bit_cast<u32>(start + step * static_cast<f32>(i)));
      if (Inside(ctx, base, rect, x, y)) {
        return static_cast<int>(REX_LOAD_U32(list) + i);
      }
    }
    return -1;
  }

  void Menu(PPCContext& ctx, u8* base, rex::hid::IInputSystem& input, i32 wheel) {
    using rex::MouseButton;
    using rex::VirtualKey;
    const u32 menus = @MENUS_NOW@;
    const u32 menu = Guest(menus) ? Call(sub_@MENU@, ctx, base, menus) : 0;
    const bool opened = menu != menu_shown_;
    menu_shown_ = menu;

    f32 x = 0.0f, y = 0.0f;
    const bool there = Points(input.GetPointer(), x, y) && Guest(menu);
    const bool moved = there && by_keyboard && (std::abs(x - x_) + std::abs(y - y_) > 0.05f || opened);
    u32 item = 0;
    if (there) {
@POINTER@      item = Under(ctx, base, menu, x, y);
      if (moved && item != 0 && (REX_LOAD_U32(item + kDynamicFlags) & kFocused) == 0) {
        Call(sub_@FOCUS@, ctx, base, menus, item, 0, 0, 0, 0, 0, x, y);
      }
      x_ = x;
      y_ = y;
    }

    const bool left = Held(input, MouseButton::kLeft), right = Held(input, MouseButton::kRight);
    const bool clicked = left && !left_, back = right && !right_;       // a click that opened the menu is still held
    left_ = left;
    right_ = right;
    const u32 kind = item != 0 ? REX_LOAD_U32(item + kKind) : 0;
    const bool changes = kind == kSlider || kind == kYesNo || kind == kMulti || kind == kChoice;
    bool press = false;
    if (clicked && !fresh_) {
      u32 fits = 1;
      const int row = kind == kList ? Row(ctx, base, item, x, y, fits) : -1;
      if (row >= 0 && static_cast<u32>(row) != REX_LOAD_U32(item + kRow)) {                 // the first click selects, the second one opens
        Call(sub_@PICK@, ctx, base, 0, item, fits, static_cast<u32>(row));
      } else if (changes) {
        Tap(ctx, base, kNext);
      } else {
        press = item != 0 || usable_ == 0;     // a page without lines waits for any button
      }
    }
    if (back && !fresh_) {
      Tap(ctx, base, changes ? kPrevious : kB);
    }
    if (press) {
      Tap(ctx, base, kA);
    }
    for (int turn = 0; turn < std::min(std::abs(wheel), 4); ++turn) {
      Tap(ctx, base, changes ? (wheel > 0 ? kNext : kPrevious) : wheel > 0 ? kUp : kDown);
    }
    constexpr std::pair<VirtualKey, int> kKeys[] = {
        {VirtualKey::kEscape, kB}, {VirtualKey::kBack, kB}, {VirtualKey::kReturn, kA}, {VirtualKey::kSpace, kA}, {VirtualKey::kUp, kUp},
        {VirtualKey::kDown, kDown}, {VirtualKey::kLeft, kLeft}, {VirtualKey::kRight, kRight}, {VirtualKey::kW, kUp}, {VirtualKey::kS, kDown},
        {VirtualKey::kA, kLeft}, {VirtualKey::kD, kRight}, {VirtualKey::kX, kX}, {VirtualKey::kY, kY}, {VirtualKey::kQ, kLeftShoulder},
        {VirtualKey::kE, kRightShoulder}, {VirtualKey::kTab, kStart}};
    for (const int button : {kA, kB, kX, kY, kLeftShoulder, kRightShoulder, kStart, kUp, kDown, kLeft, kRight}) {
      bool down = false;
      for (const auto& [key, to] : kKeys) {
        down = down || (to == button && Held(input, key));
      }
      Button(ctx, base, button, down && (!fresh_ || std::ranges::find(buttons_, button) != buttons_.end()));
    }
    fresh_ = fresh_ && (input.IsAnyKeyDown() || input.IsAnyButtonDown());
  }

  Taps* taps_ = nullptr;
  std::string texts_[kActions];
  std::vector<Bound> bound_[kActions];
  bool held_[kActions]{}, ignored_[kActions]{};
  std::vector<int> buttons_;
  std::optional<rex::PointerMode> mode_;
  i64 next_read_ = 0, next_send_ = 0;
  double sent_sensitivity_ = 0.0;
  u32 stack_ = 0, menu_shown_ = 0, usable_ = 0;
  f32 rest_x_ = 0.0f, rest_y_ = 0.0f, x_ = -1.0f, y_ = -1.0f;
  bool menu_ = false, read_ = false, fresh_ = true, wait_ = false, left_ = false, right_ = false;
};

Input& TheInput() {
  static Input input;                          // only the game's main thread uses it
  return input;
}

}  // namespace launcher_pc

REX_HOOK_RAW(sub_@FRAME@) {
  __imp__sub_@FRAME@(ctx, base);
  launcher_pc::TheInput().Frame(ctx, base);
}

REX_HOOK_RAW(sub_@LOOK@) {
  launcher_pc::TheInput().Look(ctx, base);
  __imp__sub_@LOOK@(ctx, base);
}

REX_HOOK_RAW(sub_@HINT@) {
  const u32 command = ctx.r4.u32, out = ctx.r5.u32;
  std::string name;
  for (u32 i = 0; i < 48 && command != 0 && REX_LOAD_U8(command + i) != 0; ++i) {
    name += static_cast<char>(REX_LOAD_U8(command + i));
  }
  const std::string key = launcher_pc::Input::Name(name);
  if (key.empty()) {
    __imp__sub_@HINT@(ctx, base);
    return;
  }
  for (u32 i = 0; i <= key.size(); ++i) {
    REX_STORE_U8(out + i, i < key.size() ? static_cast<u8>(key[i]) : 0);
  }
@HINT_END@  ctx.r3.u64 = 1;                              // one key does this
}
"""


PIECES = {
    1: {
        "MORE_FUNCTIONS": "REX_EXTERN(sub_@MENUS@);\nREX_EXTERN(sub_@INSIDE@);",
        "OFFSETS": """constexpr u32 kRect = 4, kKind = 268, kData = 400, kRow = 384, kStaticFlags = 76, kDynamicFlags = 80, kItemCount = 176, kItems = 308;
constexpr u32 kPointerX = 16, kPointerY = 20;""",
        "SECOND_PLAYER": "ctx.r3.u32 != 0",
        "PLAYER": "REX_LOAD_U32(@PLAYERS@u)",
        "MENUS_NOW": "Call(sub_@MENUS@, ctx, base, 0)",
        "INSIDE_BODY": "    return Call(sub_@INSIDE@, ctx, base, 0, rect, 0, 0, 0, 0, 0, x, y) != 0;",
        "POINTER": """      REX_STORE_U32(menus + kPointerX, std::bit_cast<u32>(x));
      REX_STORE_U32(menus + kPointerY, std::bit_cast<u32>(y));
""",
        "HINT_END": "",
    },
    2: {
        "MORE_FUNCTIONS": "REX_EXTERN(sub_@LAYOUT@);",
        "OFFSETS": "constexpr u32 kRect = 4, kKind = 260, kData = 396, kRow = 380, kStaticFlags = 68, kDynamicFlags = 72, kItemCount = 180, kItems = 184;",
        "SECOND_PLAYER": "false",
        "PLAYER": "@PLAYERS@u",
        "MENUS_NOW": "@MENUS@u",
        # This one has no function for it, but the one that every line is drawn with.
        "INSIDE_BODY": """    constexpr u32 kPlace = @PLACE@u;
    const auto number = [base](u32 at) { return std::bit_cast<f32>(REX_LOAD_U32(at)); };
    const u32 copy = stack_ + 0x140;
    for (u32 i = 0; i < 4; ++i) {
      REX_STORE_U32(copy + i * 4, REX_LOAD_U32(rect + i * 4));
    }
    Call(sub_@LAYOUT@, ctx, base, kPlace, copy, copy + 4, copy + 8, copy + 12, REX_LOAD_U8(rect + 16), REX_LOAD_U8(rect + 17));
    const f32 at_x = number(kPlace + 24) + x / 640.0f * number(kPlace + 32), at_y = number(kPlace + 28) + y / 480.0f * number(kPlace + 36);
    return at_x >= number(copy) && at_x <= number(copy) + number(copy + 8) && at_y >= number(copy + 4) && at_y <= number(copy + 4) + number(copy + 12);""",
        "POINTER": "",
        "HINT_END": "  REX_STORE_U8(out + 128, 0);                  // the second key\n",
    },
}
