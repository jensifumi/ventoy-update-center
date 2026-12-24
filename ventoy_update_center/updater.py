"""Download, Integritätsprüfung, sichere Übertragung auf den Stick, Ventoy-Installation/-Update.

Grundregel: Eine vorhandene, funktionierende Datei wird erst entfernt, wenn die neue Datei
vollständig auf dem Stick liegt und ihre Prüfsumme dort erneut bestätigt wurde."""
import bz2
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path

from . import isoinfo, stick, store
from .sources import UA, is_newer, version_key

CHUNK = 4 * 1024 * 1024


class Cancelled(Exception):
    pass


class UpdateError(Exception):
    pass


def sha256_file(path, progress=None, cancel=None):
    h = hashlib.sha256()
    total = os.path.getsize(path)
    done = 0
    with open(path, "rb") as f:
        while True:
            if cancel and cancel():
                raise Cancelled()
            b = f.read(CHUNK)
            if not b:
                break
            h.update(b)
            done += len(b)
            if progress:
                progress(done, total)
    return h.hexdigest()


def download(url, dest, progress=None, cancel=None):
    """Lädt nach dest.part (mit Fortsetzen), benennt erst am Ende in dest um."""
    dest = Path(dest)
    part = dest.with_name(dest.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    headers = {"User-Agent": UA}
    if have:
        headers["Range"] = f"bytes={have}-"
    req = urllib.request.Request(url, headers=headers)
    try:
        r = urllib.request.urlopen(req, timeout=60)
    except Exception as e:  # noqa: BLE001
        raise UpdateError(f"Download fehlgeschlagen: {e}") from e
    with r:
        length0 = r.headers.get("Content-Length")
        if length0 and length0.isdigit():  # Gesamtgröße merken, damit Fortschritt auch nach Abbruch sichtbar ist
            dest.with_name(dest.name + ".groesse").write_text(str(have + int(length0)))
        ctype = (r.headers.get("Content-Type") or "").lower()
        if ctype.startswith("text/html"):
            raise UpdateError("Der Server hat eine Webseite statt der Datei geliefert "
                              f"(Adresse geändert?): {r.geturl()}")
        if have and r.status != 206:
            have = 0  # Server kann nicht fortsetzen: neu beginnen
        length = r.headers.get("Content-Length")
        total = have + int(length) if length and length.isdigit() else None
        done = have
        with open(part, "ab" if have else "wb") as f:
            while True:
                if cancel and cancel():
                    raise Cancelled()
                b = r.read(CHUNK)
                if not b:
                    break
                f.write(b)
                done += len(b)
                if progress:
                    progress(done, total)
    if total and done != total:
        raise UpdateError(f"Download unvollständig ({done} von {total} Bytes).")
    os.replace(part, dest)
    dest.with_name(dest.name + ".groesse").unlink(missing_ok=True)
    return dest


def cache_status(res):
    """Stand im Zwischenspeicher für ein Prüfergebnis:
    ('fertig', 100) geprüft bereit, ('teilweise', prozent oder None, bytes), ('geladen', 100) noch ungeprüft, None."""
    if not res or res.get("status") != "ok" or not res.get("target_name") or not res.get("file"):
        return None
    final = store.DOWNLOAD_DIR / res["target_name"]
    marker = final.with_name(final.name + ".geprueft")
    if final.exists() and marker.exists():
        try:
            if json.loads(marker.read_text()).get("version") == res["version"]:
                return ("fertig", 100, final.stat().st_size)
        except (OSError, ValueError):
            pass
    raw = store.DOWNLOAD_DIR / res["file"]
    if raw.exists():
        return ("geladen", 100, raw.stat().st_size)
    part = raw.with_name(raw.name + ".part")
    if part.exists():
        have = part.stat().st_size
        total = res.get("size")
        try:
            total = int(raw.with_name(raw.name + ".groesse").read_text())
        except (OSError, ValueError):
            pass
        pct = int(have * 100 / total) if total else None
        return ("teilweise", pct, have)
    return None


CACHE_SUFFIXES = (".geprueft", ".groesse", ".part", ".tmp")


def cache_overview(catalog, results, on_stick=()):
    """Ordnet alles im Zwischenspeicher ein. Rückgabe: Liste von {name, files, size, state}.
    state: 'veraltet'     sicher eine ältere Version als die aktuell angebotene
           'ueberfluessig' schon auf dem Stick, abgewählt oder nicht zuzuordnen
           'gebraucht'    aktuelle Version, oder ohne gültiges Prüfergebnis nicht beurteilbar
    on_stick: IDs, deren aktuelle Version auf dem gerade angeschlossenen Stick liegt."""
    try:
        files = [f for f in store.DOWNLOAD_DIR.iterdir() if f.is_file() and not f.is_symlink()]
    except OSError:
        return []
    groups = {}
    for f in files:
        base = f.name
        for suffix in CACHE_SUFFIXES:
            base = base.removesuffix(suffix)
        groups.setdefault(base, []).append(f)
    out = []
    for base, fs in sorted(groups.items()):
        states = []
        for p in catalog:
            r = results.get(p["id"]) or {}
            if r.get("local"):
                continue
            chk = p.get("check", {})
            hits = [m for m in (re.match(rx, base) for rx in (p.get("filename_regex"), chk.get("file_regex"),
                                                             chk.get("asset_regex")) if rx) if m]
            current = r.get("status") == "ok" and base in (r.get("file"), r.get("target_name"))
            if current:
                states.append("ueberfluessig" if p["id"] in on_stick else "gebraucht")
            elif hits and r.get("status") != "ok":
                states.append("gebraucht")   # Quelle gerade nicht prüfbar: lieber behalten
            elif hits:
                found = [m.groupdict().get("v") for m in hits]
                old = all(v and is_newer(r["version"], v) for v in found)
                states.append("veraltet" if old else "ueberfluessig")
        state = ("gebraucht" if "gebraucht" in states or not results
                 else "veraltet" if states and set(states) == {"veraltet"} else "ueberfluessig")
        size = 0
        for f in fs:
            try:
                size += f.stat().st_size
            except OSError:
                pass
        out.append({"name": base, "files": fs, "size": size, "state": state})
    return out


def clean_cache(entries):
    """Löscht die übergebenen Einträge aus cache_overview. Gibt (Namen, Bytes, Fehler) zurück."""
    names, freed, bad = [], 0, []
    for e in entries:
        try:
            for f in e["files"]:
                f.unlink(missing_ok=True)
            names.append(e["name"])
            freed += e["size"]
        except OSError as err:
            bad.append(f"{e['name']}: {err}")
    if names:
        store.log("aufraeumen", dateien=names, bytes=freed)
    return names, freed, bad


def extract(archive_path, kind, member_regex, out_path):
    if kind == "bz2":
        with bz2.open(archive_path, "rb") as src, open(out_path, "wb") as dst:
            shutil.copyfileobj(src, dst, CHUNK)
    elif kind == "zip":
        with zipfile.ZipFile(archive_path) as z:
            names = [n for n in z.namelist() if re.search(member_regex, n)]
            if len(names) != 1:
                raise UpdateError(f"Im Archiv nicht eindeutig gefunden: {member_regex} ({names})")
            with z.open(names[0]) as src, open(out_path, "wb") as dst:
                shutil.copyfileobj(src, dst, CHUNK)
    else:
        raise UpdateError(f"Unbekanntes Archivformat: {kind}")
    return out_path


def prepare(project, res, progress=None, cancel=None, allow_unverified=False):
    """Download + Prüfung in den lokalen Zwischenspeicher. Gibt Pfad und Hash der fertigen Datei zurück.
    Der Stick wird hier nicht berührt."""
    store.DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    pid = project["id"]
    if res.get("local"):  # eigenes Image: liegt schon auf dem Rechner, nichts herunterladen
        src = Path(res["url"])
        if not src.is_file():
            raise UpdateError(f"Eigene Datei nicht gefunden: {src}")
        return src, res["sha256"], False
    rx = project.get("check", {}).get("file_regex") or project["check"].get("asset_regex")
    if rx and not re.match(rx, res.get("file", "")):
        raise UpdateError("Das Prüfergebnis ist veraltet (Programm wurde aktualisiert). "
                          "Bitte zuerst „Auf Updates prüfen“.")
    if not res.get("sha256") and not allow_unverified:
        raise UpdateError("Keine offizielle Prüfsumme vorhanden. Download nur nach ausdrücklicher Bestätigung.")
    raw = store.DOWNLOAD_DIR / res["file"]
    final = store.DOWNLOAD_DIR / res["target_name"]
    ready_marker = final.with_name(final.name + ".geprueft")

    if final.exists() and ready_marker.exists():
        info = json.loads(ready_marker.read_text())
        if info.get("source_sha256") == res.get("sha256") and info.get("version") == res["version"]:
            return final, info["sha256"], info["verified"]
        # Andere Version unter gleichem Dateinamen: nicht mit der neuen verwechseln
        final.unlink()
        ready_marker.unlink()

    if not raw.exists():
        download(res["url"], raw, lambda d, t: progress and progress("Download", d, t), cancel)
    store.log("download", projekt=pid, version=res["version"], datei=res["file"], ergebnis="ok")

    verified = False
    if res.get("sha256"):
        got = sha256_file(raw, lambda d, t: progress and progress("Prüfsumme", d, t), cancel)
        if got != res["sha256"]:
            raw.unlink(missing_ok=True)
            store.log("integritaet", projekt=pid, version=res["version"], ergebnis="FEHLER",
                      erwartet=res["sha256"], erhalten=got)
            raise UpdateError("Prüfsumme stimmt nicht. Download wurde verworfen, Stick bleibt unverändert.")
        verified = True
        store.log("integritaet", projekt=pid, version=res["version"], ergebnis="ok", sha256=got)
    else:
        store.log("integritaet", projekt=pid, version=res["version"],
                  ergebnis="keine offizielle Prüfsumme (vom Nutzer bestätigt)")

    if res.get("archive"):
        if progress:
            progress("Entpacken", 0, None)
        tmp = final.with_name(final.name + ".tmp")
        extract(raw, res["archive"], res.get("member_regex"), tmp)
        os.replace(tmp, final)
        raw.unlink(missing_ok=True)
    elif raw != final:
        os.replace(raw, final)

    final_hash = sha256_file(final, lambda d, t: progress and progress("Prüfsumme", d, t), cancel) \
        if res.get("archive") else (res.get("sha256") or sha256_file(final))
    ready_marker.write_text(json.dumps({"version": res["version"], "sha256": final_hash,
                                        "source_sha256": res.get("sha256"), "verified": verified}))
    return final, final_hash, verified


# ---------------- Geschwindigkeit ----------------
MB = 1000 ** 2
SYNC_STEP = 32 * 1024 * 1024       # so oft wird wirklich auf den Stick geschrieben, sonst misst man den Arbeitsspeicher
SPEED_MIN_SIZE = 200 * MB          # kleinere Übertragungen sagen nichts aus
SPEED_TEST_SIZE = 1000 * MB
SPEED_TEST_SECONDS = 40
# Grenzen in MB/s: (ab hier gelb, ab hier grün)
SPEED_LIMITS = {"write": (20, 60), "read": (60, 150)}


def rate_speed(kind, mbs):
    """0 = langsam (rot), 1 = mittel (gelb), 2 = schnell (grün)."""
    yellow, green = SPEED_LIMITS[kind]
    return 2 if mbs >= green else 1 if mbs >= yellow else 0


USB2_LIMIT = 28   # ab hier reizt ein Stick USB 2.0 praktisch aus (MB/s)


def diagnose(s):
    """Liegt es am Stick oder am Anschluss? s: gespeicherte Messung. Ergebnis: (Ursache, kurz, Erklärung).
    Ursache: 'ok', 'stick', 'anschluss', 'beides' oder 'unklar'."""
    write, read, port, usb = s["write"], s["read"], s.get("port"), s.get("usb")
    slow = {k: rate_speed(k, v) < 2 for k, v in (("write", write), ("read", read))}
    if not any(slow.values()):
        return "ok", "keine Bremse", "Stick und Anschluss sind schnell."
    if not port:
        return "unklar", "unklar", "Bei der Messung war der Anschluss nicht bekannt. Bitte neu testen."
    if port >= 5000:
        return "stick", "am Stick", "Der Anschluss ist schnell genug (USB 3). Der Stick selbst ist die Bremse."
    if port < 480:
        return "anschluss", "am Anschluss", ("Die Verbindung ist extrem langsam (USB 1). Nimm einen anderen Anschluss "
                                             "oder ein anderes Kabel. Bleibt es dabei, ist der Stick defekt.")
    if usb and usb < 2.1:
        return "stick", "am Stick", "Der Stick kann selbst nur USB 2.0. Ein anderer Anschluss macht ihn nicht schneller."
    capped = {k: slow[k] and v >= USB2_LIMIT for k, v in (("write", write), ("read", read))}
    own = "Er kann vermutlich USB 3" if usb else "Falls er USB 3 kann"
    if slow["write"] and not capped["write"]:
        text = (f"Das Schreiben ({write:.0f} MB/s) ist langsamer, als USB 2.0 erlaubt. Das liegt am Stick.")
        if capped["read"]:
            return "beides", "am Stick und am Anschluss", text + (" Das Lesen bremst der USB-2.0-Anschluss. "
                                                                 "An USB 3 wird nur das Lesen deutlich schneller.")
        return "stick", "am Stick", text
    if any(capped.values()):
        return "anschluss", "am Anschluss", ("Der Stick reizt den USB-2.0-Anschluss aus. " + own
                                             + (". Teste ihn" if usb else ", teste ihn") + " an einem USB-3-Anschluss.")
    return "stick", "am Stick", "Der Stick ist langsamer, als der Anschluss erlaubt."


def drop_cache(path):
    """Datei aus dem Arbeitsspeicher werfen, damit das nächste Lesen wirklich vom Stick kommt."""
    try:
        with open(path, "rb") as f:
            os.fsync(f.fileno())
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
    except (OSError, AttributeError):
        pass


def save_speed(write, read, source, serial=None):
    """Messwerte zu einem Stick merken (MB/s). Ohne Angabe: der zugeordnete."""
    serial = serial or store.load_config().get("stick_serial")
    if not serial:
        return
    try:
        port, usb = stick.port_info(stick.find_stick(serial))
    except (stick.StickError, OSError, ValueError):
        port = usb = None
    state = store.load_state()
    state.setdefault("speed", {})[serial] = {"port": port, "usb": usb, "write": round(write, 1), "read": round(read, 1), "source": source,
                                             "time": time.strftime("%Y-%m-%d %H:%M")}
    store.save_state(state)
    store.log("geschwindigkeit", ergebnis="ok", schreiben_mb_s=round(write, 1), lesen_mb_s=round(read, 1),
              quelle=source)


def speed_test(root, progress=None, cancel=None, serial=None):
    """Schreibt eine Testdatei auf den Stick, liest sie zurück und löscht sie. Gibt (Schreiben, Lesen) in MB/s."""
    size = min(SPEED_TEST_SIZE, stick.free_space(root) - 100 * MB)
    if size < SPEED_MIN_SIZE:
        raise UpdateError("Zu wenig freier Platz für den Geschwindigkeitstest (mindestens 300 MB nötig).")
    path = Path(root) / ".geschwindigkeitstest.tmp"
    block = os.urandom(CHUNK)
    try:
        done = unsynced = 0
        t0 = time.monotonic()
        with open(path, "wb") as f:
            while done < size and time.monotonic() - t0 < SPEED_TEST_SECONDS:
                if cancel and cancel():
                    raise Cancelled()
                f.write(block)
                done += CHUNK
                unsynced += CHUNK
                if unsynced >= SYNC_STEP:
                    f.flush()
                    os.fdatasync(f.fileno())
                    unsynced = 0
                    if progress:
                        progress("Schreiben", min(done, size), size)
            f.flush()
            os.fsync(f.fileno())
        write = done / MB / max(time.monotonic() - t0, 0.001)
        drop_cache(path)
        total, done = done, 0
        t0 = time.monotonic()
        with open(path, "rb", buffering=0) as f:
            while b := f.read(CHUNK):
                if cancel and cancel():
                    raise Cancelled()
                done += len(b)
                if progress:
                    progress("Lesen", done, total)
        read = done / MB / max(time.monotonic() - t0, 0.001)
    except OSError as e:
        raise UpdateError(f"Der Stick meldet einen Fehler beim Geschwindigkeitstest: {e}") from e
    finally:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    save_speed(write, read, "Test", serial)
    return write, read


def install_to_stick(root, project, version, local_file, file_hash, verified,
                     keep_old=False, progress=None, cancel=None, source_url=None):
    """Kopiert eine geprüfte Datei auf den Stick. Alte Version bleibt bis zum Erfolg erhalten."""
    root = Path(root)
    folder = root / "ISO" / project["folder"]
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / Path(local_file).name
    size = os.path.getsize(local_file)
    manifest = stick.read_manifest(root)
    old = manifest.get(project["id"])
    old_path = root / old["rel"].lstrip("/") if old else None

    reserve = 50 * 1024 * 1024
    if stick.free_space(root) < size + reserve:
        raise UpdateError(f"Zu wenig Platz auf dem Stick: benötigt {stick.human(size)}, "
                          f"frei {stick.human(stick.free_space(root))}. Nichts wurde verändert.")

    part = target.with_name(target.name + ".part")
    try:
        with open(local_file, "rb") as src, open(part, "wb") as dst:
            done = unsynced = 0
            wtime = 0.0   # nur die Zeit auf dem Stick, nicht das Lesen von der Festplatte
            while True:
                if cancel and cancel():
                    raise Cancelled()
                b = src.read(CHUNK)
                if not b:
                    break
                t0 = time.monotonic()
                dst.write(b)
                done += len(b)
                unsynced += len(b)
                if unsynced >= SYNC_STEP:
                    dst.flush()
                    os.fdatasync(dst.fileno())
                    unsynced = 0
                wtime += time.monotonic() - t0
                if progress:
                    progress("Übertragung", done, size)
            t0 = time.monotonic()
            dst.flush()
            os.fsync(dst.fileno())
            wtime += time.monotonic() - t0
        drop_cache(part)   # Kontrolle soll den Stick lesen, nicht den Arbeitsspeicher
        t0 = time.monotonic()
        got = sha256_file(part, lambda d, t: progress and progress("Kontrolle auf Stick", d, t), cancel)
        rtime = time.monotonic() - t0
        if got != file_hash:
            raise UpdateError("Kontrolle auf dem Stick fehlgeschlagen (Datei fehlerhaft geschrieben).")
    except BaseException:
        part.unlink(missing_ok=True)
        raise

    if size >= SPEED_MIN_SIZE:
        save_speed(size / MB / max(wtime, 0.001), size / MB / max(rtime, 0.001), "Übertragung")

    backup = None
    if target.exists():  # gleicher Dateiname: alte Datei kurz beiseitelegen
        backup = target.with_name(target.name + ".alt")
        os.replace(target, backup)
    os.replace(part, target)

    manifest[project["id"]] = {
        "rel": "/" + str(target.relative_to(root)), "version": version, "sha256": file_hash,
        "verified_official": verified, "installed": time.strftime("%Y-%m-%d %H:%M"),
        "source": source_url, "name": project.get("name"),
    }
    stick.write_manifest(root, manifest)

    if backup:
        backup.unlink(missing_ok=True)
    if old_path and old_path != target and old_path.exists() and not keep_old:
        old_path.unlink()
    if old:
        from . import persist
        persist.follow_update(root, old["rel"], manifest[project["id"]]["rel"])
    update_menu(root, manifest)
    store.log("uebertragung", projekt=project["id"], version=version, datei=str(target.name),
              ergebnis="ok", alte_datei_entfernt=bool(old_path and old_path != target and not keep_old))
    return target


def stick_files(root, project, catalog):
    """Dateien auf dem Stick, die zu einem Projekt gehören (auch behaltene ältere Versionen).
    Dateien, die ein anderes Projekt verwaltet, gehören nie dazu."""
    root = Path(root)
    manifest = stick.read_manifest(root)
    foreign = {e.get("rel") for pid, e in manifest.items() if pid != project["id"]}
    others = [re.compile(p.get("filename_regex", "$^")) for p in catalog if p["id"] != project["id"]]
    rels = []
    e = manifest.get(project["id"])
    if e:
        rels.append(e["rel"])
    rx = re.compile(project.get("filename_regex", "$^"))
    for i in stick.list_images(root):
        if i["rel"] not in rels and i["rel"] not in foreign and i["folder"] == project["folder"] \
                and rx.match(i["name"]) and not any(o.match(i["name"]) for o in others):
            rels.append(i["rel"])
    base = (root / "ISO").resolve()
    out = []
    for rel in rels:
        p = root / rel.lstrip("/")
        if p.is_file() and base in p.resolve().parents:
            out.append((rel, p.stat().st_size))
    return out


def remove_from_stick(root, project, rels):
    """Löscht die (vorher bestätigten) Dateien eines Projekts vom Stick und räumt Menü und Verwaltung auf."""
    root = Path(root)
    base = (root / "ISO").resolve()
    for rel in rels:
        p = root / rel.lstrip("/")
        if base not in p.resolve().parents:
            raise UpdateError(f"Unerwarteter Pfad, nichts gelöscht: {rel}")
        p.unlink(missing_ok=True)
    manifest = stick.read_manifest(root)
    if manifest.pop(project["id"], None) is not None:
        stick.write_manifest(root, manifest)
    update_menu(root, manifest)
    store.log("entfernt", projekt=project["id"], dateien=list(rels), ergebnis="ok")


def import_manual(root, project, src_file, version=None, expected_sha=None, progress=None, cancel=None):
    """Manuell heruntergeladene Datei (z.B. Windows 11) prüfen und übernehmen."""
    got = sha256_file(src_file, lambda d, t: progress and progress("Prüfsumme", d, t), cancel)
    if expected_sha and got.lower() != expected_sha.strip().lower():
        store.log("integritaet", projekt=project["id"], ergebnis="FEHLER", erwartet=expected_sha, erhalten=got)
        raise UpdateError("Prüfsumme stimmt nicht mit dem eingegebenen Wert überein. Nichts übernommen.")
    store.log("integritaet", projekt=project["id"], ergebnis="ok" if expected_sha else "ohne Vergleichswert",
              sha256=got)
    if not version:
        m = re.match(project.get("filename_regex", "$^"), Path(src_file).name)
        version = m.group("v") if m and "v" in m.groupdict() else time.strftime("%Y-%m-%d")
    return install_to_stick(root, project, version, src_file, got, bool(expected_sha),
                            progress=progress, cancel=cancel)


# ---------------- Ventoy-Menü (menu_alias) ----------------
def update_menu(root, manifest):
    """Pflegt in /ventoy/ventoy.json die Anzeigenamen (Plugin menu_alias). Schreibt nur bei Änderung.
    Eigene Einträge anderer Art bleiben unangetastet; nur Einträge unter /ISO/, deren Datei
    nicht mehr existiert, werden entfernt."""
    from .sources import all_projects
    names = {p["id"]: p["name"] for p in all_projects()}
    root = Path(root)
    path = root / "ventoy" / "ventoy.json"
    try:
        cfg = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except ValueError:
        store.log("fehler", ursache="ventoy.json nicht lesbar, Menü bleibt unverändert")
        return False
    aliases = [dict(a) for a in cfg.get("menu_alias", [])
               if not (str(a.get("image", "")).startswith("/ISO/")
                       and not (root / a["image"].lstrip("/")).exists())]
    by_img = {a.get("image"): a for a in aliases}
    for pid, e in manifest.items():
        base = names.get(pid) or e.get("name") or pid
        label = f"{base} {e['version']}"
        a = by_img.get(e["rel"])
        if a is None:
            aliases.append({"image": e["rel"], "alias": label})
        elif str(a.get("alias", "")).startswith(base):  # selbst umbenannte Einträge bleiben
            a["alias"] = label
    if not aliases and "menu_alias" not in cfg:
        return False
    new = dict(cfg)
    new["menu_alias"] = aliases
    if new == cfg:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copy2(path, path.with_suffix(".json.bak"))
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(new, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    store.log("menue", ergebnis="ventoy.json aktualisiert")
    return True


def scan_stick(root, catalog):
    """Ordnet vorhandene Dateien den Projekten zu (Manifest zuerst, sonst Dateiname)."""
    manifest = stick.read_manifest(root)
    images = stick.list_images(root)
    result = {}
    for p in catalog:
        e = manifest.get(p["id"])
        f = Path(root) / e["rel"].lstrip("/") if e else None
        if f and f.exists():
            sha_status = ("geprüft (offiziell)" if e.get("verified_official")
                          else "eigene Datei, beim Kopieren geprüft" if p.get("own")
                          else "ohne offizielle Prüfsumme")
            result[p["id"]] = {"file": Path(e["rel"]).name, "rel": e["rel"], "version": e["version"],
                               "sha_status": sha_status, "installed": e.get("installed"),
                               "sha256": e.get("sha256"), "size": f.stat().st_size}
            continue
        rx = re.compile(p.get("filename_regex", "$^"))
        hits = [(i, rx.match(i["name"])) for i in images]
        hits = [(i, m) for i, m in hits if m]
        if hits:
            def ver(h):
                return h[1].groupdict().get("v") or ""
            i, m = max(hits, key=lambda h: version_key(ver(h)))
            result[p["id"]] = {"file": i["name"], "rel": i["rel"], "version": ver((i, m)) or "unbekannt",
                               "sha_status": "nicht geprüft (manuell kopiert)", "installed": None,
                               "size": i["size"]}
    if "windows11" not in result and any(p["id"] == "windows11" for p in catalog):
        used = {e["rel"] for e in result.values()} | {e.get("rel") for e in manifest.values()}
        for i in sorted(images, key=lambda i: -i.get("mtime", 0)):
            info = isoinfo.cached(root, i) if i["rel"] not in used and i["name"].lower().endswith(".iso") else {}
            if info.get("product") == "Windows 11":
                result["windows11"] = {"file": i["name"], "rel": i["rel"], "version": info["version"], "size": i["size"],
                                       "sha_status": "nicht geprüft (manuell kopiert)", "installed": None}
                break
    return result


def found_images(root, installed):
    """Startbare Dateien auf dem Stick, die zu keinem ausgewählten Programm gehören, mit erkanntem Inhalt."""
    from .sources import all_projects
    used = {e.get("rel") for e in installed.values()}
    known = [(re.compile(p.get("filename_regex", "$^")), p) for p in all_projects()]
    out = []
    for i in stick.list_images(root):
        if i["rel"] in used:
            continue
        info = isoinfo.cached(root, i)
        name, version = isoinfo.describe(info, i["name"])
        note = "Von Hand kopiert"
        if info["kind"] != "windows":
            for rx, p in known:
                m = rx.match(i["name"])
                if m:
                    name, version = p["name"], m.groupdict().get("v") or "-"
                    note = "Weitere Version auf dem Stick" if p["id"] in installed else "Auf dem Stick, nicht ausgewählt"
                    break
        out.append({"id": "fund-" + hashlib.sha1(i["rel"].encode()).hexdigest()[:10], "name": name, "folder": i["folder"],
                    "version": version, "note": note, "rel": i["rel"], "size": i["size"], "label": info.get("label", "")})
    return out


# ---------------- Ventoy selbst ----------------
def prepare_ventoy(info, progress=None, cancel=None):
    """Lädt das offizielle Linux-Paket, prüft SHA256, entpackt es lokal. Schreibt nichts auf den Stick."""
    store.VENTOY_DIR.mkdir(parents=True, exist_ok=True)
    target_dir = store.VENTOY_DIR / f"ventoy-{info['version']}"
    if (target_dir / "Ventoy2Disk.sh").exists():
        return target_dir
    tar = store.VENTOY_DIR / info["file"]
    if not tar.exists():
        download(info["url"], tar, lambda d, t: progress and progress("Download", d, t), cancel)
    got = sha256_file(tar)
    if got != info["sha256"]:
        tar.unlink(missing_ok=True)
        store.log("integritaet", projekt="ventoy", version=info["version"], ergebnis="FEHLER")
        raise UpdateError("Prüfsumme des Ventoy-Pakets stimmt nicht. Paket verworfen.")
    store.log("integritaet", projekt="ventoy", version=info["version"], ergebnis="ok", sha256=got)
    with tarfile.open(tar) as t:
        t.extractall(store.VENTOY_DIR, filter="data")
    if not (target_dir / "Ventoy2Disk.sh").exists():
        raise UpdateError("Ventoy-Paket hat einen unerwarteten Aufbau.")
    return target_dir


def run_ventoy2disk(ventoy_dir, mode, device, log_cb=None):
    """mode: 'install' (löscht den Stick!) oder 'update' (erhält ISO-Dateien und Einstellungen).
    Secure-Boot-Unterstützung wird immer mit -s eingeschaltet. Root-Rechte nur für diesen Aufruf (pkexec)."""
    if mode not in ("install", "update"):
        raise ValueError(mode)
    if not re.match(r"^/dev/sd[a-z]+$|^/dev/nvme\d+n\d+$|^/dev/mmcblk\d+$", device):
        raise UpdateError(f"Ungültiger Gerätepfad: {device}")
    flag = "-i" if mode == "install" else "-u"
    script = ('cd "$1" || exit 90; printf "y\\ny\\n" | sh ./Ventoy2Disk.sh ' + flag + ' -s "$2"')
    cmd = ["pkexec", "/bin/sh", "-c", script, "sh", str(ventoy_dir), device]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    out = []
    for line in p.stdout:
        out.append(line)
        if log_cb:
            log_cb(line.rstrip())
    rc = p.wait()
    text = "".join(out)
    ok = rc == 0
    store.log("ventoy_" + mode, geraet=device, ergebnis="ok" if ok else f"FEHLER (Code {rc})",
              ausgabe=text[-2000:])
    if rc in (126, 127):
        raise UpdateError("Administratorrechte wurden nicht erteilt. Nichts wurde verändert.")
    if not ok:
        raise UpdateError("Ventoy2Disk meldet einen Fehler. Details im Update-Verlauf.")
    return text


def fresh_ventoy(serial, progress, message, cancel=None, path=None):
    """Richtet Ventoy neu ein und LÖSCHT dabei den Stick. Nur nach ausdrücklicher Bestätigung aufrufen."""
    from .sources import check_ventoy_latest

    def target():
        hits = [d for d in stick.usb_disks() if d["serial"] == serial]
        if not serial or len(hits) != 1 or (path and hits[0]["path"] != path):
            raise UpdateError("Der Stick ist nicht mehr eindeutig zu erkennen. Es wurde nichts gelöscht.")
        return hits[0]
    target()
    progress("Ventoy-Version ermitteln", 0, None)
    info = check_ventoy_latest()
    message(f"Offizielle Ventoy-Version: {info['version']}")
    vdir = prepare_ventoy(info, progress, cancel)
    message("Paket heruntergeladen, Prüfsumme bestätigt.")
    if cancel and cancel():
        raise Cancelled()
    disk = target()
    stick.unmount_all(disk)
    progress("Ventoy wird installiert (Passwortabfrage)", 0, None)
    run_ventoy2disk(vdir, "install", disk["path"], message)
    for _ in range(15):
        time.sleep(1)
        disk = stick.find_stick(serial)
        if disk and disk["is_ventoy"]:
            break
    if not disk or not disk["is_ventoy"]:
        raise UpdateError("Ventoy-Partitionen nach der Installation nicht erkannt. "
                          "Stick abziehen, wieder einstecken und erneut versuchen.")
    root = stick.data_mount(disk)
    stick.ensure_folders(root)
    stick.write_manifest(root, {})
    return disk, stick.ventoy_info(disk)


def needs_new_sb_key(old, new):
    """Ab Ventoy 1.1.13 muss für die UEFI CA 2023 ein neuer Schlüssel registriert werden."""
    return bool(old) and version_key(old) < version_key("1.1.13") <= version_key(new)


def backup_disk(disk, dest_root, progress=None):
    """Kopiert alle lesbaren Dateien der Partitionen in einen Ordner auf dem Rechner."""
    dest_root = Path(dest_root)
    copied = 0
    for i, p in enumerate(disk["partitions"], 1):
        if not p.get("fstype"):
            continue
        try:
            mp = stick.mount(p["path"], readonly=True)
        except stick.StickError:
            continue
        target = dest_root / f"Partition{i}_{p.get('label') or 'ohne_Name'}"
        if progress:
            progress(f"Sichere {p['path']}", 0, None)
        shutil.copytree(mp, target, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("System Volume Information", "$RECYCLE.BIN"))
        copied += 1
    return copied
