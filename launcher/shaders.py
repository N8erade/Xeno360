"""The shaders a game has used so far. The runtime saves them and prepares all of them when the game starts."""
from __future__ import annotations

import shutil
import struct
from pathlib import Path


def place(game) -> Path:
    """One folder for each title, outside the game's own, so it survives removing the game and adding it again."""
    return game.folder.parent.parent / "shader-cache" / (game.source.title_id or game.id)


def adopt(game):
    """Takes over what an earlier launcher kept among the saves."""
    old, new = game.folder / "saves" / "cache" / "shaders", place(game) / "shaders"
    if old.is_dir() and not new.exists():
        new.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copytree(old, new)
        except OSError:                          # a partial copy would look like a full one
            shutil.rmtree(new, ignore_errors=True)


def count(game) -> int:
    total = 0
    for root in (place(game) / "shaders", game.folder / "saves" / "cache" / "shaders"):
        files = list(root.glob("shareable/*.xsh"))
        for path in files:
            try:
                data = path.read_bytes()
            except OSError:
                continue
            at = 8                               # then for each shader: hash, size in words, words
            while at + 12 <= len(data):
                at += 12 + 4 * (struct.unpack_from("<I", data, at + 8)[0] & 0x7FFFFFFF)
                total += at <= len(data)
        if files:
            break
    return total


def clear(game):
    for root in (place(game) / "shaders", game.folder / "saves" / "cache" / "shaders"):
        if root.exists():
            shutil.rmtree(root)
