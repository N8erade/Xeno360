"""Finds a newer release on GitHub, downloads it, checks it and puts it in the place of the .exe."""
from __future__ import annotations

import hashlib
import json
import os
import re
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import VERSION
from .toolchain import NO_WINDOW, WINDOWS, Cancelled

REPOSITORY = "N8erade/Xeno360"
LATEST = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
DOWNLOADS = f"https://github.com/{REPOSITORY}/releases/download/"
PAGE = f"https://github.com/{REPOSITORY}/releases"
FILE = "Xeno360.exe"
EXE = "XENO360_EXE"                      # the .exe tells the launcher where it is
AGENT = {"User-Agent": f"Xeno360/{VERSION}"}


class UpdateError(Exception):
    """An update failed. The message is written for the person using the launcher."""


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    size: int
    sha256: str


def numbers(version: str) -> tuple[int, ...]:
    """1.10.0 is newer than 1.9.2. Anything that is not a plain version counts as nothing."""
    found = re.fullmatch(r"v?(\d+(?:\.\d+)*)", version.strip())
    parts = [int(n) for n in found[1].split(".")] if found else []
    while parts and not parts[-1]:
        parts.pop()
    return tuple(parts)


def newer(release: Release | None, than: str = VERSION) -> bool:
    return bool(release) and numbers(release.version) > numbers(than)


def parse(data: dict) -> Release | None:
    """Only the project's own file, and only with the checksum that GitHub worked out when it was uploaded."""
    if data.get("draft") or data.get("prerelease"):
        return None
    for asset in data.get("assets", ()):
        digest = str(asset.get("digest") or "")
        url = str(asset.get("browser_download_url") or "")
        if asset.get("name") == FILE and url.startswith(DOWNLOADS) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
            return Release(str(data["tag_name"]).lstrip("v"), url, int(asset["size"]), digest[7:])
    return None


def latest() -> Release | None:
    try:
        with urllib.request.urlopen(urllib.request.Request(LATEST, headers=AGENT), timeout=15) as response:
            text = response.read(4 << 20)
    except urllib.error.HTTPError as error:
        if error.code == 404:                      # nothing has been released yet
            return None
        raise
    except urllib.error.URLError as error:
        if not _unknown_certificate(error):
            raise
        text = subprocess.run([_curl(), "-fsSL", "-m", "30", "-A", AGENT["User-Agent"], LATEST], check=True, capture_output=True,
                              stdin=subprocess.DEVNULL, creationflags=NO_WINDOW).stdout
    return parse(json.loads(text))


def _unknown_certificate(error: urllib.error.URLError) -> bool:
    """Windows fetches some root certificates only when its own programs ask. Python cannot, but Windows' curl can."""
    return WINDOWS and isinstance(error.reason, ssl.SSLCertVerificationError) and Path(_curl()).is_file()


def _curl() -> str:
    return str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe")


def exe() -> Path | None:
    """The .exe that opened this launcher, when it is known and still there."""
    place = os.environ.get(EXE)
    return Path(place) if place and Path(place).is_file() else None


def download(release: Release, folder: Path, progress=lambda done, total: None, cancelled=lambda: False) -> Path:
    """The new file, complete and checked. A wrong or half one is never left behind."""
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / (FILE + ".part")
    try:
        try:
            with urllib.request.urlopen(urllib.request.Request(release.url, headers=AGENT), timeout=60) as response, file.open("wb") as out:
                done = 0
                while chunk := response.read(1 << 18):
                    if cancelled():
                        raise Cancelled
                    out.write(chunk)
                    done += len(chunk)
                    if done > release.size:
                        break
                    progress(done, release.size)
        except urllib.error.URLError as error:
            if not _unknown_certificate(error):
                raise
            _download_with_curl(release, file, progress, cancelled)
        with file.open("rb") as done:
            digest = hashlib.file_digest(done, "sha256").hexdigest()
        if file.stat().st_size != release.size or digest != release.sha256:
            raise UpdateError("The download was damaged, so it was thrown away.")
        return file
    except BaseException:
        file.unlink(missing_ok=True)
        raise


def _download_with_curl(release, file, progress, cancelled):
    process = subprocess.Popen([_curl(), "-fsSL", "--retry", "2", "-A", AGENT["User-Agent"], "-o", str(file), release.url],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    while process.poll() is None:
        if cancelled():
            process.kill()
            process.wait()
            raise Cancelled
        progress(file.stat().st_size if file.exists() else 0, release.size)
        time.sleep(0.2)
    if process.returncode:
        raise UpdateError("The download stopped.")


def replace(file: Path, target: Path):
    """One rename, so there is always a complete .exe. Antivirus programs hold new files for a moment."""
    for attempt in range(20):
        try:
            os.replace(file, target)
            break
        except PermissionError:
            if attempt == 19:
                file.unlink(missing_ok=True)
                raise UpdateError(f"{target.name} could not be replaced. Another program is using it, or its folder is protected.") from None
            time.sleep(0.5)
    try:
        file.parent.rmdir()                        # only when nothing else is in it
    except OSError:
        pass


def automatic(home: Path) -> bool:
    try:
        return json.loads((home / "launcher.json").read_text("utf-8")).get("auto_update") is not False
    except (OSError, ValueError, AttributeError):
        return True


def set_automatic(home: Path, on: bool):
    home.mkdir(parents=True, exist_ok=True)
    (home / "launcher.json").write_text(json.dumps({"auto_update": on}) + "\n", "utf-8")
