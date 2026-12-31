"""Repairs the C++ that the SDK writes, where it would stop with an error or not compile.

The SDK works out where every function starts and ends. For some games it cannot, and then leaves places that end the
game: a branch into the middle of another function, a label that is not there, or a jump table read the wrong way.
Nothing about the game is guessed here. Each repair does what the console does, which is to go on at that address:

* A branch to the start of a function becomes a call of it.
* A branch into the middle of a function goes to a second copy of that function, which starts at that address.
* A table jump that was not clearly understood looks at the address it jumps to, instead of at an index.

An address that is in no function at all is reported, so the launcher can have it translated as a new one.
"""
from __future__ import annotations

import bisect
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

ANY_FUNCTION = re.compile(r"^DEFINE_REX_FUNC\((\w+)\) \{$", re.M)
MAPPING = re.compile(r"SetFunction\(0x([0-9A-F]{8}), (\w+)\);")
SWITCH = re.compile(r"^\t// bctr ?\n(\tswitch \(ctx\.(r\d+)\.u32\) \{\n(.*?)^\t\}\n)", re.M | re.S)
CASE = re.compile(r"^\tcase \d+:\n(.*?)(?=^\tcase |^\tdefault:|\Z)", re.M | re.S)
TAIL = re.compile(r"\b(\w+)\(ctx, base\);")
GOTO = re.compile(r"^(\t+)((?:if \(.*\) )?)goto loc_([0-9A-F]{8});$", re.M)
OUTSIDE = re.compile(r"^(\t)(if \(.*\) )\{ /\* branch to 0x([0-9A-F]+) outside function \*/ return; \}$", re.M)
BRANCH = re.compile(r'^(\t)(if \(.*\) )REXCPU_FATAL\("Unresolved branch from 0x[0-9A-F]+ to 0x([0-9A-F]+)"\);$', re.M)
CALL = re.compile(r'^(\t)()REXCPU_FATAL\("Unresolved call from 0x[0-9A-F]+ to 0x([0-9A-F]+)"\);$', re.M)
JUMP = re.compile(r'REXCPU_FATAL\("Jump target 0x([0-9A-F]{8}) ')
LABEL = re.compile(r"^loc_([0-9A-F]{8}):$", re.M)
NEXT = re.compile(r"^\tctx\.lr = 0x([0-9A-F]+);$")
LINE = re.compile(r"^\t// (?!ERROR:|FATAL:|UNIMPLEMENTED:)(.*)$", re.M)
LOCAL = re.compile(r"(?:\t(?:REX_FUNC_PROLOGUE\(\);|(?:PPC\w+|u32) \w+\{\};)\n)*")
NULL = "detected jump to null value"
SIGNS = ('REXCPU_FATAL("', "outside function */", "\tswitch (ctx.", ".ctr.u32 != 0", ".ctr.u32 == 0", "\tgoto loc_")
KEPT = "mended.json"
COPIES = "\n// Added by the launcher: "
LOOK_BACK = 100


@dataclass
class Report:
    switches: int = 0
    branches: int = 0
    entries: list[int] = field(default_factory=list)       # places inside functions that got their own way in
    missing: list[int] = field(default_factory=list)       # addresses in no function

    def __bool__(self):
        return bool(self.switches or self.branches or self.entries)


def _digest(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


def places(body: str, start: int) -> dict[int, int]:
    """Where each instruction is in the text of a function: address -> offset."""
    found, at = {}, start
    offset = 0
    for line in body.splitlines(keepends=True):
        plain = line.rstrip("\n")
        if plain.startswith("loc_") and plain.endswith(":"):
            at = int(plain[4:-1], 16)
        elif plain.startswith("\t// "):
            if LINE.match(plain):
                found.setdefault(at, offset)
                at += 4
        elif match := NEXT.match(plain):
            at = int(match[1], 16)
        offset += len(line)
    return found


def _function(text: str, name: str) -> str:
    """The body of a function in the text of a file."""
    head = f"DEFINE_REX_FUNC({name}) {{\n"
    start = text.index(head) + len(head)
    return text[start:text.index("\n}\n", start) + 1]


def _unclear(register: str, before: str, cases: str) -> bool:
    """True unless the table jump has a plain index with a range check, which the SDK reads correctly."""
    if NULL in cases or "REXCPU_FATAL" in cases:
        return True
    lines = [line.strip() for line in LINE.findall(before[-6000:])][-30:]
    load = next((line for line in reversed(lines) if line.startswith(("lwzx ", "lbzx ", "lhzx "))), "")
    if load.startswith("lwzx ") and load.rpartition(",")[2] == register:       # an address, or an index that was multiplied
        return True
    return not any(re.match(rf"(?:cmplwi cr\d,{register},|clrlwi {register},)", line) for line in lines)


class Code:
    """The generated files of one binary."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.state = self._read_state()
        register = next(iter(sorted(self.folder.glob("*_register.cpp"))), None)
        text = self.original(register) if register else ""
        self.register = register
        self.names = {int(address, 16): name for address, name in MAPPING.findall(text)}
        self.numbers = {name: address for address, name in self.names.items()}
        self.starts = sorted(self.names)
        self.files: dict[str, Path] = {}                    # function -> its file
        self.report = Report()
        self._sources: dict[Path, str] = {}                 # as the SDK wrote them, only those that are needed
        self._bodies: dict[Path, str] = {}                  # with the repairs
        self._found: dict[str, dict[int, int]] = {}
        self._owners: dict[int, str] = {}

    # -- originals. The SDK leaves files alone when nothing changed, so what it wrote has to be kept.
    @property
    def store(self) -> Path:
        return self.folder.parent.parent / "original" / self.folder.name

    def _read_state(self) -> dict:
        try:
            return json.loads((self.store / KEPT).read_text("utf-8"))
        except (OSError, ValueError):
            return {}

    def original(self, path: Path) -> str:
        """The file as the SDK wrote it."""
        text = path.read_text("utf-8", "replace")
        kept = self.state.get(path.name)
        if kept and kept[0] == _digest(text):
            try:
                return (self.store / path.name).read_text("utf-8")
            except OSError:
                pass
        return text

    def _write(self, path: Path, source: str, text: str):
        """Replaces a file. One that ends up the same as last time also keeps its date, so it is not compiled again."""
        if text == source:
            if path.read_text("utf-8", "replace") != source:
                path.write_text(source, "utf-8")
            self.state.pop(path.name, None)
            return
        digest, before = _digest(text), self.state.get(path.name)
        if before and before[0] == digest:
            if _digest(path.read_text("utf-8", "replace")) != digest:
                path.write_text(text, "utf-8")
                os.utime(path, ns=(before[1], before[1]))
            return
        self.store.mkdir(parents=True, exist_ok=True)
        (self.store / path.name).write_text(source, "utf-8")
        path.write_text(text, "utf-8")
        self.state[path.name] = [digest, path.stat().st_mtime_ns]

    # -- the functions -------------------------------------------------------
    def owner(self, address: int) -> str:
        """The function whose code holds this address, or an empty string."""
        if address not in self._owners:
            self._owners[address] = ""
            at = bisect.bisect_right(self.starts, address) - 1
            for start in reversed(self.starts[max(0, at - LOOK_BACK):at + 1]):     # one function can lie inside another
                name = self.names[start]
                if name in self.files and address in self._places(name):
                    self._owners[address] = name
                    break
        return self._owners[address]

    def _places(self, name: str) -> dict[int, int]:
        """Where the instructions of a function are, before any repair. Empty when nothing can be added to it."""
        if name not in self._found:
            path = self.files[name]
            if path not in self._sources:
                self._sources[path] = self.original(path)
            body = _function(self._sources[path], name)
            self._found[name] = {} if "REX_SEH_TRY" in body else places(body, self.numbers[name])
        return self._found[name]

    def index(self) -> "Code":
        """Notes which file each function is in. Needed before owner()."""
        for path in sorted(self.folder.glob("*_recomp.*.cpp")):
            for match in ANY_FUNCTION.finditer(path.read_text("utf-8", "replace")):
                self.files[match[1]] = path
        return self

    def go(self, address: int) -> tuple[str, str]:
        """(declaration, call) that goes on at an address of the game."""
        if name := self.names.get(address):
            return f"DECLARE_REX_FUNC({name});", f"{name}(ctx, base);"
        if self.owner(address):
            self.entries.add(address)
            return f"REX_FUNC(launcher_at_{address:08X});", f"launcher_at_{address:08X}(ctx, base);"
        self.missing.add(address)
        return "", f"REX_CALL_INDIRECT_FUNC(0x{address:08X}u);"      # names the address when the game gets there

    # -- the work ------------------------------------------------------------
    def mend(self, extra=()) -> Report:
        """`extra` are addresses inside functions that the game also reaches through a pointer."""
        self.entries: set[int] = set()
        self.missing: set[int] = set()
        paths = sorted(self.folder.glob("*_recomp.*.cpp"))
        self.index()
        for path in paths:
            source = self._sources.get(path) or self.original(path)
            if any(sign in source for sign in SIGNS) and (text := self._mend_file(source)) != source:
                self._sources[path], self._bodies[path] = source, text
        pointers = [address for address in extra if address not in self.names and self.owner(address)]
        self.missing.update(a for a in extra if a not in self.names and a not in pointers)
        self.entries.update(pointers)
        copies: dict[str, list[int]] = {}
        for address in sorted(self.entries):
            copies.setdefault(self.owner(address), []).append(address)
        for name, addresses in copies.items():
            path = self.files[name]
            self._bodies.setdefault(path, self._sources[path])
        added = {name: self._copy(name, addresses) for name, addresses in copies.items()}
        for name, text in added.items():
            self._bodies[self.files[name]] += text
        for path in paths:
            if path in self._bodies:
                self._write(path, self._sources[path], self._bodies[path])
            elif path.name in self.state:
                text = self.original(path)
                self._write(path, text, text)
        if self.register:
            text = source = self.original(self.register)
            if pointers:
                lines = "".join(f"  registrar->SetFunction(0x{a:08X}, launcher_at_{a:08X});\n" for a in pointers)
                text = text.replace("\nvoid ", "\n" + "".join(f"REX_FUNC(launcher_at_{a:08X});\n" for a in pointers) + "\nvoid ", 1)
                end = text.rindex("}")
                text = text[:end] + lines + text[end:]
            self._write(self.register, source, text)
        if self.state or self.store.exists():
            self.store.mkdir(parents=True, exist_ok=True)
            (self.store / KEPT).write_text(json.dumps(self.state), "utf-8")
        self.report.entries, self.report.missing = sorted(self.entries), sorted(self.missing)
        return self.report

    def _mend_file(self, text: str) -> str:
        wanted: set[str] = set()

        def go(address: int) -> str:
            declaration, call = self.go(address)
            wanted.add(declaration)
            return call

        def branch(match) -> str:
            self.report.branches += 1
            tabs, condition, address = match[1], match[2], int(match[3], 16)
            if not condition:
                return f"{tabs}{go(address)}\n{tabs}return;"
            return f"{tabs}{condition}{{\n{tabs}\t{go(address)}\n{tabs}\treturn;\n{tabs}}}"

        def call(match) -> str:                              # a call comes back. A jump has its own return after it
            self.report.branches += 1
            return f"{match[1]}{go(int(match[3], 16))}"

        def switch(match, before) -> str:
            if not _unclear(match[2], before, match[3]):
                return match[0]
            self.report.switches += 1
            ways: dict[int, str] = {}
            for code in CASE.findall(match[3]):
                if NULL in code:
                    continue
                if target := re.search(r"goto loc_([0-9A-F]{8});", code):
                    ways[int(target[1], 16)] = code
                elif target := JUMP.search(code):
                    address = int(target[1], 16)
                    ways[address] = f"\t\t{go(address)}\n\t\treturn;\n"
                elif (target := TAIL.search(code)) and target[1] in self.numbers:
                    ways[self.numbers[target[1]]] = code
            cases = "".join(f"\tcase 0x{address:08X}:\n{code}" for address, code in ways.items())
            return (match[0][:match.start(1) - match.start(0)] + "\tswitch (ctx.ctr.u32) {\n" + cases
                    + "\tdefault:\n\t\tREX_CALL_INDIRECT_FUNC(ctx.ctr.u32);\n\t\treturn;\n\t}\n")

        def function(body: str) -> str:
            if "\tswitch (ctx." in body:
                parts, last = [], 0
                for match in SWITCH.finditer(body):
                    parts += [body[last:match.start()], switch(match, body[:match.start()])]
                    last = match.end()
                body = "".join(parts) + body[last:]
            if 'REXCPU_FATAL("' in body:
                body = CALL.sub(call, BRANCH.sub(branch, body))
            if "outside function */" in body:
                body = OUTSIDE.sub(branch, body)
            if "goto loc_" in body:
                labels = set(LABEL.findall(body))
                body = GOTO.sub(lambda m: m[0] if m[3] in labels else branch(m), body)
            return body

        starts = [m.start() for m in ANY_FUNCTION.finditer(text)]
        if not starts:
            return text
        pieces = [function(text[a:b]) for a, b in zip(starts, starts[1:] + [len(text)])]
        head = text[:starts[0]]
        wanted.discard("")
        if wanted:
            line = head.index("\n", head.index("#include")) + 1
            head = head[:line] + "\n" + "\n".join(sorted(wanted)) + "\n" + head[line:]
        return head + "".join(pieces)

    def _copy(self, name: str, addresses: list[int]) -> str:
        """The function once more, with a way in at each address."""
        body = _function(self._bodies[self.files[name]], name)
        where = places(body, self.numbers[name])
        labels = set(LABEL.findall(body))
        for address in sorted(addresses, key=lambda a: where[a], reverse=True):
            if f"{address:08X}" not in labels:
                body = body[:where[address]] + f"loc_{address:08X}:\n" + body[where[address]:]
        begin = LOCAL.match(body).end()
        ways = "".join(f"\tcase 0x{a:08X}: goto loc_{a:08X};\n" for a in addresses)
        inner, entry = f"launcher_inside_{name}", f"launcher_entry_{name}"
        out = (f"{COPIES}{name} again, for code that enters it somewhere else than at its start.\n"
               f"static thread_local unsigned {entry};\nstatic REX_FUNC({inner}) {{\n{body[:begin]}"
               f"\tswitch ({entry}) {{\n{ways}\tdefault: return;\n\t}}\n{body[begin:]}}}\n")
        for address in addresses:
            out += f"REX_FUNC(launcher_at_{address:08X}) {{\n\t{entry} = 0x{address:08X}u;\n\t{inner}(ctx, base);\n}}\n"
        return out


def switch_labels(folder: Path) -> set[int]:
    """Targets of the table jumps that are understood. Their tables are in the game's data, but hold no functions."""
    found = set()
    for path in Path(folder).glob("*_recomp.*.cpp"):
        found |= {int(a, 16) for a in re.findall(r"^\t\tgoto loc_([0-9A-F]{8});$", path.read_text("utf-8", "replace"), re.M)}
    return found


def mend(folder: Path, extra=()) -> Report:
    return Code(folder).mend(extra)
