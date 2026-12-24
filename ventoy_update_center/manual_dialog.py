"""Programme, die nur im Browser zu laden sind: Webseite öffnen, Speicherort nennen, fertige Datei selbst erkennen."""
import re
import struct
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout,
)

from . import sources, store, updater
from .i18n import tr

COPY_SUFFIX = re.compile(r"\s?\(\d+\)(?=\.[^.]+$)")   # Browser hängen bei doppeltem Namen " (1)" an
POLL_MS = 1500


def supported(p):
    """Nur Einträge mit Webseite und bekanntem Dateinamen lassen sich so führen."""
    return (p["check"]["type"] == "manual" and str(p.get("homepage", "")).startswith("https://")
            and p.get("filename_regex", "$^") != "$^")


def download_dir(cfg):
    """Zuletzt gewählter Ordner, sonst der Download-Ordner des Systems."""
    d = cfg.get("manual_dir")
    if d and Path(d).is_dir():
        return Path(d)
    return Path(QStandardPaths.writableLocation(QStandardPaths.DownloadLocation) or Path.home())


def find(p, folder):
    """Neueste passende Datei: (Pfad, Version, Name für den Stick, Größe, Änderungszeit) oder None."""
    rx, hits = re.compile(p["filename_regex"]), []
    try:
        for f in Path(folder).iterdir():
            name = COPY_SUFFIX.sub("", f.name)
            m = rx.match(name)
            if m and f.is_file():
                st = f.stat()
                if st.st_size:   # Firefox legt zuerst eine leere Datei mit dem endgültigen Namen an
                    hits.append((f, m.groupdict().get("v") or "", name, st.st_size, st.st_mtime))
    except OSError:
        return None
    return max(hits, key=lambda h: (sources.version_key(h[1]), h[4])) if hits else None


def complete(path):
    """Eine ISO nennt am Anfang ihre eigene Größe. False: keine ISO oder nicht vollständig geladen."""
    path = Path(path)
    if path.suffix.lower() != ".iso":
        return True
    try:
        with open(path, "rb") as f:
            f.seek(16 * 2048)
            d = f.read(2048)
        return len(d) == 2048 and d[1:6] == b"CD001" and struct.unpack_from("<I", d, 80)[0] * 2048 <= path.stat().st_size
    except OSError:
        return False


class ManualDialog(QDialog):
    """Nach „Übernehmen“ stehen in .hit die Datei und in .sha die eingetragene Prüfsumme (oder None)."""

    def __init__(self, main, project):
        super().__init__(main)
        self.main, self.p = main, project
        self.folder = download_dir(main.cfg)
        self.have = (main.installed.get(project["id"]) or {}).get("version")
        self.hit = self.last = self.sha = None
        self.setWindowTitle(tr("{0} laden", project["name"]))
        self.setMinimumWidth(680)
        v = QVBoxLayout(self)
        v.setSpacing(12)
        if project.get("warning"):
            self._text(v, "⚠ " + project["warning"]).setStyleSheet("color:#ef6c00")

        self._text(v, tr("1. Auf der Webseite die ISO-Datei herunterladen."), True)
        row = QHBoxLayout()
        if project.get("file_hint"):
            row.addWidget(self._text(None, tr("Richtige Datei: {0}", project["file_hint"])), 1)
        else:
            row.addStretch(1)
        self.web = QPushButton(tr("Webseite öffnen"))
        self.web.clicked.connect(self.open_web)
        row.addWidget(self.web)
        v.addLayout(row)

        self._text(v, tr("2. In diesem Ordner speichern:"), True)
        row = QHBoxLayout()
        self.path = QLineEdit(str(self.folder))
        self.path.setReadOnly(True)
        row.addWidget(self.path, 1)
        for text, fn in ((tr("Pfad kopieren"), lambda: QApplication.clipboard().setText(self.path.text())),
                         (tr("Anderer Ordner …"), self.choose)):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(fn)
            row.addWidget(b)
        v.addLayout(row)
        self._text(v, tr("Die meisten Browser speichern von selbst dort. Du musst nichts umbenennen."))

        self._text(v, tr("3. Das Programm erkennt die fertige Datei und kopiert sie nach /ISO/{0} auf dem Stick.", project["folder"]), True)
        self.state = self._text(v, "")
        self.sum = QLineEdit()
        self.sum.setPlaceholderText(tr("SHA256 von der offiziellen Download-Seite (empfohlen)"))
        self.sum.setToolTip(tr("Ohne Prüfsumme lässt sich nicht prüfen, ob die Datei echt ist."))
        self.sum.textChanged.connect(self.show_state)
        v.addWidget(self.sum)

        row = QHBoxLayout()
        row.addStretch(1)
        self.go = QPushButton(tr("Auf den Stick kopieren"))
        self.go.clicked.connect(self.take)
        close = QPushButton(tr("Schließen"))
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        row.addWidget(self.go)
        row.addWidget(close)
        v.addLayout(row)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.finished.connect(self.timer.stop)
        self.timer.start(POLL_MS)
        self.poll()

    def _text(self, layout, text, bold=False):
        lab = QLabel(text)
        lab.setTextFormat(Qt.PlainText)
        lab.setWordWrap(True)
        lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
        if bold:
            f = lab.font()
            f.setBold(True)
            lab.setFont(f)
        if layout is not None:
            layout.addWidget(lab)
        return lab

    def open_web(self):
        QDesktopServices.openUrl(QUrl(self.p["homepage"]))

    def choose(self):
        d = QFileDialog.getExistingDirectory(self, tr("Ordner wählen"), str(self.folder))
        if d:
            self.folder = Path(d)
            self.path.setText(d)
            self.main.cfg = store.load_config()
            self.main.cfg["manual_dir"] = d
            store.save_config(self.main.cfg)
            self.last = None
            self.poll()

    def poll(self):
        """Fertig ist die Datei, wenn sie sich zwischen zwei Blicken nicht mehr ändert und vollständig ist."""
        now = find(self.p, self.folder)
        steady = now is not None and now == self.last
        self.last = now
        self.hit = now if steady and complete(now[0]) else None
        self.steady = steady
        self.show_state()

    def show_state(self, *_):
        from .gui import size_text
        want = self.sum.text().strip()
        sum_ok = not want or bool(sources.HEX64.match(want))
        self.go.setEnabled(bool(self.hit) and sum_ok)
        if self.hit:
            text = tr("Gefunden: {0} ({1})", self.hit[0].name, size_text(self.hit[3]))
            if self.have and self.hit[1] == self.have:
                text += "\n" + tr("Diese Version liegt schon auf dem Stick.")
            if not sum_ok:
                text += "\n" + tr("Die Prüfsumme ist kein SHA256-Wert (64 Zeichen, 0 bis 9 und a bis f).")
        elif self.last and self.steady:
            text = tr("{0} ist unvollständig oder keine ISO-Datei. Läuft der Download noch? Sonst bitte neu laden.", self.last[0].name)
        elif self.last:
            text = tr("{0} wird geprüft …", self.last[0].name)
        else:
            text = tr("Warte auf die Datei …")
        if self.state.text() != text:
            self.state.setText(text)

    def take(self):
        self.sha = self.sum.text().strip() or None
        self.accept()


def run_import(root, project, hit, sha, progress, cancel):
    """Prüfen und unter dem richtigen Namen auf den Stick kopieren. Die geladene Datei bleibt liegen."""
    path, version, name = hit[:3]
    return updater.import_manual(root, project, str(path), version or None, sha, progress, cancel, target_name=name)
