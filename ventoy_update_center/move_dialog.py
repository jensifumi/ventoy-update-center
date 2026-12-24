"""Fenster „Auf anderen Stick umziehen“: Sticks testen, vergleichen, verwerfen und umziehen."""
import time

from PySide6.QtCore import QThread, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from . import genuine, move, stick, store, updater
from .gui import GB, RateMeter, Worker, duration_text, progress_text, size_text
from .i18n import dec, tr

LEVELS = ((("● " + tr("Langsam")), "#d32f2f"), (("● " + tr("Mittel")), "#c77700"), (("● " + tr("Schnell")), "#2e7d32"))


class MoveWorker(Worker):
    def step(self, *a):
        self.progress.emit(a[0], a, None)


class MoveDialog(QDialog):
    COLS = [tr("Stick"), tr("Größe"), tr("Anschluss"), tr("Schreiben"), tr("Lesen"), tr("Bewertung"), tr("Woran liegt es?"), tr("Echtheit"),
            tr("Vergleich beim Schreiben")]

    def __init__(self, main):
        super().__init__(main)
        self.setWindowTitle(tr("Auf anderen Stick umziehen"))
        self.resize(1240, 620)
        self.thread = self.worker = None
        self.disks, self.moved = [], False
        self.sig = None
        v = QVBoxLayout(self)
        info = QLabel(tr("<b>So geht es:</b> Lass den aktuellen Stick stecken und steck den neuen dazu. Teste "
        "ihn. Ist er auch zu langsam, verwirf ihn und steck den nächsten ein. Ist er schnell "
        "genug, zieh um. Der Test löscht nichts. Teste beide Sticks möglichst am selben "
        "Anschluss."))
        info.setWordWrap(True)
        v.addWidget(info)
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._buttons)
        v.addWidget(self.table, 1)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        v.addWidget(self.hint)
        row = QHBoxLayout()
        self.b_test = QPushButton(tr("Geschwindigkeit testen"))
        self.b_real = QPushButton(tr("Echtheit prüfen …"))
        self.b_real.setToolTip(tr("Hat der Stick wirklich so viel Speicher, wie er angibt? Dauert lange."))
        self.b_drop = QPushButton(tr("Verwerfen und auswerfen"))
        self.b_move = QPushButton(tr("Auf diesen Stick umziehen …"))
        self.b_sync = QPushButton(tr("Als Reserve abgleichen …"))
        self.b_sync.setToolTip(tr("Bringt diesen Stick auf den Stand des aktuellen. Der aktuelle bleibt eingestellt."))
        for b, fn in ((self.b_test, self.test), (self.b_real, self.check_real), (self.b_drop, self.drop),
                      (self.b_move, self.move_to), (self.b_sync, lambda: self.move_to(reserve=True))):
            b.clicked.connect(fn)
            b.setAutoDefault(False)
            row.addWidget(b)
        v.addLayout(row)
        rrow = QHBoxLayout()
        self.rej = QLabel()
        self.rej.setWordWrap(True)
        self.b_back = QPushButton(tr("Verworfene zurückholen"))
        self.b_back.setAutoDefault(False)
        self.b_back.clicked.connect(self.bring_back)
        rrow.addWidget(self.rej, 1)
        rrow.addWidget(self.b_back)
        v.addLayout(rrow)
        self.status = QLabel(tr("Bereit."))
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        prow = QHBoxLayout()
        self.bar = QProgressBar()
        self.b_cancel = QPushButton(tr("Abbrechen"))
        self.b_cancel.clicked.connect(self.cancel)
        self.b_close = QPushButton(tr("Schließen"))
        self.b_close.clicked.connect(self.reject)
        for b in (self.b_cancel, self.b_close):
            b.setAutoDefault(False)
        prow.addWidget(self.bar, 1)
        prow.addWidget(self.b_cancel)
        prow.addWidget(self.b_close)
        v.addLayout(prow)
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        self.out.setMaximumHeight(100)
        v.addWidget(self.out)
        self.reload(True)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(3000)

    # ---------- Anzeige ----------
    def log(self, t):
        self.out.appendPlainText(time.strftime("%H:%M:%S  ") + t)

    def busy(self):
        return self.worker is not None

    def _tick(self):
        if not self.busy() and self.isActiveWindow():
            self.reload()

    def reload(self, force=False):
        try:
            disks = stick.usb_disks()
        except (stick.StickError, OSError, ValueError) as e:
            self.hint.setText(str(e))
            return
        cfg = store.load_config()
        self.current_serial = cfg.get("stick_serial")
        rej, state = move.rejected(), store.load_state()
        speed, real, reserve = state.get("speed") or {}, state.get("genuine") or {}, cfg.get("reserve_sticks") or {}
        disks = [d for d in disks if d["serial"] not in rej or d["serial"] == self.current_serial]
        disks.sort(key=lambda d: d["serial"] != self.current_serial)
        ports = [stick.port_speed(d) for d in disks]
        sig = repr([(d["path"], d["serial"], d["is_ventoy"], p) for d, p in zip(disks, ports)]) + repr((rej, speed, real, reserve))
        if sig == self.sig and not force:
            return
        self.sig = sig
        old = self.selected()
        keep = old["serial"] if old else None
        known = {d["path"] + d["serial"] for d in self.disks}
        self.disks = disks
        ref = speed.get(self.current_serial)
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.setRowCount(len(disks))
        for r, (d, port) in enumerate(zip(disks, ports)):
            s, cur = speed.get(d["serial"]) if d["serial"] else None, d["serial"] == self.current_serial
            level = min(updater.rate_speed("write", s["write"]), updater.rate_speed("read", s["read"])) if s else None
            name = f"{d['vendor']} {d['model']}".strip() or tr("USB-Stick")
            cmp_ = tr("aktueller Stick") if cur else "-"
            if s and ref and not cur:
                q = s["write"] / max(ref["write"], 0.1)
                cmp_ = (tr("{0}-mal so schnell", dec(f"{q:.1f}")) if q >= 1.15 else
                        tr("etwa gleich schnell") if q >= 0.87 else tr("langsamer als der aktuelle"))
                if s.get("port") != ref.get("port") and "ok" not in (updater.diagnose(s)[0], updater.diagnose(ref)[0]):
                    cmp_ += tr(", aber anderer Anschluss")
            if d["serial"] in reserve and not cur:
                cmp_ = tr("Reserve, Stand {0}", reserve[d['serial']]) + ("" if cmp_ == "-" else f"; {cmp_}")
            g = real.get(d["serial"])
            vals = [name + ((" " + tr("(aktuell)")) if cur else "") + tr(", Serien-Nr. {0}", d['serial'] or tr('keine')),
                    size_text(d["size"]), "-" if not port else "USB 3" if port >= 5000 else tr("nur USB 2.0"),
                    f"{s['write']:.0f} MB/s" if s else "-", f"{s['read']:.0f} MB/s" if s else "-",
                    LEVELS[level][0] if s else tr("nicht getestet"),
                    updater.diagnose(s)[1] if s else "-",
                    tr("nicht geprüft") if not g else tr("echt") if g["ok"] else tr("NICHT ECHT, etwa {0}", size_text(g['real'])), cmp_]
            for c, t in enumerate(vals):
                it = QTableWidgetItem(t)
                if c == 5 and s:
                    it.setForeground(QColor(LEVELS[level][1]))
                if c == 6 and s:
                    it.setToolTip(updater.diagnose(s)[2])
                if c == 7 and g and not g["ok"]:
                    it.setForeground(QColor("#d32f2f"))
                self.table.setItem(r, c, it)
        others = [r for r, d in enumerate(disks) if d["serial"] != self.current_serial]
        # Neu eingesteckter Stick wird markiert, sonst bleibt die Auswahl
        fresh = [r for r in others if disks[r]["path"] + disks[r]["serial"] not in known]
        pick = fresh[0] if fresh else next((r for r, d in enumerate(disks) if keep and d["serial"] == keep),
                                           others[0] if others else None)
        self.table.clearSelection()
        if pick is not None:
            self.table.selectRow(pick)
        self.table.blockSignals(False)
        self.rej.setText("" if not rej else (tr("<b>Verworfen:</b>") + " ") + "; ".join(
            f"{e['name']} ({size_text(e.get('size'))}"
            + (tr(", Schreiben {0} MB/s, Lesen {1} MB/s)", f"{e['write']:.0f}", f"{e['read']:.0f}") if e.get("write") else tr(", nicht getestet)"))
            for e in rej.values()))
        self.b_back.setVisible(bool(rej))
        self._buttons()

    def selected(self):
        r = self.table.currentRow()
        return self.disks[r] if self.table.selectedItems() and 0 <= r < len(self.disks) else None

    def _source(self):
        return next((d for d in self.disks if self.current_serial and d["serial"] == self.current_serial), None)

    def _problem(self, d):
        """Warum dieser Stick nicht benutzt werden kann (oder None)."""
        if not d["serial"]:
            return tr("Dieser Stick meldet keine Seriennummer. Das Programm kann ihn nicht sicher wiedererkennen.")
        if sum(x["serial"] == d["serial"] for x in stick.usb_disks()) != 1:
            return (tr("Zwei angeschlossene Sticks haben dieselbe Seriennummer. Das ist zu unsicher, weil sie "
        "verwechselt werden könnten. Bitte einen anderen Stick nehmen."))
        return None

    def _buttons(self):
        d, src = self.selected(), self._source()
        b, new = self.busy(), bool(d) and d["serial"] != self.current_serial
        self.b_test.setEnabled(bool(d) and bool(d["serial"]) and not b)
        self.b_drop.setEnabled(new and bool(d["serial"]) and not b)
        for x in (self.b_move, self.b_sync):
            x.setEnabled(new and bool(d["serial"]) and bool(src) and not b)
        self.b_real.setEnabled(new and bool(d["serial"]) and not b)
        self.b_back.setEnabled(not b)
        self.b_close.setEnabled(not b)
        self.b_cancel.setEnabled(b)
        self.table.setEnabled(not b)
        if not src:
            t = tr("Der aktuelle Stick ist nicht angeschlossen. Zum Testen reicht der neue, zum Umziehen "
        "müssen beide stecken.")
        elif len(self.disks) < 2:
            t = tr("Steck jetzt den neuen Stick ein. Er erscheint hier nach wenigen Sekunden.")
        elif d and not d["serial"]:
            t = tr("Dieser Stick meldet keine Seriennummer und kann deshalb nicht verwendet werden.")
        else:
            s = (store.load_state().get("speed") or {}).get(d["serial"]) if d else None
            cause, short, why = updater.diagnose(s) if s else ("ok", "", "")
            t = "" if cause == "ok" else why if cause == "unklar" else tr("Liegt {0}: {1}", short, why)
        self.hint.setText(f"<span style='color:#c77700'>{t}</span>" if t else "")

    # ---------- Aufgaben ----------
    def _run(self, fn, done):
        self.thread, self.worker, self.meter = QThread(), MoveWorker(fn), RateMeter()
        self._done = done
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self._progress)
        self.worker.message.connect(self.log)
        self.worker.done.connect(self._finished)
        self.worker.failed.connect(self._failed)
        self._buttons()
        self.bar.setRange(0, 0)
        self.thread.start()

    def _stop(self):
        self.thread.quit()
        self.thread.wait(5000)
        self.worker = None
        self.bar.setRange(0, 1)
        self.bar.setValue(0)
        self.status.setText(tr("Bereit."))
        self.reload(True)

    def _finished(self, res):
        self._stop()
        self._done(res)

    def _failed(self, msg):
        self._stop()
        self.log(msg)
        QMessageBox.warning(self, tr("Nicht abgeschlossen"), msg)

    def cancel(self):
        if self.worker:
            self.worker.cancelled = True
            self.status.setText(tr("Wird abgebrochen …"))

    def reject(self):
        if not self.busy():
            self.timer.stop()
            super().reject()

    def closeEvent(self, e):
        if self.busy():
            e.ignore()
        else:
            super().closeEvent(e)

    def _progress(self, step, done, total):
        if isinstance(done, tuple):   # Umzug: Gesamtfortschritt über alle Dateien
            _s, name, n, count, d, size, rest = done
            rate = self.meter.update(f"{step} {n}", d)
            if rate:
                self.rates[step] = rate
            text = tr("Datei {0} von {1}, {2}: {3} {4}", n, count, name, tr(step), progress_text(d, size, rate) if size else '')
            cp, rd = self.rates.get("Kopieren"), self.rates.get("Kontrolle")
            if cp and rd:
                sec = rest / cp + rest / rd + ((size - d) / cp + size / rd if step == "Kopieren" else (size - d) / rd)
                text += ("   |   " + tr("Insgesamt noch {0}", duration_text(sec)))
            self.status.setText(text)
            half = size + d if step == "Kontrolle" else d
            all_ = max(self.move_bytes, 1)
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(((all_ - rest - size) * 2 + half) * 500 / all_))
        elif total:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(done * 1000 / total))
            self.status.setText(f"{step}: {progress_text(done, total, self.meter.update(step, done))}")
        else:
            self.bar.setRange(0, 0)
            self.status.setText(step)

    # ---------- Testen ----------
    def test(self):
        d = self.selected()
        if not d:
            return
        why = self._problem(d)
        if why:
            QMessageBox.warning(self, tr("Stick nicht verwendbar"), why)
            return
        try:
            root = move.test_mount(d)
        except stick.StickError as e:
            QMessageBox.warning(self, tr("Stick nicht lesbar"), str(e))
            return
        if not root:
            if QMessageBox.question(
                    self, tr("Stick ist nicht formatiert"), tr("Auf diesem Stick ist kein lesbares Dateisystem, deshalb kann er so nicht getestet "
        "werden.\n\nSoll er jetzt mit Ventoy eingerichtet und danach getestet werden? Dabei wird "
        "alles auf ihm gelöscht.")) == QMessageBox.Yes and self._confirm_erase(d):
                self._install(d, lambda _r: self._test_serial(d["serial"]))
            return
        self._run_test(d, root)

    def _test_serial(self, serial):
        d = stick.find_stick(serial)
        root = move.test_mount(d) if d else None
        if root:
            self._run_test(d, root)

    def _run_test(self, d, root):
        self.log(tr("Teste {0} {1} …", d['vendor'], d['model']))
        self._run(lambda w: updater.speed_test(root, w.prog, w.is_cancelled, d["serial"]), self._tested)

    def _tested(self, res):
        lv = min(updater.rate_speed("write", res[0]), updater.rate_speed("read", res[1]))
        self.log(tr("Ergebnis: {0}. Schreiben {1} MB/s, Lesen {2} MB/s.", LEVELS[lv][0][2:], f'{res[0]:.0f}', f'{res[1]:.0f}'))

    # ---------- Echtheit ----------
    def check_real(self):
        d = self.selected()
        if not d or d["serial"] == self.current_serial:
            return
        why = self._problem(d)
        if why:
            QMessageBox.warning(self, tr("Stick nicht verwendbar"), why)
            return
        try:
            root = move.test_mount(d)
            if not root:
                raise stick.StickError(tr("Auf dem Stick ist kein lesbares Dateisystem. Teste zuerst die Geschwindigkeit, dabei "
        "kann er eingerichtet werden."))
            free = stick.free_space(root)
        except (stick.StickError, OSError) as e:
            QMessageBox.warning(self, tr("Nicht möglich"), str(e))
            return
        s = (store.load_state().get("speed") or {}).get(d["serial"])
        dur = duration_text(free / 1e6 / max(s["write"], 0.1) + free / 1e6 / max(s["read"], 0.1)) if s else \
            tr("unbekannt, vorher die Geschwindigkeit testen")
        if QMessageBox.warning(
                self, tr("Echtheit prüfen?"), tr("{0} {1}, {2}\n\nDer freie Platz ({3}) wird komplett beschrieben, zurückgelesen und wieder "
        "geleert.\nDauer: {4}\n\nWICHTIG: Ist der Stick gefälscht, können dabei Dateien "
        "kaputtgehen, die schon darauf liegen. Sichere sie vorher.\n\nPrüfung starten?", d['vendor'], d['model'], size_text(d['size']), size_text(free), dur),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.log(tr("Echtheitstest läuft …"))
        self._run(lambda w: genuine.capacity_test(root, d["serial"], w.prog, w.is_cancelled), self._real_done)

    def _real_done(self, r):
        if r["ok"]:
            self.log(tr("Echtheitstest bestanden, {0} geprüft.", size_text(r['tested'])))
            QMessageBox.information(self, tr("Echtheit"), tr("Alles in Ordnung. {0} wurden geschrieben und fehlerfrei zurückgelesen.", size_text(r['tested'])))
        else:
            self.log(tr("Echtheitstest NICHT bestanden."))
            QMessageBox.warning(self, tr("Stick gefälscht oder defekt"), tr(
                "{0}.\n\nVerlässlich nutzbar sind höchstens etwa {1}. Benutze diesen Stick nicht, gib ihn zurück. "
                "Dateien darauf können beschädigt sein.", r["reason"], size_text(r["real"])))

    # ---------- Verwerfen ----------
    def drop(self):
        d = self.selected()
        if not d or d["serial"] == self.current_serial:
            return
        s = (store.load_state().get("speed") or {}).get(d["serial"])
        g = (store.load_state().get("genuine") or {}).get(d["serial"])
        if s and updater.diagnose(s)[0] == "anschluss" and not (g and not g["ok"]) and QMessageBox.question(
                self, tr("Lag am Anschluss"), updater.diagnose(s)[2] + ("\n\n" + tr("Den Stick trotzdem verwerfen?")),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        move.reject(d)
        name = f"{d['vendor']} {d['model']}".strip()
        try:
            stick.eject(d)
            self.log(tr("{0} verworfen. Du kannst ihn abziehen und den nächsten einstecken.", name))
        except stick.StickError as e:
            self.log(tr("{0} verworfen, aber nicht ausgeworfen. Bitte über die Dateiverwaltung auswerfen. ({1})", name, e))
        self.reload(True)

    def bring_back(self):
        move.restore_rejected()
        self.reload(True)

    # ---------- Umziehen ----------
    def _confirm_erase(self, d):
        text, ok = QInputDialog.getText(
            self, tr("Neuen Stick löschen"), tr("Dieser Stick wird VOLLSTÄNDIG GELÖSCHT und mit Ventoy eingerichtet:\n\n{0} {1}, {2} "
        "GB\nGerät: {3}\nSerien-Nr.: {4}\n\nZum Bestätigen LÖSCHEN eintippen:", d['vendor'], d['model'], f"{d['size'] / GB:.1f}", d['path'], d['serial']))
        if ok and text.strip() != tr("LÖSCHEN"):
            QMessageBox.information(self, tr("Nicht bestätigt"), tr("Es wurde nichts gelöscht."))
        return ok and text.strip() == tr("LÖSCHEN")

    def _install(self, d, then):
        if d["serial"] == self.current_serial:   # darf nie passieren
            return
        self.log(tr("Richte Ventoy auf dem neuen Stick ein …"))
        self._run(lambda w: updater.fresh_ventoy(d["serial"], w.prog, w.message.emit, w.is_cancelled, d["path"]), then)

    def move_to(self, _=False, reserve=False):
        d, src = self.selected(), self._source()
        if not d or not src or d["serial"] == src["serial"]:
            return
        why = self._problem(d) or self._problem(src)
        if why:
            QMessageBox.warning(self, tr("Umzug nicht möglich"), why)
            return
        try:
            sroot = stick.data_mount(src)
            droot = stick.data_mount(d) if d["is_ventoy"] else None
            pl = move.plan(sroot, droot, reserve)
            move.check_fit(pl, d, droot)
        except (stick.StickError, updater.UpdateError, OSError) as e:
            QMessageBox.warning(self, tr("Umzug nicht möglich"), str(e))
            return
        state = store.load_state()
        g = (state.get("genuine") or {}).get(d["serial"])
        if g and not g["ok"]:
            QMessageBox.warning(self, tr("Stick nicht verwendbar"), tr("Dieser Stick hat den Echtheitstest nicht bestanden. Dateien würden darauf kaputtgehen."))
            return
        speed = state.get("speed") or {}
        new, old = speed.get(d["serial"]), speed.get(src["serial"])
        txt = (tr("Von: {0} {1}, Serien-Nr. {2}\nNach: {3} {4}, Serien-Nr. {5}\n\nZu kopieren: {6} Datei(en), "
        "{7}", src['vendor'], src['model'], src['serial'], d['vendor'], d['model'], d['serial'], len(pl['todo']), size_text(pl['bytes'])))
        self.rates = {}
        if new:
            self.rates["Kontrolle"] = new["read"] * 1e6
        if new and old:
            cp = min(new["write"], old["read"]) * 1e6
            txt += ("\n" + tr("Dauer: {0}", duration_text(pl['bytes'] / cp + pl['bytes'] / self.rates['Kontrolle'])))
        if pl["same"]:
            txt += ("\n" + tr("Schon vorhanden: {0} Datei(en)", len(pl['same'])))
        if pl["replace"]:
            txt += (("\n\n" + tr("Auf dem neuen Stick werden {0} gleichnamige Datei(en) ERSETZT:", len(pl['replace'])) + "\n• ")
                    + "\n• ".join(pl["replace"][:10]) + ("\n• …" if len(pl["replace"]) > 10 else ""))
        if pl["drop"]:
            txt += (("\n\n" + tr("Von der Reserve GELÖSCHT werden {0} veraltete Datei(en):", len(pl['drop'])) + "\n• ")
                    + "\n• ".join(pl["drop"][:10]) + ("\n• …" if len(pl["drop"]) > 10 else ""))
        if reserve:
            pass
        elif not new:
            txt += ("\n\n" + tr("Hinweis: Der neue Stick ist noch nicht getestet."))
        elif old and new["write"] < old["write"] * 1.15:
            txt += ("\n\n" + tr("Hinweis: Der neue Stick schreibt nicht schneller als der aktuelle."))
        txt += (("\n\n" + tr("Der aktuelle Stick wird nur gelesen und bleibt unverändert."))
                + ("" if droot else ("\n" + tr("Der neue Stick muss zuerst mit Ventoy eingerichtet werden. Dabei wird alles auf ihm "
        "gelöscht."))) + (("\n\n" + tr("Abgleich starten?")) if reserve
                                                                          else ("\n\n" + tr("Umzug starten?"))))
        if QMessageBox.question(self, tr("Reserve abgleichen?") if reserve else tr("Auf neuen Stick umziehen?"), txt) != QMessageBox.Yes:
            return
        if droot:
            self._copy(d["serial"], reserve)
        elif self._confirm_erase(d):
            self._install(d, lambda _r: self._copy(d["serial"], reserve))

    def _copy(self, serial, reserve=False):
        src_serial = self.current_serial

        def task(w):
            s, d = stick.find_stick(src_serial), stick.find_stick(serial)
            if not s or not d:
                raise updater.UpdateError(tr("Einer der beiden Sticks ist nicht mehr angeschlossen."))
            sroot, droot = stick.data_mount(s), stick.data_mount(d)
            if sroot == droot:
                raise updater.UpdateError(tr("Beide Sticks zeigen auf denselben Ordner. Umzug abgebrochen."))
            pl = move.plan(sroot, droot, reserve)
            move.check_fit(pl, d, droot)
            self.move_bytes = pl["bytes"]
            return d, move.copy_all(sroot, droot, pl, w.step, w.is_cancelled), stick.ventoy_info(d)
        self.move_bytes = 0
        self.log(tr("Abgleich läuft …") if reserve else tr("Umzug läuft …"))
        self._run(task, self._synced if reserve else self._copied)

    def _synced(self, res):
        d, r, _vi = res
        move.mark_reserve(d)
        self.log(tr("Reserve abgeglichen."))
        self.reload(True)
        msg = tr("Kopiert und geprüft: {0} Datei(en), unverändert: {1}.", r['ok'], r['same'])
        if r["bad"]:
            QMessageBox.warning(self, tr("Reserve nicht vollständig"), msg + ("\n\n" + tr("Auf dem aktuellen Stick nicht in Ordnung:") + "\n• ") + "\n• ".join(r["bad"][:15]))
        else:
            QMessageBox.information(self, tr("Reserve abgeglichen"), msg + ("\n\n" + tr("Der aktuelle Stick bleibt eingestellt.")))

    def _copied(self, res):
        d, r, vi = res
        if r["bad"]:
            q = QMessageBox.question(
                self, tr("Nicht alles konnte kopiert werden"), (tr("Kopiert und geprüft: {0} Datei(en).\n\nDiese Dateien waren auf dem alten Stick nicht in "
        "Ordnung:", r['ok']) + "\n• ") + "\n• ".join(r["bad"][:15])
                + ("\n\n" + tr("Programme aus der Liste kannst du danach neu herunterladen und installieren.\n\nTrotzdem "
        "ab jetzt den neuen Stick verwenden?")))
            if q != QMessageBox.Yes:
                self.log(tr("Der alte Stick bleibt eingestellt."))
                return
        move.assign(d)
        self.moved = True
        self.log(tr("Umzug abgeschlossen."))
        self.reload(True)
        QMessageBox.information(
            self, tr("Umzug abgeschlossen"), tr("Kopiert und geprüft: {0} Datei(en)", r['ok'])
            + (tr(", schon vorhanden: {0}", r['same']) if r["same"] else "") + ".\n\n" + tr(
                "Das Programm verwendet ab jetzt den neuen Stick. Der alte ist unverändert. Behalte ihn als Reserve, "
                "bis du einmal vom neuen gestartet hast.")
            + ("" if vi.get("secure_boot") else ("\n\n" + tr("Secure Boot wurde auf dem neuen Stick nicht erkannt. Klick im Hauptfenster auf „Ventoy "
        "aktualisieren“."))))
