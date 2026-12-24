"""Umzug auf einen anderen USB-Stick: alles kopieren, jede Datei auf dem neuen Stick kontrollieren.
Der alte Stick wird dabei nur gelesen."""
import errno
import hashlib
import json
import os
import re
import time
from pathlib import Path

from . import stick, store, updater
from .updater import CHUNK, MB, SYNC_STEP, Cancelled, UpdateError
from .i18n import tr

SKIP_TOP = re.compile(r"^(System Volume Information|\$RECYCLE\.BIN|lost\+found|\.Trash.*|\.geschwindigkeitstest\.tmp|\.echtheitstest)$", re.I)
RESERVE = 50 * MB
FAT_LIMIT = 4 * 1024 ** 3 - 1


def test_mount(disk):
    """Einhängepunkt zum Testen: bei Ventoy die ISO-Partition, sonst die größte lesbare Partition."""
    parts = disk["partitions"][:1] if disk["is_ventoy"] else sorted(
        (p for p in disk["partitions"] if p.get("fstype")), key=lambda p: -p["size"])
    for p in parts:
        try:
            return Path(stick.mount(p["path"]))
        except stick.StickError:
            if disk["is_ventoy"]:
                raise
    return None


def list_files(root):
    """Alle Dateien, die mit umziehen: [(relativer Pfad, Größe, Änderungszeit)] und alle Ordner."""
    root = Path(root)
    files, dirs = [], []

    def fail(e):
        raise UpdateError(tr("Der bisherige Stick ist nicht vollständig lesbar: {0}", e))
    for dp, dn, fn in os.walk(root, onerror=fail):
        top = Path(dp) == root
        dn[:] = sorted(d for d in dn if not (top and SKIP_TOP.match(d)) and not (Path(dp) / d).is_symlink())
        dirs += [str((Path(dp) / d).relative_to(root)) for d in dn]
        for n in sorted(fn):
            f = Path(dp) / n
            if (top and SKIP_TOP.match(n)) or f.is_symlink() or n.endswith(".part") or not f.is_file():
                continue
            st = f.stat()
            files.append((str(f.relative_to(root)), st.st_size, st.st_mtime))
    return files, dirs


def plan(src, dst=None, mirror=False):
    """Was ist zu tun? dst=None: neuer Stick wird erst noch eingerichtet.
    mirror: Reserve abgleichen, dabei vom Programm verwaltete Dateien entfernen, die es auf dem ersten nicht mehr gibt."""
    files, dirs = list_files(src)
    files = [f for f in files if f[0] != stick.MANIFEST]   # wird am Ende passend neu geschrieben
    todo, same, replace, freed = [], [], [], 0
    for rel, size, mtime in files:
        t = Path(dst) / rel if dst else None
        if t and t.is_file():
            st = t.stat()
            # Speicher von Live-Systemen ändert sich beim Benutzen, ohne dass sich das Datum ändert
            if st.st_size == size and not rel.startswith("persistence/") and abs(st.st_mtime - mtime) <= 2:
                same.append(rel)   # aus einem abgebrochenen Umzug, dort schon kontrolliert
                continue
            replace.append(rel)
            freed += st.st_size
        todo.append((rel, size, mtime))
    todo.sort(key=lambda x: x[1])
    drop, have = [], {f[0] for f in files}
    if dst and mirror:
        for e in stick.read_manifest(dst).values():
            rel = str(e.get("rel", "")).lstrip("/")
            f = Path(dst) / rel
            if rel.startswith("ISO/") and ".." not in Path(rel).parts and rel not in have and f.is_file():
                drop.append(rel)
                freed += f.stat().st_size
    need = sum(s for _, s, _ in todo)
    # Ersetzt wird erst nach der Kontrolle, deshalb muss die größte Datei zusätzlich Platz haben
    largest = max((s for r, s, _ in todo if r in set(replace)), default=0)
    return {"todo": todo, "same": same, "replace": replace, "dirs": dirs, "bytes": need, "drop": drop,
            "space": max(need - freed + largest, 0) + RESERVE}


def check_fit(pl, disk, dst=None):
    """Vor dem Löschen oder Kopieren prüfen, ob alles passt."""
    free = stick.free_space(dst) if dst else int(disk["size"] * 0.985) - 100 * MB
    if free < pl["space"]:
        raise UpdateError(tr("Der neue Stick ist zu klein: benötigt {0} GB, verfügbar {1} GB. Nichts wurde verändert.", f"{pl['space'] / 1000000000.0:.1f}", f'{free / 1000000000.0:.1f}'))
    if dst and disk["partitions"][0].get("fstype") == "vfat" and any(s > FAT_LIMIT for _, s, _ in pl["todo"]):
        raise UpdateError(tr("Der neue Stick ist mit FAT32 formatiert und kann keine Dateien über 4 GB aufnehmen."))


class SourceError(Exception):
    pass


def _copy(src, dst, size, mtime, expected, prog, cancel):
    part = dst.with_name(dst.name + ".part")
    h = hashlib.sha256()
    try:
        fin = open(src, "rb")
    except OSError as e:
        raise SourceError(tr("auf dem bisherigen Stick nicht lesbar ({0})", e.strerror)) from e
    try:
        with fin, open(part, "wb") as out:
            done = unsynced = 0
            while True:
                if cancel and cancel():
                    raise Cancelled()
                try:
                    b = fin.read(CHUNK)
                except OSError as e:
                    raise SourceError(tr("auf dem bisherigen Stick nicht lesbar ({0})", e.strerror)) from e
                if not b:
                    break
                h.update(b)
                out.write(b)
                done += len(b)
                unsynced += len(b)
                if unsynced >= SYNC_STEP:
                    out.flush()
                    os.fdatasync(out.fileno())
                    unsynced = 0
                prog("Kopieren", done)
            out.flush()
            os.fsync(out.fileno())
        if done != size:
            raise SourceError(tr("auf dem bisherigen Stick unvollständig"))
        if expected and h.hexdigest() != expected:
            raise SourceError(tr("auf dem bisherigen Stick beschädigt (Prüfsumme stimmt nicht)"))
        updater.drop_cache(part)
        if updater.sha256_file(part, lambda d, _t: prog("Kontrolle", d), cancel) != h.hexdigest():
            raise UpdateError(tr("{0} wurde auf dem neuen Stick fehlerhaft geschrieben. Der neue Stick ist vermutlich "
        "defekt, nimm bitte einen anderen.", dst.name))
        os.utime(part, (mtime, mtime))
        os.replace(part, dst)
    except BaseException:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def copy_all(src, dst, pl, progress=None, cancel=None):
    """Kopiert alles aus plan(). progress(Schritt, Name, Nr, Anzahl, erledigt, Größe, Rest danach).
    Unlesbare Dateien des alten Sticks werden übersprungen und gemeldet, Fehler des neuen brechen ab."""
    src, dst = Path(src), Path(dst)
    manifest = stick.read_manifest(src)
    sums = {e["rel"].lstrip("/"): e.get("sha256") for e in manifest.values() if e.get("rel")}
    bad, ok = [], 0
    try:
        for rel in pl.get("drop", []):
            (dst / rel).unlink(missing_ok=True)
        for d in pl["dirs"]:
            (dst / d).mkdir(parents=True, exist_ok=True)
        rest = pl["bytes"]
        for n, (rel, size, mtime) in enumerate(pl["todo"], 1):
            rest -= size

            def prog(step, done, rel=rel, n=n, size=size, rest=rest):
                if progress:
                    progress(step, Path(rel).name, n, len(pl["todo"]), done, size, rest)
            try:
                _copy(src / rel, dst / rel, size, mtime, sums.get(rel), prog, cancel)
                ok += 1
            except SourceError as e:
                try:
                    os.listdir(src / "ISO")
                except OSError:
                    raise UpdateError(tr("Der bisherige Stick ist nicht mehr erreichbar. Steck ihn neu ein und starte den Umzug "
        "noch einmal, fertige Dateien werden übersprungen.")) from e
                bad.append(f"{rel}: {e}")
                store.log("fehler", ursache=f"Umzug: {rel}: {e}")
        # Liste der verwalteten Dateien: nur was wirklich angekommen ist
        merged = {k: e for k, e in {**stick.read_manifest(dst), **manifest}.items()
                  if (dst / e["rel"].lstrip("/")).is_file()
                  and not any(b.startswith(e["rel"].lstrip("/") + ": ") for b in bad)}
        (dst / "ISO").mkdir(exist_ok=True)
        stick.write_manifest(dst, merged)
        try:
            updater.update_menu(dst, merged)
        except (OSError, json.JSONDecodeError):
            pass
    except OSError as e:
        why = tr("Der neue Stick ist voll.") if e.errno == errno.ENOSPC else \
            tr("Der neue Stick meldet einen Fehler: {0}", e.strerror or e)
        raise UpdateError(why + (" " + tr("Der bisherige Stick ist unverändert und bleibt eingestellt."))) from e
    store.log("umzug", ergebnis="ok" if not bad else f"{len(bad)} Datei(en) nicht lesbar", kopiert=ok,
              schon_vorhanden=len(pl["same"]))
    return {"ok": ok, "same": len(pl["same"]), "bad": bad}


# ---------------- Verworfene Sticks ----------------
def rejected():
    return store.load_config().get("rejected_sticks") or {}


def reject(disk):
    """Stick aus dem Programm werfen: Er wird in der Umzugsliste nicht mehr angeboten."""
    cfg = store.load_config()
    if disk["serial"] == cfg.get("stick_serial"):
        raise UpdateError(tr("Das ist der aktuell verwendete Stick."))
    s = (store.load_state().get("speed") or {}).get(disk["serial"]) or {}
    cfg.setdefault("rejected_sticks", {})[disk["serial"]] = {
        "name": f"{disk['vendor']} {disk['model']}".strip() or "USB-Stick", "size": disk["size"],
        "write": s.get("write"), "read": s.get("read"), "time": time.strftime("%Y-%m-%d %H:%M")}
    store.save_config(cfg)
    store.log("stick_verworfen", serial=disk["serial"], schreiben_mb_s=s.get("write"), lesen_mb_s=s.get("read"))


def restore_rejected():
    cfg = store.load_config()
    cfg.pop("rejected_sticks", None)
    store.save_config(cfg)


def mark_reserve(disk):
    cfg = store.load_config()
    cfg.setdefault("reserve_sticks", {})[disk["serial"]] = time.strftime("%Y-%m-%d %H:%M")
    (cfg.get("rejected_sticks") or {}).pop(disk["serial"], None)
    store.save_config(cfg)


def assign(disk):
    """Ab jetzt verwaltet das Programm diesen Stick."""
    cfg = store.load_config()
    cfg.update(stick_serial=disk["serial"], stick_model=f"{disk['vendor']} {disk['model']}".strip(),
               stick_size=disk["size"])
    (cfg.get("reserve_sticks") or {}).pop(disk["serial"], None)
    (cfg.get("rejected_sticks") or {}).pop(disk["serial"], None)
    store.save_config(cfg)
