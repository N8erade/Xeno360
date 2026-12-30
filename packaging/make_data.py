"""Writes the launcher's data files from two public lists.

    python3 make_data.py GAME_PATCHES RECOMPILED_GAMES

GAME_PATCHES is a clone of github.com/xenia-canary/game-patches. Only an index of its file names goes into the launcher.
RECOMPILED_GAMES is a clone of github.com/wangxiaoxiang5599/recompiled-games-list (CC BY 4.0).
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from launcher import compat

DATA = Path(__file__).resolve().parent.parent / "launcher" / "data"


def patch_index(place: Path) -> dict[str, str]:
    index: dict[str, set] = {}
    for path in sorted(place.glob("patches/*.patch.toml")):
        head = path.read_text("utf-8-sig").partition("[[patch")[0]
        title = re.search(r'^title_id = "([0-9A-F]{8})"', head, re.M)
        if not title or re.search(r"\((?:.*[; ,])?TU ?[1-9]", path.name) or re.search(r"\(MP\)| MP\b|\.dll\)|\.exe\)|\.xex\)", path.name):
            continue                           # another version, or another program on the disc
        for media in re.findall(r'"([0-9A-F]{8})"', head[title.end():]):
            if media.strip("0"):
                index.setdefault(f"{title[1]}/{media}", set()).add(path.name)
    return {disc: names.pop() for disc, names in index.items() if len(names) == 1}      # two files for one disc is a guess


def main():
    DATA.mkdir(exist_ok=True)
    index = patch_index(Path(sys.argv[1]))
    (DATA / "patches.json").write_text(json.dumps(index, indent=0, sort_keys=True, ensure_ascii=False) + "\n", "utf-8")
    ports = compat.ports(json.loads((Path(sys.argv[2]) / "data/recompiled-games.json").read_text("utf-8")))
    (DATA / "ports.json").write_text(json.dumps(ports, indent=1, ensure_ascii=False) + "\n", "utf-8")
    print(len(index), "discs with community patches,", len(ports), "known ports")


if __name__ == "__main__":
    main()
