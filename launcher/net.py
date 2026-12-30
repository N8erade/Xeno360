"""Small downloads. Large ones are in update.py and toolchain.py."""
from __future__ import annotations

import os
import ssl
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from . import VERSION
from .toolchain import NO_WINDOW, WINDOWS

AGENT = {"User-Agent": f"Xeno360/{VERSION}"}


def unknown_certificate(error: urllib.error.URLError) -> bool:
    """Windows fetches some root certificates only when its own programs ask. Python cannot, but Windows' curl can."""
    return WINDOWS and isinstance(error.reason, ssl.SSLCertVerificationError) and Path(curl()).is_file()


def curl() -> str:
    return str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe")


def read(url: str, limit=4 << 20) -> bytes:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=15) as response:
            data = response.read(limit + 1)
    except urllib.error.HTTPError:
        raise
    except urllib.error.URLError as error:
        if not unknown_certificate(error):
            raise
        data = subprocess.run([curl(), "-fsSL", "-m", "30", "-A", AGENT["User-Agent"], url], check=True, capture_output=True,
                              stdin=subprocess.DEVNULL, creationflags=NO_WINDOW).stdout
    if len(data) > limit:
        raise ValueError("The answer is larger than expected.")
    return data
