#!/bin/sh
# Installs Past Paper Classifier as an app: an entry in your app menu (KDE, GNOME, XFCE, ...) and an icon on the
# desktop. It opens in its own window (no terminal, no typing localhost); closing the window stops everything.
# Run once:  sh "Install app (Linux).sh"        Run it again if you move this folder.
# Remove:    python3 launch.py --uninstall
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed. On Arch:  sudo pacman -S python"
  exit 1
fi
chmod +x ./*.sh ./*.command 2>/dev/null
exec python3 launch.py --install
