#!/bin/sh
# Installs everything Xeno360 needs on Ubuntu 24.04 or newer. Safe to run again.
set -e
cd "$(dirname "$0")"
PACKAGES="python3 python3-venv cmake ninja-build clang-20 lld-20 g++-13 libstdc++-13-dev \
libxcb-cursor0 libegl1 libgl1 libxkbcommon-x11-0 mesa-vulkan-drivers"

system_packages() {
  if ! command -v apt-get >/dev/null; then
    echo "This installer supports Ubuntu 24.04 or newer. On other systems, install Clang 20, lld 20,"
    echo "GCC 13's libstdc++, CMake 3.25, Ninja and Python 3.11 yourself, then run start-linux.sh."
    exit 1
  fi
  missing=""
  for p in $PACKAGES; do
    dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q "ok installed" || missing="$missing $p"
  done
  [ -z "$missing" ] && return 0
  echo "Installing:$missing"
  as_root=""
  [ "$(id -u)" = 0 ] || as_root="sudo"
  $as_root apt-get update
  # shellcheck disable=SC2086
  $as_root apt-get install -y $missing
}

system_packages
[ "$1" = "--system-only" ] && exit 0
if ! .venv/bin/python -c "import PySide6.QtWidgets" 2>/dev/null; then
  echo "Installing the launcher window (PySide6)"
  python3 -m venv .venv
  .venv/bin/python -m pip install -q --disable-pip-version-check -r requirements.txt
fi
.venv/bin/python run.py --install-sdk
echo "Everything is installed. Start the launcher with ./start-linux.sh"
