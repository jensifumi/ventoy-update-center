"""Grafische Oberfläche (PySide6 / Qt 6)."""
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import __version__, core, sources, stick, store, updater

COLS = ["", "Name", "Ordner", "Installiert", "Verfügbar", "Status", "Fortschritt", "Offizielle Quelle",
        "Prüfsumme", "Secure Boot"]
STATUS_COLORS = {
    core.AKTUELL: "#2e7d32", core.UPDATE: "#1565c0", core.OHNE_SUMME: "#ef6c00",
    core.FEHLT: "#6a1b9a", core.MANUELL: "#ef6c00", core.FEHLER: "#c62828", core.GEAENDERT: "#1565c0",
}
GB = 1000 ** 3
BAR_COLORS = {"stick": "#2e7d32", "cache": "#1565c0", "teil": "#ef6c00", "aktiv": "#6a1b9a"}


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
            self.failed.emit("Abgebrochen. Der Stick wurde nicht verändert.")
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
        self.setWindowIcon(QIcon.fromTheme("drive-removable-media-usb"))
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
        self._build()
        self.refresh_stick()
        if sources.USER_CATALOG_ERROR:
            self.log(sources.USER_CATALOG_ERROR)
        if self.state.get("check_results") and self.state.get("check_app_version") != __version__:
            self.log(f"Neue Programmversion {__version__}: Quellen werden automatisch neu geprüft.")
            self.do_check()

    # ---------- Aufbau ----------
    def _build(self):
        w = QWidget()
        lay = QVBoxLayout(w)

        box = QGroupBox("Status")
        g = QGridLayout(box)
        self.lbl = {}
        fields = [("stick", "USB-Stick"), ("vinst", "Ventoy auf dem Stick"), ("vlat", "Aktuelle Ventoy-Version"),
                  ("sb", "Secure-Boot-Unterstützung"), ("isos", "ISO-Dateien"), ("upd", "Verfügbare Updates"),
                  ("free", "Freier Speicherplatz"), ("check", "Letzte Prüfung"),
                  ("last", "Letzter erfolgreicher Update-Lauf"), ("integ", "Integritätsprüfungen")]
        for i, (k, t) in enumerate(fields):
            g.addWidget(QLabel(f"<b>{t}:</b>"), i % 5, (i // 5) * 2)
            self.lbl[k] = QLabel("-")
            self.lbl[k].setTextInteractionFlags(Qt.TextSelectableByMouse)
            g.addWidget(self.lbl[k], i % 5, (i // 5) * 2 + 1)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)
        lay.addWidget(box)

        row = QHBoxLayout()
        self.buttons = {}
        for key, text, fn in [
            ("check", "Auf Updates prüfen", self.do_check),
            ("dl", "Alle Updates herunterladen", self.do_download_all),
            ("inst", "Ausgewählte Updates installieren", self.do_install_selected),
            ("ventoy", "Ventoy aktualisieren", self.do_ventoy_update),
            ("verify", "USB-Stick überprüfen", self.do_verify),
            ("hist", "Update-Verlauf anzeigen", self.show_history),
        ]:
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
            self.buttons[key] = b
        lay.addLayout(row)

        srow = QHBoxLayout()
        for text, state in (("Alle auswählen", True), ("Auswahl aufheben", False)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, st=state: self.set_all_checked(st))
            srow.addWidget(b)
        srow.addStretch(1)
        lay.addLayout(srow)

        self.table = QTableWidget(0, len(COLS))
        self.table.setHorizontalHeaderLabels(COLS)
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
        self.table.setToolTip("Doppelklick öffnet die offizielle Download-Seite")
        lay.addWidget(self.table, 1)

        prow = QHBoxLayout()
        self.plabel = QLabel("Bereit.")
        self.pbar = QProgressBar()
        self.pbar.setMaximumWidth(380)
        self.cancel_btn = QPushButton("Abbrechen")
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
        f = m.addMenu("&Datei")
        self._act(f, "ISO-Auswahl verwalten …", self.show_selection)
        self._act(f, "ISO manuell hinzufügen …", self.do_manual_import)
        self._act(f, "Einstellungen …", self.show_settings)
        f.addSeparator()
        self._act(f, "Beenden", self.close)
        s = m.addMenu("&Stick")
        self._act(s, "Ersteinrichtung (Ventoy installieren) …", self.do_setup)
        self._act(s, "Vorhandenen Ventoy-Stick zuordnen …", self.do_assign)
        self._act(s, "Stick neu einlesen", self.refresh_stick)
        h = m.addMenu("&Hilfe")
        self._act(h, "Bedienungsanleitung öffnen", self.open_manual)
        self._act(h, "Über …", self.show_about)

    def _act(self, menu, text, fn):
        a = QAction(text, self)
        a.triggered.connect(fn)
        menu.addAction(a)

    def log(self, text):
        self.logview.appendPlainText(time.strftime("%H:%M:%S  ") + text)

    # ---------- Hintergrundaufgaben ----------
    def run_task(self, fn, on_done, *args, **kw):
        if self.thread and self.thread.isRunning():
            QMessageBox.information(self, "Bitte warten", "Es läuft bereits eine Aufgabe.")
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
        self.thread.start()

    def _on_progress(self, step, done, total):
        if total:
            self.pbar.setRange(0, 1000)
            self.pbar.setValue(int(done * 1000 / total))
            self.plabel.setText(f"{step}: {stick.human(done)} von {stick.human(total)}")
        elif done is not None and done != 0 and not isinstance(done, str):
            self.pbar.setRange(0, 0)
            self.plabel.setText(f"{step}: {stick.human(done)}")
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
        b.setStyleSheet("QProgressBar{text-align:center}"
                        f"QProgressBar::chunk{{background:{BAR_COLORS.get(kind, '#888')}}}")

    def _on_row(self, pid, step, done, total):
        b = self._bar(pid)
        if not b:
            return
        if total:
            self._set_bar(b, "aktiv", done * 100 / total, f"{step} %p%")
        else:
            self._set_bar(b, "aktiv", None, step)

    def set_all_checked(self, on):
        self.table.blockSignals(True)
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it:
                it.setCheckState(Qt.Checked if on else Qt.Unchecked)
        self.table.blockSignals(False)
        n = len(self.selected_ids())
        self.buttons["dl"].setText(f"Ausgewählte herunterladen ({n})" if n else "Alle Updates herunterladen")

    def _selection_changed(self, item):
        """Beschriftung zeigt, ob alle oder nur die angehakten Einträge geladen werden."""
        if item.column() != 0:
            return
        n = len(self.selected_ids())
        self.buttons["dl"].setText(f"Ausgewählte herunterladen ({n})" if n else "Alle Updates herunterladen")

    def _idle(self):
        self.pbar.setRange(0, 1)
        self.pbar.setValue(0)
        self.cancel_btn.setEnabled(False)
        for b in self.buttons.values():
            b.setEnabled(True)

    def _worker_done(self, res):
        self._idle()
        self.plabel.setText("Fertig.")
        if self._on_done:
            self._on_done(res)

    def _failed(self, msg):
        self._idle()
        self.plabel.setText("Fehler.")
        self.log("FEHLER: " + msg)
        QMessageBox.warning(self, "Fehler", msg)
        self.refresh_stick()

    def cancel(self):
        if self.worker:
            self.worker.cancelled = True
            self.plabel.setText("Wird abgebrochen …")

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
                store.save_state(self.state)
            except stick.StickError as e:
                self.log(str(e))
        self.update_view()

    def update_view(self):
        d = self.disk
        if not self.cfg.get("stick_serial"):
            self.lbl["stick"].setText("<span style='color:#ef6c00'>Kein Stick zugeordnet "
                                      "(Menü Stick → Ersteinrichtung)</span>")
        elif not d:
            self.lbl["stick"].setText(f"<span style='color:#ef6c00'>Nicht angeschlossen</span> "
                                      f"({self.cfg.get('stick_model')}, Serien-Nr. {self.cfg['stick_serial']})")
        else:
            self.lbl["stick"].setText(f"<span style='color:#2e7d32'>Angeschlossen</span>: {d['vendor']} "
                                      f"{d['model']}, {d['size'] / GB:.1f} GB, {d['path']}, "
                                      f"Serien-Nr. {d['serial']}")
        self.lbl["vinst"].setText(self.vinfo.get("version") or "-")
        vl = self.state.get("ventoy_latest") or {}
        self.lbl["vlat"].setText(vl.get("version") or vl.get("error") or "noch nicht geprüft")
        sb = self.vinfo.get("secure_boot")
        self.lbl["sb"].setText("-" if sb is None else ("aktiviert" if sb else
                               "<span style='color:#c62828'>NICHT aktiviert</span>"))
        self.lbl["free"].setText(stick.human(stick.free_space(self.root)) if self.root else "-")
        self.lbl["check"].setText(self.state.get("last_check") or "noch nie")
        self.lbl["last"].setText(self.state.get("last_successful_update") or "noch nie")
        self.lbl["isos"].setText(str(len(stick.list_images(self.root))) if self.root
                                 else f"{len(self.installed)} (letzter Stand)")
        self.fill_table()

    def fill_table(self):
        results = self.state.get("check_results", {})
        keep = set(self.selected_ids())  # Häkchen beim Neuaufbau erhalten
        self.table.setRowCount(len(self.catalog))
        n_upd = 0
        n_ok = n_unv = 0
        for r, p in enumerate(self.catalog):
            inst = self.installed.get(p["id"])
            chk = results.get(p["id"], {})
            status = core.evaluate(p, chk, inst) if chk else ("Noch nicht geprüft" if inst else core.FEHLT)
            if status in core.NEU_ZU_UEBERTRAGEN:
                n_upd += 1
            if inst:
                if inst["sha_status"].startswith("geprüft"):
                    n_ok += 1
                else:
                    n_unv += 1
            cb = QTableWidgetItem()
            cb.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            cb.setCheckState(Qt.Checked if p["id"] in keep else Qt.Unchecked)
            cb.setData(Qt.UserRole, p["id"])
            vals = [p["name"], p["folder"], inst["version"] if inst else "-",
                    chk.get("version", "-") if chk.get("status") == "ok" else "-", status,
                    p["check"]["path"] if p.get("own") else p["homepage"], inst["sha_status"] if inst else "-",
                    f"{p['secure_boot']['native']}: {p['secure_boot']['note']}"]
            self.table.setItem(r, 0, cb)
            bar = QProgressBar()
            self.bars[p["id"]] = bar
            self._fill_bar(bar, p, chk, inst, status)
            self.table.setCellWidget(r, 6, bar)
            for c, v in zip([1, 2, 3, 4, 5, 7, 8, 9], vals):
                it = QTableWidgetItem(str(v))
                if c == 5:
                    it.setForeground(QColor(STATUS_COLORS.get(status, "#555")))
                    tip = chk.get("note") or ""
                    if chk.get("checksum_insecure"):
                        tip += " Hinweis: Prüfsumme kam über eine unverschlüsselte Weiterleitung."
                    it.setToolTip(tip.strip())
                if c == 9:
                    it.setToolTip(v)
                self.table.setItem(r, c, it)
        self.lbl["upd"].setText(str(n_upd))
        self.lbl["integ"].setText(f"{n_ok} geprüft, {n_unv} ohne offizielle Prüfsumme")
        n_sel = len(self.selected_ids())
        self.buttons["dl"].setText(f"Ausgewählte herunterladen ({n_sel})" if n_sel else "Alle Updates herunterladen")
        if not self._widths_set:  # Startbreiten nur einmal setzen, danach gilt deine Einstellung
            self._widths_set = True
            saved = self.cfg.get("column_widths")
            if saved and len(saved) == len(COLS):
                for c, wdt in enumerate(saved):
                    self.table.setColumnWidth(c, wdt)
            else:
                self.table.resizeColumnsToContents()
                self.table.setColumnWidth(6, 270)
                self.table.setColumnWidth(7, min(self.table.columnWidth(7), 420))

    def closeEvent(self, event):
        """Spaltenbreiten für den nächsten Start merken."""
        self.cfg = store.load_config()
        self.cfg["column_widths"] = [self.table.columnWidth(c) for c in range(len(COLS))]
        store.save_config(self.cfg)
        super().closeEvent(event)

    def _fill_bar(self, bar, p, chk, inst, status):
        """Ruhezustand: Was liegt auf dem Stick, was im Zwischenspeicher?"""
        if inst and status in (core.AKTUELL, core.MANUELL, "Noch nicht geprüft"):
            return self._set_bar(bar, "stick", 100, "Auf dem Stick")
        if chk.get("local"):
            return self._set_bar(bar, "cache", 100, "Eigene Datei bereit")
        cs = updater.cache_status(chk)
        if cs and cs[0] == "fertig":
            return self._set_bar(bar, "cache", 100, "Im Zwischenspeicher, geprüft")
        if cs and cs[0] == "geladen":
            return self._set_bar(bar, "cache", 100, "Geladen, noch ungeprüft")
        if cs and cs[0] == "teilweise":
            if cs[1] is None:
                return self._set_bar(bar, "teil", 0, f"Teilweise geladen ({stick.human(cs[2])})")
            return self._set_bar(bar, "teil", cs[1], "Unterbrochen bei %p%")
        if inst:
            return self._set_bar(bar, "stick", 100, "Auf dem Stick (ältere Version)")
        return self._set_bar(bar, "", 0, "Nicht geladen")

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
        QDesktopServices.openUrl(QUrl(self.catalog[row]["homepage"]))

    def open_manual(self):
        doc = Path(__file__).resolve().parent.parent / "ANLEITUNG-Programm.md"
        if not doc.exists():
            doc = Path.home() / ".local/share/ventoy-update-center/ANLEITUNG-Programm.md"
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(doc)))

    def show_about(self):
        QMessageBox.about(self, "Über Ventoy Update Center",
                          f"<b>Ventoy Update Center {__version__}</b><br>Copyright (c) 2026 jensifumi, MIT-Lizenz<br><br>"
                          "Quellcode: <a href='https://github.com/jensifumi/ventoy-update-center'>"
                          "github.com/jensifumi/ventoy-update-center</a><br>"
                          "Oberfläche: Qt 6 und PySide6 (LGPL-3.0)<br><br>"
                          "Ohne Gewährleistung. Kein offizielles Produkt des Ventoy-Projekts.")

    # ---------- Prüfen ----------
    def do_check(self):
        self.log("Prüfe offizielle Quellen …")

        def task(w):
            return core.run_check(self.installed, lambda n, t: w.prog("Prüfe Quellen", n, t))
        self.run_task(task, self._checked)

    def _checked(self, res):
        self.catalog, results, self.state = res
        errs = [p["name"] for p in self.catalog if results[p["id"]].get("status") == "error"]
        self.log(f"Prüfung abgeschlossen. Updates: {len(self.state['pending'])}."
                 + (f" Nicht prüfbar: {', '.join(errs)}" if errs else ""))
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
            self, "Ohne offizielle Prüfsumme",
            "Für folgende Projekte veröffentlicht der Hersteller keine Prüfsumme:\n\n• "
            + "\n• ".join(unv) + "\n\nDie Dateien kommen trotzdem nur von der offiziellen Adresse. "
            "Trotzdem herunterladen?") == QMessageBox.Yes

    # ---------- Herunterladen (nur Zwischenspeicher) ----------
    def do_download_all(self):
        if not self.state.get("check_results"):
            QMessageBox.information(self, "Hinweis", "Bitte zuerst „Auf Updates prüfen“.")
            return
        sel = self.selected_ids()  # angehakt: nur diese, sonst alle
        cands = [c for c in self._candidates(sel or [p["id"] for p in self.catalog])
                 if not c[1].get("local")]  # eigene Dateien liegen schon auf dem Rechner
        if not cands:
            QMessageBox.information(self, "Hinweis", "Für die Auswahl gibt es nichts herunterzuladen."
                                    if sel else "Keine Updates verfügbar.")
            return
        if not self._confirm_unverified(cands):
            cands = [c for c in cands if c[1].get("sha256")]
        total = sum((r.get("size") or 0) for _, r, _ in cands)
        if QMessageBox.question(self, "Herunterladen",
                                f"{len(cands)} Datei(en) in den Zwischenspeicher auf diesem Rechner laden?"
                                + (f"\nBekannte Größe: {stick.human(total)}" if total else "")
                                + "\n\nAuf den Stick wird dabei noch nichts geschrieben.") != QMessageBox.Yes:
            return

        def task(w):
            ok, bad = [], []
            for p, r, _ in cands:
                w.message.emit(f"Lade {p['name']} {r['version']} …")
                try:
                    updater.prepare(p, r, w.rowprog(p["id"], p["name"]), w.is_cancelled,
                                    allow_unverified=True)
                    ok.append(p["name"])
                    w.message.emit(f"{p['name']}: Download und Prüfung erfolgreich.")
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
        msg = f"Heruntergeladen und geprüft: {len(ok)}."
        if bad:
            msg += "\n\nFehlgeschlagen:\n" + "\n".join(bad)
        QMessageBox.information(self, "Downloads", msg + "\n\nZum Übertragen auf den Stick die Einträge "
                                "anhaken und „Ausgewählte Updates installieren“ wählen.")

    # ---------- Installieren (Stick) ----------
    def do_install_selected(self):
        ids = self.selected_ids()  # vor dem Neueinlesen merken
        self.refresh_stick()
        if not self.root:
            QMessageBox.warning(self, "Stick fehlt", "Der zugeordnete Ventoy-Stick ist nicht angeschlossen. "
                                "Die Updates bleiben vorgemerkt.")
            return
        if not ids:
            QMessageBox.information(self, "Hinweis", "Bitte in der ersten Spalte die gewünschten Einträge anhaken.")
            return
        cands = self._candidates(ids)
        if not cands:
            QMessageBox.information(self, "Hinweis", "Für die Auswahl gibt es nichts zu installieren "
                                    "(aktuell, manuell oder noch nicht geprüft).")
            return
        if not self._confirm_unverified(cands):
            cands = [c for c in cands if c[1].get("sha256")]
            if not cands:
                return
        lines = []
        for p, r, _ in cands:
            old = self.installed.get(p["id"])
            lines.append(f"• {p['name']}: {old['version'] if old else 'neu'} → {r['version']}  "
                         f"(/ISO/{p['folder']}/{r['target_name']})")
        txt = ("Folgende Änderungen werden auf den Stick geschrieben:\n\n" + "\n".join(lines)
               + f"\n\nStick: {self.disk['model']}, Serien-Nr. {self.disk['serial']}"
               "\n\nDie bisherige Datei wird erst gelöscht, wenn die neue vollständig geschrieben und "
               "auf dem Stick erneut geprüft wurde.")
        if QMessageBox.question(self, "Auf den Stick schreiben?", txt) != QMessageBox.Yes:
            return
        root, keep = self.root, self.cfg.get("keep_old_versions", False)

        def task(w):
            ok, bad = [], []
            for p, r, _ in cands:
                try:
                    cb = w.rowprog(p["id"], p["name"])
                    f, h, verified = updater.prepare(p, r, cb, w.is_cancelled, allow_unverified=True)
                    updater.install_to_stick(root, p, r["version"], f, h, verified, keep, cb,
                                             w.is_cancelled, r["url"])
                    if not r.get("local"):  # eigene Dateien niemals löschen, nur Zwischenspeicher
                        Path(f).unlink(missing_ok=True)
                        Path(str(f) + ".geprueft").unlink(missing_ok=True)
                    ok.append(p["name"])
                    w.message.emit(f"{p['name']} {r['version']}: auf dem Stick und geprüft.")
                except updater.Cancelled:
                    raise
                except Exception as e:  # noqa: BLE001
                    bad.append(f"{p['name']}: {e}")
                    store.log("fehler", projekt=p["id"], ursache=str(e))
            return ok, bad
        self.run_task(task, self._installed)

    def _installed(self, res):
        ok, bad = res
        if ok and not bad:
            self.state = store.load_state()
            self.state["last_successful_update"] = time.strftime("%Y-%m-%d %H:%M")
            store.save_state(self.state)
        self.refresh_stick()
        msg = f"Erfolgreich übertragen und geprüft: {len(ok)}."
        if bad:
            msg += "\n\nNicht durchgeführt (alte Version bleibt erhalten):\n" + "\n".join(bad)
        QMessageBox.information(self, "Installation", msg)

    # ---------- Manuell ----------
    def do_manual_import(self):
        self.refresh_stick()
        if not self.root:
            QMessageBox.warning(self, "Stick fehlt", "Bitte den Ventoy-Stick anschließen.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("ISO manuell hinzufügen")
        form = QFormLayout(dlg)
        combo = QComboBox()
        for p in sources.load_catalog():
            combo.addItem(f"{p['name']}  (→ /ISO/{p['folder']}/)", p["id"])
        path = QLineEdit()
        pick = QPushButton("Datei wählen …")
        pick.clicked.connect(lambda: path.setText(QFileDialog.getOpenFileName(
            dlg, "ISO-Datei wählen", str(Path.home() / "Downloads"), "Abbilder (*.iso *.img)")[0]))
        prow = QHBoxLayout()
        prow.addWidget(path)
        prow.addWidget(pick)
        ver = QLineEdit()
        ver.setPlaceholderText("z.B. 25H2 (leer = aus Dateiname)")
        sha = QLineEdit()
        sha.setPlaceholderText("SHA256 von der offiziellen Download-Seite (empfohlen)")
        link = QPushButton("Offizielle Download-Seite öffnen")
        link.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.project(combo.currentData())["homepage"])))
        form.addRow("Projekt:", combo)
        form.addRow("", link)
        form.addRow("Datei:", prow)
        form.addRow("Version:", ver)
        form.addRow("Prüfsumme:", sha)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QDialog.Accepted or not path.text():
            return
        p = self.project(combo.currentData())
        if not sha.text().strip() and QMessageBox.question(
                self, "Ohne Prüfsumme", "Ohne Vergleichswert kann die Echtheit nicht geprüft werden. "
                "Trotzdem übernehmen?") != QMessageBox.Yes:
            return
        root = self.root

        def task(w):
            return updater.import_manual(root, p, path.text(), ver.text().strip() or None,
                                         sha.text().strip() or None, w.prog, w.is_cancelled)
        self.run_task(task, lambda t: (self.refresh_stick(),
                                       QMessageBox.information(self, "Übernommen", f"Gespeichert als {t}")))

    # ---------- Ventoy ----------
    def do_ventoy_update(self):
        self.refresh_stick()
        if not self.disk or not self.disk["is_ventoy"]:
            QMessageBox.warning(self, "Stick fehlt", "Der zugeordnete Ventoy-Stick ist nicht angeschlossen.")
            return

        def task(w):
            w.prog("Prüfe Ventoy-Version", 0, None)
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
            QMessageBox.information(self, "Ventoy", f"Ventoy {old} ist aktuell.")
            return
        warn = ""
        if updater.needs_new_sb_key(old, info["version"]):
            warn = ("\n\nWICHTIG Secure Boot: Ab Ventoy 1.1.13 muss auf jedem Rechner mit Secure Boot "
                    "beim ersten Start einmal ein neuer Schlüssel im blauen MokManager registriert werden "
                    "(siehe Anleitung).")
        d = self.disk
        txt = (f"Ventoy auf dem Stick aktualisieren?\n\n{old} → {info['version']}\n\n"
               f"Gerät: {d['path']}\nModell: {d['vendor']} {d['model']}\nSerien-Nr.: {d['serial']}\n\n"
               "Dies ist ein UPDATE, keine Neuinstallation: ISO-Dateien und Einstellungen bleiben erhalten. "
               "Secure-Boot-Unterstützung bleibt eingeschaltet.\n\nDanach fragt das System nach deinem "
               "Passwort (Administratorrechte nur für diesen Schreibvorgang)." + warn)
        if QMessageBox.question(self, "Ventoy aktualisieren", txt) != QMessageBox.Yes:
            return
        serial = d["serial"]

        def task(w):
            disk = stick.find_stick(serial)
            if not disk:
                raise updater.UpdateError("Stick nicht mehr gefunden.")
            stick.unmount_all(disk)
            updater.run_ventoy2disk(vdir, "update", disk["path"], w.message.emit)
            time.sleep(3)
            disk = stick.find_stick(serial)
            return stick.ventoy_info(disk)
        self.run_task(task, lambda vi: self._ventoy_done(vi, info["version"]))

    def _ventoy_done(self, vi, expected):
        self.refresh_stick()
        if vi.get("version") == expected and vi.get("secure_boot"):
            QMessageBox.information(self, "Ventoy", f"Ventoy {expected} ist installiert, Secure Boot aktiv.")
        else:
            QMessageBox.warning(self, "Ventoy", f"Kontrolle nach dem Update: Version {vi.get('version')}, "
                                f"Secure Boot {'aktiv' if vi.get('secure_boot') else 'NICHT erkannt'}. "
                                "Bitte Stick neu einlesen und Verlauf prüfen.")

    # ---------- Ersteinrichtung ----------
    def do_setup(self):
        SetupDialog(self).exec()
        self.refresh_stick()

    def do_assign(self):
        disks = [d for d in stick.usb_disks() if d["is_ventoy"]]
        if not disks:
            QMessageBox.information(self, "Kein Ventoy-Stick", "Kein angeschlossener Ventoy-Stick gefunden.")
            return
        items = [f"{d['path']}  {d['vendor']} {d['model']}  {d['size'] / GB:.1f} GB  Serien-Nr. {d['serial']}"
                 for d in disks]
        dlg = QDialog(self)
        dlg.setWindowTitle("Stick zuordnen")
        v = QVBoxLayout(dlg)
        combo = QComboBox()
        combo.addItems(items)
        v.addWidget(QLabel("Welcher Ventoy-Stick soll verwaltet werden?"))
        v.addWidget(combo)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        if dlg.exec() == QDialog.Accepted:
            d = disks[combo.currentIndex()]
            if not d["serial"]:
                QMessageBox.warning(self, "Keine Seriennummer", "Dieser Stick meldet keine Seriennummer und "
                                    "kann nicht eindeutig erkannt werden.")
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
            QMessageBox.warning(self, "Stick fehlt", "Der zugeordnete Ventoy-Stick ist nicht angeschlossen.")
            return
        root, disk, vinfo = self.root, self.disk, self.vinfo

        def task(w):
            rep = [f"Gerät: {disk['path']}, {disk['vendor']} {disk['model']}, {disk['size'] / GB:.1f} GB",
                   f"Serien-Nr.: {disk['serial']} (stimmt mit Zuordnung überein)",
                   "Partitionen: " + ", ".join(f"{p['path']} {p.get('fstype')} {p.get('label') or ''}"
                                               for p in disk["partitions"]),
                   f"Ventoy-Version: {vinfo.get('version')}",
                   f"Secure-Boot-Unterstützung: {'aktiviert' if vinfo.get('secure_boot') else 'NICHT aktiviert'}",
                   f"Freier Speicher: {stick.human(stick.free_space(root))}", "",
                   "Ordner: " + ", ".join(f + (" ✓" if (root / 'ISO' / f).is_dir() else " fehlt")
                                          for f in stick.FOLDERS), ""]
            man = stick.read_manifest(root)
            imgs = stick.list_images(root)
            rep.append(f"Startbare Dateien gefunden: {len(imgs)}")
            bad = 0
            for i, (pid, e) in enumerate(man.items(), 1):
                f = root / e["rel"].lstrip("/")
                if not f.exists():
                    rep.append(f"✗ {e['rel']}: Datei fehlt")
                    bad += 1
                    continue
                got = updater.sha256_file(f, lambda d, t: w.prog(f"Prüfe {f.name} ({i}/{len(man)})", d, t),
                                          w.is_cancelled)
                if got == e["sha256"]:
                    rep.append(f"✓ {e['rel']}: unverändert")
                else:
                    rep.append(f"✗ {e['rel']}: PRÜFSUMME WEICHT AB")
                    bad += 1
            unknown = [i["rel"] for i in imgs if i["rel"] not in {e["rel"] for e in man.values()}]
            for u in unknown:
                rep.append(f"• {u}: nicht vom Programm verwaltet (nicht geprüft)")
            rep.append("")
            rep.append("Ergebnis: " + ("alles in Ordnung" if not bad else f"{bad} Problem(e)"))
            store.log("stickpruefung", ergebnis="ok" if not bad else f"{bad} Probleme")
            return "\n".join(rep)
        self.run_task(task, lambda t: TextDialog(self, "Stick-Überprüfung", t).exec())

    # ---------- Verlauf / Einstellungen ----------
    def show_history(self):
        rows = list(reversed(store.read_history()))
        dlg = QDialog(self)
        dlg.setWindowTitle("Update-Verlauf")
        dlg.resize(1000, 550)
        v = QVBoxLayout(dlg)
        t = QTableWidget(len(rows), 4)
        t.setHorizontalHeaderLabels(["Zeit", "Ereignis", "Ergebnis", "Details"])
        t.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        names = {"pruefung": "Prüfung", "download": "Download", "integritaet": "Integritätsprüfung",
                 "uebertragung": "Übertragung auf Stick", "fehler": "Fehler", "menue": "Ventoy-Menü",
                 "ventoy_install": "Ventoy-Installation", "ventoy_update": "Ventoy-Update",
                 "stickpruefung": "Stick-Überprüfung"}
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
        self.log(f"ISO-Auswahl gespeichert: {len(self.catalog)} Einträge.")
        if new:
            self.log("Neu: " + ", ".join(new) + ". Prüfe Quellen …")
            self.do_check()

    def show_settings(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Einstellungen")
        v = QVBoxLayout(dlg)
        weekly = QCheckBox("Einmal pro Woche automatisch auf Updates prüfen (mit KDE-Benachrichtigung)")
        weekly.setChecked(self.cfg.get("weekly_check", False))
        auto = QCheckBox("Neue Versionen dabei automatisch in den Zwischenspeicher laden "
                         "(nie ohne Zustimmung auf den Stick)")
        auto.setChecked(self.cfg.get("auto_download", False))
        keep = QCheckBox("Alte ISO-Version nach erfolgreichem Update auf dem Stick behalten")
        keep.setChecked(self.cfg.get("keep_old_versions", False))
        for c in (weekly, auto, keep):
            v.addWidget(c)
        v.addWidget(QLabel(f"Zwischenspeicher: {store.DOWNLOAD_DIR}"))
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
            QMessageBox.warning(self, "Zeitplan", "Wöchentliche Prüfung konnte nicht umgestellt werden:\n" + err)


class SelectionDialog(QDialog):
    """Welche Images verwaltet werden: Einträge aus der Software-Liste, eigene Dateien, Ablageordner."""

    def __init__(self, main):
        super().__init__(main)
        self.setWindowTitle("ISO-Auswahl verwalten")
        self.resize(900, 640)
        self.setAcceptDrops(True)
        cfg = store.load_config()
        self.cfg = cfg
        sel = cfg.get("selected_projects")
        self.selected = list(sel) if sel is not None else [p["id"] for p in sources.load_catalog()]
        self.own = [dict(o) for o in cfg.get("own_images", [])]
        self.drop = str(sources.drop_folder(cfg))
        v = QVBoxLayout(self)

        g1 = QGroupBox("Aus der Software-Liste hinzufügen")
        l1 = QVBoxLayout(g1)
        r1 = QHBoxLayout()
        self.combo = QComboBox()
        self.combo.setMinimumWidth(420)
        add = QPushButton("Hinzufügen")
        add.clicked.connect(self.add_from_list)
        r1.addWidget(self.combo, 1)
        r1.addWidget(add)
        l1.addLayout(r1)
        r2 = QHBoxLayout()
        for text, fn in (("Neuen Eintrag in die Liste …", self.new_entry),
                         ("Liste als Datei bearbeiten …", self.edit_list_file),
                         ("Liste neu laden", self.reload)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            r2.addWidget(b)
        r2.addStretch(1)
        l1.addLayout(r2)
        v.addWidget(g1)

        g2 = QGroupBox("Verwendete Images (ISO-Dateien können hierher gezogen werden)")
        l2 = QVBoxLayout(g2)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        l2.addWidget(self.list)
        r3 = QHBoxLayout()
        for text, fn in (("Eigene Datei hinzufügen …", self.add_files), ("Entfernen", self.remove)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            r3.addWidget(b)
        r3.addStretch(1)
        l2.addLayout(r3)
        l2.addWidget(QLabel("Entfernen ändert nichts auf dem Stick. Das Programm verwaltet den Eintrag "
                            "nur nicht mehr."))
        v.addWidget(g2, 1)

        g3 = QGroupBox("Ablageordner")
        l3 = QVBoxLayout(g3)
        r4 = QHBoxLayout()
        self.drop_lbl = QLabel()
        self.drop_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        r4.addWidget(self.drop_lbl, 1)
        for text, fn in (("Ordner öffnen", self.open_drop), ("Ändern …", self.change_drop)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            r4.addWidget(b)
        l3.addLayout(r4)
        hint = QLabel("Jede ISO-Datei in diesem Ordner wird automatisch verwendet und landet auf dem Stick "
                      f"in /ISO/{sources.OWN_FOLDER}. Liegt sie in einem Unterordner (z.B. Linux oder Rettung), "
                      "kommt sie in den gleichnamigen Ordner auf dem Stick.")
        hint.setWordWrap(True)
        l3.addWidget(hint)
        v.addWidget(g3)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.save)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.reload()

    # Anzeige
    def reload(self):
        self.catalog = sources.load_catalog()
        if sources.USER_CATALOG_ERROR:
            QMessageBox.warning(self, "Software-Liste", sources.USER_CATALOG_ERROR)
        ids = {p["id"] for p in self.catalog}
        self.selected = [i for i in self.selected if i in ids]
        self.fill()

    def fill(self):
        self.combo.clear()
        for p in self.catalog:
            if p["id"] not in self.selected:
                mark = "  (eigener Eintrag)" if p.get("user_entry") else ""
                self.combo.addItem(f"{p['name']}  →  /ISO/{p['folder']}{mark}", p["id"])
        if not self.combo.count():
            self.combo.addItem("(alle Einträge der Liste sind bereits ausgewählt)", None)
        self.list.clear()
        for p in self.catalog:
            if p["id"] in self.selected:
                self._item(f"{p['name']}  →  /ISO/{p['folder']}", ("liste", p["id"]),
                           p.get("homepage", ""))
        for o in self.own:
            pr = sources.own_project(o["path"], o.get("name"), o.get("folder"))
            miss = "" if Path(pr["check"]["path"]).is_file() else "  [Datei fehlt]"
            self._item(f"{pr['name']}  →  /ISO/{pr['folder']}   (Datei: {pr['check']['path']}){miss}",
                       ("pfad", o["path"]), pr["check"]["path"])
        tmp_cfg = dict(self.cfg, drop_folder=self.drop)
        for pr in sources.scan_drop_folder(tmp_cfg):
            it = self._item(f"{pr['name']}  →  /ISO/{pr['folder']}   (Ablageordner)", ("ablage", None),
                            "Zum Entfernen die Datei aus dem Ablageordner nehmen.")
            it.setForeground(QColor("#555"))
        self.drop_lbl.setText(self.drop + ("" if Path(self.drop).is_dir() else "  (noch nicht angelegt)"))

    def _item(self, text, data, tip):
        it = QListWidgetItem(text)
        it.setData(Qt.UserRole, data)
        it.setToolTip(tip)
        self.list.addItem(it)
        return it

    # Software-Liste
    def add_from_list(self):
        pid = self.combo.currentData()
        if pid and pid not in self.selected:
            self.selected.append(pid)
            self.fill()

    def new_entry(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Neuer Eintrag in der Software-Liste")
        form = QFormLayout(dlg)
        name = QLineEdit()
        name.setPlaceholderText("z.B. Clonezilla Live")
        folder = QComboBox()
        folder.setEditable(True)
        folder.addItems(stick.FOLDERS + [sources.OWN_FOLDER])
        home = QLineEdit()
        home.setPlaceholderText("https://… (offizielle Download-Seite)")
        pattern = QLineEdit()
        pattern.setPlaceholderText("z.B. clonezilla-live-*-amd64.iso  (* steht für die Version)")
        form.addRow("Name:", name)
        form.addRow("Ordner auf dem Stick:", folder)
        form.addRow("Offizielle Seite:", home)
        form.addRow("Dateiname:", pattern)
        info = QLabel("Der Eintrag zeigt Link und Status. Automatische Versionsprüfung lässt sich später "
                      "in der Datei ergänzen (Anleitung, Abschnitt 7).")
        info.setWordWrap(True)
        form.addRow(info)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec() != QDialog.Accepted:
            return
        if not name.text().strip():
            QMessageBox.warning(self, "Eintrag", "Bitte einen Namen angeben.")
            return
        if home.text().strip() and not home.text().strip().startswith("https://"):
            QMessageBox.warning(self, "Eintrag", "Die Adresse muss mit https:// beginnen.")
            return
        try:
            pid = sources.add_catalog_entry(name.text(), folder.currentText(), home.text(), pattern.text())
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Eintrag", f"Konnte nicht gespeichert werden:\n{e}")
            return
        self.selected.append(pid)
        self.reload()

    def edit_list_file(self):
        path = sources.ensure_user_catalog()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        QMessageBox.information(self, "Software-Liste",
                                f"Die Datei {path} wird im Editor geöffnet.\n\n"
                                "Nach dem Speichern hier auf „Liste neu laden“ klicken.")

    # Eigene Dateien
    def _ask_folder(self, n):
        items = [sources.OWN_FOLDER] + stick.FOLDERS
        folder, ok = QInputDialog.getItem(self, "Zielordner",
                                          f"In welchen Ordner auf dem Stick sollen {n} Datei(en)?",
                                          items, 0, True)
        return sources.clean_folder(folder) if ok else None

    def add_paths(self, paths):
        paths = [str(Path(p).absolute()) for p in paths
                 if Path(p).is_file() and p.lower().endswith(sources.IMAGE_EXT)]
        known = {o["path"] for o in self.own}
        paths = [p for p in paths if p not in known]
        if not paths:
            QMessageBox.information(self, "Eigene Datei", "Keine neue ISO- oder IMG-Datei erkannt.")
            return
        folder = self._ask_folder(len(paths))
        if not folder:
            return
        for p in paths:
            self.own.append({"path": p, "name": Path(p).stem, "folder": folder})
        self.fill()

    def add_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Eigene Images wählen", str(Path.home()),
                                                "Abbilder (*.iso *.img *.wim *.vhd *.vhdx *.efi *.vtoy)")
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
            if kind == "liste":
                self.selected = [i for i in self.selected if i != key]
            elif kind == "pfad":
                self.own = [o for o in self.own if o["path"] != key]
            else:
                blocked += 1
        self.fill()
        if blocked:
            QMessageBox.information(self, "Ablageordner", "Dateien aus dem Ablageordner verschwinden aus der "
                                    "Liste, sobald du sie aus dem Ordner nimmst.")

    # Ablageordner
    def open_drop(self):
        Path(self.drop).mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.drop))
        self.fill()

    def change_drop(self):
        d = QFileDialog.getExistingDirectory(self, "Ablageordner wählen", self.drop)
        if d:
            self.drop = d
            self.fill()

    def save(self):
        order = [p["id"] for p in self.catalog]
        self.cfg = store.load_config()
        self.cfg["selected_projects"] = [i for i in order if i in self.selected]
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
        self.setWindowTitle("Ersteinrichtung des Ventoy-Sticks")
        self.resize(760, 520)
        v = QVBoxLayout(self)
        v.addWidget(QLabel("<b>Achtung:</b> Die Installation von Ventoy <b>löscht den ausgewählten USB-Stick "
                           "vollständig</b>. Interne Festplatten werden nicht angezeigt."))
        self.combo = QComboBox()
        v.addWidget(QLabel("1. USB-Stick auswählen:"))
        hr = QHBoxLayout()
        hr.addWidget(self.combo, 1)
        rb = QPushButton("Neu suchen")
        rb.clicked.connect(self.reload)
        hr.addWidget(rb)
        v.addLayout(hr)
        self.details = QLabel()
        self.details.setWordWrap(True)
        v.addWidget(self.details)
        self.combo.currentIndexChanged.connect(self.show_details)

        v.addWidget(QLabel("2. Vorhandene Daten sichern (empfohlen, falls etwas Wichtiges darauf ist):"))
        self.backup_btn = QPushButton("Daten des Sticks in den persönlichen Ordner sichern")
        self.backup_btn.clicked.connect(self.backup)
        v.addWidget(self.backup_btn)

        v.addWidget(QLabel("3. Bestätigen:"))
        self.chk = QCheckBox("Ich habe Modell, Größe und Seriennummer geprüft. Alle Daten auf diesem Stick "
                             "dürfen gelöscht werden.")
        v.addWidget(self.chk)
        self.word = QLineEdit()
        self.word.setPlaceholderText("Zur Sicherheit LÖSCHEN eintippen")
        v.addWidget(self.word)
        self.go = QPushButton("Ventoy mit Secure-Boot-Unterstützung installieren")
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
            self.combo.addItem(f"{d['path']}  {d['vendor']} {d['model']}  {d['size'] / GB:.1f} GB  "
                               f"Serien-Nr. {d['serial'] or '(keine)'}")
        if not self.disks:
            self.details.setText("Kein USB-Stick gefunden. Bitte anschließen und „Neu suchen“ klicken.")

    def current(self):
        i = self.combo.currentIndex()
        return self.disks[i] if 0 <= i < len(self.disks) else None

    def show_details(self):
        d = self.current()
        if not d:
            return
        warn = ""
        if not 100 * GB <= d["size"] <= 140 * GB:
            warn = ("<br><span style='color:#c62828'><b>Größe passt nicht zu einem 128-GB-Stick. "
                    "Bitte genau prüfen!</b></span>")
        parts = "<br>".join(f"&nbsp;&nbsp;{p['path']}: {p.get('fstype') or '?'} „{p.get('label') or ''}“ "
                            f"{stick.human(p['size'])}" for p in d["partitions"]) or "&nbsp;&nbsp;(keine)"
        self.details.setText(f"Gerät: <b>{d['path']}</b><br>Hersteller/Modell: <b>{d['vendor']} {d['model']}"
                             f"</b><br>Kapazität: <b>{d['size'] / GB:.1f} GB</b><br>Seriennummer: <b>"
                             f"{d['serial'] or 'keine'}</b><br>Partitionen:<br>{parts}"
                             + ("<br><i>Ist bereits ein Ventoy-Stick. Für Updates „Ventoy aktualisieren“ nutzen, "
                                "nicht neu installieren.</i>" if d["is_ventoy"] else "") + warn)

    def log(self, t):
        self.out.appendPlainText(t)

    def backup(self):
        d = self.current()
        if not d:
            return
        dest = Path.home() / f"Ventoy-Sicherung-{time.strftime('%Y%m%d-%H%M')}"
        self.log(f"Sichere nach {dest} …")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            n = updater.backup_disk(d, dest)
            self.log(f"Gesichert: {n} Partition(en) nach {dest}")
        except Exception as e:  # noqa: BLE001
            self.log(f"Sicherung fehlgeschlagen: {e}")
        finally:
            QApplication.restoreOverrideCursor()

    def install(self):
        d = self.current()
        if not d:
            return
        if not d["serial"]:
            QMessageBox.warning(self, "Keine Seriennummer", "Der Stick meldet keine Seriennummer und kann später "
                                "nicht eindeutig erkannt werden. Bitte einen anderen Stick verwenden.")
            return
        if not self.chk.isChecked() or self.word.text().strip() != "LÖSCHEN":
            QMessageBox.information(self, "Bestätigung fehlt", "Bitte Haken setzen und LÖSCHEN eintippen.")
            return
        if QMessageBox.warning(self, "Letzte Rückfrage",
                               f"{d['path']} ({d['vendor']} {d['model']}, {d['size'] / GB:.1f} GB, "
                               f"Serien-Nr. {d['serial']}) wird jetzt vollständig gelöscht.\n\nFortfahren?",
                               QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        serial = d["serial"]
        self.go.setEnabled(False)

        def task(w):
            w.prog("Ventoy-Version ermitteln", 0, None)
            info = sources.check_ventoy_latest()
            w.message.emit(f"Offizielle Ventoy-Version: {info['version']}")
            vdir = updater.prepare_ventoy(info, w.prog, w.is_cancelled)
            w.message.emit("Paket heruntergeladen, Prüfsumme bestätigt.")
            disk = stick.find_stick(serial)
            if not disk:
                raise updater.UpdateError("Stick nicht mehr gefunden.")
            stick.unmount_all(disk)
            w.prog("Ventoy wird installiert (Passwortabfrage)", 0, None)
            updater.run_ventoy2disk(vdir, "install", disk["path"], w.message.emit)
            for _ in range(15):
                time.sleep(1)
                disk = stick.find_stick(serial)
                if disk and disk["is_ventoy"]:
                    break
            if not disk or not disk["is_ventoy"]:
                raise updater.UpdateError("Ventoy-Partitionen nach der Installation nicht erkannt. "
                                          "Stick abziehen, wieder einstecken und „Vorhandenen Stick zuordnen“.")
            root = stick.data_mount(disk)
            stick.ensure_folders(root)
            stick.write_manifest(root, {})
            return disk, stick.ventoy_info(disk)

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
        self.log(f"Fertig: Ventoy {vi.get('version')}, Secure Boot "
                 f"{'aktiv' if vi.get('secure_boot') else 'NICHT erkannt'}. Ordner unter /ISO angelegt.")
        QMessageBox.information(self, "Ersteinrichtung abgeschlossen",
                                "Ventoy ist installiert.\n\nNächster Schritt im Hauptfenster: "
                                "„Auf Updates prüfen“, dann alle Einträge anhaken und "
                                "„Ausgewählte Updates installieren“. Windows 11 über "
                                "Datei → ISO manuell hinzufügen.")
        self.go.setEnabled(True)

    def _fail(self, msg):
        self.go.setEnabled(True)
        self.log("FEHLER: " + msg)
        QMessageBox.warning(self, "Ersteinrichtung", msg)


def main():
    import sys
    app = QApplication(sys.argv)
    app.setApplicationName("Ventoy Update Center")
    app.setDesktopFileName("ventoy-update-center")
    w = MainWindow()
    w.show()
    return app.exec()
