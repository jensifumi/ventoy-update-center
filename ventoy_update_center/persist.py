"""Live-Systeme mit Speicher: legt eine Speicherdatei an und trägt sie in ventoy.json ein (Plugin „persistence“).
Namen der Speicherbereiche nach https://www.ventoy.net/en/plugin_persistence.html"""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import move, stick, store
from .updater import MB, UpdateError
from .i18n import tr

FOLDER = "persistence"
# Projekt -> (Name des Speicherbereichs, Hinweis)
_LIKE = tr("Baut auf einem von Ventoy genannten System auf, aber nicht einzeln bestätigt.")
_SEL = tr("Im Startmenü des Systems zusätzlich die Startoption selinux=0 anhängen.")
SUPPORTED = {
    "ubuntu": ("casper-rw", ""), "mint": ("casper-rw", ""), "arch": ("vtoycow", ""), "mxlinux": ("MX-Persist", ""),
    "kubuntu": ("casper-rw", _LIKE), "xubuntu": ("casper-rw", _LIKE), "lubuntu": ("casper-rw", _LIKE),
    "ubuntu-mate": ("casper-rw", _LIKE), "cachyos": ("vtoycow", _LIKE), "endeavouros": ("vtoycow", _LIKE),
    "fedora": ("vtoycow", _SEL), "fedora-kde": ("vtoycow", _SEL),
}


def _json_path(root):
    return Path(root) / "ventoy" / "ventoy.json"


def _read(root):
    p = _json_path(root)
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        raise UpdateError(tr("Die Datei ventoy.json auf dem Stick ist fehlerhaft. Es wurde nichts geändert.")) from e
    if not isinstance(data, dict):
        raise UpdateError(tr("Die Datei ventoy.json auf dem Stick hat einen unerwarteten Aufbau."))
    return data


def _write(root, data):
    p = _json_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        shutil.copy2(p, p.with_suffix(".json.bak"))
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


def backend(pid):
    return f"/{FOLDER}/{pid}.dat"


def existing(root):
    """Vorhandene Speicherdateien des Programms: {Projekt-ID: Größe}."""
    base = Path(root) / FOLDER
    return {f.stem: f.stat().st_size for f in sorted(base.glob("*.dat"))} if base.is_dir() else {}


def _mkfs(path, label):
    exe = shutil.which("mkfs.ext4") or next((x for x in ("/usr/sbin/mkfs.ext4", "/sbin/mkfs.ext4")
                                             if os.path.exists(x)), None)
    if not exe:
        raise UpdateError(tr("Das Werkzeug mkfs.ext4 fehlt (Paket e2fsprogs)."))
    err = ""
    # Neue ext4-Funktionen abschalten, die ältere Live-Systeme nicht kennen
    for opts in (["-O", "^orphan_file,^metadata_csum_seed"], []):
        r = subprocess.run([exe, "-F", "-q", "-m", "0", "-L", label, *opts, str(path)], capture_output=True, text=True)
        if r.returncode == 0:
            return
        err = r.stderr.strip()
    raise UpdateError(tr("Speicherbereich konnte nicht angelegt werden: {0}", err))


def create(root, pid, image_rel, size, progress=None, cancel=None):
    """Legt den Speicher an. Vorhandenen Speicher desselben Programms ersetzt er."""
    root, label = Path(root), SUPPORTED[pid][0]
    cfg = _read(root)   # zuerst prüfen, ob ventoy.json in Ordnung ist
    if stick.free_space(root) < size + 100 * MB:
        raise UpdateError(tr("Zu wenig Platz auf dem Stick: frei sind {0} GB.", f'{stick.free_space(root) / 1000000000.0:.1f}'))
    dst = root / backend(pid).lstrip("/")
    dst.parent.mkdir(exist_ok=True)
    store.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="speicher-", dir=store.CACHE_DIR) as tmp:
        img = Path(tmp) / "speicher.dat"
        with open(img, "wb") as f:
            f.truncate(size)
        _mkfs(img, label)

        def prog(step, done):
            if progress:
                progress((tr("Speicher anlegen,") + " ") + tr(step), done, size)
        try:
            move._copy(img, dst, size, img.stat().st_mtime, None, prog, cancel)
        except (OSError, move.SourceError) as e:
            raise UpdateError(tr("Speicher konnte nicht geschrieben werden: {0}", e)) from e
    entries = [e for e in cfg.get("persistence", []) if e.get("image") != image_rel and e.get("backend") != backend(pid)]
    # Ohne autosel/timeout fragt Ventoy bei jedem Start, ob mit oder ohne Speicher
    cfg["persistence"] = entries + [{"image": image_rel, "backend": backend(pid)}]
    _write(root, cfg)
    store.log("speicher", ergebnis="angelegt", projekt=pid, groesse_mb=round(size / MB))


def remove(root, pid):
    cfg = _read(root)
    if "persistence" in cfg:
        cfg["persistence"] = [e for e in cfg["persistence"] if e.get("backend") != backend(pid)]
        if not cfg["persistence"]:
            del cfg["persistence"]
        _write(root, cfg)
    (Path(root) / backend(pid).lstrip("/")).unlink(missing_ok=True)
    store.log("speicher", ergebnis="gelöscht", projekt=pid)


def follow_update(root, old_rel, new_rel):
    """Nach einem ISO-Update zeigt der Speicher auf die neue Datei. Fehler sind hier nicht schlimm."""
    if not old_rel or old_rel == new_rel:
        return
    try:
        cfg = _read(root)
        hits = [e for e in cfg.get("persistence", []) if e.get("image") == old_rel]
        for e in hits:
            e["image"] = new_rel
        if hits:
            _write(root, cfg)
    except (UpdateError, OSError) as e:
        store.log("fehler", ursache=f"Speicher nicht angepasst: {e}")
