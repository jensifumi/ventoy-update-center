"""Fenster für Starttest und Live-Systeme mit Speicher."""
import time
from pathlib import Path

from PySide6.QtCore import QThread
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar,
    QPushButton, QVBoxLayout,
)

from . import persist, stick, updater, vmtest
from .gui import RateMeter, Worker, progress_text, size_text


class TaskDialog(QDialog):
    """Fenster mit einer Hintergrundaufgabe, Fortschritt und Abbrechen."""

    def __init__(self, main, title):
        super().__init__(main)
        self.main = main
        self.setWindowTitle(title)
        self.resize(720, 300)
        self.worker = self.thread = None
        self.v = QVBoxLayout(self)

    def text(self, t):
        lab = QLabel(t)
        lab.setWordWrap(True)
        self.v.addWidget(lab)
        return lab

    def footer(self):
        self.v.addStretch(1)
        self.status = self.text("Bereit.")
        row = QHBoxLayout()
        self.bar = QProgressBar()
        self.bar.setRange(0, 1)
        self.b_cancel, self.b_close = QPushButton("Abbrechen"), QPushButton("Schließen")
        self.b_cancel.clicked.connect(self.cancel)
        self.b_close.clicked.connect(self.reject)
        row.addWidget(self.bar, 1)
        for b in (self.b_cancel, self.b_close):
            b.setAutoDefault(False)
            row.addWidget(b)
        self.v.addLayout(row)
        self.enable()

    def enable(self):
        busy = self.worker is not None
        self.b_cancel.setEnabled(busy)
        self.b_close.setEnabled(not busy)

    def start(self, fn, done, text):
        self.thread, self.worker, self.meter, self._done = QThread(), Worker(fn), RateMeter(), done
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self._progress)
        self.worker.done.connect(self._finished)
        self.worker.failed.connect(self._failed)
        self.bar.setRange(0, 0)
        self.status.setText(text)
        self.enable()
        self.thread.start()

    def _progress(self, step, done, total):
        if total:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(done * 1000 / total))
            self.status.setText(f"{step}: {progress_text(done, total, self.meter.update(step, done))}")
        else:
            self.status.setText(step)

    def _stop(self):
        self.thread.quit()
        self.thread.wait(5000)
        self.worker = None
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        self.status.setText("Bereit.")
        self.enable()

    def _finished(self, res):
        self._stop()
        self._done(res)

    def _failed(self, msg):
        self._stop()
        if msg.startswith("Abgebrochen"):
            self.status.setText("Abgebrochen.")
        else:
            QMessageBox.warning(self, "Nicht abgeschlossen", msg)

    def cancel(self):
        if self.worker:
            self.worker.cancelled = True
            self.status.setText("Wird abgebrochen …")

    def reject(self):
        if self.worker is None:
            super().reject()

    def closeEvent(self, e):
        if self.worker is not None:
            e.ignore()
        else:
            super().closeEvent(e)


class VmDialog(TaskDialog):
    def __init__(self, main):
        super().__init__(main, "Starttest")
        self.text("Startet deinen Stick oder eine ISO in einem Fenster auf diesem Rechner. Auf den Stick wird dabei "
                  "nichts geschrieben. Zum Beenden schließt du das Fenster mit dem gestarteten System. Erscheint statt des "
                  "Systems ein graues Einstellungsmenü, passt die Startart nicht. Nimm dann die andere.")
        form = QFormLayout()
        self.what = QComboBox()
        if main.disk and main.disk["is_ventoy"]:
            self.what.addItem("Ganzer Stick mit Ventoy-Menü (fragt nach dem Passwort)", ("stick", main.disk["path"]))
        results = main.state.get("check_results", {})
        for p in main.catalog:
            inst = main.installed.get(p["id"])
            path = main.root / inst["rel"].lstrip("/") if main.root and inst and inst.get("rel") else None
            where = "Stick"
            if not path or not path.is_file():
                r = results.get(p["id"]) or {}
                cs = updater.cache_status(r)
                path = updater.store.DOWNLOAD_DIR / r["target_name"] if cs and cs[0] == "fertig" else None
                where = "Zwischenspeicher"
            if path and path.is_file() and path.suffix.lower() in (".iso", ".img"):
                self.what.addItem(f"Nur {p['name']} ({where}, ohne Ventoy)", ("datei", str(path)))
        for e in main.state.get("found_snapshot") or [] if main.root else []:
            f = main.root / e["rel"].lstrip("/")
            if f.is_file() and f.suffix.lower() in (".iso", ".img"):
                self.what.addItem(f"Nur {e['name']} (Stick, ohne Ventoy)", ("datei", str(f)))
        self.fw = QComboBox()
        if vmtest.firmware():
            self.fw.addItem("UEFI (wie neuere Rechner)", True)
        self.fw.addItem("BIOS (wie ältere Rechner)", False)
        form.addRow("Was starten:", self.what)
        form.addRow("Startart:", self.fw)
        self.v.addLayout(form)
        self.go = QPushButton("Starttest beginnen")
        self.go.clicked.connect(self.begin)
        self.v.addWidget(self.go)
        self.text("Nicht getestet werden Secure Boot und deine echte Hardware (Grafik, WLAN)."
                  + ("" if vmtest.has_kvm() else " <span style='color:#c77700'>Die Beschleunigung (KVM) ist nicht "
                     "verfügbar, der Test läuft deshalb sehr langsam. Meist hilft es, die Virtualisierung im BIOS "
                     "einzuschalten.</span>"))
        self.missing = not vmtest.qemu() or not vmtest.firmware()
        if self.missing:
            self.text("<span style='color:#c77700'>" + ("Für den Starttest fehlt QEMU." if not vmtest.qemu() else
                      "Für den UEFI-Start fehlt OVMF.") + "</span> Einmal in der Konsole ausführen, dann dieses "
                      "Fenster neu öffnen:")
            row = QHBoxLayout()
            cmd = QLineEdit(vmtest.install_hint())
            cmd.setReadOnly(True)
            copy = QPushButton("Kopieren")
            copy.clicked.connect(lambda: QApplication.clipboard().setText(cmd.text()))
            row.addWidget(cmd, 1)
            row.addWidget(copy)
            self.v.addLayout(row)
        self.footer()

    def enable(self):
        super().enable()
        self.go.setEnabled(self.worker is None and self.what.count() > 0 and bool(vmtest.qemu()))

    def begin(self):
        kind, path = self.what.currentData()
        uefi = self.fw.currentData()
        disk = self.main.disk

        def task(w):
            if kind == "datei":
                return vmtest.run(path, path.lower().endswith(".img"), uefi, w.is_cancelled)
            now = stick.find_stick(disk["serial"])
            if not now or now["path"] != path:
                raise updater.UpdateError("Der Stick ist nicht mehr angeschlossen.")
            stick.unmount_all(now)   # damit das gestartete System einen sauberen Stand sieht
            with vmtest.ReadAccess(path):
                return vmtest.run(path, True, uefi, w.is_cancelled)
        self.start(task, self.ended, "Das Testfenster ist offen. Schließ es, wenn du fertig bist.")

    def ended(self, sec):
        self.main.refresh_stick()
        self.status.setText("Starttest beendet." if sec > 3 else "Das Testfenster hat sich sofort wieder geschlossen.")


class PersistDialog(TaskDialog):
    SIZES = (1, 2, 4, 8, 16, 32)

    def __init__(self, main):
        super().__init__(main, "Live-System mit Speicher")
        self.text("Normalerweise ist in einem Live-System nach dem Neustart alles weg. Mit einem Speicher auf dem Stick "
                  "bleiben Einstellungen, WLAN-Passwörter und Dateien erhalten. Ventoy fragt beim Start, ob du mit "
                  "oder ohne Speicher starten willst.")
        form = QFormLayout()
        self.prog, self.size = QComboBox(), QComboBox()
        for s in self.SIZES:
            self.size.addItem(f"{s} GB", s * 1000 ** 3)
        self.size.setCurrentIndex(2)
        form.addRow("Programm:", self.prog)
        form.addRow("Größe:", self.size)
        self.v.addLayout(form)
        self.note = self.text("")
        row = QHBoxLayout()
        self.b_new, self.b_del = QPushButton("Speicher anlegen"), QPushButton("Speicher löschen")
        self.b_new.clicked.connect(self.create_)
        self.b_del.clicked.connect(self.delete)
        row.addWidget(self.b_new)
        row.addWidget(self.b_del)
        self.v.addLayout(row)
        self.text("<b>Achtung:</b> Der Speicher ist nicht verschlüsselt. Wer den Stick hat, kann alles darauf lesen.")
        self.prog.currentIndexChanged.connect(lambda _=0: self.enable())
        self.footer()
        self.fill()

    def fill(self):
        keep = self.prog.currentData()
        have = persist.existing(self.main.root)
        self.prog.blockSignals(True)
        self.prog.clear()
        ids = [p["id"] for p in self.main.catalog if p["id"] in persist.SUPPORTED and p["id"] in self.main.installed]
        for pid in ids + [h for h in have if h not in ids]:
            try:
                name = self.main.project(pid)["name"]
            except StopIteration:
                name = pid
            state = f"Speicher: {size_text(have[pid])}" if pid in have else "ohne Speicher"
            self.prog.addItem(f"{name} ({state})" + ("" if pid in ids else ", Programm fehlt auf dem Stick"), pid)
        i = self.prog.findData(keep)
        self.prog.setCurrentIndex(max(i, 0) if self.prog.count() else -1)
        self.prog.blockSignals(False)
        self.enable()

    def enable(self):
        super().enable()
        pid, busy = self.prog.currentData(), self.worker is not None
        have = persist.existing(self.main.root)
        self.b_new.setEnabled(not busy and pid in persist.SUPPORTED and pid in self.main.installed)
        self.b_new.setText("Speicher neu anlegen" if pid in have else "Speicher anlegen")
        self.b_del.setEnabled(not busy and pid in have)
        free = stick.free_space(self.main.root)
        hint = persist.SUPPORTED.get(pid, ("", ""))[1] if pid else \
            "Auf dem Stick ist kein Live-System, das dafür geeignet ist (z.B. Linux Mint oder Ubuntu)."
        self.note.setText(f"Frei auf dem Stick: {size_text(free)}. " + hint)

    def create_(self):
        pid, size = self.prog.currentData(), self.size.currentData()
        root, rel = self.main.root, self.main.installed[pid]["rel"]
        old = persist.existing(root).get(pid)
        if old and QMessageBox.warning(
                self, "Speicher ersetzen", "Der vorhandene Speicher wird ersetzt. Alles, was darin gespeichert ist, "
                "geht verloren.\n\nFortfahren?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.start(lambda w: persist.create(root, pid, rel, size, w.prog, w.is_cancelled), self.created,
                   "Speicher wird angelegt …")

    def created(self, _res):
        self.fill()
        self.main.log("Speicher für Live-System angelegt.")
        QMessageBox.information(self, "Speicher angelegt", "Der Speicher ist angelegt und geprüft.\n\nWähl beim Start "
                                "im Ventoy-Menü das Programm und danach den Eintrag mit „.dat“.")

    def delete(self):
        pid = self.prog.currentData()
        if QMessageBox.warning(self, "Speicher löschen", "Alles, was in diesem Speicher liegt, geht endgültig "
                               "verloren. Das Programm selbst bleibt.\n\nLöschen?", QMessageBox.Yes | QMessageBox.No,
                               QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            persist.remove(self.main.root, pid)
        except (updater.UpdateError, OSError) as e:
            QMessageBox.warning(self, "Nicht gelöscht", str(e))
        self.fill()


def stamp():
    return time.strftime("%Y-%m-%d")


def default_file():
    return str(Path.home() / f"ventoy-einstellungen-{stamp()}.json")
