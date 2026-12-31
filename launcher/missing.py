"""Stand-ins for console functions that a game names and the SDK does not have.

Without them the program could not be linked, so the game would not start at all. Most of these are rarely or never
called. One that is called reports success with nothing in it, and says so once in the game's log.
"""
from __future__ import annotations

import re

SYMBOL = r"((?:__imp__|sub_|rexshim_)\w+)"
UNDEFINED = (re.compile(rf"undefined symbol: {SYMBOL}"),                       # lld
             re.compile(rf"unresolved external symbol {SYMBOL}"),              # Microsoft's linker
             re.compile(rf"undefined reference to [`']{SYMBOL}'"))            # GNU ld


def names(lines: list[str]) -> list[str]:
    """The functions that the linker did not find."""
    return sorted({match[1] for line in lines for rule in UNDEFINED for match in rule.finditer(line)})


def source(symbols: list[str]) -> str:
    out = ["// Written by the launcher: console functions this game names and the SDK does not have.", ""]
    for name in symbols:
        out += [f"REX_EXTERN({name}) {{", "  static bool said = false;", "  if (!said) {", "    said = true;",
                f'    REXCPU_WARN("{name} is not available, so it does nothing");', "  }", "  ctx.r3.u64 = 0;", "}", ""]
    return "\n".join(out)
