"""The classifier's own native window: a PyQt6 app (like InkPDF), showing the subject menu in Qt's web engine.
Run with the app's environment Python (core/desktop.py does this):

    python -m core.window URL ICON STORAGE_DIR

- Its own window, title and icon; the dock / taskbar matches it to past-paper-classifier.desktop
  (setDesktopFileName, the same way InkPDF does), on Wayland and X11.
- Downloads (booklets, tests, mark schemes) ask where to save, starting in ~/Downloads.
- Links to other websites (PapaCambridge, syllabus pages ...) open in your normal browser.
- macOS-style traffic lights in its own title bar (close / minimise / maximise; drag the bar to move it,
  double-click to maximise). PPC_SYSTEM_TITLEBAR=1 leaves the title bar to the desktop instead.
- Remembers its size and position. Ctrl+R reload · Alt+Left back · Ctrl +/- zoom · F11 full screen.
Exit code 3 means "no native window possible here" - core/desktop.py then falls back to a browser app window.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_ID = "past-paper-classifier"
APP_NAME = "Past Paper Classifier"
LOCAL = {"localhost", "127.0.0.1"}


def main() -> int:
    url, icon, storage = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    try:
        from PyQt6.QtCore import QUrl, QSettings, QStandardPaths, Qt
        from PyQt6.QtGui import QIcon, QDesktopServices, QKeySequence, QShortcut, QGuiApplication
        from PyQt6.QtWidgets import (QApplication, QMainWindow, QFileDialog, QWidget, QHBoxLayout, QVBoxLayout,
                                     QPushButton, QLabel, QSizeGrip)
        from PyQt6.QtWebEngineCore import QWebEngineProfile, QWebEnginePage, QWebEngineSettings
        from PyQt6.QtWebEngineWidgets import QWebEngineView
    except Exception as e:                                   # PyQt6 / its web engine not installed here
        print(f"native window unavailable: {e}", flush=True)
        return 3

    app = QApplication([APP_ID])                             # argv[0] -> X11 WM_CLASS
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(APP_NAME)
    app.setDesktopFileName(APP_ID)                           # Wayland app_id -> the installed icon and name
    app.setWindowIcon(QIcon(icon))

    storage.mkdir(parents=True, exist_ok=True)
    profile = QWebEngineProfile(APP_ID, app)                 # own cookies / settings, kept between starts
    profile.setPersistentStoragePath(str(storage / "data"))
    profile.setCachePath(str(storage / "cache"))
    s = profile.settings()
    for attr in ("PluginsEnabled", "PdfViewerEnabled", "LocalStorageEnabled", "JavascriptCanOpenWindows",
                 "FullScreenSupportEnabled"):
        if hasattr(QWebEngineSettings.WebAttribute, attr):
            s.setAttribute(getattr(QWebEngineSettings.WebAttribute, attr), True)

    def external(qurl) -> bool:
        return qurl.scheme() in ("http", "https") and qurl.host() not in LOCAL

    class Page(QWebEnginePage):
        def acceptNavigationRequest(self, qurl, kind, main_frame):
            if main_frame and external(qurl):
                QDesktopServices.openUrl(qurl)               # other websites: your normal browser
                return False
            return super().acceptNavigationRequest(qurl, kind, main_frame)

        def createWindow(self, kind):                        # target="_blank" links
            return Popup(profile, self)

    class Popup(QWebEnginePage):
        """Catches the first address a new-tab link goes to: other sites -> browser, the app -> this window."""
        def __init__(self, prof, opener):
            super().__init__(prof, opener)
            self.opener = opener

        def acceptNavigationRequest(self, qurl, kind, main_frame):
            if external(qurl):
                QDesktopServices.openUrl(qurl)
            else:
                self.opener.load(qurl)
            self.deleteLater()
            return False

    try:
        dark = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except Exception:
        dark = True
    BAR_BG, BAR_FG = ("#0f1216", "#94a3b8") if dark else ("#e7ecf3", "#3b495e")
    own_bar = os.environ.get("PPC_SYSTEM_TITLEBAR") != "1"     # PPC_SYSTEM_TITLEBAR=1: let the desktop draw it

    class Light(QPushButton):
        """One macOS-style traffic light; shows its symbol while the mouse is over the buttons."""
        def __init__(self, color, symbol, action, parent):
            super().__init__("", parent)
            self.symbol = symbol
            self.setFixedSize(13, 13)
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.setStyleSheet(f"QPushButton{{background:{color};border:none;border-radius:6px;color:rgba(0,0,0,.6);"
                               f"font:bold 9px sans-serif;padding:0 0 1px 0}}"
                               f"QPushButton:pressed{{background:{color}cc}}")
            self.clicked.connect(action)

    class TitleBar(QWidget):
        """Traffic lights on the left, the title in the middle; drag to move, double-click to maximise."""
        def __init__(self, win):
            super().__init__(win)
            self.win = win
            self.setFixedHeight(38)
            self.setAutoFillBackground(True)
            self.setStyleSheet(f"background:{BAR_BG}")
            lay = QHBoxLayout(self)
            lay.setContentsMargins(14, 0, 14, 0)
            lay.setSpacing(8)
            self.lights = [Light("#ff5f57", "×", win.close, self),
                           Light("#febc2e", "–", win.showMinimized, self),
                           Light("#28c840", "+", self.toggle_max, self)]
            for b in self.lights:
                lay.addWidget(b)
            lay.addStretch(1)
            self.title = QLabel(APP_NAME, self)
            self.title.setStyleSheet(f"color:{BAR_FG};font-size:13px;background:transparent")
            self.title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            lay.addWidget(self.title)
            lay.addStretch(1)
            lay.addSpacing(3 * 13 + 2 * 8)                   # keeps the title centred
            self.setMouseTracking(True)

        def set_title(self, t):
            self.title.setText(t)

        def toggle_max(self):
            self.win.showNormal() if self.win.isMaximized() else self.win.showMaximized()

        def enterEvent(self, e):
            for b in self.lights:
                b.setText(b.symbol)

        def leaveEvent(self, e):
            for b in self.lights:
                b.setText("")

        def mousePressEvent(self, e):
            if e.button() == Qt.MouseButton.LeftButton and self.win.windowHandle():
                self.win.windowHandle().startSystemMove()

        def mouseDoubleClickEvent(self, e):
            self.toggle_max()

    class Window(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle(APP_NAME)
            self.view = QWebEngineView(self)
            self.view.setPage(Page(profile, self.view))
            self.bar = None
            if own_bar:
                self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
                body = QWidget(self)
                col = QVBoxLayout(body)
                col.setContentsMargins(0, 0, 0, 0)
                col.setSpacing(0)
                self.bar = TitleBar(self)
                col.addWidget(self.bar)
                col.addWidget(self.view, 1)
                self.setCentralWidget(body)
                self.grip = QSizeGrip(self)                  # resize from the bottom-right corner
                self.grip.setFixedSize(16, 16)
                self.grip.setStyleSheet("background:transparent")
            else:
                self.setCentralWidget(self.view)
            self.view.titleChanged.connect(self.on_title)
            self.prefs = QSettings(str(storage / "window.ini"), QSettings.Format.IniFormat)
            geo = self.prefs.value("geometry")
            if geo is not None:
                self.restoreGeometry(geo)
            else:
                self.resize(1440, 920)
            self.view.setZoomFactor(float(self.prefs.value("zoom", 1.0)))
            keys = {"Ctrl+R": self.view.reload, "F5": self.view.reload, "Alt+Left": self.view.back,
                    "Alt+Right": self.view.forward, "Ctrl+=": lambda: self.zoom(0.1),
                    "Ctrl++": lambda: self.zoom(0.1), "Ctrl+-": lambda: self.zoom(-0.1),
                    "Ctrl+0": lambda: self.zoom(0), "F11": self.toggle_full,
                    "Ctrl+Q": self.close, "Ctrl+Home": lambda: self.view.load(QUrl(url))}
            for k, fn in keys.items():
                QShortcut(QKeySequence(k), self, activated=fn)
            self.view.load(QUrl(url))

        def on_title(self, t):
            title = APP_NAME if not t or t.startswith("localhost") or t.startswith(APP_NAME) else f"{t} — {APP_NAME}"
            if t.startswith(APP_NAME):
                title = t
            self.setWindowTitle(title)
            if self.bar:
                self.bar.set_title(title)

        def resizeEvent(self, e):
            super().resizeEvent(e)
            if self.bar:
                self.grip.move(self.width() - 16, self.height() - 16)
                self.grip.raise_()

        def zoom(self, d):
            z = 1.0 if d == 0 else min(2.5, max(0.5, self.view.zoomFactor() + d))
            self.view.setZoomFactor(z)
            self.prefs.setValue("zoom", z)

        def toggle_full(self):
            self.showNormal() if self.isFullScreen() else self.showFullScreen()

        def closeEvent(self, event):
            self.prefs.setValue("geometry", self.saveGeometry())
            super().closeEvent(event)

    win = Window()

    def download(req):
        """Booklet / test / mark-scheme downloads: ask where to save (starts in ~/Downloads)."""
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation) or str(Path.home())
        path, _ = QFileDialog.getSaveFileName(win, "Save", str(Path(folder) / (req.downloadFileName() or "download")))
        if not path:
            req.cancel()
            return
        req.setDownloadDirectory(str(Path(path).parent))
        req.setDownloadFileName(Path(path).name)
        req.accept()
        bar = win.statusBar()
        bar.show()
        bar.showMessage(f"Saving {Path(path).name} …")
        req.isFinishedChanged.connect(lambda: (bar.showMessage(f"Saved {path}", 6000)))

    profile.downloadRequested.connect(download)
    win.statusBar().setSizeGripEnabled(False)
    win.statusBar().hide()
    win.statusBar().messageChanged.connect(lambda m: win.statusBar().setVisible(bool(m)))
    win.show()
    rc = app.exec()
    win.view.setPage(None)                                   # tidy shutdown of the web engine
    return rc


if __name__ == "__main__":
    sys.exit(main())
