"""Cheats, mouse aim, ultrawide, frame pacing and PS5 controller effects for Syndicate (2012).

Its engine is Starbreeze's own, so nothing from the Call of Duty games fits here. All places were read from the
recompiled code of one exact build, the disc's default.xex 0.0.0.2, and nothing of this is used with any other build.

- The engine is driven by a script console. The developers' own test commands are still in the program, and the ones for
  weapons ask the player's character for permission, which the finished game always refuses.
- `Refresh` is the main loop's step. `Control` receives what the player does, once or more in every step of a level, so
  it also tells who the player is and that a level runs and is not paused.
- The console version still adds the mouse to the view with the PC version's code. It only never gets any motion.
"""
from __future__ import annotations

from .pacing import source as pacing_source

FEATURES = ("aim", "pacing", "wide", "weapon")

# Name in the list, what the engine calls it.
LEVELS = (("Training 1", "S00_Tutorial1"), ("Training 2", "S00_Tutorial2"), ("Training 3", "S00_Tutorial3"),
          ("Wakeup Call", "S01_WAKEUPCALL"), ("Executive Search, part 1", "S04_EXECSEARCH_A"),
          ("Executive Search, part 2", "S04_EXECSEARCH_B"), ("Executive Search, part 3", "S04_EXECSEARCH_C"),
          ("Lily Drawl", "S05_LILYDRAWL"), ("Survey Lily, part 1", "S06_SURVEYLILY01"), ("Survey Lily, part 2", "S06_SURVEYLILY02"),
          ("La Ballena, arrival", "S07_LABALLENA_INTRO"), ("La Ballena, part 1", "S07_LABALLENA"), ("La Ballena, part 2", "S08_LABALLENA"),
          ("Downzone, part 1", "S09_DOWNZONE01"), ("Downzone, part 2", "S09_DOWNZONE02"), ("Downzone, part 3", "S11_DOWNZONE01"),
          ("Downzone, part 4", "S11_DOWNZONE02"), ("Human Resources", "S13_HUMANRESOURCES"), ("Rising Force, part 1", "S15_RISINGFORCE01"),
          ("Rising Force, part 2", "S15_RISINGFORCE02"), ("Rising Force, part 3", "S16_RISINGFORCE"), ("Datacore", "S16_DATACORE"))
STOPS = tuple((name, f"map('{id_}')") for name, id_ in LEVELS)          # where the game goes to save shaders
WEAPONS = (("Bullhammer", "bullhammer"), ("Razorback M786", "RazorbackM786"), ("TAR-39", "TAR39"), ("TAR-39 with scope", "TAR39_scoped"),
           ("UMK Mark IV", "UMKMarkIV"), ("Gauss gun", "GaussGun"), ("Kusanagi", "Kusanagi"), ("Kusanagi sniper", "Kusanagi_sniper"),
           ("CQC-11", "CQC11"), ("Swarm", "swarm"), ("LAWS", "laws"), ("Minigun", "minigun"), ("COIL", "coil"), ("Sniper rifle", "sniperrifle"),
           ("LTB-P thermite gun", "thermitegun"), ("Persuadertron", "persuader"), ("Hand grenade", "HandGrenade"),
           ("EMP grenade", "EmpHandGrenade"))
# What the buttons of a controller do here, for the list of keys.
BUTTONS = {"keybind_a": "Jump, choose in menus", "keybind_b": "Crouch, slide, back in menus", "keybind_left_shoulder": "Breach",
           "keybind_right_shoulder": "DART overlay", "keybind_dpad_up": "Menu up, D-pad action", "keybind_dpad_down": "Menu down, D-pad action",
           "keybind_dpad_left": "Menu left, D-pad action", "keybind_dpad_right": "Menu right, D-pad action"}
# (address, name, registers) of hooks between two instructions. The screen elements get a middle part of their own on a wide
# screen: the engine compares the picture with 16:9 and works out that part. The first number is the shape, the second the width.
HOOKS = ((0x824DFDCC, "launcher_syndicate_shape", ("f9",)), (0x824DFDD8, "launcher_syndicate_middle", ("f12",)))


def switches():
    from .cheats import CAMERA, CHEATS, LEVELS as LEVEL_GROUP, WORLD, Switch
    return (
        Switch("god", CHEATS, "God mode", "Nothing hurts you. Falling out of the level still can."),
        Switch("ammo", CHEATS, "Endless ammo", "Firing does not empty the magazine."),
        Switch("points", CHEATS, "Give 8 upgrade points", "Spend them in the upgrade menu.", "button"),
        Switch("speed", WORLD, "Game speed", "Slow motion below 1, fast forward above it.", "slider", (0.2, 2.0, 0.05), 1.0, "×"),
        Switch("run", WORLD, "Moving speed", "", "slider", (1.0, 3.0, 0.1), 1.0, "×"),
        Switch("fov", CAMERA, "Field of view", "Shows more around you. 1 is the game's own.", "slider", (1.0, 1.6, 0.05), 1.0, "×"),
        Switch("hud", CAMERA, "Hide or show the screen elements", "For screenshots. Press it again to bring them back.", "button"),
    ) + tuple(Switch(f"weapon_{id_}", "Get a weapon", name, "", "button") for name, id_ in WEAPONS) + tuple(
        Switch(f"go_{id_}", LEVEL_GROUP, name, "", "button") for name, id_ in LEVELS)


def source(number: dict[str, int]) -> str:
    """The C++ for launcher_fixes.cpp. `number` is the place of each switch in the list of them."""
    commands = {"points": "addupgradepoints(8)", "hud": "cl_toggleshowhud()",
                **{f"weapon_{id_}": f"cl_additem('weapon_{id_}')" for _, id_ in WEAPONS},
                **{f"go_{id_}": f"map('{id_}')" for _, id_ in LEVELS}}
    orders = "\n".join(f'    {{{number[id_]}, "{text}", {str(not id_.startswith("go_")).lower()}}},' for id_, text in commands.items() if id_ in number)
    text = GAME.replace("@ORDERS@", orders)
    for id_ in ("god", "ammo", "speed", "run", "fov"):
        text = text.replace(f"@{id_.upper()}@", str(number.get(id_, -1)))
    return pacing_source(None, before=BEFORE, hook=PRESENT, head=HEAD) + text


HEAD = """
REX_EXTERN(__imp__sub_823591A0);
REX_EXTERN(__imp__sub_82358728);
"""

# The screen is asked to show frames as soon as they are drawn. The game's own setting would wait for every second refresh.
BEFORE = """
  void Before(PPCContext& ctx, u8* base) {
    const bool on = LauncherPacing();
    if (on != active_) {
      const PPCContext saved = ctx;
      ctx.r1.u64 = (saved.r1.u32 - 0x200) & ~u32{15};
      ctx.r4.u64 = on ? 0 : 1;
      __imp__sub_82358728(ctx, base);          // changes nothing when it is so already
      ctx = saved;
      active_ = on;
    }
    const Clock::time_point now = Clock::now();
    if (tunes_ < 3 && now >= next_tune_) {     // the first shader threads end once the saved shaders are loaded
      LauncherTuneProcess();
      next_tune_ = now + std::chrono::seconds(20);
      ++tunes_;
    }
  }
"""

PRESENT = """
REX_HOOK_RAW(sub_823591A0) {
  static launcher_pacing::Pacer pacer;
  static std::mutex one_at_a_time;
  std::unique_lock lock(one_at_a_time, std::try_to_lock);
  if (lock.owns_lock()) {
    pacer.Before(ctx, base);
  }
  __imp__sub_823591A0(ctx, base);
  if (lock.owns_lock()) {
    pacer.After();
  }
}
"""

GAME = r"""
#include <algorithm>
#include <atomic>
#include <bit>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <string>
#include <string_view>
#include <rex/hid/input_system.h>
#include <rex/ui/ui_system.h>

REX_EXTERN(__imp__sub_82358628);               // reads the settings of the screen
REX_EXTERN(__imp__sub_821B2BD0);               // Refresh
REX_EXTERN(__imp__sub_821EA9F0);               // Control
REX_EXTERN(__imp__sub_82261B20);               // the test commands of the player
REX_EXTERN(__imp__sub_821B4548);               // fits the camera to the picture
REX_EXTERN(__imp__sub_824743B8);               // a camera of the level, in a scene
REX_EXTERN(__imp__sub_824DFD30);               // places the screen elements and menus
REX_EXTERN(__imp__sub_829DF580);               // works out what a camera sees
REX_EXTERN(__imp__sub_82551400);               // turns the view
REX_EXTERN(__imp__sub_82BC8180);               // reads a controller
REX_EXTERN(sub_82318090);                      // makes a text of the engine
REX_EXTERN(sub_821BBF80);                      // puts a line in the queue of the script console
bool LauncherInvertsMouse();                   // in launcher_menu.cpp
double LauncherPictureShape(double own);
void LauncherPadEvent(int what, int milliseconds);         // in launcher_pad.cpp
void LauncherPadFrame(bool playing, int health, int grenade);

namespace launcher_syndicate {

using Clock = std::chrono::steady_clock;
constexpr int kGod = @GOD@, kAmmo = @AMMO@, kSpeed = @SPEED@, kRun = @RUN@, kFov = @FOV@;
enum Event { kDry = 0, kShot = 4, kLastShot = 5, kMagazineOut = 8, kMagazineIn = 9, kMagazineInEmpty = 10 };         // as in launcher_pad.cpp

i64 Now() { return std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now().time_since_epoch()).count(); }
bool Guest(u32 address) { return address >= 0x40000000u && address < 0xC0000000u && address % 4 == 0; }
bool On(int cheat) { return cheat >= 0 && LauncherSwitch(cheat); }
f32 Value(int cheat) { return cheat >= 0 ? LauncherCheatAt(cheat).value.load() : 1.0f; }
f32 Float(u32 value) { return std::bit_cast<f32>(value); }
u32 Bits(f32 value) { return std::bit_cast<u32>(value); }

// -- the player ----------------------------------------------------------------------------------------------------
// A character keeps what the player has and is in a block of its own. A change of it has to be marked, or the game does not
// pass it on.
constexpr u32 kBlock = 512, kNumber = 5413, kHealth = 5026, kFullHealth = 5406, kFlags = 5272, kChanged = 12, kWeapon = 4972, kShared = 24;
constexpr u32 kGodMode = 0x200, kNoDamage = 0x4, kFlagsChanged = 1024, kMoving = 1700, kMovingChanged = 32768;

std::atomic<i64> played{-100000};              // when a level last took what the player does
std::atomic<int> health{100}, rounds{0}, room{0}, reserve{0};
std::atomic<u32> character{0};
std::atomic<i64> allowed{0};                   // until when the test commands may run

bool Playing(i64 within = 400) { return Now() - played < within; }

class Player {
 public:
  void Step(u8* base, u32 object) {
    const u32 block = REX_LOAD_U32(object + kBlock);
    if (!Guest(block)) {
      return;
    }
    const u8 number = REX_LOAD_U8(block + kNumber);
    const i64 now = Now();
    if (number == 255 || (number > number_ && now - played < 1000)) {
      return;                                  // not a player, or the second one
    }
    if (object != character || number != number_) {
      flags_ = 0;
      moving_ = false;
      item_ = 0;
      number_ = number;
      character = object;
    }
    played = now;
    const int full = std::max<int>(static_cast<i16>(REX_LOAD_U16(block + kFullHealth)), 1);
    health = std::clamp(static_cast<int>(static_cast<i16>(REX_LOAD_U16(block + kHealth))) * 100 / full, 0, 100);
    Weapon(base, REX_LOAD_U32(block + kWeapon));

    const u32 wanted = On(kGod) || LauncherTourRuns() ? kGodMode | kNoDamage : 0;
    const u32 flags = REX_LOAD_U32(block + kFlags);
    const u32 next = (flags & ~(flags_ & ~wanted)) | wanted;
    if (next != flags) {
      REX_STORE_U32(block + kFlags, next);
      REX_STORE_U32(block + kChanged, REX_LOAD_U32(block + kChanged) | kFlagsChanged);
    }
    flags_ = wanted;
    if (const u32 shared = REX_LOAD_U32(block + kShared); Guest(shared)) {
      Moving(base, shared);
    }
  }

 private:
  void Weapon(u8* base, u32 item) {
    const u32 magazine = Guest(item) ? REX_LOAD_U32(item + 20) : 0;
    if (!Guest(magazine)) {
      item_ = rounds = room = reserve = 0;
      return;
    }
    const int now = static_cast<i16>(REX_LOAD_U16(magazine + 8)), size = static_cast<i16>(REX_LOAD_U16(magazine + 10));
    const u32 rest = REX_LOAD_U32(magazine + 16);
    reserve = !Guest(rest) ? 0 : REX_LOAD_U8(rest + 16) != 0 ? 1 : static_cast<i16>(REX_LOAD_U16(rest + 8));
    if (item != item_) {
      item_ = item;
      if (now > 0) {
        LauncherPadEvent(kShot, 0);            // makes no sound. The trigger gets its pressure point back
      }
    } else if (now < last_) {
      LauncherPadEvent(now > 0 ? kShot : kLastShot, 0);
      if (now <= 0 && reserve > 0) {
        LauncherPadEvent(kMagazineOut, 450);   // the character reloads by itself
      }
    } else if (now > last_) {
      LauncherPadEvent(last_ > 0 ? kMagazineIn : kMagazineInEmpty, 0);
    }
    last_ = now;
    if (On(kAmmo) && size > 0 && now >= 0 && now < size) {
      REX_STORE_U16(magazine + 8, static_cast<u16>(size));
      last_ = size;
    }
    rounds = last_;
    room = size - last_;
  }

  // The game sets this speed itself, for example with a heavy weapon. What it sets last is what the cheat multiplies.
  void Moving(u8* base, u32 shared) {
    const f32 now = Float(REX_LOAD_U32(shared + kMoving));
    const bool on = On(kRun) && Value(kRun) > 1.0f;
    if (!on && !moving_) {
      return;
    }
    if (!moving_ || now != set_) {
      own_ = now;
    }
    const f32 next = on ? own_ * Value(kRun) : own_;
    if (next != now && std::isfinite(own_) && own_ >= 0.0f && own_ < 10.0f) {
      REX_STORE_U32(shared + kMoving, Bits(next));
      REX_STORE_U32(shared + kChanged, REX_LOAD_U32(shared + kChanged) | kMovingChanged);
    }
    set_ = next;
    moving_ = on;
  }

  u32 item_ = 0, flags_ = 0;
  int last_ = 0;
  u8 number_ = 255;
  bool moving_ = false;
  f32 own_ = 1.0f, set_ = 1.0f;
};

// The character answers "no" to the question whether test commands are allowed. While one of ours runs it answers "yes".
class Permission {
 public:
  Permission(u8* base, u32 object) : base_(base) {
    if (Now() > allowed || object != character) {
      return;
    }
    const u32 table = REX_LOAD_U32(object);
    constexpr u32 kQuestion = 324, kNo = 0x8299B010, kYes = 0x82E53B40;
    if (table < 0x82000000u || table >= 0x83000000u || REX_LOAD_U32(table + kQuestion) != kNo || !LauncherUnprotect(table + kQuestion, 4)) {
      return;
    }
    place_ = table + kQuestion;
    REX_STORE_U32(place_, kYes);
  }
  ~Permission() {
    if (place_ != 0) {
      u8* const base = base_;
      REX_STORE_U32(place_, 0x8299B010u);
    }
  }
  Permission(const Permission&) = delete;
  Permission& operator=(const Permission&) = delete;

 private:
  u8* base_;
  u32 place_ = 0;
};

// -- commands ------------------------------------------------------------------------------------------------------
struct Order {
  int cheat;
  const char* text;
  bool level;                                  // only makes sense while a level runs
};
constexpr Order kOrders[] = {
@ORDERS@
    {-1, "", false},
};

// Puts a line in the game's own queue, which runs it when it is safe. The text goes into unused guest stack.
void Send(PPCContext& ctx, u8* base, u32 game, std::string_view text) {
  const PPCContext saved = ctx;
  const u32 stack = saved.r1.u32, place = (stack - 0x800) & ~u32{15}, holder = place - 0x20;
  for (u32 i = 0; i < text.size() && i < 0x200; ++i) {
    REX_STORE_U8(place + i, static_cast<u8>(text[i]));
  }
  REX_STORE_U8(place + static_cast<u32>(text.size()), 0);
  ctx.r1.u64 = (stack - 0xA00) & ~u32{15};
  ctx.r3.u64 = holder;
  ctx.r4.u64 = place;
  sub_82318090(ctx, base);
  ctx.r3.u64 = game;
  ctx.r4.u64 = holder;
  sub_821BBF80(ctx, base);                     // takes the text over
  ctx = saved;
}

void Commands(PPCContext& ctx, u8* base, u32 game) {
  if (const char* const text = LauncherTourStep(Playing())) {
    Send(ctx, base, game, text);
  }
  for (const Order& order : kOrders) {
    if (!On(order.cheat)) {
      continue;
    }
    LauncherCheatAt(order.cheat).value = 0.0f;
    if (order.level && !Playing(2000)) {
      continue;
    }
    allowed = Now() + 3000;
    Send(ctx, base, game, order.text);
    LauncherNote(std::string("Launcher cheats: ") + order.text);
  }
  // The speed starts over with every level.
  static f32 sent = 1.0f;
  static u32 last = 0;
  if (character != last) {
    last = character;
    sent = 1.0f;
  }
  const f32 speed = Value(kSpeed);
  if (speed != sent && Playing()) {
    char text[64];
    std::snprintf(text, sizeof(text), "sv_set('timescale','%.2f')", static_cast<double>(speed));
    sent = speed;
    Send(ctx, base, game, text);
  }
}

// -- the shape of the picture --------------------------------------------------------------------------------------
// A camera has its angle from side to side in a 4:3 picture, the shapes of picture and pixel, and a mark that it changed.
constexpr u32 kAngle = 260, kAngleShape = 264, kPixel = 272, kPixelTurned = 276, kLeft = 316, kTop = 320, kRight = 324, kBottom = 328, kDirty = 336;
constexpr f32 kOwnShape = 16.0f / 9.0f;
std::atomic<f32> wider{1.0f};                  // how much wider than 16:9 the picture is
thread_local bool elements = false;            // the screen elements are being placed

void Widen(u8* base, u32 camera, f32 by) {
  REX_STORE_U32(camera + kPixel, Bits(by));
  REX_STORE_U32(camera + kPixelTurned, Bits(1.0f / by));
  REX_STORE_U8(camera + kDirty, 1);
}

// -- the mouse -----------------------------------------------------------------------------------------------------
class Menu {                                   // what the mouse and Escape do while no level runs
 public:
  u16 Buttons(rex::hid::IInputSystem& input) {
    const i64 now = Now();
    const bool left = input.IsButtonDown(rex::MouseButton::kLeft), right = input.IsButtonDown(rex::MouseButton::kRight);
    const bool escape = input.IsKeyDown(rex::VirtualKey::kEscape);
    if (now - last_ > 250) {                   // what is held now was pressed for something else
      wait_ = true;
      x_ = y_ = 0.0f;
      steps_ = 0;
      input.TakeWheel();
      input.TakeMotion();
    }
    last_ = now;
    wait_ = wait_ && (left || right || escape);
    const auto motion = input.TakeMotion();
    x_ = std::abs(motion.dx) > std::abs(motion.dy) ? x_ + motion.dx : x_ * 0.8f;
    y_ = std::abs(motion.dy) > std::abs(motion.dx) ? y_ + motion.dy : y_ * 0.95f;
    constexpr u16 kUp = 1, kDown = 2, kToLeft = 4, kToRight = 8, kA = 0x1000, kB = 0x2000;
    if (const i32 wheel = input.TakeWheel(); wheel != 0) {
      Step(wheel > 0 ? kUp : kDown, std::min(std::abs(wheel), 4));
    } else if (std::abs(y_) > 60.0f) {
      Step(y_ < 0.0f ? kUp : kDown, 1);
      x_ = y_ = 0.0f;
    } else if (std::abs(x_) > 130.0f) {
      Step(x_ < 0.0f ? kToLeft : kToRight, 1);
      x_ = y_ = 0.0f;
    }
    u16 buttons = 0;
    if (steps_ > 0) {                          // down for a moment, then up for a moment
      if (now - stepped_ > 110) {
        stepped_ = now;
        --steps_;
      } else if (now - stepped_ < 55) {
        buttons |= way_;
      }
    }
    if (!wait_) {
      buttons |= (left ? kA : 0) | (right || escape ? kB : 0);
    }
    return buttons;
  }

 private:
  void Step(u16 way, int count) {
    if (steps_ > 0 && way == way_) {
      steps_ = std::min(steps_ + count, 5);
      return;
    }
    way_ = way;
    steps_ = count;
    stepped_ = Now();
  }
  i64 last_ = 0, stepped_ = 0;
  f32 x_ = 0.0f, y_ = 0.0f;
  int steps_ = 0;
  u16 way_ = 0;
  bool wait_ = true;
};

bool Usable(rex::hid::IInputSystem& input) {
  const rex::ui::IUISystem* const ui = REX_UI();
  return input.GetSettings().mnk_mode.Get() && ui && ui->IsFocused() && !ui->IsExclusiveInputActive();
}

// The engine counts 65536 for a full turn, and keeps the part it has not used yet in two numbers. Its own code then slows the
// mouse down with the zoom of the weapon.
void Look(u8* base, u32 client) {
  constexpr u32 kPitch = 27656, kYaw = 27660, kHelp = 28644, kStick = 28612;
  constexpr f32 kDegrees = 0.05f, kUnits = 65536.0f / 360.0f;
  static i64 last = 0, moved = 0;
  static f32 rest_x = 0.0f, rest_y = 0.0f, help = 0.0f;
  static u32 helped = 0;                       // the client whose aim assist is off
  rex::hid::IInputSystem* const input = REX_INPUT();
  if (!input) {
    return;
  }
  auto& settings = input->GetSettings();
  const i64 now = Now();
  const bool resumed = now - last > 250;
  last = now;
  if (const f32 turn = LauncherTourTurn(Playing()); turn != 0.0f) {
    REX_STORE_U32(client + kYaw, Bits(Float(REX_LOAD_U32(client + kYaw)) + turn * kUnits));
  }
  if (settings.mnk_mode.Get() && !settings.mnk_mouse.Get()) {
    const auto motion = input->TakeMotion();
    if (!resumed && Usable(*input) && (motion.dx != 0.0f || motion.dy != 0.0f)) {      // what the mouse did in a menu does not turn the view
      const f32 scale = static_cast<f32>(settings.mnk_sensitivity.Get()) * kDegrees * kUnits;
      rest_x += motion.dx * scale;
      rest_y += motion.dy * scale * (LauncherInvertsMouse() ? -1.0f : 1.0f);
      const f32 x = std::trunc(rest_x), y = std::trunc(rest_y);
      rest_x -= x;
      rest_y -= y;
      REX_STORE_U32(client + kYaw, Bits(Float(REX_LOAD_U32(client + kYaw)) + x));
      REX_STORE_U32(client + kPitch, Bits(Float(REX_LOAD_U32(client + kPitch)) + y));
      moved = now;
    }
  }
  // The help for the stick pulls the view away from where a mouse points.
  const bool stick = REX_LOAD_U32(client + kStick) << 1 != 0 || REX_LOAD_U32(client + kStick + 4) << 1 != 0;
  const f32 own = Float(REX_LOAD_U32(client + kHelp));
  if (now - moved < 4000 && !stick) {
    if (own != 0.0f) {
      help = own;
      helped = client;
      REX_STORE_U32(client + kHelp, 0);
    }
  } else if (helped == client && own == 0.0f) {
    REX_STORE_U32(client + kHelp, Bits(help));
    helped = 0;
  }
}

// After the game has read the controller, which includes the keyboard while that is in use.
void Controller(u8* base, u32 state) {
  constexpr u16 kX = 0x4000, kY = 0x8000;
  rex::hid::IInputSystem* const input = REX_INPUT();
  if (!input || !Guest(state & ~3u)) {
    return;
  }
  static Menu menu;
  static u16 last_buttons = 0, given = 0;
  static u32 changes = 0;
  static bool pulled = false, held = false;
  static i64 turned = 0;
  auto& settings = input->GetSettings();
  const bool wanted = settings.mnk_mode.Get() && !settings.mnk_mouse.Get();
  if (wanted != held) {
    held = wanted;
    input->SetPointerMode(wanted ? rex::PointerMode::kLocked : rex::PointerMode::kFree);
  }
  u16 buttons = REX_LOAD_U16(state + 4);
  const bool trigger = REX_LOAD_U8(state + 7) > 60;
  if (Playing()) {
    if ((buttons & ~last_buttons & kX) != 0 && room > 0 && reserve > 0) {
      LauncherPadEvent(kMagazineOut, 150);
    }
    if (trigger && !pulled && rounds == 0 && reserve == 0 && room > 0) {
      LauncherPadEvent(kDry, 0);
    }
  }
  last_buttons = buttons;
  pulled = trigger;
  u16 more = 0;
  if (Playing() && wanted && Usable(*input)) {
    const i64 now = Now();
    if (input->TakeWheel() != 0 && now - turned > 300) {
      turned = now;
    }
    more = now - turned < 80 ? kY : 0;         // the wheel changes the weapon
  } else if (!Playing() && wanted && Usable(*input)) {
    more = menu.Buttons(*input);
    if (input->IsButtonDown(rex::MouseButton::kLeft)) {
      REX_STORE_U8(state + 7, 0);              // the click is a choice here, not a shot
    }
    if (input->IsButtonDown(rex::MouseButton::kRight)) {
      REX_STORE_U8(state + 6, 0);
    }
  }
  changes += more != given ? 1 : 0;            // the game looks at the state only when its number is new
  given = more;
  REX_STORE_U16(state + 4, static_cast<u16>(buttons | more));
  REX_STORE_U32(state, REX_LOAD_U32(state) + changes);
}

}  // namespace launcher_syndicate

REX_HOOK_RAW(sub_82358728) {                   // r_vsync
  if (LauncherPacing()) {
    ctx.r4.u64 = 0;
  }
  __imp__sub_82358728(ctx, base);
}

REX_HOOK_RAW(sub_82358628) {
  const u32 screen = ctx.r3.u32;
  __imp__sub_82358628(ctx, base);
  if (LauncherPacing()) {
    REX_STORE_U32(screen + 324, REX_LOAD_U32(screen + 324) & 0x7FFFFFFFu);
  }
  launcher_syndicate::wider = static_cast<f32>(LauncherPictureShape(launcher_syndicate::kOwnShape)) / launcher_syndicate::kOwnShape;
}

REX_HOOK_RAW(sub_821B2BD0) {
  const u32 game = ctx.r3.u32;
  __imp__sub_821B2BD0(ctx, base);
  launcher_syndicate::Commands(ctx, base, game);
  LauncherPadFrame(launcher_syndicate::Playing(), launcher_syndicate::health, 0);
}

REX_HOOK_RAW(sub_821EA9F0) {
  static launcher_syndicate::Player player;
  const u32 object = ctx.r3.u32;
  {
    const launcher_syndicate::Permission permission(base, object);
    __imp__sub_821EA9F0(ctx, base);
  }
  player.Step(base, object);
}

REX_HOOK_RAW(sub_82261B20) {
  const launcher_syndicate::Permission permission(base, ctx.r3.u32);
  __imp__sub_82261B20(ctx, base);
}

REX_HOOK_RAW(sub_821B4548) {
  using namespace launcher_syndicate;
  const u32 camera = ctx.r4.u32;
  __imp__sub_821B4548(ctx, base);
  const f32 by = wider, zoom = On(kFov) ? Value(kFov) : 1.0f;
  if (by <= 1.001f && zoom == 1.0f) {
    return;
  }
  const f32 angle = Float(REX_LOAD_U32(camera + kAngle));
  if (zoom != 1.0f && angle > 1.0f && angle < 170.0f) {
    constexpr f32 kHalf = 3.14159265f / 360.0f;
    REX_STORE_U32(camera + kAngle, Bits(std::atan(std::tan(angle * kHalf) * zoom) / kHalf));
  }
  Widen(base, camera, by * Float(REX_LOAD_U32(camera + kPixel)));
  const PPCContext saved = ctx;
  ctx.r3.u64 = camera;
  sub_829DF580(ctx, base);
  ctx = saved;
}

REX_HOOK_RAW(sub_824743B8) {
  using namespace launcher_syndicate;
  constexpr u32 kSetsCamera = 36;
  const u32 message = ctx.r5.u32;
  const bool camera_message = REX_LOAD_U32(message) == kSetsCamera && REX_LOAD_U32(message + 44) == 416;
  __imp__sub_824743B8(ctx, base);
  const f32 by = wider;
  if (!camera_message || by <= 1.001f || ctx.r3.u32 != 1) {
    return;
  }
  const u32 camera = REX_LOAD_U32(message + 40);
  if (std::abs(Float(REX_LOAD_U32(camera + kPixel)) - by) < 0.001f) {   // keep its height, and see more at the sides
    REX_STORE_U32(camera + kAngleShape, Bits(Float(REX_LOAD_U32(camera + kAngleShape)) / by));
    REX_STORE_U8(camera + kDirty, 1);
  }
}

REX_HOOK_RAW(sub_824DFD30) {
  launcher_syndicate::elements = launcher_syndicate::wider > 1.001f;
  __imp__sub_824DFD30(ctx, base);
  launcher_syndicate::elements = false;
}

void launcher_syndicate_shape(PPCRegister& f9) {
  f9.f64 *= launcher_syndicate::wider.load();
}

void launcher_syndicate_middle(PPCRegister& f12) {
  f12.f64 /= launcher_syndicate::wider.load();
}

REX_HOOK_RAW(sub_829DF580) {
  // The function asks itself again for a part of the picture, and does nothing without the mark.
  if (launcher_syndicate::elements && REX_LOAD_U8(ctx.r3.u32 + launcher_syndicate::kDirty) != 0) {
    launcher_syndicate::Widen(base, ctx.r3.u32, launcher_syndicate::wider);
  }
  __imp__sub_829DF580(ctx, base);
}

REX_HOOK_RAW(sub_82551400) {
  launcher_syndicate::Look(base, ctx.r3.u32);
  __imp__sub_82551400(ctx, base);
}

REX_HOOK_RAW(sub_82BC8180) {
  const u32 user = ctx.r3.u32, state = ctx.r4.u32;
  __imp__sub_82BC8180(ctx, base);
  if (user == 0 && ctx.r3.u32 == 0) {
    launcher_syndicate::Controller(base, state);
  }
}
"""
