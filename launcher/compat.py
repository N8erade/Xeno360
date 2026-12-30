"""Which games work, from three places: this PC, reports of other players, and known PC versions of single games.

Reports are issues on the project's page with a fixed title, so the list grows without anyone keeping it. Nothing is
sent by itself: sharing a result opens a filled-in page in the browser, and the player presses the button there.
The known PC versions come from github.com/wangxiaoxiang5599/recompiled-games-list (CC BY 4.0), in short form.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
from collections import Counter
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from . import VERSION, net
from .update import REPOSITORY

DATA = Path(__file__).parent / "data"
PORTS = "https://raw.githubusercontent.com/wangxiaoxiang5599/recompiled-games-list/main/data/recompiled-games.json"
PORTS_PAGE = "https://github.com/wangxiaoxiang5599/recompiled-games-list"
TESTED = f"https://raw.githubusercontent.com/{REPOSITORY}/main/launcher/data/tested.json"
REPORTS = f"https://api.github.com/repos/{REPOSITORY}/issues?state=all&per_page=100&page="
NEW_REPORT = f"https://github.com/{REPOSITORY}/issues/new?"
FRESH = 12 * 3600                              # seconds a downloaded list counts as new

# id, name, what it means. Best first.
RATINGS = (
    ("great", "Great", "Plays from start to finish without real problems"),
    ("good", "Playable", "Plays, with smaller problems"),
    ("starts", "Starts", "Gets into the game, but something important is broken"),
    ("broken", "Does not work", "Crashes, or never gets into the game"),
)
NAMES = {key: name for key, name, _ in RATINGS}
ORDER = {key: place for place, (key, _, _) in enumerate(RATINGS)}
STAGES = {"Working": ("port_working", "PC version works"), "Beta": ("port_beta", "PC version in beta"),
          "Early": ("port_early", "PC version started")}
TITLE = re.compile(r"^Compatibility: (.{1,80}) \[([0-9A-F]{8})\] (Great|Playable|Starts|Does not work)$")


@dataclass(frozen=True)
class Entry:
    name: str
    status: str                # a rating, or port_working, port_beta, port_early
    label: str
    note: str = ""
    title_id: str = ""
    url: str = ""
    source: str = ""           # here, players, port
    reports: int = 0
    rexglue: bool = False

    @property
    def order(self) -> tuple:
        place = {"great": 0, "good": 1, "port_working": 2, "port_beta": 3, "starts": 4, "port_early": 5, "broken": 6}[self.status]
        return (place, -self.rexglue, plain(self.name))


def plain(name: str) -> str:
    """A game's name without what differs between lists."""
    name = re.sub(r"\(.*?\)|\[.*?\]", " ", name.lower().replace("&", "and"))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", name).split())


def ports(rows: list[dict]) -> list[dict]:
    """The Xbox 360 part of the public list, in short form."""
    out = []
    for row in rows:
        if "Xbox 360" not in str(row.get("console")) or row.get("stage") not in STAGES or row.get("method") != "Static recompilation":
            continue
        url = str(row.get("url") or "")
        out.append({"name": _line(row.get("game"), 80), "stage": row["stage"], "project": _line(row.get("project"), 80),
                    "url": url if url.startswith("https://") else "", "rexglue": "rexglue" in str(row.get("note")).lower(),
                    "platforms": [_line(p, 20) for p in row.get("platforms") or ()][:6]})
    return [row for row in out if row["name"]]


def _line(text, limit: int) -> str:
    return " ".join("".join(c for c in str(text or "") if c.isprintable()).split())[:limit]


def reports(issues: list[dict]) -> dict[str, dict]:
    """Votes from issue titles in the launcher's own form. One vote for each person and game."""
    votes: dict[str, dict] = {}
    for issue in issues:
        found = TITLE.fullmatch(str(issue.get("title", "")).strip())
        if not found or "pull_request" in issue:
            continue
        who = str((issue.get("user") or {}).get("login", issue.get("number")))
        key = next(k for k, name in NAMES.items() if name == found[3])
        entry = votes.setdefault(found[2], {"name": _line(found[1], 80), "by": {}})
        entry["by"].setdefault(who, key)       # newest first, so a later report of the same person counts
    out = {}
    for title_id, entry in votes.items():
        count = Counter(entry["by"].values())
        best = max(count.values())             # with a tie, the more careful answer
        rating = max((k for k, n in count.items() if n == best), key=ORDER.get)
        out[title_id] = {"name": entry["name"], "rating": rating, "reports": sum(count.values())}
    return out


@lru_cache(4)
def _shipped(name: str) -> tuple:
    return tuple(json.loads((DATA / name).read_text("utf-8")))


def _cache(home: Path) -> Path:
    return home / "compatibility.json"


def stale(home: Path) -> bool:
    try:
        return time.time() - _cache(home).stat().st_mtime > FRESH
    except OSError:
        return True


def refresh(home: Path):
    """Gets all three lists. One that cannot be reached keeps what was there before."""
    known, problems = _stored(home), []

    def get(key, work):
        try:
            known[key] = work()
        except Exception as error:             # offline, moved, or not what was expected
            problems.append(str(error))

    def all_reports():
        issues = []
        for page in (1, 2, 3):
            part = json.loads(net.read(REPORTS + str(page)))
            issues += part
            if len(part) < 100:
                break
        return reports(issues)
    get("ports", lambda: ports(json.loads(net.read(PORTS))))
    get("tested", lambda: [r for r in json.loads(net.read(TESTED)) if r.get("rating") in NAMES])
    get("reports", all_reports)
    if len(problems) < 3:
        home.mkdir(parents=True, exist_ok=True)
        temp = _cache(home).with_suffix(".tmp")
        temp.write_text(json.dumps(known, ensure_ascii=False), "utf-8")
        temp.replace(_cache(home))
    else:
        raise OSError(problems[0])


def _stored(home: Path) -> dict:
    try:
        data = json.loads(_cache(home).read_text("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def entries(home: Path, games=()) -> list[Entry]:
    """One line for each game and source of knowledge, best first. What was seen on this PC replaces other ratings."""
    stored, by_title, out = _stored(home), {}, []
    for row in stored.get("tested") or _shipped("tested.json"):
        by_title[row["title_id"]] = Entry(row["name"], row["rating"], NAMES[row["rating"]], row.get("note", ""), row["title_id"],
                                          source="players", reports=1)
    for title_id, row in (stored.get("reports") or {}).items():
        known = by_title.get(title_id)
        if known is None:
            by_title[title_id] = Entry(row["name"], row["rating"], NAMES[row["rating"]], "", title_id, source="players",
                                       reports=row["reports"])
        else:
            by_title[title_id] = replace(known, reports=known.reports + row["reports"])
    for game in games:
        if game.rating:
            known = by_title.get(game.source.title_id)
            by_title[game.source.title_id or game.id] = Entry(
                known.name if known else game.name, game.rating, NAMES[game.rating], known.note if known else "",
                game.source.title_id, source="here")
    out += by_title.values()
    rated = {plain(e.name) for e in out}
    for row in stored.get("ports") or _shipped("ports.json"):
        status, text = STAGES[row["stage"]]
        if plain(row["name"]) not in rated:
            out.append(Entry(row["name"], status, text, f"{row['project']}, for {', '.join(row['platforms'])}" if row["platforms"] else row["project"],
                             url=row["url"], source="port", rexglue=row["rexglue"]))
    return sorted(out, key=lambda e: e.order)


def for_game(game, home: Path) -> Entry | None:
    """The best known answer for one game of the library."""
    names = {plain(game.name), plain(game.known.name)} - {""}
    found = [e for e in entries(home, [game]) if e.title_id and e.title_id == game.source.title_id or plain(e.name) in names]
    return min(found, key=lambda e: (e.source == "port", e.order), default=None)


def report_link(game) -> str:
    """A filled-in report. The player reads it in the browser and decides whether to send it."""
    source = game.source
    title = f"Compatibility: {_line(game.known.name or game.name, 80)} [{source.title_id}] {NAMES[game.rating]}"
    body = "\n".join((
        f"Title ID {source.title_id}, media ID {source.media_id or 'unknown'}, version {source.version or 'unknown'}",
        f"Xeno360 {VERSION}" + (", with a title update" if game.update else ""),
        "", "What works, what does not, and your graphics card:", ""))
    return NEW_REPORT + urllib.parse.urlencode({"title": title, "body": body}, quote_via=urllib.parse.quote)
