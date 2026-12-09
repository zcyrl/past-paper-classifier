"""The classifier as a desktop app: its own window and icon instead of a browser tab on localhost.
Standard library only (used by launch.py before the Python environment exists). Same code on Linux, Windows, macOS.

    python launch.py --install     add "Past Paper Classifier" to the app menu / Start menu / Applications + desktop
    python launch.py --app         what the icon runs: starts the subject menu in the background and opens it
                                   in its own app window; closing the window stops everything
    python launch.py --uninstall   remove the icons again (your papers, booklets and tests are not touched)

The window is the app's own native window (core/window.py: a PyQt6 app like InkPDF, with Qt's web engine). If that is
not available it is a Chromium-family browser (Chrome, Chromium, Brave, Edge, Vivaldi) in app mode with its own profile,
so it has no tabs or address bar, its own taskbar entry and icon, and remembers its size. Firefox is used (as a
separate window) when no Chromium browser is installed. Windows always has Edge.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import socket
from pathlib import Path

APP_NAME = "Past Paper Classifier"
APP_ID = "past-paper-classifier"
WM_CLASS = APP_ID          # = setDesktopFileName in core/window.py, so the dock matches the window
WINDOWS = os.name == "nt"
MAC = sys.platform == "darwin"
HERE = Path(__file__).resolve().parent.parent
ICONS = HERE / "static" / "icon"


def state_dir() -> Path:
    """Per-computer folder (outside the synced app folder) for the window profile and the log."""
    if WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "PastPaperClassifier"
    elif MAC:
        base = Path.home() / "Library" / "Caches" / "PastPaperClassifier"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "past-paper-classifier"
    base.mkdir(parents=True, exist_ok=True)
    return base


def log_file() -> Path:
    return state_dir() / "app.log"


# ---------------------------------------------------------------- messages without a terminal
def notify(text: str, title: str = APP_NAME):
    """A small desktop notification (used while setting up on first start)."""
    try:
        if WINDOWS:
            return                                     # first start shows nothing; errors use alert()
        if MAC:
            subprocess.Popen(["osascript", "-e", f'display notification "{_q(text)}" with title "{_q(title)}"'])
        elif shutil.which("notify-send"):
            subprocess.Popen(["notify-send", "-a", APP_NAME, "-i", str(ICONS / "icon-128.png"), title, text])
    except OSError:
        pass


def alert(text: str, title: str = APP_NAME):
    """A message box for errors (there is no terminal window to print to)."""
    try:
        if WINDOWS:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, title, 0x10)
        elif MAC:
            subprocess.call(["osascript", "-e", f'display dialog "{_q(text)}" with title "{_q(title)}" '
                                                f'buttons {{"OK"}} with icon stop'])
        elif shutil.which("zenity"):
            subprocess.call(["zenity", "--error", "--title", title, "--text", text, "--no-wrap"])
        elif shutil.which("kdialog"):
            subprocess.call(["kdialog", "--title", title, "--error", text])
        elif shutil.which("notify-send"):
            subprocess.call(["notify-send", "-u", "critical", "-a", APP_NAME, title, text])
    except OSError:
        pass


def _q(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


# ---------------------------------------------------------------- the app window
def _first(paths) -> str | None:
    for p in paths:
        if p and (os.path.isfile(p) or shutil.which(p)):
            return shutil.which(p) or p
    return None


def find_browser() -> tuple[str | None, str]:
    """(path, kind): kind is "chromium" (app mode) or "firefox" (separate window). (None, "") if neither."""
    if WINDOWS:
        roots = [os.environ.get(k) for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        rel = [r"Google\Chrome\Application\chrome.exe", r"BraveSoftware\Brave-Browser\Application\brave.exe",
               r"Chromium\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe",
               r"Vivaldi\Application\vivaldi.exe"]
        chromium = [os.path.join(r, x) for x in rel for r in roots if r]
        firefox = [os.path.join(r, r"Mozilla Firefox\firefox.exe") for r in roots if r]
    elif MAC:
        apps = ["/Applications", str(Path.home() / "Applications")]
        rel = ["Google Chrome.app/Contents/MacOS/Google Chrome", "Brave Browser.app/Contents/MacOS/Brave Browser",
               "Chromium.app/Contents/MacOS/Chromium", "Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
               "Vivaldi.app/Contents/MacOS/Vivaldi", "Arc.app/Contents/MacOS/Arc"]
        chromium = [os.path.join(a, x) for x in rel for a in apps]
        firefox = [os.path.join(a, "Firefox.app/Contents/MacOS/firefox") for a in apps]
    else:
        chromium = ["chromium", "chromium-browser", "google-chrome-stable", "google-chrome", "brave",
                    "brave-browser", "brave-browser-stable", "microsoft-edge-stable", "microsoft-edge",
                    "vivaldi-stable", "vivaldi", "thorium-browser", "ungoogled-chromium"]
        firefox = ["firefox", "firefox-esr", "librewolf", "floorp", "zen-browser", "zen", "waterfox"]
    exe = _first(chromium)
    if exe:
        return exe, "chromium"
    exe = _first(firefox)
    return (exe, "firefox") if exe else (None, "")


def window_command(url: str) -> list[str] | None:
    exe, kind = find_browser()
    if not exe:
        return None
    profile = state_dir() / ("window" if kind == "chromium" else "window-firefox")
    profile.mkdir(parents=True, exist_ok=True)
    if kind == "chromium":
        return [exe, f"--app={url}", f"--user-data-dir={profile}", f"--class={WM_CLASS}", "--no-first-run",
                "--no-default-browser-check", "--disable-background-mode", "--disable-features=Translate",
                "--window-size=1440,920"]
    return [exe, "--new-instance", "--profile", str(profile), "--class", WM_CLASS, url]


def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def window_python(py: Path) -> str:
    """Linux: the system Python when it has PyQt6 + its web engine (Arch: python-pyqt6-webengine). The window then
    uses your system Qt - your theme and window buttons (traffic lights), exactly like InkPDF. Otherwise the copy
    of PyQt6 in the app's environment (Qt's own plain window buttons)."""
    if not WINDOWS and not MAC:
        for cand in ("/usr/bin/python3", shutil.which("python3")):
            if cand and os.path.isfile(cand) and subprocess.call(
                    [cand, "-c", "import PyQt6.QtWebEngineWidgets"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0:
                return cand
    return str(py)


def run_app(py: Path, hub_port: int) -> int:
    """Start the subject menu without a terminal, open it in its own window, stop everything when it closes."""
    url = f"http://localhost:{hub_port}/"
    hub = None
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if not port_open(hub_port):                          # not running yet (else: just open another window)
        log = open(log_file(), "a", encoding="utf-8")
        log.write(f"\n==== {time.ctime()} starting the subject menu\n")
        log.flush()
        hub = subprocess.Popen([str(py), str(HERE / "studio.py"), "--no-browser"], cwd=HERE, stdout=log,
                               stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=flags)
        for _ in range(150):                             # up to 30 s
            if port_open(hub_port):
                break
            if hub.poll() is not None:
                alert(f"The subject menu could not start. Details are in\n{log_file()}")
                return 1
            time.sleep(0.2)
    # 1. the app's own native window (pywebview + Qt web engine on Linux) - needs no browser at all
    started = time.time()
    with open(log_file(), "a", encoding="utf-8") as log:
        try:
            r = subprocess.call([window_python(py), "-m", "core.window", url, str(ICONS / "icon-256.png"),
                                 str(state_dir() / "webview")], cwd=HERE, stdout=log, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, creationflags=flags)
        except OSError:
            r = 3
    if r != 0 and time.time() - started < 6:            # crashed while opening (e.g. no Qt display): fall back
        r = 3
    if r != 3:                                          # the window was open and has been closed
        _stop(hub)
        return 0
    # 2. a Chromium-family browser in app mode (no tabs, no address bar), or Firefox as a separate window
    cmd = window_command(url)
    if not cmd:
        import webbrowser
        webbrowser.open(url)
        alert("No Chrome, Chromium, Brave, Edge or Firefox was found, so the classifier opened in your normal "
              "browser. Install Chromium (Arch: sudo pacman -S chromium) to get its own app window.\n\n"
              "Press OK to stop the classifier when you are done.")
        _stop(hub)
        return 0
    try:
        win = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        win.wait()                                       # until the app window is closed
    except OSError as e:
        alert(f"Could not open the app window: {e}")
    finally:
        _stop(hub)
    return 0


def _stop(hub):
    """Stop the subject menu we started; it stops every subject it opened (Windows: its job object does)."""
    if hub and hub.poll() is None:
        hub.terminate()
        try:
            hub.wait(timeout=10)
        except subprocess.TimeoutExpired:
            hub.kill()


# ---------------------------------------------------------------- installing the icon
def _gui_python() -> str:
    """The Python that the icon runs (Windows: pythonw.exe, so no black console window opens)."""
    exe = Path(sys.executable)
    if WINDOWS:
        w = exe.with_name("pythonw.exe")
        return str(w if w.exists() else exe)
    return str(exe)


def install() -> list[str]:
    """Add the app to this computer. Returns what was done (lines to print)."""
    if WINDOWS:
        return _install_windows()
    if MAC:
        return _install_mac()
    return _install_linux()


def uninstall() -> list[str]:
    done = []
    for p in _installed_paths():
        if p.exists():
            shutil.rmtree(p) if p.is_dir() else p.unlink()
            done.append(f"removed {p}")
    return done or ["Nothing to remove."]


def _desktop_dir() -> Path | None:
    if WINDOWS:
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command", "[Environment]::GetFolderPath('Desktop')"],
                                 capture_output=True, text=True, timeout=20).stdout.strip()
            if out:
                return Path(out)
        except (OSError, subprocess.SubprocessError):
            pass
    elif not MAC and shutil.which("xdg-user-dir"):
        try:
            out = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True).stdout.strip()
            if out and Path(out) != Path.home():
                return Path(out)
        except OSError:
            pass
    d = Path.home() / "Desktop"
    return d if d.is_dir() else None


def _linux_data() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))


def _installed_paths() -> list[Path]:
    desk = _desktop_dir()
    if WINDOWS:
        start = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        return [start / f"{APP_NAME}.lnk"] + ([desk / f"{APP_NAME}.lnk"] if desk else [])
    if MAC:
        return [Path.home() / "Applications" / f"{APP_NAME}.app"]
    data = _linux_data()
    paths = [data / "applications" / f"{APP_ID}.desktop", data / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg"]
    paths += [data / "icons" / "hicolor" / f"{s}x{s}" / "apps" / f"{APP_ID}.png" for s in (16, 24, 32, 48, 64, 128, 256, 512)]
    paths += [data / "icons" / t / "apps" / "scalable" / f"{APP_ID}.svg"
              for t in ("MacTahoe", "MacTahoe-dark", "WhiteSur", "WhiteSur-dark")]
    paths.append(Path.home() / ".local" / "bin" / APP_ID)
    if desk:
        paths.append(desk / f"{APP_ID}.desktop")
    return paths


def _install_linux() -> list[str]:
    data = _linux_data()
    apps = data / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    hicolor = data / "icons" / "hicolor"
    for s in (16, 24, 32, 48, 64, 128, 256, 512):
        d = hicolor / f"{s}x{s}" / "apps"
        d.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ICONS / f"icon-{s}.png", d / f"{APP_ID}.png")
    (hicolor / "scalable" / "apps").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ICONS / "icon.svg", hicolor / "scalable" / "apps" / f"{APP_ID}.svg")
    for old in ("past-paper-physics", "past-paper-maths", "past-paper-chem_o", "past-paper-chem_a"):
        (apps / f"{old}.desktop").unlink(missing_ok=True)          # entries from older versions
    entry = f"""[Desktop Entry]
Type=Application
Name={APP_NAME}
GenericName=Past paper booklets and tests
Comment=Classified past-paper booklets and tests (Eng. Omar Adel)
Exec="{_gui_python()}" "{HERE / 'launch.py'}" --app
Path={HERE}
Icon={APP_ID}
Terminal=false
StartupNotify=true
StartupWMClass={WM_CLASS}
Categories=Education;Office;
Keywords=past papers;Cambridge;IGCSE;Edexcel;A Level;booklet;test;exam;classifier;
Actions=Browser;

[Desktop Action Browser]
Name=Open in the browser instead
Exec="{_gui_python()}" "{HERE / 'launch.py'}" --browser
"""
    # like InkPDF: also into user icon themes that docks use (MacTahoe / WhiteSur, used by iNiR)
    icons_root = data / "icons"
    for theme in ("MacTahoe", "MacTahoe-dark", "WhiteSur", "WhiteSur-dark"):
        d = icons_root / theme / "apps" / "scalable"
        if d.is_dir():
            shutil.copyfile(ICONS / "icon.svg", d / f"{APP_ID}.svg")
            if shutil.which("gtk-update-icon-cache"):
                subprocess.call(["gtk-update-icon-cache", "-f", "-t", str(icons_root / theme)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # a terminal command too:  past-paper-classifier
    bindir = Path.home() / ".local" / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    cmd = bindir / APP_ID
    cmd.write_text(f'#!/bin/sh\n# opens Past Paper Classifier and gives the terminal back at once\n'
                   f'setsid -f "{_gui_python()}" "{HERE / "launch.py"}" --app "$@" </dev/null >/dev/null 2>&1 '
                   f'|| nohup "{_gui_python()}" "{HERE / "launch.py"}" --app "$@" </dev/null >/dev/null 2>&1 &\n',
                   encoding="utf-8")
    cmd.chmod(0o755)
    target = apps / f"{APP_ID}.desktop"
    target.write_text(entry, encoding="utf-8")
    target.chmod(0o755)
    done = [f"app menu entry: {target}", f"command: {cmd}"]
    desk = _desktop_dir()
    if desk:
        d = desk / f"{APP_ID}.desktop"
        d.write_text(entry, encoding="utf-8")
        d.chmod(0o755)
        if shutil.which("gio"):                            # GNOME: allow launching without the "untrusted" prompt
            subprocess.call(["gio", "set", str(d), "metadata::trusted", "true"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        done.append(f"desktop icon: {d}")
    for cmd in (["update-desktop-database", str(apps)], ["gtk-update-icon-cache", "-f", "-t", str(hicolor)],
                ["kbuildsycoca6"], ["kbuildsycoca5"]):
        if shutil.which(cmd[0]):
            subprocess.call(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return done


def _ps(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def _install_windows() -> list[str]:
    done = []
    for lnk in _installed_paths():
        lnk.parent.mkdir(parents=True, exist_ok=True)
        script = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut({_ps(lnk)});"
                  f"$s.TargetPath={_ps(_gui_python())};"
                  f"$s.Arguments={_ps(chr(34) + str(HERE / 'launch.py') + chr(34) + ' --app')};"
                  f"$s.WorkingDirectory={_ps(HERE)};"
                  f"$s.IconLocation={_ps(str(ICONS / 'icon.ico') + ',0')};"
                  f"$s.Description={_ps('Classified past-paper booklets and tests')};$s.Save()")
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                           capture_output=True, text=True)
        done.append(f"shortcut: {lnk}" if r.returncode == 0 else f"could not make {lnk}: {r.stderr.strip()}")
    done.append("Tip: right-click the Start menu entry > Pin to taskbar.")
    return done


def _install_mac() -> list[str]:
    app = Path.home() / "Applications" / f"{APP_NAME}.app"
    if app.exists():
        shutil.rmtree(app)
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Resources").mkdir(parents=True)
    shutil.copyfile(ICONS / "icon.icns", app / "Contents" / "Resources" / "icon.icns")
    (app / "Contents" / "Info.plist").write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>{APP_NAME}</string>
  <key>CFBundleDisplayName</key><string>{APP_NAME}</string>
  <key>CFBundleIdentifier</key><string>com.omaradel.pastpaperclassifier</string>
  <key>CFBundleExecutable</key><string>run</string>
  <key>CFBundleIconFile</key><string>icon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSMinimumSystemVersion</key><string>10.13</string>
</dict></plist>
""", encoding="utf-8")
    run = app / "Contents" / "MacOS" / "run"
    run.write_text(f'#!/bin/sh\ncd "{HERE}" || exit 1\nexec "{_gui_python()}" "{HERE / "launch.py"}" --app\n',
                   encoding="utf-8")
    run.chmod(0o755)
    subprocess.call(["touch", str(app)])
    return [f"app: {app}  (drag it to the Dock to keep it there)"]
