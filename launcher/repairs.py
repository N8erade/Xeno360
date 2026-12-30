"""Finds problems in freshly recompiled code that would crash many games, and writes their fixes.

Both checks read the instruction comments that the SDK leaves in the generated C++.
"""
from __future__ import annotations

import re
from pathlib import Path

FUNCTION = re.compile(r"^DEFINE_REX_FUNC\(sub_([0-9A-F]{8})\) \{$", re.M)
COMMENT = re.compile(r"^\t// (.*)$", re.M)
NULL_JUMP = "detected jump to null value"
LOAD_FIRST = re.compile(r"// lfd f14,0\(r\d+\)")
LOAD_LAST = re.compile(r"// lfd f31,136\(r\d+\)")


SWITCH = re.compile(r"^\t// bctr ?\n\tswitch \(ctx\.(r\d+)\.u32\) \{\n(.*?)^\t\}\n", re.M | re.S)
LABEL = re.compile(r"^loc_([0-9A-F]{8}):$", re.M)
TARGET = re.compile(r"goto loc_([0-9A-F]{8});")


def scan(generated: Path) -> dict:
    """setjmp and longjmp of the C library, and tables of functions that were taken for switch statements."""
    saves, restores, jumps, functions = [], [], [], []
    for path in sorted(generated.glob("*_recomp.*.cpp")):
        text = path.read_text("utf-8", "replace")
        if not ("// bctr" in text or "f14,0(r" in text):
            continue
        starts = list(FUNCTION.finditer(text))
        for index, match in enumerate(starts):
            end = starts[index + 1].start() if index + 1 < len(starts) else len(text)
            body = text[match.end():end]
            if "// stfd f14,0(r3)" in body and "// stfd f31,136(r3)" in body and "// mfcr " in body:
                saves.append(match[1])
            elif LOAD_FIRST.search(body) and LOAD_LAST.search(body):
                restores.append(match[1])
            for switch in SWITCH.finditer(body):
                before = body[:switch.start()]
                empty = len(re.findall(r"\bcase \d+:", switch[2])) == switch[2].count(NULL_JUMP)
                if empty or _is_table_address(switch[1], before):
                    jumps.append(_address(int(match[1], 16), before))
                    functions += TARGET.findall(switch[2])
    found = {"jumps": jumps, "functions": sorted(set(functions))}
    if len(saves) == 1 and len(restores) == 1:      # anything else is a guess, so leave it alone
        found["setjmp"], found["longjmp"] = saves[0], restores[0]
    return found


def _address(start: int, before: str) -> str:
    """The address of the instruction that follows `before`, counted from the nearest label."""
    labels = list(LABEL.finditer(before))
    if labels:
        start, before = int(labels[-1][1], 16), before[labels[-1].end():]
    return f"{start + 4 * len(COMMENT.findall(before)):08X}"


def _is_table_address(register: str, before: str) -> bool:
    """True when the value that is switched on is the address of the table, not an index into it."""
    code = [line.strip() for line in COMMENT.findall(before)]
    for index in range(len(code) - 1, -1, -1):
        name, _, operands = code[index].partition(" ")
        if operands.split(",")[0] != register or name.startswith(("st", "cmp")):
            continue
        parts = operands.split(",")
        if name != "addi" or len(parts) != 3:
            return False
        high = next((line for line in reversed(code[:index]) if line.partition(" ")[2].split(",")[0] == parts[1]), "")
        return high.startswith("lis ")
    return False


def manifest(found: dict) -> str:
    out = ["# Written by the launcher from what it found in this game's code."]
    if found.get("functions"):
        out += ["", "[functions]"] + [f"0x{address} = {{}}" for address in found["functions"]]
    for address in found.get("jumps", []):
        out += ["", "[[midasm_hook]]", f"address = 0x{address}", f'name = "launcher_jump_{address}"',
                'registers = ["ctx"]', "return = true"]
    return "\n".join(out) + "\n"


def source(found: dict) -> str:
    if not found.get("jumps"):
        return ""
    out = ["", "#include <rex/kernel/title_runtime.h>", "#include <rex/ppc/hook.h>", "",
           "// These jump to whatever function the game looked up, as the console does."]
    for address in found["jumps"]:
        out += [f"void launcher_jump_{address}(PPCContext& ctx) {{",
                "  ctx.r1.u64 += rex::ppc::kRedZone;",
                "  rex::ppc::ResolveFunction(ctx.ctr.u32)(ctx, REX_RUNTIME()->GetMembase().GetBase());",
                "  ctx.r1.u64 -= rex::ppc::kRedZone;", "}"]
    return "\n".join(out) + "\n"
