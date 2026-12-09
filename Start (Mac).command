#!/bin/sh
# Opens the subject menu (all subjects). All the setup lives in launch.py (shared by Windows, macOS and Linux).
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed. Get it from https://www.python.org/downloads/"
  read -r _
  exit 1
fi
exec python3 launch.py
