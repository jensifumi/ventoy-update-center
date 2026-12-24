"""Grafische Oberfläche (PySide6 / Qt 6)."""
import html
import time
import traceback
from collections import deque
from pathlib import Path

from PySide6.QtCore import (
    QLibraryInfo, QObject, QProcess, QSize, Qt, QThread, QTimer, QTranslator, QUrl, Signal,
)
from PySide6.QtGui import QAction, QActionGroup, QColor, QDesktopServices, QFontDatabase, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget, QWidgetAction,
)

from . import __version__, core, i18n, icons, manual_dialog, sources, stick, store, transfer, updater
from .i18n import dec, thousands, tr

COLS = ["", tr("Name"), tr("Ordner"), tr("Installiert"), tr("Verfügbar"), tr("Größe"), tr("Status"), tr("Fortschritt"), tr("Offizielle Quelle"),
        tr("Prüfsumme"), "Secure Boot"]
STATUS_COLORS = {
    core.AKTUELL: "#2e7d32", core.UPDATE: "#1565c0", core.OHNE_SUMME: "#ef6c00",
    core.FEHLT: "#6a1b9a", core.MANUELL: "#ef6c00", core.FEHLER: "#c62828", core.GEAENDERT: "#1565c0",
}
GB = 1000 ** 3
# hell, damit der Text darauf lesbar bleibt
BAR_COLORS = {"stick": "#81c784", "cache": "#90caf9", "teil": "#ffb74d", "aktiv": "#ce93d8"}


def size_text(n):
    """Dateigröße in den Einheiten der Hersteller: 6,2 GB oder 650 MB."""
    if not n:
        return "-"
    return dec(f"{n / GB:.1f} GB") if n >= GB else f"{max(n / 1e6, 1):.0f} MB"


def mb_text(n):
    return thousands(f"{n / 1e6:,.0f} MB")


def duration_text(sec):
    if sec < 60:
        return tr("unter 1 Min.")
    mins = round(sec / 60)
    if mins < 60:
        return tr("etwa {0} Min.", mins)
    return tr("etwa {0} Std. {1} Min.", mins // 60, mins % 60)


STEP_WRITE, STEP_READ, STEP_LOAD = tr("Übertragung"), tr("Kontrolle auf Stick"), tr("Download")


def queue_seconds(queue, rates):
    """Geschätzte Dauer für [(id, Bytes, schon geladen?, auf den Stick?)]. rates: Schritt -> Bytes/s.
    None, wenn eine Größe oder eine nötige Geschwindigkeit nicht bekannt ist."""
    write, read, load = (rates.get(s) for s in (STEP_WRITE, STEP_READ, STEP_LOAD))
    sec = 0.0
    for _pid, size, cached, to_stick in queue:
        if not size or (to_stick and not write) or (not cached and not load):
            return None
        if not cached:
            sec += size / load
        if to_stick:
            sec += size / write + size / (read or write)
    return sec


class RateMeter:
    """Übertragungsrate über die letzten Sekunden. Beginnt bei jedem neuen Schritt von vorn."""
    WINDOW = 8.0

    def __init__(self):
        self.key, self.samples = None, deque()

    def update(self, key, done, now=None):
        now = time.monotonic() if now is None else now
        if key != self.key or (self.samples and done < self.samples[-1][1]):
            self.key = key
            self.samples.clear()
        self.samples.append((now, done))
        while len(self.samples) > 2 and now - self.samples[1][0] >= self.WINDOW:
            self.samples.popleft()
        t0, d0 = self.samples[0]
        return (done - d0) / (now - t0) if now - t0 >= 0.5 else None


def progress_text(done, total, rate):
    parts = [f"{int(done * 100 / total)} %"] if total else [mb_text(done)]
    if rate is not None:
        mbs = rate / 1e6
        parts.append((dec(f"{mbs:.1f}") if mbs < 10 else f"{mbs:.0f}") + " MB/s")
    if total:
        parts.append(tr("noch {0}", mb_text(max(total - done, 0))))
        if rate:
            parts.append(duration_text((total - done) / rate))
    return ", ".join(parts)


ABORTED = tr("Abgebrochen. Die gerade laufende Datei wurde verworfen, bereits Fertiges bleibt.")


class Worker(QObject):
    progress = Signal(str, object, object)   # Schritt, erledigt, gesamt
    row = Signal(str, str, object, object)   # Projekt-ID, Schritt, erledigt, gesamt
    message = Signal(str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, *args, **kw):
        super().__init__()
        self.fn, self.args, self.kw = fn, args, kw
        self.cancelled = False

    def run(self):
        try:
            res = self.fn(self, *self.args, **self.kw)
            self.done.emit(res)
        except updater.Cancelled:
            self.failed.emit(ABORTED)
        except Exception as e:  # noqa: BLE001
            store.log("fehler", ursache=str(e), details=traceback.format_exc()[-1500:])
            self.failed.emit(str(e))

    def prog(self, step, done, total):
        self.progress.emit(step, done, total)

    def rowprog(self, pid, name):
        """Fortschritts-Rückruf, der zusätzlich den Balken in der Zeile des Projekts bewegt."""
        def cb(step, done, total):
            self.progress.emit(f"{name}: {step}", done, total)
            self.row.emit(pid, step, done, total)
        return cb

    def is_cancelled(self):
        return self.cancelled


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Ventoy Update Center {__version__}")
        self.resize(1250, 760)
        self.cfg = store.load_config()
        self.state = store.load_state()
        self.catalog = sources.active_projects(self.cfg)
        self.disk = None
        self.root = None
        self.vinfo = {}
        self.installed = self.state.get("stick_snapshot", {})
        self.thread = None
        self.worker = None
        self.meter = RateMeter()
        self._rate = None
        self._rates = {}    # Schritt -> zuletzt gemessene Bytes/s
        self._queue = []    # was in der laufenden Aufgabe insgesamt ansteht
        self.icons = icons.IconStore(self)
        self.icons.ready.connect(self._icon_ready)
        self._build()
        self.refresh_stick()
        self.watch = QTimer(self)   # Stick später eingesteckt oder abgezogen: Anzeige von selbst anpassen
        self.watch.timeout.connect(self._watch_stick)
        self.watch.start(4000)
        if sources.USER_CATALOG_ERROR:
            self.log(sources.USER_CATALOG_ERROR)
        if self.state.get("check_results") and self.state.get("check_app_version") != __version__:
            self.log(tr("Neue Programmversion {0}: Quellen werden automatisch neu geprüft.", __version__))
            self.do_check()

    # ---------- Aufbau ----------
    def _build(self):
        w = QWidget()
        lay = QVBoxLayout(w)

        box = QGroupBox(tr("Status"))
        g = QGridLayout(box)
        self.lbl = {}
        fields = [("stick", tr("USB-Stick")), ("vinst", tr("Ventoy auf dem Stick")), ("vlat", tr("Aktuelle Ventoy-Version")),
                  ("sb", tr("Secure-Boot-Unterstützung")), ("isos", tr("ISO-Dateien")), ("upd", tr("Verfügbare Updates")),
                  ("free", tr("Freier Speicherplatz")), ("check", tr("Letzte Prüfung")),
                  ("last", tr("Letzter erfolgreicher Update-Lauf")), ("integ", tr("Integritätsprüfungen"))]
        for i, (k, t) in enumerate(fields):
            g.addWidget(QLabel(f"<b>{t}:</b>"), i % 5, (i // 5) * 2)
            self.lbl[k] = QLabel("-")
            self.lbl[k].setTextInteractionFlags(Qt.TextSelectableByMouse)
            g.addWidget(self.lbl[k], i % 5, (i // 5) * 2 + 1)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)
        g.addWidget(QLabel(tr("<b>Belegung des Sticks:</b>")), 5, 0)
        self.space = QProgressBar()
        self.space.setRange(0, 1000)
        self.space.setMinimumHeight(24)
        g.addWidget(self.space, 5, 1, 1, 3)
        g.addWidget(QLabel(tr("<b>Geschwindigkeit:</b>")), 6, 0)
        self.speed = QLabel()
        self.speed.setWordWrap(True)
        self.speed.setToolTip((tr("Rot: langsam, Gelb: mittel, Grün: schnell. Der schlechtere Wert zählt.") + "\n")
                              + "\n".join(tr("{0}: Gelb ab {1} MB/s, Grün ab {2} MB/s", n, updater.SPEED_LIMITS[k][0], updater.SPEED_LIMITS[k][1])
                                          for n, k in ((tr("Schreiben"), "write"), (tr("Lesen"), "read"))))
        self.speed_btn = QPushButton(tr("Geschwindigkeit testen"))
        self.speed_btn.setToolTip(tr("Schreibt bis zu 1 GB Testdaten auf den Stick, liest sie zurück und löscht sie wieder."))
        self.speed_btn.clicked.connect(self.do_speed_test)
        sp = QHBoxLayout()
        sp.addWidget(self.speed, 1)
        sp.addWidget(self.speed_btn)
        self.move_btn = QPushButton(tr("Auf anderen Stick umziehen …"))
        self.move_btn.setToolTip(tr("Neue Sticks testen und vergleichen, dann alles auf den schnelleren kopieren."))
        self.move_btn.clicked.connect(self.do_move)
        sp.addWidget(self.move_btn)
        g.addLayout(sp, 6, 1, 1, 3)
        lay.addWidget(box)

        row = QHBoxLayout()
        self.buttons = {}
        for key, text, fn in [
            ("check", tr("Auf Updates prüfen"), self.do_check),
            ("dl", tr("Alle Updates herunterladen"), self.do_download_all),
            ("inst", tr("Ausgewählte Updates installieren"), self.do_install_selected),
            ("ventoy", tr("Ventoy aktualisieren"), self.do_ventoy_update),
            ("verify", tr("USB-Stick überprüfen"), self.do_verify),
            ("hist", tr("Update-Verlauf anzeigen"), self.show_history),
        ]:
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
            self.buttons[key] = b
        lay.addLayout(row)
        self.buttons["speed"] = self.speed_btn
        self.buttons["move"] = self.move_btn

        srow = QHBoxLayout()
        self.pick_btn = QToolButton()
        self.pick_btn.setText((tr("Programme auswählen") + "  "))
        self.pick_btn.setToolTip(tr("Angehakt: kommt auf den Stick. Abgehakt: wird vom Stick entfernt."))
        self.pick_btn.setPopupMode(QToolButton.InstantPopup)
        self.pick_btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.picker = ProgramPicker(self)
        self.pick_btn.setMenu(self.picker)
        srow.addWidget(self.pick_btn)
        self.buttons["pick"] = self.pick_btn
        own = QPushButton(tr("Eigenes Projekt hinzufügen …"))
        own.clicked.connect(lambda: self.edit_project())
        srow.addWidget(own)
        self.buttons["own"] = own
        srow.addSpacing(30)
        for text, state in ((tr("Alle auswählen"), True), (tr("Auswahl aufheben"), False)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, st=state: self.set_all_checked(st))
            srow.addWidget(b)
        b = QPushButton(tr("Heruntergeladene anhaken"))
        b.setToolTip(tr("Hakt genau die Einträge an, die fertig im Zwischenspeicher liegen und auf den Stick "
        "können."))
        b.clicked.connect(self.check_downloaded)
        srow.addWidget(b)
        self.buttons["dlsel"] = b
        srow.addStretch(1)
        for key, text, tip, fn in (
                ("vm", tr("Starttest …"), tr("Stick oder ISO in einem Fenster starten, ohne Neustart."), self.do_vmtest),
                ("persist", tr("Live-Speicher …"), tr("Live-System anlegen, das Einstellungen behält."), self.do_persist)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            srow.addWidget(b)
            self.buttons[key] = b
        b = QPushButton(tr("Zwischenspeicher aufräumen …"))
        b.setToolTip(tr("Heruntergeladene Dateien auf diesem Rechner löschen:\n{0}", store.DOWNLOAD_DIR))
        b.clicked.connect(self.do_clean_cache)
        srow.addWidget(b)
        self.buttons["clean"] = b
        lay.addLayout(srow)

        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
        self.table.setIconSize(QSize(22, 22))
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)  # jede Spalte per Maus veränderbar
        hh.setStretchLastSection(True)
        self._widths_set = False
        self.bars = {}
        self.table.cellDoubleClicked.connect(self.open_source)
        self.table.itemChanged.connect(self._selection_changed)
        self.table.setToolTip(tr("Doppelklick öffnet die offizielle Download-Seite"))
        lay.addWidget(self.table, 1)

        prow = QHBoxLayout()
        self.plabel = QLabel(tr("Bereit."))
        self.pbar = QProgressBar()
        self.pbar.setMaximumWidth(380)
        self.cancel_btn = QPushButton(tr("Abbrechen"))
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel)
        prow.addWidget(self.plabel, 1)
        prow.addWidget(self.pbar)
        prow.addWidget(self.cancel_btn)
        lay.addLayout(prow)

        self.logview = QPlainTextEdit()
        self.logview.setReadOnly(True)
        self.logview.setMaximumHeight(120)
        lay.addWidget(self.logview)
        self.setCentralWidget(w)

        m = self.menuBar()
        f = m.addMenu(tr("&Datei"))
        self._act(f, tr("Eigenes Projekt hinzufügen …"), lambda: self.edit_project())
        self._act(f, tr("Eigene ISO-Dateien und Ablageordner …"), self.show_selection)
        self._act(f, tr("ISO manuell hinzufügen …"), self.do_manual_import)
        self._act(f, tr("Software-Liste als Datei bearbeiten …"), self.edit_list_file)
        self._act(f, tr("Einstellungen …"), self.show_settings)
        self._act(f, tr("Auswahl und eigene Projekte speichern …"), self.do_export)
        self._act(f, tr("Auswahl und eigene Projekte laden …"), self.do_import)
        f.addSeparator()
        self._act(f, tr("Beenden"), self.close)
        s = m.addMenu(tr("&Stick"))
        self._act(s, tr("Ersteinrichtung (Ventoy installieren) …"), self.do_setup)
        self._act(s, tr("Vorhandenen Ventoy-Stick zuordnen …"), self.do_assign)
        self._act(s, tr("Auf anderen Stick umziehen, Reserve, Echtheitstest …"), self.do_move)
        self._act(s, tr("Starttest …"), self.do_vmtest)
        self._act(s, tr("Live-System mit Speicher …"), self.do_persist)
        self._act(s, tr("Stick neu einlesen"), self.refresh_stick)
        lang = m.addMenu(tr("Sprache") + ("" if i18n.LANG == "en" else " / Language"))
        group = QActionGroup(self)
        cur = self.cfg.get("language") if self.cfg.get("language") in i18n.LANGS else None
        for code, name in [(None, tr("Wie das System")), *i18n.LANGS.items()]:
            a = QAction(name, self, checkable=True, checked=code == cur)
            a.triggered.connect(lambda _=False, c=code: self.set_language(c))
            group.addAction(a)
            lang.addAction(a)
        h = m.addMenu(tr("&Hilfe"))
        self._act(h, tr("Bedienungsanleitung öffnen"), self.open_manual)
        self._act(h, tr("Über …"), self.show_about)

    def _act(self, menu, text, fn):
        a = QAction(text, self)
        a.triggered.connect(fn)
        menu.addAction(a)

    def log(self, text):
        self.logview.appendPlainText(time.strftime("%H:%M:%S  ") + text)

    # ---------- Hintergrundaufgaben ----------
    def run_task(self, fn, on_done, *args, **kw):
        if self.thread and self.thread.isRunning():
            QMessageBox.information(self, tr("Bitte warten"), tr("Es läuft bereits eine Aufgabe."))
            return
        self.thread = QThread()
        self.worker = Worker(fn, *args, **kw)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self._on_progress)
        self.worker.row.connect(self._on_row)
        self.worker.message.connect(self.log)
        self._on_done = on_done
        self.worker.done.connect(self._worker_done)   # gebundene Methode: läuft im GUI-Thread
        self.worker.failed.connect(self._failed)
        self.worker.done.connect(self.thread.quit)
        self.worker.failed.connect(self.thread.quit)
        for b in self.buttons.values():
            b.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.meter = RateMeter()
        self._queue = []
        self._rates = self._known_rates()
        self.thread.start()

    def _on_progress(self, step, done, total):
        self._rate = None
        if total:
            self.pbar.setRange(0, 1000)
            self.pbar.setValue(int(done * 1000 / total))
            if total < 1000:   # Anzahl (z.B. geprüfte Quellen), keine Bytes
                self.plabel.setText(tr("{0}: {1} von {2}", step, done, total))
            else:
                self._rate = self.meter.update(step, done)
                self.plabel.setText(f"{step}: {progress_text(done, total, self._rate)}")
        elif isinstance(done, int) and done >= 1000:
            self._rate = self.meter.update(step, done)
            self.pbar.setRange(0, 0)
            self.plabel.setText(f"{step}: {progress_text(done, None, self._rate)}")
        else:
            self.pbar.setRange(0, 0)
            self.plabel.setText(step)

    def _bar(self, pid):
        b = self.bars.get(pid)
        return b

    def _set_bar(self, b, kind, pct, text):
        if pct is None:
            b.setRange(0, 0)
        else:
            b.setRange(0, 100)
            b.setValue(int(pct))
        b.setFormat(text)
        b.setStyleSheet("QProgressBar{text-align:center;color:#111;background:#f4f4f4;border:1px solid #aaa}"
                        f"QProgressBar::chunk{{background:{BAR_COLORS.get(kind, '#888')}}}")

    def _known_rates(self):
        """Startwerte für die Zeitschätzung: letzte Messung des Sticks und letzter Download."""
        rates = {k: v for k, v in self._rates.items() if k == STEP_LOAD}
        s = (self.state.get("speed") or {}).get(self.cfg.get("stick_serial"))
        if s:
            rates.update({STEP_WRITE: s["write"] * 1e6, STEP_READ: s["read"] * 1e6})
        return rates

    def _make_queue(self, items, to_stick):
        out = []
        for p, r in items:
            cs = updater.cache_status(r)
            cached = bool(r.get("local") or (cs and cs[0] in ("fertig", "geladen")))
            size = r.get("size") or (cs[2] if cached and cs else None)
            if r.get("local") and not size:
                try:
                    size = Path(r["url"]).stat().st_size
                except OSError:
                    pass
            out.append((p["id"], size, cached, to_stick))
        return out

    def _show_total_time(self, pid, step, done, total):
        """Hängt unten die geschätzte Restzeit für alle noch offenen Dateien an."""
        if self._rate:
            self._rates[step] = self._rate
        pos = next((i for i, q in enumerate(self._queue) if q[0] == pid), None)
        if pos is None or len(self._queue) < 2 and step != STEP_WRITE or not total or not self._rate:
            return
        sec = (total - done) / self._rate
        _pid, size, _cached, to_stick = self._queue[pos]
        if step == STEP_WRITE:
            sec += total / (self._rates.get(STEP_READ) or self._rate)
        elif to_stick and step != STEP_READ:
            own = queue_seconds([(pid, size or total, True, True)], self._rates)
            if own is None:
                return
            sec += own
        rest = queue_seconds(self._queue[pos + 1:], self._rates)
        if rest is not None:
            self.plabel.setText(tr("{0}   |   Insgesamt noch {1}", self.plabel.text(), duration_text(sec + rest)))

    def _on_row(self, pid, step, done, total):
        self._show_total_time(pid, step, done, total)
        b = self._bar(pid)
        if not b:
            return
        if total:
            self._set_bar(b, "aktiv", done * 100 / total, f"{step}: {progress_text(done, total, self._rate)}")
        else:
            self._set_bar(b, "aktiv", None, f"{step}: {progress_text(done, None, self._rate)}" if done else step)

    def downloaded_ids(self):
        """Fertig im Zwischenspeicher und noch nicht auf dem Stick."""
        return [p["id"] for p, r, _ in self._candidates([p["id"] for p in self.catalog])
                if not r.get("local") and (updater.cache_status(r) or ("",))[0] in ("fertig", "geladen")]

    def check_downloaded(self):
        ids = self.downloaded_ids()
        if not ids:
            QMessageBox.information(self, tr("Hinweis"), tr("Im Zwischenspeicher liegt keine fertige Datei, die noch auf den Stick muss."))
            return
        self.set_all_checked(True, ids)
        self.log(tr("{0} heruntergeladene Einträge angehakt.", len(ids)))

    def do_clean_cache(self):
        self.refresh_stick()
        results = self.state.get("check_results", {})
        on_stick = {p["id"] for p in self.catalog if self.root and results.get(p["id"])
                    and core.evaluate(p, results[p["id"]], self.installed.get(p["id"])) == core.AKTUELL}
        entries = updater.cache_overview(self.catalog, results, on_stick)
        if not entries:
            QMessageBox.information(self, tr("Zwischenspeicher"), tr("Der Zwischenspeicher ist leer."))
            return
        junk = [e for e in entries if e["state"] != "gebraucht"]
        need = [e for e in entries if e["state"] == "gebraucht"]

        def part(title, es):
            lines = [f"• {e['name']}  ({stick.human(e['size'])})" for e in es[:15]]
            if len(es) > 15:
                lines.append(("• " + tr("und {0} weitere", len(es) - 15)))
            return f"{title} ({stick.human(sum(e['size'] for e in es))}):\n" + "\n".join(lines)
        parts = []
        if junk:
            parts.append(part(tr("Überflüssig: veraltet, schon auf dem Stick oder nicht mehr ausgewählt"), junk))
        if need:
            parts.append(part(tr("Noch gebraucht: müsstest du sonst erneut herunterladen"), need))
        box = QMessageBox(QMessageBox.Question, tr("Zwischenspeicher aufräumen"), "\n\n".join(parts)
                          + ("\n\n" + tr("Der Stick und deine eigenen ISO-Dateien werden nicht verändert.")),
                          QMessageBox.NoButton, self)
        b_junk = box.addButton(tr("Überflüssiges löschen"), QMessageBox.AcceptRole) if junk else None
        b_all = box.addButton(tr("Alles löschen"), QMessageBox.DestructiveRole) if need else None
        b_no = box.addButton(tr("Abbrechen"), QMessageBox.RejectRole)
        box.setDefaultButton(b_junk or b_no)
        box.setEscapeButton(b_no)
        box.exec()
        hit = box.clickedButton()
        if hit is None or hit not in (b_junk, b_all):
            return
        names, freed, bad = updater.clean_cache(entries if hit is b_all else junk)
        self.fill_table()
        self.log(tr("Zwischenspeicher aufgeräumt: {0} Datei(en), {1} frei geworden.", len(names), stick.human(freed)))
        if bad:
            QMessageBox.warning(self, tr("Zwischenspeicher"), (tr("Nicht gelöscht:") + "\n") + "\n".join(bad))

    def set_all_checked(self, on, only=None):
        """only: nur diese Einträge anhaken, alle anderen abwählen."""
        self.table.blockSignals(True)
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.flags() & Qt.ItemIsUserCheckable:
                yes = on and (only is None or it.data(Qt.UserRole) in only)
                it.setCheckState(Qt.Checked if yes else Qt.Unchecked)
        self.table.blockSignals(False)
        n = len(self.selected_ids())
        self.buttons["dl"].setText(tr("Ausgewählte herunterladen ({0})", n) if n else tr("Alle Updates herunterladen"))

    def _selection_changed(self, item):
        """Beschriftung zeigt, ob alle oder nur die angehakten Einträge geladen werden."""
        if item.column() != 0:
            return
        n = len(self.selected_ids())
        self.buttons["dl"].setText(tr("Ausgewählte herunterladen ({0})", n) if n else tr("Alle Updates herunterladen"))

    def _idle(self):
        self.pbar.setRange(0, 1)
        self.pbar.setValue(0)
        self.cancel_btn.setEnabled(False)
        for b in self.buttons.values():
            b.setEnabled(True)

    def _worker_done(self, res):
        self._idle()
        self.plabel.setText(tr("Fertig."))
        if self._on_done:
            self._on_done(res)

    def _failed(self, msg):
        self._idle()
        self.plabel.setText(tr("Fehler."))
        self.log((tr("FEHLER:") + " ") + msg)
        QMessageBox.warning(self, tr("Fehler"), msg)
        self.refresh_stick()

    def cancel(self):
        if self.worker:
            self.worker.cancelled = True
            self.plabel.setText(tr("Wird abgebrochen …"))

    # ---------- Stick ----------
    def refresh_stick(self):
        self.cfg = store.load_config()
        self.disk, self.root, self.vinfo = None, None, {}
        try:
            self.disk = stick.find_stick(self.cfg.get("stick_serial"))
        except stick.StickError as e:
            self.log(str(e))
        if self.disk and self.disk["is_ventoy"]:
            try:
                self.root = stick.data_mount(self.disk)
                self.vinfo = stick.ventoy_info(self.disk)
                self.installed = updater.scan_stick(self.root, self.catalog)
                self.state = store.load_state()
                self.state["stick_snapshot"] = self.installed
                self.state["found_snapshot"] = updater.found_images(self.root, self.installed)
                store.save_state(self.state)
            except stick.StickError as e:
                self.log(str(e))
        self.update_view()

    def _watch_stick(self):
        busy = self.thread and self.thread.isRunning()
        if busy or QApplication.activeModalWidget() or QApplication.activePopupWidget():
            return
        try:
            d = stick.find_stick(self.cfg.get("stick_serial"))
        except (stick.StickError, OSError, ValueError):
            return
        if (d and d["path"]) != (self.disk and self.disk["path"]):
            self.log(tr("Stick erkannt.") if d else tr("Stick abgezogen."))
            self.refresh_stick()

    def _show_space(self):
        """Freier Platz und Belegungsbalken. Ohne Stick: letzter bekannter Stand."""
        now = None
        if self.root:
            try:
                now = list(stick.usage(self.root))
            except OSError as e:
                self.log(tr("Freier Speicherplatz nicht lesbar: {0}", e))
        if now and now != self.state.get("stick_usage"):
            self.state = store.load_state()
            self.state["stick_usage"] = now
            store.save_state(self.state)
        total, free = now or self.state.get("stick_usage") or (0, 0)
        if not total:
            self.lbl["free"].setText("- " + tr("(Stick nicht angeschlossen)") if not self.disk else "- " + tr("(nicht lesbar)"))
            self.space.setValue(0)
            self.space.setFormat(tr("Noch keine Angabe, bitte Stick anschließen"))
            self.space.setStyleSheet("")
            return
        used = total - free
        pct = used * 100 / total
        old = "" if now else tr(", letzter Stand")
        self.lbl["free"].setText(dec(tr("{0} GB von {1} GB{2}", f'{free / GB:.1f}', f'{total / GB:.1f}', old)))
        self.space.setValue(round(pct * 10))
        self.space.setFormat(dec(tr("{0} GB belegt, {1} GB frei", f'{used / GB:.1f}', f'{free / GB:.1f}'))
                             + (" " + tr("({0} % voll{1})", f'{pct:.0f}', old)))
        color = "#c62828" if pct >= 95 else "#ef6c00" if pct >= 85 else "#2e7d32"
        self.space.setStyleSheet("QProgressBar{text-align:center;border:1px solid #888;border-radius:3px}"
                                 f"QProgressBar::chunk{{background:{color if now else '#888'}}}")

    def _show_speed(self):
        """Ampel mit den letzten Messwerten des zugeordneten Sticks."""
        s = (self.state.get("speed") or {}).get(self.cfg.get("stick_serial"))
        port = stick.port_speed(self.disk) if self.disk else None
        usb = "" if not port else (tr("Anschluss: USB 3") if port >= 5000 else
                                   tr("<span style='color:#ef6c00'>Anschluss: nur USB 2.0, bremst schnelle Sticks</span>"))
        level = None
        if s:
            level = min(updater.rate_speed("write", s["write"]), updater.rate_speed("read", s["read"]))
        dots = "".join(f"<span style='font-size:20pt;color:{c if level == i else '#c4c4c4'}'>●</span>"
                       for i, c in enumerate(("#d32f2f", "#f9a825", "#2e7d32")))
        if s:
            mins = 5000 / max(s["write"], 0.1) / 60
            dur = tr("unter 1 Minute") if mins < 1 else tr("etwa {0} Min.", f'{mins:.0f}')
            cause, short, why = updater.diagnose(s)
            if cause not in ("ok", "unklar"):
                usb = tr("<span style='color:#c77700'><b>Liegt {0}:</b></span> {1}", short, why)
            elif cause == "unklar":
                usb += (". " if usb else "") + why
            text = (tr("<b>{0}</b>: Schreiben {1} MB/s, Lesen {2} MB/s. 5 GB schreiben: {3} ({4}, {5})", (tr("Langsam"), tr("Mittel"), tr("Schnell"))[level], f"{s['write']:.0f}", f"{s['read']:.0f}", dur, tr(s['source']), s['time']))
        else:
            text = tr("Noch nicht gemessen")
        self.speed.setText("<table cellspacing='0'><tr><td>" + dots + "</td><td style='vertical-align:middle;"
                           f"padding-left:10px'>{text}{'<br>' + usb if usb else ''}</td></tr></table>")

    def do_speed_test(self):
        self.refresh_stick()
        if not self.root:
            QMessageBox.warning(self, tr("Stick fehlt"), tr("Der zugeordnete Ventoy-Stick ist nicht angeschlossen oder lässt sich nicht einhängen."))
            return
        root = self.root
        self.log(tr("Messe Geschwindigkeit des Sticks (höchstens ein bis zwei Minuten) …"))

        def task(w):
            return updater.speed_test(root, w.prog, w.is_cancelled)
        self.run_task(task, self._speed_done)

    def do_move(self):
        from .move_dialog import MoveDialog
        if self.thread and self.thread.isRunning():
            QMessageBox.information(self, tr("Bitte warten"), tr("Es läuft bereits eine Aufgabe."))
            return
        if not self.cfg.get("stick_serial"):
            QMessageBox.information(self, tr("Kein Stick zugeordnet"), tr("Ordne zuerst deinen jetzigen Stick zu (Menü Stick)."))
            return
        dlg = MoveDialog(self)
        dlg.exec()
        if dlg.moved:
            self.log(tr("Umgezogen: Ab jetzt wird der neue Stick verwendet."))
        dlg.deleteLater()
        self.state = store.load_state()
        self.refresh_stick()

    def _task_running(self):
        if self.thread and self.thread.isRunning():
            QMessageBox.information(self, tr("Bitte warten"), tr("Es läuft bereits eine Aufgabe."))
            return True
        return False

    def do_vmtest(self):
        from .extras_dialogs import VmDialog
        if self._task_running():
            return
        self.refresh_stick()
        dlg = VmDialog(self)
        dlg.exec()
        dlg.deleteLater()
        self.refresh_stick()

    def do_persist(self):
        from .extras_dialogs import PersistDialog
        if self._task_running():
            return
        self.refresh_stick()
        if not self.root:
            QMessageBox.warning(self, tr("Stick fehlt"), tr("Der zugeordnete Ventoy-Stick ist nicht angeschlossen."))
            return
        dlg = PersistDialog(self)
        dlg.exec()
        dlg.deleteLater()
        self.refresh_stick()

    def do_export(self):
        from .extras_dialogs import default_file
        path = QFileDialog.getSaveFileName(self, tr("Auswahl und eigene Projekte speichern"), default_file(),
                                           tr("Einstellungen (*.json)"))[0]
        if not path:
            return
        try:
            d = transfer.export(path)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, tr("Nicht gespeichert"), str(e))
            return
        self.log(tr("Gespeichert: {0} ausgewählte Programme, {1} eigene Projekte.", len(d['auswahl']), len(d['eigene_projekte'])))

    def do_import(self):
        if self._task_running():
            return
        path = QFileDialog.getOpenFileName(self, tr("Auswahl und eigene Projekte laden"), str(Path.home()),
                                           tr("Einstellungen (*.json)"))[0]
        if not path:
            return
        try:
            d = transfer.read(path)
            own = "".join(f"\n• {e['name']}: {e.get('homepage') or tr("ohne Link")}" for e in d["eigene_projekte"][:15])
            txt = (tr("Ausgewählte Programme in der Datei: {0}. Sie ersetzen deine jetzige Auswahl.\nEigene "
        "Projekte: {1}{2}\n\nDie Links stammen vom Ersteller der Datei. Lade nur Dateien von "
        "Leuten, denen du vertraust.\n\nVom Stick wird dabei nichts gelöscht. Übernehmen?", len(d['auswahl']), len(d['eigene_projekte']), own))
            if QMessageBox.question(self, tr("Einstellungen laden?"), txt) != QMessageBox.Yes:
                return
            unknown = transfer.apply(d)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, tr("Nicht geladen"), str(e))
            return
        self.cfg = store.load_config()
        self.catalog = sources.active_projects(self.cfg)
        ok, err = core.set_weekly_timer(self.cfg["weekly_check"]) if d["einstellungen"].get("weekly_check") else (True, "")
        if not ok:
            self.log((tr("Wöchentliche Prüfung konnte nicht eingeschaltet werden:") + " ") + err)
        self.refresh_stick()
        self.log(tr("Einstellungen geladen.") + ((" " + tr("Unbekannt und übersprungen: {0}", ', '.join(unknown))) if unknown else ""))
        self.do_check()

    def _speed_done(self, res):
        self.log(tr("Geschwindigkeit: Schreiben {0} MB/s, Lesen {1} MB/s.", f'{res[0]:.0f}', f'{res[1]:.0f}'))
        self.refresh_stick()

    def update_view(self):
        d = self.disk
        if not self.cfg.get("stick_serial"):
            self.lbl["stick"].setText(tr("<span style='color:#ef6c00'>Kein Stick zugeordnet (Menü Stick → Ersteinrichtung)</span>"))
        elif not d:
            self.lbl["stick"].setText(tr("<span style='color:#ef6c00'>Nicht angeschlossen</span> ({0}, Serien-Nr. {1})", self.cfg.get('stick_model'), self.cfg['stick_serial']))
        else:
            self.lbl["stick"].setText(tr("<span style='color:#2e7d32'>Angeschlossen</span>: {0} {1}, {2} GB, {3}, Serien-Nr. {4}", d['vendor'], d['model'], f"{d['size'] / GB:.1f}", d['path'], d['serial']))
        self.lbl["vinst"].setText(self.vinfo.get("version") or "-")
        vl = self.state.get("ventoy_latest") or {}
        self.lbl["vlat"].setText(vl.get("version") or vl.get("error") or tr("noch nicht geprüft"))
        sb = self.vinfo.get("secure_boot")
        self.lbl["sb"].setText("-" if sb is None else (tr("aktiviert") if sb else
                               tr("<span style='color:#c62828'>NICHT aktiviert</span>")))
        self._show_space()
        self._show_speed()
        self.lbl["check"].setText(self.state.get("last_check") or tr("noch nie"))
        self.lbl["last"].setText(self.state.get("last_successful_update") or tr("noch nie"))
        self.lbl["isos"].setText(str(len(stick.list_images(self.root))) if self.root
                                 else tr("{0} (letzter Stand)", len(self.installed)))
        self.fill_table()

    def fill_table(self):
        results = self.state.get("check_results", {})
        keep = set(self.selected_ids())  # Häkchen beim Neuaufbau erhalten
        found = self.state.get("found_snapshot") or []
        self.table.setRowCount(len(self.catalog) + len(found))
        n_upd = 0
        n_ok = n_unv = 0
        for r, p in enumerate(self.catalog):
            inst = self.installed.get(p["id"])
            chk = results.get(p["id"], {})
            status = core.evaluate(p, chk, inst) if chk else (tr("Noch nicht geprüft") if inst else core.FEHLT)
            if status in core.NEU_ZU_UEBERTRAGEN:
                n_upd += 1
            if inst:
                if inst["sha_status"].startswith("geprüft"):
                    n_ok += 1
                else:
                    n_unv += 1
            s_inst, s_new = (inst or {}).get("size"), chk.get("size")
            if chk.get("local") and not s_new:
                try:
                    s_new = Path(chk["url"]).stat().st_size
                except OSError:
                    pass
            size = s_inst or s_new if status == core.AKTUELL else s_new or s_inst
            cb = QTableWidgetItem()
            cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            cb.setCheckState(Qt.Checked if p["id"] in keep else Qt.Unchecked)
            cb.setData(Qt.UserRole, p["id"])
            cb.setIcon(self.icons.get(p))
            cb.setToolTip(p["name"])
            vals = [p["name"], p["folder"], inst["version"] if inst else "-",
                    chk.get("version", "-") if chk.get("status") == "ok" else "-", size_text(size), status,
                    p["check"]["path"] if p.get("own") else p["homepage"], tr(inst["sha_status"]) if inst else "-",
                    f"{tr(p['secure_boot']['native'])}: {p['secure_boot']['note']}"]
            self.table.setItem(r, 0, cb)
            bar = QProgressBar()
            self.bars[p["id"]] = bar
            self._fill_bar(bar, p, chk, inst, status)
            if not inst and manual_dialog.supported(p):
                btn = QPushButton(tr("Von Hand laden …"))
                btn.setToolTip(tr("Öffnet die Webseite und übernimmt die geladene Datei auf den Stick."))
                btn.clicked.connect(lambda _=False, pid=p["id"]: QTimer.singleShot(0, lambda: self.do_guided(pid)))
                self.table.setCellWidget(r, 7, btn)
            else:
                self.table.setCellWidget(r, 7, bar)
            for c, v in zip([1, 2, 3, 4, 5, 6, 8, 9, 10], vals):
                it = QTableWidgetItem(str(v))
                if c == 5:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    it.setToolTip(tr("Auf dem Stick: {0}\nDownload: {1}", size_text(s_inst), size_text(s_new))
                                  + ((" " + tr("(gepackt)")) if chk.get("archive") else ""))
                if c == 6:
                    it.setForeground(QColor(STATUS_COLORS.get(status, "#555")))
                    tip = chk.get("note") or ""
                    if chk.get("checksum_insecure"):
                        tip += (" " + tr("Hinweis: Prüfsumme kam über eine unverschlüsselte Weiterleitung."))
                    it.setToolTip(tip.strip())
                if c == 10:
                    it.setToolTip(v)
                self.table.setItem(r, c, it)
        for r, e in enumerate(found, len(self.catalog)):   # von Hand kopierte Dateien, nur zur Anzeige
            cb = QTableWidgetItem()
            cb.setFlags(Qt.ItemIsEnabled)
            cb.setIcon(self.icons.get({"id": e["id"], "name": e["name"]}))
            self.table.setItem(r, 0, cb)
            bar = QProgressBar()
            self._set_bar(bar, "stick", 100, tr("Auf dem Stick"))
            self.table.setCellWidget(r, 7, bar)
            tip = tr("Datei: {0}", e['rel']) + (("\n" + tr("Bezeichnung in der ISO: {0}", e['label'])) if e["label"] else "")
            for c, v in ((1, e["name"]), (2, e["folder"]), (3, e["version"]), (4, "-"), (5, size_text(e["size"])),
                         (6, tr(e["note"])), (8, e["rel"]), (9, tr("nicht geprüft")), (10, "unbekannt")):
                it = QTableWidgetItem(v)
                it.setToolTip(tip)
                if c == 5:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if c == 6:
                    it.setForeground(QColor("#555"))
                self.table.setItem(r, c, it)
        self.icons.load_missing(self.catalog)
        self.lbl["upd"].setText(str(n_upd))
        self.lbl["integ"].setText(tr("{0} geprüft, {1} ohne offizielle Prüfsumme", n_ok, n_unv))
        n_sel = len(self.selected_ids())
        self.buttons["dl"].setText(tr("Ausgewählte herunterladen ({0})", n_sel) if n_sel else tr("Alle Updates herunterladen"))
        n_dl = len(self.downloaded_ids())
        self.buttons["dlsel"].setText(tr("Heruntergeladene anhaken ({0})", n_dl) if n_dl else tr("Heruntergeladene anhaken"))
        if not self._widths_set:  # Startbreiten nur einmal setzen, danach gilt deine Einstellung
            self._widths_set = True
            saved = self.cfg.get("column_widths")
            if saved and len(saved) == len(COLS) - 1:   # vor 1.6 gab es die Spalte „Größe“ noch nicht
                saved = saved[:5] + [80] + saved[5:]
                saved[7] = max(saved[7], 400)
            if saved and len(saved) == len(COLS):
                for c, wdt in enumerate(saved):
                    self.table.setColumnWidth(c, wdt)
                self.table.setColumnWidth(0, max(self.table.columnWidth(0), 62))
            else:
                self.table.resizeColumnsToContents()
                self.table.setColumnWidth(0, 62)
                self.table.setColumnWidth(5, max(self.table.columnWidth(5), 80))
                self.table.setColumnWidth(7, 400)
                self.table.setColumnWidth(8, min(self.table.columnWidth(8), 420))

    def _icon_ready(self, pid):
        self.table.blockSignals(True)
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and pid and it.data(Qt.UserRole) == pid:
                it.setIcon(self.icons.get(self.project(pid)))
        self.table.blockSignals(False)
        self.table.viewport().update()

    def closeEvent(self, event):
        """Spaltenbreiten für den nächsten Start merken."""
        self.cfg = store.load_config()
        if getattr(self, "_keep_widths", True):
            self.cfg["column_widths"] = [self.table.columnWidth(c) for c in range(len(COLS))]
        store.save_config(self.cfg)
        super().closeEvent(event)

    def _fill_bar(self, bar, p, chk, inst, status):
        """Ruhezustand: Was liegt auf dem Stick, was im Zwischenspeicher?"""
        if inst and status in (core.AKTUELL, core.MANUELL, tr("Noch nicht geprüft")):
            return self._set_bar(bar, "stick", 100, tr("Auf dem Stick"))
        if chk.get("local"):
            return self._set_bar(bar, "cache", 100, tr("Eigene Datei bereit"))
        cs = updater.cache_status(chk)
        if cs and cs[0] == "fertig":
            return self._set_bar(bar, "cache", 100, tr("Im Zwischenspeicher, geprüft"))
        if cs and cs[0] == "geladen":
            return self._set_bar(bar, "cache", 100, tr("Geladen, noch ungeprüft"))
        if cs and cs[0] == "teilweise":
            if cs[1] is None:
                return self._set_bar(bar, "teil", 0, tr("Teilweise geladen ({0})", stick.human(cs[2])))
            return self._set_bar(bar, "teil", cs[1], tr("Unterbrochen bei %p%"))
        if inst:
            return self._set_bar(bar, "stick", 100, tr("Auf dem Stick (ältere Version)"))
        return self._set_bar(bar, "", 0, tr("Nicht heruntergeladen"))

    def selected_ids(self):
        out = []
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it and it.checkState() == Qt.Checked:
                out.append(it.data(Qt.UserRole))
        return out

    def project(self, pid):
        return (next((p for p in self.catalog if p["id"] == pid), None)
                or next(p for p in sources.all_projects(self.cfg) if p["id"] == pid))

    def open_source(self, row, _col):
        if row < len(self.catalog) and manual_dialog.supported(self.catalog[row]):
            self.do_guided(self.catalog[row]["id"])
        elif row < len(self.catalog):
            QDesktopServices.openUrl(QUrl(self.catalog[row]["homepage"]))

    def set_language(self, code):
        new = code or i18n.system_language()
        systems = {"zh": QFontDatabase.SimplifiedChinese, "ja": QFontDatabase.Japanese}
        if new in systems and not QFontDatabase.families(systems[new]):
            QMessageBox.warning(self, tr("Sprache"), tr(
                "Auf diesem Rechner fehlt eine Schriftart für diese Sprache. Statt der Zeichen wären nur Kästchen zu "
                "sehen. Installiere zuerst: {0}", core.cjk_font_hint()))
            for a in self.sender().actionGroup().actions() if self.sender() else []:
                a.setChecked(a.text() == i18n.LANGS.get(self.cfg.get("language"), tr("Wie das System")))
            return
        self.cfg = store.load_config()
        self.cfg["language"] = code
        self.cfg.pop("column_widths", None)   # andere Textlängen, andere Spaltenbreiten
        self._keep_widths = new == i18n.LANG
        store.save_config(self.cfg)
        if new == i18n.LANG or self.thread and self.thread.isRunning():
            return
        if QMessageBox.question(self, tr("Sprache"), tr(
                "Das Programm muss neu starten, damit die neue Sprache gilt. Jetzt neu starten?")) == QMessageBox.Yes:
            prog, args = core.restart_command()
            if QProcess.startDetached(prog, args):
                self.close()

    def open_manual(self):
        if i18n.LANG != "de":
            QMessageBox.information(self, tr("Bedienungsanleitung öffnen"),
                                    tr("Die Bedienungsanleitung gibt es bisher nur auf Deutsch."))
        doc = Path(__file__).resolve().parent.parent / "ANLEITUNG-Programm.md"
        if not doc.exists():
            doc = Path.home() / ".local/share/ventoy-update-center/ANLEITUNG-Programm.md"
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(doc)))

    def show_about(self):
        QMessageBox.about(self, tr("Über Ventoy Update Center"),
                          tr("<b>Ventoy Update Center {0}</b><br>Copyright (c) 2026 jensifumi, "
        "MIT-Lizenz<br><br>Quellcode: <a "
        "href='https://github.com/jensifumi/ventoy-update-center'>github.com/jensifumi/ventoy-upd"
        "ate-center</a><br>Oberfläche: Qt 6 und PySide6 (LGPL-3.0)<br><br>Ohne Gewährleistung. "
        "Kein offizielles Produkt des Ventoy-Projekts.", __version__))

    # ---------- Prüfen ----------
    def do_check(self):
        self.log(tr("Prüfe offizielle Quellen …"))

        def task(w):
            return core.run_check(self.installed, lambda n, t: w.prog(tr("Prüfe Quellen"), n, t))
        self.run_task(task, self._checked)

    def _checked(self, res):
        self.catalog, results, self.state = res
        errs = [p["name"] for p in self.catalog if results[p["id"]].get("status") == "error"]
        self.log(tr("Prüfung abgeschlossen. Updates: {0}.", len(self.state['pending']))
                 + ((" " + tr("Nicht prüfbar: {0}", ', '.join(errs))) if errs else ""))
        self.update_view()

    def _candidates(self, ids):
        results = self.state.get("check_results", {})
        out = []
        for pid in ids:
            p = self.project(pid)
            r = results.get(pid, {})
            st = core.evaluate(p, r, self.installed.get(pid)) if r else None
            if st in core.NEU_ZU_UEBERTRAGEN or st == core.FEHLT:
                out.append((p, r, st))
        return out

    def _confirm_unverified(self, cands):
        unv = [p["name"] for p, r, _ in cands if not r.get("sha256")]
        if not unv:
            return True
        return QMessageBox.question(
            self, tr("Ohne offizielle Prüfsumme"),
            (tr("Für folgende Projekte veröffentlicht der Hersteller keine Prüfsumme:") + "\n\n• ")
            + "\n• ".join(unv) + ("\n\n" + tr("Die Dateien kommen trotzdem nur von der offiziellen Adresse. Trotzdem herunterladen?"))) == QMessageBox.Yes

    # ---------- Programme auswählen ----------
    def edit_list_file(self):
        path = sources.ensure_user_catalog()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def edit_project(self, pid=None):
        """Eigenes Projekt anlegen (pid=None) oder ändern."""
        entry = next((p for p in sources.load_catalog() if p["id"] == pid), None) if pid else None
        dlg = ProjectDialog(self, entry)
        if dlg.exec() != QDialog.Accepted:
            return
        try:
            new = sources.save_user_project(*dlg.values(), pid=pid)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, tr("Eigenes Projekt"), tr("Konnte nicht gespeichert werden:\n{0}", e))
            return
        state = store.load_state()   # altes Prüfergebnis gehört zum alten Link
        state.get("check_results", {}).pop(new, None)
        store.save_state(state)
        self.state = state
        self.log(tr("Eigenes Projekt gespeichert: {0}.", dlg.values()[0]))
        self.catalog = sources.active_projects(self.cfg)
        self.refresh_stick()
        if not pid:
            on = sources.selected_ids(self.cfg)
            self.apply_selection(on | {new}, only={new})

    def delete_project(self, pid):
        p = self.project(pid)
        if QMessageBox.question(self, tr("Projekt löschen"), tr("„{0}“ aus der Liste löschen?\n\nEine Datei auf dem Stick bleibt dabei liegen. Soll sie "
        "auch weg, zuerst den Haken entfernen und übernehmen.", p['name'])) != QMessageBox.Yes:
            return
        try:
            sources.delete_user_project(pid)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, tr("Projekt löschen"), tr("Konnte nicht gespeichert werden:\n{0}", e))
            return
        self.catalog = sources.active_projects(self.cfg)
        self.refresh_stick()
        self.log(tr("Projekt gelöscht: {0}.", p['name']))

    def apply_selection(self, wanted, only=None):
        """Auswahl übernehmen: Angehaktes auf den Stick, Abgehaktes vom Stick.
        only: nur diese Einträge übertragen (z.B. ein gerade angelegtes Projekt)."""
        if self.thread and self.thread.isRunning():
            QMessageBox.information(self, tr("Bitte warten"), tr("Es läuft bereits eine Aufgabe."))
            return
        self.refresh_stick()
        cat = sources.load_catalog()
        before = sources.selected_ids(self.cfg, cat)
        off = [p for p in cat if p["id"] in before and p["id"] not in wanted]
        if off and not self.root:
            QMessageBox.warning(self, tr("Stick fehlt"), tr("Zum Entfernen muss der zugeordnete Ventoy-Stick angeschlossen sein. Es wurde nichts "
        "geändert."))
            return
        if not self._confirm_warnings([p for p in cat if p["id"] in wanted and p["id"] not in before]):
            self.log(tr("Auswahl nicht übernommen, nichts geändert."))
            return
        drop = [(p, updater.stick_files(self.root, p, cat)) for p in off]
        on_stick = updater.scan_stick(self.root, cat) if self.root else self.installed
        add = [p for p in cat if p["id"] in wanted and p["id"] not in on_stick
               and (only is None or p["id"] in only)]

        def task(w):
            res = {}
            for n, p in enumerate(add, 1):
                w.prog(tr("Prüfe {0}", p['name']), n, None)
                res[p["id"]] = sources.check_project(p)
            return res
        done = lambda res: QTimer.singleShot(0, lambda: self._selection_checked(wanted, drop, add, res))  # noqa: E731
        if add:
            self.run_task(task, done)
        else:
            self._selection_checked(wanted, drop, add, {})

    def _confirm_warnings(self, projects):
        """Zeigt die Warnungen der Einträge (Feld "warning"). True: keine vorhanden oder trotzdem weiter."""
        text = "\n\n".join(f"{p['name']}:\n{p['warning']}" for p in projects if p.get("warning"))
        return not text or QMessageBox.warning(
            self, tr("Warnung"), text + "\n\n" + tr("Trotzdem fortfahren?"),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes

    def _save_selection(self, wanted):
        self.cfg = store.load_config()
        self.cfg["selected_projects"] = [p["id"] for p in sources.load_catalog() if p["id"] in wanted]
        store.save_config(self.cfg)
        self.catalog = sources.active_projects(self.cfg)

    def _selection_checked(self, wanted, drop, add, res):
        if self.thread:
            self.thread.quit()
            self.thread.wait(3000)
        self.state = store.load_state()
        self.state.setdefault("check_results", {}).update(res)
        store.save_state(self.state)
        ready = [(p, res[p["id"]]) for p in add if res[p["id"]].get("status") == "ok"]
        manual = [p["name"] for p in add if res[p["id"]].get("status") == "manual"]
        failed = [f"{p['name']}: {res[p['id']].get('note')}" for p in add if res[p["id"]].get("status") == "error"]
        files = [(p, rel, size) for p, fs in drop for rel, size in fs]
        parts = []
        if ready:
            lines = [f"• {p['name']} {r['version']}" + (f"  ({stick.human(r['size'])})" if r.get("size") else "")
                     + ("" if r.get("sha256") else ("  " + tr("[ohne offizielle Prüfsumme]"))) for p, r in ready]
            parts.append(((tr("Kommt auf den Stick:") + "\n") if self.root else
                          (tr("Wird vorgemerkt (Stick nicht angeschlossen):") + "\n")) + "\n".join(lines))
        if files:
            parts.append((tr("Wird vom Stick GELÖSCHT:") + "\n") + "\n".join(
                f"• {p['name']}: {rel}  ({stick.human(size)})" for p, rel, size in files))
        gone = [p["name"] for p, fs in drop if not fs]
        if gone:
            parts.append((tr("Wird abgewählt (liegt nicht auf dem Stick):") + "\n• ") + "\n• ".join(gone))
        if manual:
            parts.append((tr("Lädst du selbst auf der Webseite (in der Tabelle „Von Hand laden“):") + "\n• ") + "\n• ".join(manual))
        if failed:
            parts.append((tr("Nicht prüfbar, wird übersprungen:") + "\n• ") + "\n• ".join(failed))
        if not parts:
            self._save_selection(wanted)
            self.refresh_stick()
            self.log(tr("Auswahl gespeichert. Auf dem Stick ist nichts zu ändern."))
            return
        if ready and self.root:
            parts.append(self._estimate_text(ready).strip())
        box = QMessageBox(QMessageBox.Warning if files else QMessageBox.Question, tr("Auswahl übernehmen"),
                          "\n\n".join(parts) + ("\n\n" + tr("So übernehmen?")), QMessageBox.Yes | QMessageBox.No, self)
        box.setDefaultButton(QMessageBox.No if files else QMessageBox.Yes)
        if box.exec() != QMessageBox.Yes:
            self.update_view()
            self.log(tr("Auswahl nicht übernommen, nichts geändert."))
            return
        self._save_selection(wanted)
        guided = [p["id"] for p in add if manual_dialog.supported(p)]
        if self.root and guided and not ready and not drop:   # nichts zu übertragen: gleich weiter zum Laden
            self.refresh_stick()
            QTimer.singleShot(0, lambda: self.do_guided(guided[0]))
            return
        if not self.root:
            self.refresh_stick()
            self.log(tr("Auswahl gespeichert. Übertragen wird, sobald der Stick angeschlossen ist: „Programme "
        "auswählen“ → „Übernehmen“."))
            return
        root = self.root
        self.fill_table()   # neue Zeilen, damit ihr Fortschritt sichtbar ist

        def task(w):
            ok, bad, removed = [], [], []
            for p, fs in drop:   # zuerst löschen, das schafft Platz
                try:
                    updater.remove_from_stick(root, p, [rel for rel, _ in fs])
                    if fs:
                        removed.append(p["name"])
                        w.message.emit(tr("{0}: vom Stick entfernt.", p['name']))
                except Exception as e:  # noqa: BLE001
                    bad.append(f"{p['name']}: {e}")
                    store.log("fehler", projekt=p["id"], ursache=str(e))
            o, b = self._transfer(w, root, ready, False)
            return ok + o, bad + b, removed
        self.run_task(task, self._selection_done)

    def _selection_done(self, res):
        ok, bad, removed = res
        if ok and not bad:
            self.state = store.load_state()
            self.state["last_successful_update"] = time.strftime("%Y-%m-%d %H:%M")
            store.save_state(self.state)
        self.refresh_stick()
        msg = tr("Auf den Stick übertragen: {0}.\nVom Stick entfernt: {1}.", len(ok), len(removed))
        if bad:
            msg += ("\n\n" + tr("Nicht durchgeführt:") + "\n") + "\n".join(bad)
        QMessageBox.information(self, tr("Auswahl übernommen"), msg)

    def _estimate_text(self, items):
        """Voraussichtliche Dauer für das Bestätigungsfenster."""
        queue = self._make_queue(items, True)
        rates = self._known_rates()
        missing = [q for q in queue if not q[2]]
        sec = queue_seconds([(i, n, True, s) for i, n, _c, s in queue], rates)
        if not rates.get(STEP_WRITE):
            text = tr("noch nicht abschätzbar, erst „Geschwindigkeit testen“ ausführen")
        elif sec is None:
            text = tr("nicht abschätzbar, bei mindestens einer Datei ist die Größe unbekannt")
        else:
            text = duration_text(sec) + (" " + tr("für Kopieren und Kontrolle"))
            if missing:
                text += tr(", dazu der Download von {0} Datei(en)", len(missing))
        total = sum(n or 0 for _i, n, _c, _s in queue)
        return (("\n" + tr("Menge: {0}", size_text(total))) if total else "") + ("\n" + tr("Dauer: {0}", text))

    def _transfer(self, w, root, items, keep):
        """Herunterladen, prüfen, auf den Stick kopieren. items: [(Projekt, Prüfergebnis)]"""
        self._queue = self._make_queue(items, True)
        ok, bad = [], []
        for p, r in items:
            try:
                cb = w.rowprog(p["id"], p["name"])
                f, h, verified = updater.prepare(p, r, cb, w.is_cancelled, allow_unverified=True)
                updater.install_to_stick(root, p, r["version"], f, h, verified, keep, cb,
                                         w.is_cancelled, r["url"])
                if not r.get("local"):  # eigene Dateien niemals löschen, nur Zwischenspeicher
                    Path(f).unlink(missing_ok=True)
                    Path(str(f) + ".geprueft").unlink(missing_ok=True)
                ok.append(p["name"])
                w.message.emit(tr("{0} {1}: auf dem Stick und geprüft.", p['name'], r['version']))
            except updater.Cancelled:
                raise
            except Exception as e:  # noqa: BLE001
                bad.append(f"{p['name']}: {e}")
                store.log("fehler", projekt=p["id"], ursache=str(e))
        return ok, bad

    # ---------- Herunterladen (nur Zwischenspeicher) ----------
    def do_download_all(self):
        if not self.state.get("check_results"):
            QMessageBox.information(self, tr("Hinweis"), tr("Bitte zuerst „Auf Updates prüfen“."))
            return
        sel = self.selected_ids()  # angehakt: nur diese, sonst alle
        cands = [c for c in self._candidates(sel or [p["id"] for p in self.catalog])
                 if not c[1].get("local")]  # eigene Dateien liegen schon auf dem Rechner
        if not cands:
            QMessageBox.information(self, tr("Hinweis"), tr("Für die Auswahl gibt es nichts herunterzuladen.")
                                    if sel else tr("Keine Updates verfügbar."))
            return
        if not self._confirm_unverified(cands):
            cands = [c for c in cands if c[1].get("sha256")]
        total = sum((r.get("size") or 0) for _, r, _ in cands)
        if QMessageBox.question(self, tr("Herunterladen"),
                                tr("{0} Datei(en) in den Zwischenspeicher auf diesem Rechner laden?", len(cands))
                                + (("\n" + tr("Bekannte Größe: {0}", stick.human(total))) if total else "")
                                + ("\n\n" + tr("Auf den Stick wird dabei noch nichts geschrieben."))) != QMessageBox.Yes:
            return

        def task(w):
            self._queue = self._make_queue([(p, r) for p, r, _ in cands], False)
            ok, bad = [], []
            for p, r, _ in cands:
                w.message.emit(tr("Lade {0} {1} …", p['name'], r['version']))
                try:
                    updater.prepare(p, r, w.rowprog(p["id"], p["name"]), w.is_cancelled,
                                    allow_unverified=True)
                    ok.append(p["name"])
                    w.message.emit(tr("{0}: Download und Prüfung erfolgreich.", p['name']))
                except updater.Cancelled:
                    raise
                except Exception as e:  # noqa: BLE001
                    bad.append(f"{p['name']}: {e}")
                    store.log("fehler", projekt=p["id"], ursache=str(e))
            return ok, bad
        self.run_task(task, self._downloaded)

    def _downloaded(self, res):
        ok, bad = res
        self.fill_table()
        msg = tr("Heruntergeladen und geprüft: {0}.", len(ok))
        if bad:
            msg += ("\n\n" + tr("Fehlgeschlagen:") + "\n") + "\n".join(bad)
        QMessageBox.information(self, tr("Downloads"), msg + ("\n\n" + tr("Zum Übertragen auf den Stick die Einträge anhaken und „Ausgewählte Updates "
        "installieren“ wählen.")))

    # ---------- Installieren (Stick) ----------
    def do_install_selected(self):
        ids = self.selected_ids()  # vor dem Neueinlesen merken
        self.refresh_stick()
        if not self.root:
            QMessageBox.warning(self, tr("Stick fehlt"), tr("Der zugeordnete Ventoy-Stick ist nicht angeschlossen. Die Updates bleiben vorgemerkt."))
            return
        if not ids:
            QMessageBox.information(self, tr("Hinweis"), tr("Bitte in der ersten Spalte die gewünschten Einträge anhaken."))
            return
        cands = self._candidates(ids)
        if not cands:
            QMessageBox.information(self, tr("Hinweis"), tr("Für die Auswahl gibt es nichts zu installieren (aktuell, manuell oder noch nicht geprüft)."))
            return
        if not self._confirm_unverified(cands):
            cands = [c for c in cands if c[1].get("sha256")]
            if not cands:
                return
        lines = []
        for p, r, _ in cands:
            old = self.installed.get(p["id"])
            lines.append(f"• {p['name']}: {old['version'] if old else tr('neu')} → {r['version']}  "
                         f"(/ISO/{p['folder']}/{r['target_name']})")
        txt = ((tr("Folgende Änderungen werden auf den Stick geschrieben:") + "\n\n") + "\n".join(lines)
               + ("\n\n" + tr("Stick: {0}, Serien-Nr. {1}", self.disk['model'], self.disk['serial']))
               + self._estimate_text([(p, r) for p, r, _ in cands]) +
               ("\n\n" + tr("Die bisherige Datei wird erst gelöscht, wenn die neue vollständig geschrieben und auf "
        "dem Stick erneut geprüft wurde.")))
        if QMessageBox.question(self, tr("Auf den Stick schreiben?"), txt) != QMessageBox.Yes:
            return
        root, keep = self.root, self.cfg.get("keep_old_versions", False)

        def task(w):
            return self._transfer(w, root, [(p, r) for p, r, _ in cands], keep)
        self.run_task(task, self._installed)

    def _installed(self, res):
        ok, bad = res
        if ok and not bad:
            self.state = store.load_state()
            self.state["last_successful_update"] = time.strftime("%Y-%m-%d %H:%M")
            store.save_state(self.state)
        self.refresh_stick()
        msg = tr("Erfolgreich übertragen und geprüft: {0}.", len(ok))
        if bad:
            msg += ("\n\n" + tr("Nicht durchgeführt (alte Version bleibt erhalten):") + "\n") + "\n".join(bad)
        QMessageBox.information(self, tr("Installation"), msg)

    # ---------- Manuell ----------
    def do_guided(self, pid):
        """Von Hand zu ladendes Programm: Webseite öffnen, auf die Datei warten, auf den Stick kopieren."""
        if self._task_running():
            return
        self.refresh_stick()
        if not self.root:
            QMessageBox.warning(self, tr("Stick fehlt"), tr("Bitte den Ventoy-Stick anschließen."))
            return
        p = self.project(pid)
        dlg = manual_dialog.ManualDialog(self, p)
        if not dlg.last or dlg.last[1] == dlg.have:   # noch nichts Neues geladen
            dlg.open_web()
        ok = dlg.exec() == QDialog.Accepted
        hit, sha = dlg.hit, dlg.sha
        dlg.deleteLater()
        self.refresh_stick()
        if not ok or not hit:
            return
        if not self.root:
            QMessageBox.warning(self, tr("Stick fehlt"), tr("Bitte den Ventoy-Stick anschließen."))
            return
        root = self.root
        row = next((r for r, x in enumerate(self.catalog) if x["id"] == pid), None)
        if row is not None and self.table.cellWidget(row, 7) is not self.bars.get(pid):
            self.table.setCellWidget(row, 7, self.bars[pid])   # Knopf weicht dem Fortschritt

        def task(w):
            return manual_dialog.run_import(root, p, hit, sha, w.rowprog(pid, p["name"]), w.is_cancelled)

        def done(target):
            self.refresh_stick()
            QMessageBox.information(self, tr("Übernommen"), tr("{0} liegt jetzt auf dem Stick.", Path(target).name) + "\n\n"
                                    + tr("Die geladene Datei wird nicht mehr gebraucht und kann gelöscht werden:\n{0}", hit[0]))
        self.run_task(task, done)

    def do_manual_import(self):
        self.refresh_stick()
        if not self.root:
            QMessageBox.warning(self, tr("Stick fehlt"), tr("Bitte den Ventoy-Stick anschließen."))
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("ISO manuell hinzufügen"))
        form = QFormLayout(dlg)
        combo = QComboBox()
        for p in sources.load_catalog():
            combo.addItem(f"{p['name']}  (→ /ISO/{p['folder']}/)", p["id"])
        path = QLineEdit()
        pick = QPushButton(tr("Datei wählen …"))
        pick.clicked.connect(lambda: path.setText(QFileDialog.getOpenFileName(
            dlg, tr("ISO-Datei wählen"), str(Path.home() / tr("Downloads")), tr("Abbilder (*.iso *.img)"))[0]))
        prow = QHBoxLayout()
        prow.addWidget(path)
        prow.addWidget(pick)
        ver = QLineEdit()
        ver.setPlaceholderText(tr("z.B. 25H2 (leer = aus Dateiname)"))
        sha = QLineEdit()
        sha.setPlaceholderText(tr("SHA256 von der offiziellen Download-Seite (empfohlen)"))
        link = QPushButton(tr("Offizielle Download-Seite öffnen"))
        link.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.project(combo.currentData())["homepage"])))
        form.addRow(tr("Projekt:"), combo)
        form.addRow("", link)
        form.addRow(tr("Datei:"), prow)
        form.addRow(tr("Version:"), ver)
        form.addRow(tr("Prüfsumme:"), sha)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QDialog.Accepted or not path.text():
            return
        p = self.project(combo.currentData())
        if not self._confirm_warnings([p]):
            return
        if not sha.text().strip() and QMessageBox.question(
                self, tr("Ohne Prüfsumme"), tr("Ohne Vergleichswert kann die Echtheit nicht geprüft werden. Trotzdem übernehmen?")) != QMessageBox.Yes:
            return
        root = self.root

        def task(w):
            return updater.import_manual(root, p, path.text(), ver.text().strip() or None,
                                         sha.text().strip() or None, w.prog, w.is_cancelled)
        self.run_task(task, lambda t: (self.refresh_stick(),
                                       QMessageBox.information(self, tr("Übernommen"), tr("Gespeichert als {0}", t))))

    # ---------- Ventoy ----------
    def do_ventoy_update(self):
        self.refresh_stick()
        if not self.disk or not self.disk["is_ventoy"]:
            QMessageBox.warning(self, tr("Stick fehlt"), tr("Der zugeordnete Ventoy-Stick ist nicht angeschlossen."))
            return

        def task(w):
            w.prog(tr("Prüfe Ventoy-Version"), 0, None)
            info = sources.check_ventoy_latest()
            d = updater.prepare_ventoy(info, w.prog, w.is_cancelled)
            return info, d
        self.run_task(task, self._ventoy_ready)

    def _ventoy_ready(self, res):
        info, vdir = res
        old = self.vinfo.get("version")
        self.state = store.load_state()
        self.state["ventoy_latest"] = info
        store.save_state(self.state)
        self.update_view()
        if old and not sources.is_newer(info["version"], old):
            QMessageBox.information(self, "Ventoy", tr("Ventoy {0} ist aktuell.", old))
            return
        warn = ""
        if updater.needs_new_sb_key(old, info["version"]):
            warn = (("\n\n" + tr("WICHTIG Secure Boot: Ab Ventoy 1.1.13 muss auf jedem Rechner mit Secure Boot beim "
        "ersten Start einmal ein neuer Schlüssel im blauen MokManager registriert werden (siehe "
        "Anleitung).")))
        d = self.disk
        txt = (tr("Ventoy auf dem Stick aktualisieren?\n\n{0} → {1}\n\nGerät: {2}\nModell: {3} {4}\nSerien-Nr.: "
        "{5}\n\nDies ist ein UPDATE, keine Neuinstallation: ISO-Dateien und Einstellungen bleiben "
        "erhalten. Secure-Boot-Unterstützung bleibt eingeschaltet.\n\nDanach fragt das System nach "
        "deinem Passwort (Administratorrechte nur für diesen Schreibvorgang).", old, info['version'], d['path'], d['vendor'], d['model'], d['serial']) + warn)
        if QMessageBox.question(self, tr("Ventoy aktualisieren"), txt) != QMessageBox.Yes:
            return
        serial = d["serial"]

        def task(w):
            disk = stick.find_stick(serial)
            if not disk:
                raise updater.UpdateError(tr("Stick nicht mehr gefunden."))
            stick.unmount_all(disk)
            updater.run_ventoy2disk(vdir, "update", disk["path"], w.message.emit)
            time.sleep(3)
            disk = stick.find_stick(serial)
            return stick.ventoy_info(disk)
        self.run_task(task, lambda vi: self._ventoy_done(vi, info["version"]))

    def _ventoy_done(self, vi, expected):
        self.refresh_stick()
        if vi.get("version") == expected and vi.get("secure_boot"):
            QMessageBox.information(self, "Ventoy", tr("Ventoy {0} ist installiert, Secure Boot aktiv.", expected))
        else:
            QMessageBox.warning(self, "Ventoy", tr("Kontrolle nach dem Update: Version {0}, Secure Boot {1}. Bitte Stick neu einlesen und "
        "Verlauf prüfen.", vi.get('version'), tr('aktiv') if vi.get('secure_boot') else tr("NICHT erkannt")))

    # ---------- Ersteinrichtung ----------
    def do_setup(self):
        SetupDialog(self).exec()
        self.refresh_stick()

    def do_assign(self):
        disks = [d for d in stick.usb_disks() if d["is_ventoy"]]
        if not disks:
            QMessageBox.information(self, tr("Kein Ventoy-Stick"), tr("Kein angeschlossener Ventoy-Stick gefunden."))
            return
        items = [tr("{0}  {1} {2}  {3} GB  Serien-Nr. {4}", d['path'], d['vendor'], d['model'], f"{d['size'] / GB:.1f}", d['serial'])
                 for d in disks]
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Stick zuordnen"))
        v = QVBoxLayout(dlg)
        combo = QComboBox()
        combo.addItems(items)
        v.addWidget(QLabel(tr("Welcher Ventoy-Stick soll verwaltet werden?")))
        v.addWidget(combo)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        if dlg.exec() == QDialog.Accepted:
            d = disks[combo.currentIndex()]
            if not d["serial"]:
                QMessageBox.warning(self, tr("Keine Seriennummer"), tr("Dieser Stick meldet keine Seriennummer und kann nicht eindeutig erkannt werden."))
                return
            self.cfg.update(stick_serial=d["serial"], stick_model=f"{d['vendor']} {d['model']}".strip(),
                            stick_size=d["size"])
            store.save_config(self.cfg)
            root = stick.data_mount(stick.find_stick(d["serial"]))
            stick.ensure_folders(root)
            self.refresh_stick()

    # ---------- Überprüfen ----------
    def do_verify(self):
        self.refresh_stick()
        if not self.root:
            QMessageBox.warning(self, tr("Stick fehlt"), tr("Der zugeordnete Ventoy-Stick ist nicht angeschlossen."))
            return
        root, disk, vinfo = self.root, self.disk, self.vinfo

        def task(w):
            rep = [tr("Gerät: {0}, {1} {2}, {3} GB", disk['path'], disk['vendor'], disk['model'], f"{disk['size'] / GB:.1f}"),
                   tr("Serien-Nr.: {0} (stimmt mit Zuordnung überein)", disk['serial']),
                   (tr("Partitionen:") + " ") + ", ".join(f"{p['path']} {p.get('fstype')} {p.get('label') or ''}"
                                               for p in disk["partitions"]),
                   tr("Ventoy-Version: {0}", vinfo.get('version')),
                   tr("Secure-Boot-Unterstützung: {0}", tr('aktiviert') if vinfo.get('secure_boot') else tr("NICHT aktiviert")),
                   tr("Freier Speicher: {0}", stick.human(stick.free_space(root))), "",
                   (tr("Ordner:") + " ") + ", ".join(f + (" ✓" if (root / 'ISO' / f).is_dir() else (" " + tr("fehlt")))
                                          for f in stick.FOLDERS), ""]
            man = stick.read_manifest(root)
            imgs = stick.list_images(root)
            rep.append(tr("Startbare Dateien gefunden: {0}", len(imgs)))
            bad = 0
            for i, (pid, e) in enumerate(man.items(), 1):
                f = root / e["rel"].lstrip("/")
                if not f.exists():
                    rep.append(("✗ " + tr("{0}: Datei fehlt", e['rel'])))
                    bad += 1
                    continue
                got = updater.sha256_file(f, lambda d, t: w.prog(tr("Prüfe {0} ({1}/{2})", f.name, i, len(man)), d, t),
                                          w.is_cancelled)
                if got == e["sha256"]:
                    rep.append(("✓ " + tr("{0}: unverändert", e['rel'])))
                else:
                    rep.append(("✗ " + tr("{0}: PRÜFSUMME WEICHT AB", e['rel'])))
                    bad += 1
            unknown = [i["rel"] for i in imgs if i["rel"] not in {e["rel"] for e in man.values()}]
            for u in unknown:
                rep.append(("• " + tr("{0}: nicht vom Programm verwaltet (nicht geprüft)", u)))
            rep.append("")
            rep.append((tr("Ergebnis:") + " ") + (tr("alles in Ordnung") if not bad else tr("{0} Problem(e)", bad)))
            store.log("stickpruefung", ergebnis="ok" if not bad else f"{bad} Probleme")
            return "\n".join(rep)
        self.run_task(task, lambda t: TextDialog(self, tr("Stick-Überprüfung"), t).exec())

    # ---------- Verlauf / Einstellungen ----------
    def show_history(self):
        rows = list(reversed(store.read_history()))
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Update-Verlauf"))
        dlg.resize(1000, 550)
        v = QVBoxLayout(dlg)
        t = QTableWidget(len(rows), 4)
        t.setHorizontalHeaderLabels([tr("Zeit"), tr("Ereignis"), tr("Ergebnis"), tr("Details")])
        t.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        names = {"pruefung": tr("Prüfung"), "download": tr("Download"), "integritaet": tr("Integritätsprüfung"),
                 "uebertragung": tr("Übertragung auf Stick"), "fehler": tr("Fehler"), "menue": tr("Ventoy-Menü"),
                 "ventoy_install": tr("Ventoy-Installation"), "ventoy_update": tr("Ventoy-Update"),
                 "stickpruefung": tr("Stick-Überprüfung"), "aufraeumen": tr("Zwischenspeicher aufgeräumt"),
                 "geschwindigkeit": tr("Geschwindigkeit gemessen"),
                 "umzug": tr("Umzug auf neuen Stick"), "stick_verworfen": tr("Stick verworfen"),
                 "echtheit": tr("Echtheitstest"), "speicher": tr("Live-Speicher")}
        for r, e in enumerate(rows):
            details = {k: v for k, v in e.items() if k not in ("zeit", "ereignis", "ergebnis", "ausgabe", "details")}
            for c, val in enumerate([e.get("zeit"), names.get(e.get("ereignis"), e.get("ereignis")),
                                     e.get("ergebnis", ""), ", ".join(f"{k}: {v}" for k, v in details.items())]):
                t.setItem(r, c, QTableWidgetItem(str(val)))
        v.addWidget(t)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        dlg.exec()

    def show_selection(self):
        dlg = SelectionDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        before = {p["id"] for p in self.catalog}
        self.cfg = store.load_config()
        self.catalog = sources.active_projects(self.cfg)
        self.refresh_stick()
        new = [p["name"] for p in self.catalog if p["id"] not in before]
        self.log(tr("Eigene Dateien gespeichert."))
        if new:
            self.log((tr("Neu:") + " ") + ", ".join(new) + ". " + tr("Prüfe offizielle Quellen …"))
            self.do_check()

    def show_settings(self):
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Einstellungen"))
        v = QVBoxLayout(dlg)
        weekly = QCheckBox(tr("Einmal pro Woche automatisch auf Updates prüfen (mit KDE-Benachrichtigung)"))
        weekly.setChecked(self.cfg.get("weekly_check", False))
        auto = QCheckBox(tr("Neue Versionen dabei automatisch in den Zwischenspeicher laden (nie ohne Zustimmung auf "
        "den Stick)"))
        auto.setChecked(self.cfg.get("auto_download", False))
        keep = QCheckBox(tr("Alte ISO-Version nach erfolgreichem Update auf dem Stick behalten"))
        keep.setChecked(self.cfg.get("keep_old_versions", False))
        for c in (weekly, auto, keep):
            v.addWidget(c)
        v.addWidget(QLabel(tr("Zwischenspeicher: {0}", store.DOWNLOAD_DIR)))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        if dlg.exec() != QDialog.Accepted:
            return
        self.cfg.update(weekly_check=weekly.isChecked(), auto_download=auto.isChecked(),
                        keep_old_versions=keep.isChecked())
        store.save_config(self.cfg)
        ok, err = core.set_weekly_timer(weekly.isChecked())
        if not ok and (weekly.isChecked() or "not loaded" not in err and "does not exist" not in err):
            QMessageBox.warning(self, tr("Zeitplan"), (tr("Wöchentliche Prüfung konnte nicht umgestellt werden:") + "\n") + err)


class ProgramPicker(QMenu):
    """Ausklappmenü mit allen Programmen zum An- und Abhaken. Geändert wird erst mit „Übernehmen“."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        w = QWidget()
        v = QVBoxLayout(w)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Suchen …"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        v.addWidget(self.search)
        self.list = QListWidget()
        self.list.setFixedSize(QSize(500, 380))
        self.list.itemChanged.connect(self._changed)
        self.list.currentItemChanged.connect(lambda *_: self._current())
        v.addWidget(self.list)
        v.addWidget(QLabel(tr("Angehakt: kommt auf den Stick. Abgehakt: wird vom Stick entfernt.")))
        r1 = QHBoxLayout()
        self.new_btn = QPushButton(tr("Eigenes Projekt …"))
        self.new_btn.clicked.connect(lambda: self._then(self.main.edit_project))
        self.edit_btn = QPushButton(tr("Bearbeiten …"))
        self.edit_btn.clicked.connect(lambda: self._then(self.main.edit_project, self._pid()))
        self.del_btn = QPushButton(tr("Aus Liste löschen"))
        self.del_btn.clicked.connect(lambda: self._then(self.main.delete_project, self._pid()))
        for b in (self.new_btn, self.edit_btn, self.del_btn):
            r1.addWidget(b)
        v.addLayout(r1)
        self.apply_btn = QPushButton(tr("Übernehmen"))
        self.apply_btn.clicked.connect(lambda: self._then(self.main.apply_selection, self.checked()))
        v.addWidget(self.apply_btn)
        act = QWidgetAction(self)
        act.setDefaultWidget(w)
        self.addAction(act)
        self.aboutToShow.connect(self.reload)

    def _then(self, fn, *args):
        """Erst das Menü schließen, dann das nächste Fenster öffnen."""
        self.close()
        QTimer.singleShot(0, lambda: fn(*args))

    def reload(self):
        cat = sources.load_catalog()
        self.start = sources.selected_ids(self.main.cfg, cat)
        have = updater.scan_stick(self.main.root, cat) if self.main.root else self.main.installed
        self.list.blockSignals(True)
        self.list.clear()
        self.user = set()
        for p in sorted(cat, key=lambda x: x["name"].lower()):
            inst = have.get(p["id"])
            text = p["name"] + ((" " + tr("(eigenes Projekt)")) if p.get("user_entry") else "")
            text += tr(", auf dem Stick: {0}", inst['version']) if inst else ""
            it = QListWidgetItem(text)
            it.setData(Qt.UserRole, p["id"])
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if p["id"] in self.start else Qt.Unchecked)
            it.setToolTip(tr("Ordner: /ISO/{0}\n{1}", p['folder'], p['homepage']))
            if p.get("user_entry"):
                self.user.add(p["id"])
            self.list.addItem(it)
        self.list.blockSignals(False)
        self.search.clear()
        self._filter("")
        self._changed()
        self._current()

    def _filter(self, text):
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(text.strip().lower() not in it.text().lower())

    def checked(self):
        items = (self.list.item(i) for i in range(self.list.count()))
        return {it.data(Qt.UserRole) for it in items if it.checkState() == Qt.Checked}

    def _pid(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it else None

    def _current(self):
        mine = self._pid() in self.user
        for b in (self.edit_btn, self.del_btn):
            b.setEnabled(mine)
            b.setToolTip("" if mine else tr("Geht nur bei eigenen Projekten. Zuerst eines in der Liste anklicken."))

    def _changed(self, *_):
        n = len(self.checked() ^ self.start)
        self.apply_btn.setText(tr("Übernehmen ({0} geändert)", n) if n else tr("Übernehmen"))


class ProjectDialog(QDialog):
    """Eigenes Projekt eintragen: Name, Update-Link, Datei, Ordner. „Link prüfen“ sucht die Dateien."""

    def __init__(self, main, entry=None):
        super().__init__(main)
        self.setWindowTitle(tr("Eigenes Projekt bearbeiten") if entry else tr("Eigenes Projekt hinzufügen"))
        self.resize(760, 220)
        self.thread = None
        self.names = {}
        form = QFormLayout(self)
        self.name = QLineEdit()
        self.name.setPlaceholderText(tr("z.B. Tails"))
        self.link = QLineEdit()
        self.link.setPlaceholderText(
            tr("https://…  (Download-Seite, Verzeichnis, GitHub-Projekt oder direkte ISO-Adresse)"))
        self.probe_btn = QPushButton(tr("Link prüfen"))
        self.probe_btn.setAutoDefault(False)
        self.probe_btn.clicked.connect(self.probe)
        row = QHBoxLayout()
        row.addWidget(self.link, 1)
        row.addWidget(self.probe_btn)
        self.pattern = QComboBox()
        self.pattern.setEditable(True)
        self.pattern.lineEdit().setPlaceholderText(tr("Zuerst „Link prüfen“ oder selbst eintragen, z.B. tails-amd64-*.iso"))
        self.folder = QComboBox()
        self.folder.setEditable(True)
        self.folder.addItems(stick.FOLDERS + [sources.OWN_FOLDER])
        self.folder.setCurrentText("Linux")
        self.info = QLabel(tr("Trag die Adresse ein, unter der neue Versionen erscheinen, und klick auf „Link prüfen“. "
        "Im Dateinamen steht * für die Versionsnummer."))
        self.info.setWordWrap(True)
        form.addRow(tr("Name:"), self.name)
        form.addRow(tr("Update-Link:"), row)
        form.addRow(tr("Datei:"), self.pattern)
        form.addRow(tr("Ordner auf dem Stick:"), self.folder)
        form.addRow(self.info)
        self.bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.bb.button(QDialogButtonBox.Save).setText(tr("Speichern"))
        self.bb.button(QDialogButtonBox.Cancel).setText(tr("Abbrechen"))
        self.bb.accepted.connect(self.accept)
        self.bb.rejected.connect(self.reject)
        form.addRow(self.bb)
        if entry:
            self.name.setText(entry["name"])
            self.link.setText(entry["check"].get("url") or entry.get("homepage", ""))
            self.pattern.setEditText(entry.get("pattern", ""))
            self.folder.setCurrentText(entry["folder"])

    def values(self):
        return (self.name.text().strip(), self.folder.currentText(), self.link.text().strip(),
                self.pattern.currentText().strip())

    def _busy(self, on):
        self.probe_btn.setEnabled(not on)
        self.bb.setEnabled(not on)
        self.probe_btn.setText(tr("Prüfe …") if on else tr("Link prüfen"))

    def probe(self):
        link = self.link.text().strip()
        self._busy(True)
        self.thread = QThread()
        self.worker = Worker(lambda _w: sources.find_images(link))
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.done.connect(self._found)
        self.worker.failed.connect(self._not_found)
        self.worker.done.connect(self.thread.quit)
        self.worker.failed.connect(self.thread.quit)
        self.thread.start()

    def _found(self, files):
        self._busy(False)
        files = sorted(files, key=lambda f: sources.version_key(f["name"]), reverse=True)
        pats = {}
        for f in files:
            pats.setdefault(sources.pattern_from_name(f["name"]), f)
        old = self.pattern.currentText().strip()
        self.pattern.clear()
        self.pattern.addItems(list(pats))
        if old in pats:
            self.pattern.setCurrentText(old)
        self.info.setText(tr("<span style='color:#2e7d32'>Gefunden: {0} Datei(en)</span>, zum Beispiel {1}.", len(files), html.escape(files[0]['name']))
                          + ((" " + tr("Wähl bei „Datei“ die richtige aus.")) if len(pats) > 1 else ""))

    def _not_found(self, msg):
        self._busy(False)
        self.info.setText(f"<span style='color:#c62828'>{html.escape(msg)}</span>")

    def reject(self):
        if self.thread and self.thread.isRunning():
            return   # Prüfung läuft noch, endet spätestens mit der Zeitüberschreitung
        super().reject()

    def accept(self):
        name, _folder, link, pattern = self.values()
        problem = None
        if not name:
            problem = tr("Bitte einen Namen eintragen.")
        elif link and not link.startswith("https://"):
            problem = tr("Der Update-Link muss mit https:// beginnen.")
        elif link and not pattern:
            problem = tr("Bitte zuerst auf „Link prüfen“ klicken und die Datei auswählen.")
        elif pattern and not pattern.lower().endswith((".iso", ".img")):
            problem = tr("Der Dateiname muss auf .iso oder .img enden.")
        elif pattern and not pattern.rsplit(".", 1)[0].strip("*. "):
            problem = tr("Der Dateiname ist zu allgemein. Beispiel: tails-amd64-*.iso")
        elif "/" in pattern:
            problem = tr("Bei „Datei“ nur den Dateinamen eintragen, keinen Pfad.")
        if problem:
            QMessageBox.warning(self, tr("Eigenes Projekt"), problem)
            return
        super().accept()


class SelectionDialog(QDialog):
    """Eigene ISO-Dateien vom Rechner und der Ablageordner."""

    def __init__(self, main):
        super().__init__(main)
        self.setWindowTitle(tr("Eigene ISO-Dateien und Ablageordner"))
        self.resize(900, 520)
        self.setAcceptDrops(True)
        cfg = store.load_config()
        self.cfg = cfg
        self.own = [dict(o) for o in cfg.get("own_images", [])]
        self.drop = str(sources.drop_folder(cfg))
        v = QVBoxLayout(self)

        g2 = QGroupBox(tr("Eigene Dateien (ISO-Dateien können hierher gezogen werden)"))
        l2 = QVBoxLayout(g2)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        l2.addWidget(self.list)
        r3 = QHBoxLayout()
        for text, fn in ((tr("Eigene Datei hinzufügen …"), self.add_files), (tr("Entfernen"), self.remove)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            r3.addWidget(b)
        r3.addStretch(1)
        l2.addLayout(r3)
        l2.addWidget(QLabel(tr("Entfernen ändert nichts auf dem Stick. Das Programm verwaltet den Eintrag nur nicht mehr.")))
        v.addWidget(g2, 1)

        g3 = QGroupBox(tr("Ablageordner"))
        l3 = QVBoxLayout(g3)
        r4 = QHBoxLayout()
        self.drop_lbl = QLabel()
        self.drop_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        r4.addWidget(self.drop_lbl, 1)
        for text, fn in ((tr("Ordner öffnen"), self.open_drop), (tr("Ändern …"), self.change_drop)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            r4.addWidget(b)
        l3.addLayout(r4)
        hint = QLabel(tr("Jede ISO-Datei in diesem Ordner wird automatisch verwendet und landet auf dem Stick in "
        "/ISO/{0}. Liegt sie in einem Unterordner (z.B. Linux oder Rettung), kommt sie in den "
        "gleichnamigen Ordner auf dem Stick.", sources.OWN_FOLDER))
        hint.setWordWrap(True)
        l3.addWidget(hint)
        v.addWidget(g3)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.fill()

    # Anzeige
    def fill(self):
        self.list.clear()
        for o in self.own:
            pr = sources.own_project(o["path"], o.get("name"), o.get("folder"))
            miss = "" if Path(pr["check"]["path"]).is_file() else ("  " + tr("[Datei fehlt]"))
            self._item(tr("{0}  →  /ISO/{1}   (Datei: {2}){3}", pr['name'], pr['folder'], pr['check']['path'], miss),
                       ("pfad", o["path"]), pr["check"]["path"])
        tmp_cfg = dict(self.cfg, drop_folder=self.drop)
        for pr in sources.scan_drop_folder(tmp_cfg):
            it = self._item(tr("{0}  →  /ISO/{1}   (Ablageordner)", pr['name'], pr['folder']), ("ablage", None),
                            tr("Zum Entfernen die Datei aus dem Ablageordner nehmen."))
            it.setForeground(QColor("#555"))
        self.drop_lbl.setText(self.drop + ("" if Path(self.drop).is_dir() else ("  " + tr("(noch nicht angelegt)"))))

    def _item(self, text, data, tip):
        it = QListWidgetItem(text)
        it.setData(Qt.UserRole, data)
        it.setToolTip(tip)
        self.list.addItem(it)
        return it

    # Eigene Dateien
    def _ask_folder(self, n):
        items = [sources.OWN_FOLDER] + stick.FOLDERS
        folder, ok = QInputDialog.getItem(self, tr("Zielordner"),
                                          tr("In welchen Ordner auf dem Stick sollen {0} Datei(en)?", n),
                                          items, 0, True)
        return sources.clean_folder(folder) if ok else None

    def add_paths(self, paths):
        paths = [str(Path(p).absolute()) for p in paths
                 if Path(p).is_file() and p.lower().endswith(sources.IMAGE_EXT)]
        known = {o["path"] for o in self.own}
        paths = [p for p in paths if p not in known]
        if not paths:
            QMessageBox.information(self, tr("Eigene Datei"), tr("Keine neue ISO- oder IMG-Datei erkannt."))
            return
        folder = self._ask_folder(len(paths))
        if not folder:
            return
        for p in paths:
            self.own.append({"path": p, "name": Path(p).stem, "folder": folder})
        self.fill()

    def add_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, tr("Eigene Images wählen"), str(Path.home()),
                                                tr("Abbilder (*.iso *.img *.wim *.vhd *.vhdx *.efi *.vtoy)"))
        if files:
            self.add_paths(files)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_paths([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def remove(self):
        blocked = 0
        for it in self.list.selectedItems():
            kind, key = it.data(Qt.UserRole)
            if kind == "pfad":
                self.own = [o for o in self.own if o["path"] != key]
            else:
                blocked += 1
        self.fill()
        if blocked:
            QMessageBox.information(self, tr("Ablageordner"), tr("Dateien aus dem Ablageordner verschwinden aus der Liste, sobald du sie aus dem Ordner "
        "nimmst."))

    # Ablageordner
    def open_drop(self):
        Path(self.drop).mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.drop))
        self.fill()

    def change_drop(self):
        d = QFileDialog.getExistingDirectory(self, tr("Ablageordner wählen"), self.drop)
        if d:
            self.drop = d
            self.fill()

    def save(self):
        self.cfg = store.load_config()
        self.cfg["own_images"] = self.own
        self.cfg["drop_folder"] = self.drop
        store.save_config(self.cfg)
        self.accept()


class TextDialog(QDialog):
    def __init__(self, parent, title, text):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(820, 560)
        v = QVBoxLayout(self)
        t = QPlainTextEdit(text)
        t.setReadOnly(True)
        v.addWidget(t)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)


class SetupDialog(QDialog):
    """Ersteinrichtung: Stick auswählen, Daten sichern, Ventoy mit Secure Boot installieren, Ordner anlegen."""

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle(tr("Ersteinrichtung des Ventoy-Sticks"))
        self.resize(760, 520)
        v = QVBoxLayout(self)
        v.addWidget(QLabel(tr("<b>Achtung:</b> Die Installation von Ventoy <b>löscht den ausgewählten USB-Stick "
        "vollständig</b>. Interne Festplatten werden nicht angezeigt.")))
        self.combo = QComboBox()
        v.addWidget(QLabel(tr("1. USB-Stick auswählen:")))
        hr = QHBoxLayout()
        hr.addWidget(self.combo, 1)
        rb = QPushButton(tr("Neu suchen"))
        rb.clicked.connect(self.reload)
        hr.addWidget(rb)
        v.addLayout(hr)
        self.details = QLabel()
        self.details.setWordWrap(True)
        v.addWidget(self.details)
        self.combo.currentIndexChanged.connect(self.show_details)

        v.addWidget(QLabel(tr("2. Vorhandene Daten sichern (empfohlen, falls etwas Wichtiges darauf ist):")))
        self.backup_btn = QPushButton(tr("Daten des Sticks in den persönlichen Ordner sichern"))
        self.backup_btn.clicked.connect(self.backup)
        v.addWidget(self.backup_btn)

        v.addWidget(QLabel(tr("3. Bestätigen:")))
        self.chk = QCheckBox(tr("Ich habe Modell, Größe und Seriennummer geprüft. Alle Daten auf diesem Stick dürfen "
        "gelöscht werden."))
        v.addWidget(self.chk)
        self.word = QLineEdit()
        self.word.setPlaceholderText(tr("Zur Sicherheit LÖSCHEN eintippen"))
        v.addWidget(self.word)
        self.go = QPushButton(tr("Ventoy mit Secure-Boot-Unterstützung installieren"))
        self.go.clicked.connect(self.install)
        v.addWidget(self.go)
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        v.addWidget(self.out, 1)
        self.reload()

    def reload(self):
        self.disks = stick.usb_disks()
        self.combo.clear()
        for d in self.disks:
            self.combo.addItem(tr("{0}  {1} {2}  {3} GB  Serien-Nr. {4}", d['path'], d['vendor'], d['model'], f"{d['size'] / GB:.1f}", d['serial'] or tr("(keine)")))
        if not self.disks:
            self.details.setText(tr("Kein USB-Stick gefunden. Bitte anschließen und „Neu suchen“ klicken."))

    def current(self):
        i = self.combo.currentIndex()
        return self.disks[i] if 0 <= i < len(self.disks) else None

    def show_details(self):
        d = self.current()
        if not d:
            return
        warn = ""
        if not 100 * GB <= d["size"] <= 140 * GB:
            warn = (tr("<br><span style='color:#c62828'><b>Größe passt nicht zu einem 128-GB-Stick. Bitte genau "
        "prüfen!</b></span>"))
        parts = "<br>".join(f"&nbsp;&nbsp;{p['path']}: {p.get('fstype') or '?'} „{p.get('label') or ''}“ "
                            f"{stick.human(p['size'])}" for p in d["partitions"]) or tr("&nbsp;&nbsp;(keine)")
        self.details.setText(tr("Gerät: <b>{0}</b><br>Hersteller/Modell: <b>{1} {2}</b><br>Kapazität: <b>{3} "
        "GB</b><br>Seriennummer: <b>{4}</b><br>Partitionen:<br>{5}", d['path'], d['vendor'], d['model'], f"{d['size'] / GB:.1f}", d['serial'] or tr('keine'), parts)
                             + (tr("<br><i>Ist bereits ein Ventoy-Stick. Für Updates „Ventoy aktualisieren“ nutzen, nicht "
        "neu installieren.</i>") if d["is_ventoy"] else "") + warn)

    def log(self, t):
        self.out.appendPlainText(t)

    def backup(self):
        d = self.current()
        if not d:
            return
        dest = Path.home() / f"Ventoy-Sicherung-{time.strftime('%Y%m%d-%H%M')}"
        self.log(tr("Sichere nach {0} …", dest))
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            n = updater.backup_disk(d, dest)
            self.log(tr("Gesichert: {0} Partition(en) nach {1}", n, dest))
        except Exception as e:  # noqa: BLE001
            self.log(tr("Sicherung fehlgeschlagen: {0}", e))
        finally:
            QApplication.restoreOverrideCursor()

    def install(self):
        d = self.current()
        if not d:
            return
        if not d["serial"]:
            QMessageBox.warning(self, tr("Keine Seriennummer"), tr("Der Stick meldet keine Seriennummer und kann später nicht eindeutig erkannt werden. "
        "Bitte einen anderen Stick verwenden."))
            return
        if not self.chk.isChecked() or self.word.text().strip() != tr("LÖSCHEN"):
            QMessageBox.information(self, tr("Bestätigung fehlt"), tr("Bitte Haken setzen und LÖSCHEN eintippen."))
            return
        if QMessageBox.warning(self, tr("Letzte Rückfrage"),
                               tr("{0} ({1} {2}, {3} GB, Serien-Nr. {4}) wird jetzt vollständig gelöscht.\n\nFortfahren?", d['path'], d['vendor'], d['model'], f"{d['size'] / GB:.1f}", d['serial']),
                               QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        serial, path = d["serial"], d["path"]
        self.go.setEnabled(False)

        def task(w):
            return updater.fresh_ventoy(serial, w.prog, w.message.emit, w.is_cancelled, path)

        self.thread = QThread()
        self.worker = Worker(task)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.message.connect(self.log)
        self.worker.progress.connect(self._progress)
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._fail)
        self.worker.done.connect(self.thread.quit)
        self.worker.failed.connect(self.thread.quit)
        self.thread.start()

    def _progress(self, step, done, _total):
        if not done:
            self.log(step)

    def _done(self, res):
        disk, vi = res
        cfg = store.load_config()
        cfg.update(stick_serial=disk["serial"], stick_model=f"{disk['vendor']} {disk['model']}".strip(),
                   stick_size=disk["size"])
        store.save_config(cfg)
        self.log(tr("Fertig: Ventoy {0}, Secure Boot {1}. Ordner unter /ISO angelegt.", vi.get('version'), tr('aktiv') if vi.get('secure_boot') else tr("NICHT erkannt")))
        QMessageBox.information(self, tr("Ersteinrichtung abgeschlossen"),
                                tr("Ventoy ist installiert.\n\nNächster Schritt im Hauptfenster: „Auf Updates prüfen“, dann "
        "alle Einträge anhaken und „Ausgewählte Updates installieren“. Windows 11 über Datei → "
        "ISO manuell hinzufügen."))
        self.go.setEnabled(True)

    def _fail(self, msg):
        self.go.setEnabled(True)
        self.log((tr("FEHLER:") + " ") + msg)
        QMessageBox.warning(self, tr("Ersteinrichtung"), msg)


def main():
    import sys
    app = QApplication(sys.argv)
    app.setApplicationName("Ventoy Update Center")
    qt = QTranslator(app)   # Beschriftung der Standardknöpfe (Ja, Nein, Abbrechen …)
    if qt.load("qtbase_" + {"zh": "zh_CN"}.get(i18n.LANG, i18n.LANG), QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(qt)
    app.setDesktopFileName("ventoy-update-center")
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("symbol.png"))))
    w = MainWindow()
    w.show()
    return app.exec()
