"""Turns single PowerPC instructions into C++ for a hook, so a patch made for an emulator works in recompiled code.

A recompiled game has no instructions left to overwrite. A hook runs in front of the original one instead: it does
what the new instruction would do, then skips the old one. Only instructions whose meaning is certain are translated.
"""
from __future__ import annotations

import re
import struct
from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    """`code` runs in the hook. `goes` says what follows it: next, return, or jump to `target`. A call names its target too.
    A test jumps when the C++ condition in `code` holds, and otherwise goes on with the next instruction."""
    code: str
    goes: str = "next"             # next, return, jump, test
    target: int = 0


def _signed(value: int, bits: int) -> int:
    return value - (1 << bits) if value >> (bits - 1) & 1 else value


LOADS = {32: ("u64", "Load<u32>"), 34: ("u64", "Load<u8>"), 40: ("u64", "Load<u16>")}
STORES = {36: "u32", 38: "u8", 44: "u16"}
CR_BITS = ("lt", "gt", "eq", "so")


def _condition(bo: int, bi: int) -> str | None:
    if bo & 0b10100 == 0b10100:
        return "true"
    if bo & 0b00100 == 0:                      # also counts ctr down
        return None
    return f"{'' if bo & 0b01000 else '!'}ctx.cr{bi >> 2}.{CR_BITS[bi & 3]}"


def translate(word: int, address: int) -> Step | None:
    """What an instruction does, or None when this does not know it for certain."""
    op, rd, ra, rb = word >> 26, word >> 21 & 31, word >> 16 & 31, word >> 11 & 31
    imm, low, extended, record = _signed(word & 0xFFFF, 16), word & 0xFFFF, word >> 1 & 0x3FF, word & 1
    r, f = "ctx.r{}".format, "ctx.f{}".format
    base = f"{r(ra)}.u32 + " if ra else ""
    if word == 0x60000000:
        return Step("")
    if op in (14, 15):                         # addi, addis
        value = imm << 16 if op == 15 else imm
        return Step(f"{r(rd)}.s64 = {f'{r(ra)}.s64 + ' if ra else ''}{value};")
    if op in (24, 25, 26, 27):                 # ori, oris, xori, xoris
        return Step(f"{r(ra)}.u64 = {r(rd)}.u64 {'|' if op < 26 else '^'} {low << 16 if op & 1 else low}ull;")
    if op == 7:
        return Step(f"{r(rd)}.s64 = {r(ra)}.s64 * {imm};")
    if op in (10, 11) and not word >> 21 & 3:  # cmplwi, cmpwi
        field = f"ctx.cr{word >> 23 & 7}"
        return Step(f"{field}.Compare<u32>({r(ra)}.u32, {low}u, ctx.xer);" if op == 10 else
                    f"{field}.Compare<i32>({r(ra)}.s32, {imm}, ctx.xer);")
    if op in LOADS:
        kind, load = LOADS[op]
        return Step(f"{r(rd)}.{kind} = {load}(base, {base}{imm});")
    if op in STORES:
        return Step(f"Store<{STORES[op]}>(base, {base}{imm}, {r(rd)}.{STORES[op]});")
    if op == 48:
        return Step(f"{f(rd)}.f64 = std::bit_cast<f32>(Load<u32>(base, {base}{imm}));")
    if op == 50:
        return Step(f"{f(rd)}.u64 = Load<u64>(base, {base}{imm});")
    if op == 52:
        return Step(f"Store<u32>(base, {base}{imm}, std::bit_cast<u32>(static_cast<f32>({f(rd)}.f64)));")
    if op == 54:
        return Step(f"Store<u64>(base, {base}{imm}, {f(rd)}.u64);")
    if op == 21 and not record:                # rlwinm
        shift, begin, end = rb, word >> 6 & 31, word >> 1 & 31
        mask = (0xFFFFFFFF >> begin) & (0xFFFFFFFF << (31 - end) & 0xFFFFFFFF) if begin <= end else (
            (0xFFFFFFFF >> begin) | (0xFFFFFFFF << (31 - end) & 0xFFFFFFFF))
        if begin > end:                        # the wrapped form also touches the high half
            return None
        return Step(f"{r(ra)}.u64 = std::rotl({r(rd)}.u32, {shift}) & {mask}u;")
    if op == 31 and not record:
        two = {266: f"{r(rd)}.u64 = {r(ra)}.u64 + {r(rb)}.u64;", 40: f"{r(rd)}.s64 = {r(rb)}.s64 - {r(ra)}.s64;",
               444: f"{r(ra)}.u64 = {r(rd)}.u64 | {r(rb)}.u64;", 28: f"{r(ra)}.u64 = {r(rd)}.u64 & {r(rb)}.u64;",
               316: f"{r(ra)}.u64 = {r(rd)}.u64 ^ {r(rb)}.u64;"}.get(extended)
        if two:
            return Step(two)
        if extended in (0, 32) and not word >> 21 & 3:
            field, kind = f"ctx.cr{word >> 23 & 7}", "i32" if extended == 0 else "u32"
            part = "s32" if extended == 0 else "u32"
            return Step(f"{field}.Compare<{kind}>({r(ra)}.{part}, {r(rb)}.{part}, ctx.xer);")
    if op == 59 and not record:
        rc, small = word >> 6 & 31, word >> 1 & 31
        a, b, c = f"{f(ra)}.f64", f"{f(rb)}.f64", f"{f(rc)}.f64"
        text = {18: f"{a} / {b}", 20: f"{a} - {b}", 21: f"{a} + {b}", 25: f"{a} * {c}"}.get(small)
        if text and (rc == 0 if small != 25 else rb == 0):
            return Step(f"{f(rd)}.f64 = static_cast<f32>({text});")
    if op == 63 and extended == 72 and not record:
        return Step(f"{f(rd)}.f64 = {f(rb)}.f64;")
    if op == 18 and not word & 2:              # b, bl
        target = (address + _signed(word & 0x3FFFFFC, 26)) & 0xFFFFFFFF
        return Step(f"Call(ctx, base, 0x{target:08X}u);", "next", target) if word & 1 else Step("", "jump", target)
    if op == 16 and not word & 3:              # bc
        test = _condition(rd, ra)
        target = (address + _signed(word & 0xFFFC, 16)) & 0xFFFFFFFF
        if test:
            return Step("", "jump", target) if test == "true" else Step(test, "test", target)
    if word == 0x4E800020:
        return Step("", "return")
    return None


REGISTERS = {"lwz": 32, "lbz": 34, "lhz": 40, "stw": 36, "stb": 38, "sth": 44, "lfs": 48, "lfd": 50, "stfs": 52, "stfd": 54}
IMMEDIATES = {"addi": 14, "addis": 15, "mulli": 7}
LOGICAL = {"ori": 24, "oris": 25, "xori": 26, "xoris": 27}
BRANCHES = {"blt": (12, 0), "bgt": (12, 1), "beq": (12, 2), "bso": (12, 3), "bge": (4, 0), "ble": (4, 1), "bne": (4, 2), "bns": (4, 3)}


def assemble(text: str, address: int) -> int | None:
    """The machine word of an instruction as the SDK writes it, for the kinds a patch changes a part of."""
    name, _, rest = text.strip().partition(" ")
    parts = [p for p in rest.split(",") if p]
    try:
        if name in REGISTERS and (found := re.fullmatch(r"(-?\d+)\(r(\d+)\)", parts[1])):
            return REGISTERS[name] << 26 | int(parts[0][1:]) << 21 | int(found[2]) << 16 | int(found[1]) & 0xFFFF
        if name in ("li", "lis"):
            return (14 if name == "li" else 15) << 26 | int(parts[0][1:]) << 21 | int(parts[1]) & 0xFFFF
        if name in IMMEDIATES:
            return IMMEDIATES[name] << 26 | int(parts[0][1:]) << 21 | int(parts[1][1:]) << 16 | int(parts[2]) & 0xFFFF
        if name in LOGICAL:
            return LOGICAL[name] << 26 | int(parts[1][1:]) << 21 | int(parts[0][1:]) << 16 | int(parts[2]) & 0xFFFF
        if name in ("cmpwi", "cmplwi"):
            field = int(parts.pop(0)[2:]) if parts[0].startswith("cr") else 0
            return (11 if name == "cmpwi" else 10) << 26 | field << 23 | int(parts[0][1:]) << 16 | int(parts[1]) & 0xFFFF
        plain = name.rstrip("+-")
        if plain in BRANCHES:
            field = int(parts.pop(0)[2:]) if parts[0].startswith("cr") else 0
            distance = int(parts[0], 16) - address
            if not -0x8000 <= distance < 0x8000:
                return None
            bo, bit = BRANCHES[plain]
            return 16 << 26 | bo << 21 | (field * 4 + bit) << 16 | distance & 0xFFFC
        if name in ("b", "bl"):
            return 18 << 26 | (int(parts[0], 16) - address) & 0x3FFFFFC | (name == "bl")
        if name == "nop":
            return 0x60000000
        if name == "blr":
            return 0x4E800020
    except (IndexError, ValueError):
        pass
    return None


def words(data: bytes) -> list[int]:
    return list(struct.unpack(f">{len(data) // 4}I", data))
