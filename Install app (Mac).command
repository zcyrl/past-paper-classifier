#!/bin/sh
# Installs Past Paper Classifier as an app in your Applications folder (drag it to the Dock to keep it there).
# It opens in its own window; closing the window stops everything. Run it again if you move this folder.
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed. Get it from https://www.python.org/downloads/"
  read -r _
  exit 1
fi
python3 launch.py --install
echo
read -r -p "Press Enter to close this window." _
