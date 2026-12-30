"""Finds functions in recompiled code by their shape, so a fix still lands after a title update moved the code.

`shapes` looks for functions known from one build of a game. `aim` looks for the function that turns the
player's view in Call of Duty games of the console generation, and `aim_source` adds the mouse to it.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from . import pacing
from .repairs import COMMENT, FUNCTION

IMMEDIATE = {"lis", "addis", "addi", "ori", "lwz", "lwzu", "lfs", "lfd", "lbz", "lhz", "stw", "stfs", "stb", "sth"}
NUMBER = re.compile(r"-?\b\d+\b(?!\))")
MEMORY = re.compile(r"^(\w+),(-?\d+)\((r\d+)\)$")


def _shape(line: str) -> str:
    """An instruction without the parts that change when code or data moves."""
    name, _, operands = line.strip().partition(" ")
    if name.startswith("b") and "lr" not in name and "ctr" not in name:
        return name
    if name in IMMEDIATE and "(r1)" not in operands and ",r1," not in operands:
        operands = NUMBER.sub("N", operands)
    return f"{name} {operands}"


def fingerprint(lines: list[str]) -> str:
    return hashlib.sha1("\n".join(map(_shape, lines)).encode()).hexdigest()


def functions(generated: Path):
    """(address, instructions) of every function."""
    for path in sorted(Path(generated).glob("*_recomp.*.cpp")):
        text = path.read_text("utf-8", "replace")
        starts = list(FUNCTION.finditer(text))
        for index, match in enumerate(starts):
            end = starts[index + 1].start() if index + 1 < len(starts) else len(text)
            yield match[1], COMMENT.findall(text, match.end(), end)


def scan(generated: Path, wanted: dict[str, str]) -> dict:
    """`wanted` maps the address in the build a fix was written for to that function's fingerprint."""
    names = {print_: address for address, print_ in wanted.items()}
    hits: dict[str, list[str]] = {}
    aims, small, presents, commands = [], {}, [], []
    for address, lines in functions(generated):
        shape = fingerprint(lines)
        if name := names.get(shape):
            hits.setdefault(name, []).append(address)
        if shape in pacing.PRESENTS:
            presents.append((address, pacing.PRESENTS[shape]))
        elif shape in pacing.COMMANDS:
            commands.append(address)
        if len(lines) < 400:
            small[address] = lines
        if 25 < len(lines) < 80 and (found := _aim(lines)):
            aims.append((address, found))
    result = {"shapes": {name: found[0] for name, found in hits.items() if len(found) == 1}}
    if len(aims) == 1:
        address, found = aims[0]
        calls = found.pop("calls")
        zoom = next((z for z in (_zoom(small.get(c, [])) for c in calls) if z), 0)
        result["aim"] = {"address": address, "zoom": zoom, **found}
    if len(presents) == 1 and len(commands) == 1:
        result["pacing"] = {"present": presents[0][0], "interval": presents[0][1], "commands": commands[0]}
    return result


def _aim(lines: list[str]) -> dict | None:
    """The view function: copies the view's pitch and yaw from its input (r3) to its output (r4), looks up the
    player's aim assist state in a table, and unless that is switched off runs each aim assist step on both."""
    code = [line.strip().partition(" ")[::2] for line in lines]
    test = next((i for i, (name, _) in enumerate(code[:30]) if name == "beq"), None)
    if test is None:
        return None
    alias, high, constants = {"r3": "in", "r4": "out"}, {}, []
    loads, stores, words, stride = {}, {}, set(), 0
    for name, operands in code[:test]:
        parts = operands.split(",")
        if name in ("bl", "bctrl"):
            if loads:                               # only the register saving helper comes first
                return None
            continue
        if memory := MEMORY.match(operands):
            value, offset, base = memory[1], int(memory[2]), alias.get(memory[3])
            if name == "lfs" and base == "in":
                loads[value] = offset
            elif name == "stfs" and base == "out" and value in loads:
                stores[offset] = loads[value]
            elif name == "lwz" and base == "in":
                words.add(offset)
        if name == "mr" and parts[1] in alias:
            alias[parts[0]] = alias[parts[1]]
            continue
        if name == "mulli":
            stride = int(parts[2])
        elif name == "lis":
            high[parts[0]] = int(parts[1])
        elif name == "addi" and parts[1] in high:
            constants.append(((high[parts[1]] << 16) + int(parts[2])) & 0xFFFFFFFF)
        if not name.startswith(("st", "cmp")) and parts[0] in alias:
            del alias[parts[0]]
    if set(stores) != {0, 4} or stores[4] - stores[0] != 12 or stride < 256 or len(constants) != 1:
        return None
    client = stores[0] + 36
    calls = [operands[2:].upper() for name, operands in code[test:] if name == "bl"]
    if client not in words or len(calls) < 4:
        return None
    return {"client": client, "state": f"{constants[0]:08X}", "stride": stride, "calls": calls}


def _zoom(lines: list[str]) -> int:
    """The state's field of view scale. The step that turns the view by the stick keeps its two turn rates
    side by side, and multiplies both by the scale, which lies 12 bytes before them."""
    stores, loads = {}, {}
    for line in lines:
        name, _, operands = line.strip().partition(" ")
        if name in ("stfs", "lfs") and (memory := MEMORY.match(operands)):
            (stores if name == "stfs" else loads).setdefault(memory[3], set()).add(int(memory[2]))
    for base, offsets in stores.items():
        for offset in sorted(offsets):
            if offset >= 16 and offset + 4 in offsets and offset - 12 in loads.get(base, ()):
                return offset - 12
    return 0


# 1.0 on the launcher's sensitivity slider turns the view by this many degrees for each step of the mouse.
AIM_SOURCE = """
#include <bit>
#include <chrono>
#include <rex/hid/input_system.h>
#include <rex/ppc/hook.h>
#include <rex/ui/ui_system.h>

REX_EXTERN(__imp__sub_@ADDRESS@);
bool LauncherInvertsMouse();                   // in launcher_menu.cpp

// The game works out the view from the controller, then the motion of the mouse is added to its pitch and yaw.
static void LauncherAddMouse(u8* base, u32 output, u32 state) {
  using Clock = std::chrono::steady_clock;
  constexpr f32 kDegrees = 0.05f;
  static Clock::time_point last{};
  static bool held = false;

  rex::hid::IInputSystem* device = REX_INPUT();
  if (!device) {
    return;
  }
  auto& settings = device->GetSettings();
  const bool wanted = settings.mnk_mode.Get() && !settings.mnk_mouse.Get();
  if (wanted != held) {
    held = wanted;
    device->SetPointerMode(wanted ? rex::PointerMode::kLocked : rex::PointerMode::kFree);
  }
  if (!wanted) {
    return;
  }
  const auto motion = device->TakeMotion();
  const Clock::time_point now = Clock::now();
  const bool resumed = now - last > std::chrono::milliseconds(250);
  last = now;
  const rex::ui::IUISystem* ui = REX_UI();
  if (resumed || (ui && ui->IsExclusiveInputActive()) || (motion.dx == 0.0f && motion.dy == 0.0f)) {
    return;                                    // what the mouse did in a menu does not turn the view
  }
  const f32 vertical = LauncherInvertsMouse() ? -1.0f : 1.0f;
  f32 scale = static_cast<f32>(settings.mnk_sensitivity.Get()) * kDegrees;
  if constexpr (@ZOOM@u != 0) {                // looking down the sights slows the turn, as the stick does
    const f32 zoom = std::bit_cast<f32>(REX_LOAD_U32(state + @ZOOM@u));
    if (zoom > 0.02f && zoom < 1.5f) {
      scale *= zoom;
    }
  }
  const f32 pitch = std::bit_cast<f32>(REX_LOAD_U32(output)) + motion.dy * scale * vertical;
  const f32 yaw = std::bit_cast<f32>(REX_LOAD_U32(output + 4)) - motion.dx * scale;
  REX_STORE_U32(output, std::bit_cast<u32>(pitch));
  REX_STORE_U32(output + 4, std::bit_cast<u32>(yaw));
}

REX_HOOK_RAW(sub_@ADDRESS@) {
  const u32 output = ctx.r4.u32;
  const u32 client = REX_LOAD_U32(ctx.r3.u32 + @CLIENT@u);
  __imp__sub_@ADDRESS@(ctx, base);
  if (client == 0) {                           // the first player. A second one uses a controller
    LauncherAddMouse(base, output, 0x@STATE@u);
  }
}
"""


def aim_source(found: dict) -> str:
    text = AIM_SOURCE
    for key, value in found.items():
        text = text.replace(f"@{key.upper()}@", str(value))
    return text
