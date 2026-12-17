#!/bin/sh
# Starts the Telegram bot (your teacher drives it from his phone; this computer does the work).
# Keep this terminal open while he uses it - close it (Ctrl+C) to stop the bot.
# First, create telegram.env next to this file with your @BotFather token (see docs/TELEGRAM.md).
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is not installed. On Arch:  sudo pacman -S python"
  exit 1
fi
python3 launch.py --setup || exit 1          # prepares the app environment (incl. python-telegram-bot)
PY="${XDG_CACHE_HOME:-$HOME/.cache}/past-paper-classifier/venv/bin/python"
if [ -x "$PY" ]; then
  exec "$PY" telegram_bot.py
else
  exec python3 telegram_bot.py
fi
