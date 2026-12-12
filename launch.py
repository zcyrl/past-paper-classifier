"""One launcher for every subject on Windows, macOS and Linux.

    python launch.py                 -> subject menu (pick a subject card; http://localhost:8500)
    python launch.py physics         -> IGCSE Physics 0625 directly
    python launch.py chem_o          -> IGCSE Chemistry 0620
    python launch.py bio_o           -> IGCSE Biology 0610
    python launch.py bio_a           -> AS & A Level Biology 9700
    python launch.py chem_a          -> AS & A Level Chemistry 9701
    python launch.py chem_edexcel        -> Edexcel IAL Chemistry YCH11 (WCH11–WCH16, Modular)
    python launch.py chem_edexcel_linear -> Edexcel A Level Chemistry 9CH0 / AS 8CH0 (Linear)
    python launch.py chem_edexcel_igcse  -> Edexcel International GCSE Chemistry 4CH1 (Linear)
    python launch.py chem_edexcel_igcse_modular -> Edexcel International GCSE Chemistry 4XCH1 (Modular)
    python launch.py psych_a         -> AS & A Level Psychology 9990
    python launch.py maths_cie       -> IGCSE Mathematics 0580
    python launch.py maths           -> Edexcel International GCSE Maths 4MA1

As a desktop app (its own window and icon, no terminal, no typing localhost):
    python launch.py --install       -> adds "Past Paper Classifier" to the app menu / Start menu / Applications
                                        and the desktop (the "Install app" file of each system runs this)
    python launch.py --browser       -> the subject menu in a normal browser tab instead of the app window
    python launch.py --app           -> what that icon runs (same as the command  past-paper-classifier): the subject menu in its own window;
                                        closing the window stops everything
    python launch.py --uninstall     -> removes the icons again (your work is not touched)
    python launch.py --setup         -> only prepare the Python environment

The "Start ..." files for each system only call this script, so a change made here (or anywhere in the app)
applies to Windows, macOS and Linux alike. Uses only the Python standard library.
The subjects, their codes and ports are listed once, in core/subjects.py.

The Python environment is kept OUTSIDE this folder, one per computer, so the folder can be synced between
computers (OneDrive, Dropbox, Google Drive, git, a USB stick) without a Windows environment breaking a Mac:
    Windows : %LOCALAPPDATA%\\PastPaperClassifier\\venv
    macOS   : ~/Library/Caches/PastPaperClassifier/venv
    Linux   : ~/.cache/past-paper-classifier/venv   (or $XDG_CACHE_HOME)
It is rebuilt automatically whenever requirements.txt changes.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from core.subjects import SUBJECTS, HUB_PORT  # noqa: E402  (standard library only, no side effects)
UV_PYTHON = "3.12"      # Python version uv installs when the system Python is too new for the packages
# Heavy compiled packages: always ready-made, never built from source (a build can take an hour on a brand-new
# Python with no sign of progress). Small pure-Python packages may still install from source (that is instant).
BINARY_ONLY = ["pyarrow", "numpy", "pandas", "pymupdf", "pillow", "tornado", "protobuf", "watchdog", "psutil",
               "pydantic-core", "rpds-py", "markupsafe", "charset-normalizer", "pyqt6", "pyqt6-qt6", "pyqt6-sip",
               "pyqt6-webengine", "pyqt6-webengine-qt6", "zstandard", "cffi"]
BIN_FLAGS = [x for pkg in BINARY_ONLY for x in ("--only-binary", pkg)]
WINDOWS = os.name == "nt"
MAC = sys.platform == "darwin"


def env_dir() -> Path:
    if WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "PastPaperClassifier"
    elif MAC:
        base = Path.home() / "Library" / "Caches" / "PastPaperClassifier"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "past-paper-classifier"
    return base / "venv"


def env_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if WINDOWS else "bin/python")


QUIET = False          # --app: no terminal, so setup output goes to a log file and no console windows open


def run(cmd, **kw) -> bool:
    if QUIET:
        from core.desktop import log_file
        with open(log_file(), "a", encoding="utf-8") as log:
            return subprocess.call([str(c) for c in cmd], stdout=log, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                   **kw) == 0
    return subprocess.call([str(c) for c in cmd], **kw) == 0


def build_env(venv: Path) -> bool:
    """Create the environment and install requirements.
    1. uv, if installed (fast; fetches Python 3.12 when the system Python is too new for the packages)
    2. pip with ready-made packages only (--only-binary): it never compiles a package from source, which on a very
       new Python (Arch) can take an hour or more with no sign of progress. If a package has no ready-made build
       for this Python, it stops at once with a clear message instead."""
    req = HERE / "requirements.txt"
    shutil.rmtree(venv, ignore_errors=True)
    venv.parent.mkdir(parents=True, exist_ok=True)
    print(f"Setting up (first run, or requirements.txt changed) - about a minute. Python {sys.version.split()[0]}")
    uv = shutil.which("uv")
    if uv:
        for pyver in ([] if sys.version_info >= (3, 14) else [sys.executable]) + [UV_PYTHON]:
            print(f"Installing with uv (Python {'this computer' if pyver == sys.executable else pyver})...")
            shutil.rmtree(venv, ignore_errors=True)
            if run([uv, "venv", "-q", "--python", pyver, venv]) and \
                    run([uv, "pip", "install", *BIN_FLAGS, "--python", env_python(venv), "-r", req]):
                return True
    if run([sys.executable, "-m", "venv", venv]):
        py = env_python(venv)
        print("Installing with pip (progress below)...")
        if run([py, "-m", "pip", "install", "--disable-pip-version-check", *BIN_FLAGS,
                "--progress-bar", "on", "-r", req]):
            return True
    print("\nCould not install the packages in requirements.txt.")
    if not WINDOWS and not MAC:
        print(f"Your Python ({sys.version.split()[0]}) is probably newer than some packages support yet.\n"
              "On Arch Linux the fix is:  sudo pacman -S uv   then start again "
              f"(uv fetches Python {UV_PYTHON}, which every package supports).")
    return False


def ensure_env() -> Path | None:
    venv = env_dir()
    stamp = venv / "requirements.sha1"
    want = hashlib.sha1((HERE / "requirements.txt").read_bytes()).hexdigest()
    have = stamp.read_text().strip() if stamp.exists() else ""
    if not env_python(venv).exists() or have != want:
        if QUIET:
            from core.desktop import notify
            notify("Setting up (first start or after an update) - about a minute. The window opens when it is ready.")
        if not build_env(venv):
            if QUIET:
                from core.desktop import alert, log_file
                alert("Could not install the packages the classifier needs.\n\nRun the \"Start\" file of your "
                      f"system once to see why, or look at\n{log_file()}")
            return None
        stamp.write_text(want)
    return env_python(venv)


def streamlit_quiet():
    """Skip Streamlit's first-run e-mail question."""
    cfg = Path.home() / ".streamlit" / "credentials.toml"
    if not cfg.exists():
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text('[general]\nemail = ""\n')


def main() -> int:
    global QUIET
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    if flags & {"--install", "--uninstall"}:
        from core import desktop
        if "--uninstall" in flags:
            print("\n".join(desktop.uninstall()))
            return 0
        if not ensure_env():                       # prepare once now, so the icon opens fast the first time
            return 1
        print("\n".join(desktop.install()))
        print(f"\nDone. Open \"{desktop.APP_NAME}\" from your app menu or desktop.")
        return 0
    if "--setup" in flags:
        return 0 if ensure_env() else 1
    if "--app" in flags:
        QUIET = True
        from core import desktop
        py = ensure_env()
        return desktop.run_app(py, HUB_PORT) if py else 1
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    subject = (args[0] if args else "menu").strip().lower()
    if subject not in SUBJECTS and subject not in ("menu", "hub"):
        print(f"Unknown subject '{subject}'. Use one of: {', '.join(SUBJECTS)}  (or nothing for the subject menu)")
        return 2
    if sys.version_info < (3, 9):
        print("Python 3.9 or newer is needed.")
        return 1
    py = ensure_env()
    if not py:
        return 1
    streamlit_quiet()
    try:
        if "--streamlit" in flags:
            if subject in ("menu", "hub"):
                return subprocess.call([str(py), str(HERE / "hub.py")], cwd=HERE)
            env = dict(os.environ, CLASSIFIER_SUBJECT=subject)
            port = SUBJECTS[subject]["port"]
            print(f"Starting legacy Streamlit {subject} on http://localhost:{port}  (close this window to stop)")
            cmd = [py, "-m", "streamlit", "run", HERE / "app.py", "--server.port", port,
                   "--server.headless", "false", "--browser.gatherUsageStats", "false"]
            return subprocess.call([str(c) for c in cmd], cwd=HERE, env=env)
        if subject in ("menu", "hub"):
            if "--browser" in flags:                    # the Studio in a normal browser tab
                return subprocess.call([str(py), str(HERE / "studio.py")], cwd=HERE)
            # hand over to the app (detached) and quit, so a terminal that started us can close right away
            subprocess.Popen([sys.executable, str(HERE / "launch.py"), "--app"], cwd=HERE,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=not WINDOWS,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) |
                             getattr(subprocess, "DETACHED_PROCESS", 0) if WINDOWS else 0)
            print("Past Paper Classifier is opening in its own window.")
            return 0
        print(f"Starting Past Paper Classifier Studio ({subject}) on http://localhost:{HUB_PORT}/#/{subject}/papers")
        return subprocess.call([str(py), str(HERE / "studio.py"), f"--hash=#/{subject}/papers"], cwd=HERE)
    except KeyboardInterrupt:
        return 0

if __name__ == "__main__":
    sys.exit(main())
