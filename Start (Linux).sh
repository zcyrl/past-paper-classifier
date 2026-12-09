#!/bin/sh
# Opens Past Paper Classifier in its own window and gives the terminal back (you can close it).
# All the setup lives in launch.py (shared by Windows, macOS and Linux). Old browser tab:  python3 launch.py --browser
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed. On Arch:  sudo pacman -S python"
  exit 1
fi
python3 launch.py --setup || exit 1          # first start / after an update: shows progress here
setsid -f python3 launch.py --app </dev/null >/dev/null 2>&1 || (python3 launch.py --app </dev/null >/dev/null 2>&1 &)
echo "Past Paper Classifier is opening in its own window. You can close this terminal."
