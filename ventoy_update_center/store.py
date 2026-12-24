"""Lokale Ablage: Einstellungen, Zustand, Update-Verlauf. Alles bleibt auf dem Rechner."""
import json
import os
import time
from pathlib import Path

APP = "ventoy-update-center"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / APP
DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / APP
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / APP
DOWNLOAD_DIR = CACHE_DIR / "downloads"
VENTOY_DIR = DATA_DIR / "ventoy"

CONFIG_FILE = CONFIG_DIR / "config.json"
STATE_FILE = DATA_DIR / "state.json"
HISTORY_FILE = DATA_DIR / "verlauf.jsonl"

DEFAULT_CONFIG = {
    "stick_serial": None,        # eindeutige Kennung des zugeordneten Sticks
    "stick_model": None,
    "stick_size": None,
    "language": None,            # None: wie das System
    "weekly_check": False,
    "auto_download": False,      # nur in den Zwischenspeicher, nie ohne Zustimmung auf den Stick
    "keep_old_versions": False,  # alte ISO nach erfolgreichem Update behalten
}


def _ensure():
    for d in (CONFIG_DIR, DATA_DIR, DOWNLOAD_DIR, VENTOY_DIR):
        d.mkdir(parents=True, exist_ok=True)


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(path, data):
    _ensure()
    tmp = Path(str(path) + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(_read_json(CONFIG_FILE, {}))
    return cfg


def save_config(cfg):
    _write_json(CONFIG_FILE, cfg)


def load_state():
    return _read_json(STATE_FILE, {
        "last_check": None,
        "last_successful_update": None,
        "check_results": {},     # project_id -> Ergebnis der letzten Prüfung
        "stick_snapshot": {},    # project_id -> {file, version} vom letzten angeschlossenen Stick
        "pending": [],           # vorgemerkte Updates, falls Stick fehlte
        "ventoy_latest": None,
    })


def save_state(state):
    _write_json(STATE_FILE, state)


def log(event, **data):
    """Ein Eintrag im Update-Verlauf. event z.B. pruefung, download, integritaet, uebertragung, fehler."""
    _ensure()
    entry = {"zeit": time.strftime("%Y-%m-%d %H:%M:%S"), "ereignis": event}
    entry.update(data)
    with open(HISTORY_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_history(limit=500):
    try:
        with open(HISTORY_FILE, encoding="utf-8") as f:
            lines = f.readlines()[-limit:]
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out
