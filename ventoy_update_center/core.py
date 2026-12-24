"""Ablauf der Update-Prüfung, gemeinsam für Oberfläche und wöchentliche Prüfung im Hintergrund."""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

from . import __version__, sources, stick, store, updater
from .i18n import tr

# Anzeigetexte für den Update-Status
AKTUELL = tr("Aktuell")
UPDATE = tr("Update verfügbar")
FEHLT = tr("Fehlt auf dem Stick")
MANUELL = tr("Manuelle Prüfung erforderlich")
FEHLER = tr("Fehler")
OHNE_SUMME = tr("Update verfügbar (ohne offizielle Prüfsumme)")
GEAENDERT = tr("Datei geändert")
NEU_ZU_UEBERTRAGEN = (UPDATE, OHNE_SUMME, GEAENDERT)


def evaluate(project, check, installed):
    """Vergleicht Prüfergebnis mit installierter Version und liefert den Statustext."""
    if check.get("status") == "manual":
        return MANUELL
    if check.get("status") != "ok":
        return FEHLER
    if not installed:
        return FEHLT
    if check.get("local"):  # eigenes Image: jede Änderung zählt, auch eine ältere Datei
        if installed.get("sha256"):
            return AKTUELL if installed["sha256"] == check.get("sha256") else GEAENDERT
        return AKTUELL if installed.get("version") == check.get("version") else GEAENDERT
    if installed.get("version") in (None, "unbekannt"):
        return UPDATE if check.get("sha256") else OHNE_SUMME
    if sources.is_newer(check["version"], installed["version"]):
        return UPDATE if check.get("sha256") else OHNE_SUMME
    return AKTUELL


def run_check(installed_map, progress=None):
    """Prüft alle Projekte parallel. installed_map: project_id -> {version, ...}."""
    catalog = sources.active_projects()
    results = {}

    def one(p):
        return p["id"], sources.check_project(p)

    with ThreadPoolExecutor(max_workers=6) as ex:
        for n, (pid, res) in enumerate(ex.map(one, catalog), 1):
            results[pid] = res
            if progress:
                progress(n, len(catalog))
    state = store.load_state()
    state["check_results"] = results
    state["last_check"] = time.strftime("%Y-%m-%d %H:%M")
    state["check_app_version"] = __version__
    try:
        state["ventoy_latest"] = sources.check_ventoy_latest()
    except sources.CheckError as e:
        state["ventoy_latest"] = {"error": str(e)}
    found = []
    for p in catalog:
        st = evaluate(p, results[p["id"]], installed_map.get(p["id"]))
        if st in NEU_ZU_UEBERTRAGEN:
            found.append(f"{p['name']} {results[p['id']]['version']}")
    state["pending"] = found
    store.save_state(state)
    store.log("pruefung", ergebnis="ok", neue_versionen=found,
              fehler=[pid for pid, r in results.items() if r.get("status") == "error"])
    # Zwischenspeicher: nur eindeutig ältere Versionen automatisch entfernen
    updater.clean_cache([e for e in updater.cache_overview(catalog, results) if e["state"] == "veraltet"])
    return catalog, results, state


def notify(title, text):
    """KDE-Benachrichtigung über die Freedesktop-Schnittstelle."""
    for cmd in (["notify-send", "-a", "Ventoy Update Center", "-i", "drive-removable-media-usb", title, text],
                ["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
                 "--object-path", "/org/freedesktop/Notifications",
                 "--method", "org.freedesktop.Notifications.Notify",
                 "Ventoy Update Center", "0", "drive-removable-media-usb", title, text, "[]", "{}", "10000"]):
        try:
            if subprocess.run(cmd, capture_output=True).returncode == 0:
                return True
        except FileNotFoundError:
            continue
    return False


def background_check():
    """Wöchentliche Prüfung: kein Schreiben auf den Stick, nur Vormerken und Benachrichtigen."""
    cfg = store.load_config()
    state = store.load_state()
    installed = state.get("stick_snapshot", {})
    disk = stick.find_stick(cfg.get("stick_serial"))
    if disk and disk["is_ventoy"]:
        try:
            installed = updater.scan_stick(stick.data_mount(disk), sources.active_projects(cfg))
            state["stick_snapshot"] = installed
            store.save_state(state)
        except stick.StickError:
            pass
    catalog, results, state = run_check(installed)
    if cfg.get("auto_download"):
        for p in catalog:
            r = results[p["id"]]
            if evaluate(p, r, installed.get(p["id"])) == UPDATE:  # nur mit offizieller Prüfsumme
                try:
                    updater.prepare(p, r)
                except Exception as e:  # noqa: BLE001
                    store.log("fehler", projekt=p["id"], ursache=str(e))
    if state["pending"]:
        hint = "" if disk else (" " + tr("Stick anschließen, um sie zu übernehmen."))
        notify(tr("Ventoy: Updates verfügbar"), ", ".join(state["pending"]) + "." + hint)
    return 0


# ---------------- Wöchentlicher Timer ----------------
SYSTEMD_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd/user"


def launch_command():
    """Womit sich das Programm selbst startet: AppImage, installierter Starter oder Python-Modul."""
    appimage = os.environ.get("APPIMAGE", "")
    if appimage.startswith("/opt/ventoy-update-center/") and Path("/usr/bin/ventoy-update-center").exists():
        return "/usr/bin/ventoy-update-center"   # über das pacman-Paket installiert
    if appimage:
        return f'"{appimage}"'
    starter = Path.home() / ".local/bin/ventoy-update-center"
    if starter.exists():
        return f'"{starter}"'
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    return shutil.which("ventoy-update-center") or f'"{sys.executable}" -m ventoy_update_center'


def restart_command():
    """(Programm, Argumente) zum Neustarten."""
    appimage = os.environ.get("APPIMAGE", "")
    if appimage:
        return appimage, []
    if getattr(sys, "frozen", False):
        return sys.executable, []
    return sys.executable, ["-m", "ventoy_update_center"]


def cjk_font_hint():
    from .vmtest import distro
    return {"arch": "sudo pacman -S noto-fonts-cjk", "debian": "sudo apt install fonts-noto-cjk",
            "fedora": "sudo dnf install google-noto-sans-cjk-fonts"}.get(distro(), "Noto Sans CJK")


def set_weekly_timer(on):
    """Schreibt die systemd-Benutzer-Units (Pfad immer aktuell, z.B. wenn das AppImage verschoben wurde)
    und schaltet den Timer ein oder aus. Gibt (ok, Fehlertext) zurück."""
    if on:
        SYSTEMD_DIR.mkdir(parents=True, exist_ok=True)
        (SYSTEMD_DIR / "ventoy-update-center.service").write_text(
            "[Unit]\nDescription=Ventoy Update Center: Prüfung auf neue ISO-Versionen\n"
            "After=network-online.target\n\n[Service]\nType=oneshot\n"
            f"ExecStart={launch_command()} --check\n", encoding="utf-8")
        (SYSTEMD_DIR / "ventoy-update-center.timer").write_text(
            "[Unit]\nDescription=Ventoy Update Center: wöchentliche Prüfung\n\n[Timer]\n"
            "OnCalendar=weekly\nPersistent=true\nRandomizedDelaySec=1h\n\n"
            "[Install]\nWantedBy=timers.target\n", encoding="utf-8")
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
    act = ["enable", "--now"] if on else ["disable", "--now"]
    try:
        r = subprocess.run(["systemctl", "--user", *act, "ventoy-update-center.timer"],
                           capture_output=True, text=True)
    except FileNotFoundError:
        return False, tr("systemctl nicht gefunden (System ohne systemd?).")
    return r.returncode == 0, r.stderr.strip()
