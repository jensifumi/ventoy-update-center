"""Echtheitstest: Hat der Stick wirklich so viel Speicher, wie er angibt?
Füllt den freien Platz mit berechenbaren Zufallsdaten, liest alles zurück und löscht es wieder."""
import errno
import os
import random
import shutil
import time
from pathlib import Path

from . import stick, store
from .updater import MB, Cancelled, UpdateError, drop_cache
from .i18n import tr

FOLDER = ".echtheitstest"
BLOCK = 4 * 1024 * 1024
FILE_BLOCKS = 250          # rund 1 GB je Datei, geht auch auf FAT32
SAMPLE = 64 * 1024
RESERVE = 16 * MB
MIN_FREE = 500 * MB


def _data(nonce, n):
    return random.Random((nonce << 40) | n).randbytes(BLOCK)


def cleanup(root):
    shutil.rmtree(Path(root) / FOLDER, ignore_errors=True)


def _samples_ok(files, nonce):
    """Stichproben aus früheren Dateien: Gefälschte Sticks überschreiben sie beim Weiterschreiben."""
    pick = files if len(files) <= 40 else files[:: len(files) // 40 + 1] + files[-1:]
    for path, first, count in pick:
        drop_cache(path)
        with open(path, "rb", buffering=0) as f:
            for i in {0, count // 2, count - 1}:
                f.seek(i * BLOCK)
                if f.read(SAMPLE) != _data(nonce, first + i)[:SAMPLE]:
                    return False
    return True


def capacity_test(root, serial, progress=None, cancel=None):
    """Ergebnis: {ok, tested, real, time}. real: geschätzter echter Speicher in Bytes, wenn nicht ok."""
    root = Path(root)
    cleanup(root)
    total, free = stick.usage(root)
    if free < MIN_FREE:
        raise UpdateError(tr("Zu wenig freier Platz für den Echtheitstest (mindestens 500 MB nötig)."))
    used, nonce = total - free, int.from_bytes(os.urandom(8), "big")
    blocks = (free - RESERVE) // BLOCK
    folder, files, n, real, reason = root / FOLDER, [], 0, None, ""
    try:
        try:
            folder.mkdir()
            while n < blocks and real is None:
                path, first, count = folder / f"{len(files):05d}.tmp", n, 0
                try:
                    with open(path, "wb", buffering=0) as f:
                        while count < FILE_BLOCKS and n < blocks:
                            if cancel and cancel():
                                raise Cancelled()
                            f.write(_data(nonce, n))
                            n, count = n + 1, count + 1
                            if count % 8 == 0:
                                os.fdatasync(f.fileno())
                                if progress:
                                    progress(tr("Echtheitstest, Schreiben"), n * BLOCK, blocks * BLOCK)
                        os.fsync(f.fileno())
                except OSError as e:
                    if e.errno != errno.ENOSPC:
                        raise
                    blocks = n = first + count   # Dateisystem braucht selbst etwas mehr Platz
                if count:
                    files.append((path, first, count))
                    if not _samples_ok(files, nonce):
                        real, reason = used + n * BLOCK, tr("Daten gehen beim Beschreiben verloren")
            if real is None:
                good = done = 0
                for path, first, count in files:
                    drop_cache(path)
                    with open(path, "rb", buffering=0) as f:
                        for i in range(count):
                            if cancel and cancel():
                                raise Cancelled()
                            good += f.read(BLOCK) == _data(nonce, first + i)
                            done += 1
                            if progress:
                                progress(tr("Echtheitstest, Lesen"), done * BLOCK, n * BLOCK)
                if good != done:
                    real, reason = used + good * BLOCK, tr("Zurückgelesene Daten stimmen nicht")
        except OSError as e:
            if e.errno in (errno.EROFS, errno.EACCES, errno.EPERM):
                raise UpdateError(tr("Auf diesen Stick kann nicht geschrieben werden: {0}", e.strerror)) from e
            real, reason = used + n * BLOCK, tr("Der Stick meldet einen Fehler: {0}", e.strerror or e)
    finally:
        cleanup(root)
    res = {"ok": real is None, "tested": n * BLOCK, "real": real, "reason": reason,
           "time": time.strftime("%Y-%m-%d %H:%M")}
    state = store.load_state()
    state.setdefault("genuine", {})[serial] = res
    store.save_state(state)
    store.log("echtheit", ergebnis="ok" if res["ok"] else "FEHLER", geprueft_gb=round(n * BLOCK / 1e9, 1), grund=reason)
    return res
