"""Versionsprüfung über die offiziellen Quellen aus catalog.json."""
import hashlib
import json
import re
import threading
import time
import urllib.request
from pathlib import Path

from . import store

UA = "ventoy-update-center/1.0 (+lokal)"
CATALOG_FILE = Path(__file__).with_name("catalog.json")
USER_CATALOG = Path.home() / ".config/ventoy-update-center/catalog.local.json"
HEX64 = re.compile(r"^[0-9a-fA-F]{64}$")
DEFAULT_DROP = Path.home() / "Ventoy-Ablage"
IMAGE_EXT = (".iso", ".img", ".wim", ".vhd", ".vhdx", ".efi", ".vtoy")
OWN_FOLDER = "Eigene"
USER_CATALOG_ERROR = None   # Fehlermeldung, falls catalog.local.json nicht lesbar ist


class CheckError(Exception):
    pass


def _normalize(p):
    """Fehlende Felder in (selbst eingetragenen) Projekten ergänzen, damit nichts abstürzt."""
    p = dict(p)
    p.setdefault("homepage", "")
    p["folder"] = clean_folder(p.get("folder"))
    p.setdefault("filename_regex", "$^")
    p.setdefault("check", {"type": "manual", "reason": "Keine automatische Prüfung hinterlegt."})
    sb = p.get("secure_boot") or {}
    p["secure_boot"] = {"native": sb.get("native", "unbekannt"), "note": sb.get("note", "")}
    return p


def load_catalog():
    """Software-Liste: catalog.json plus eigene Einträge aus catalog.local.json."""
    global USER_CATALOG_ERROR
    with open(CATALOG_FILE, encoding="utf-8") as f:
        projects = json.load(f)["projects"]
    USER_CATALOG_ERROR = None
    # eigene Ergänzungen (gleiche id ersetzt den Standard-Eintrag)
    if USER_CATALOG.exists():
        try:
            with open(USER_CATALOG, encoding="utf-8") as f:
                extra = json.load(f).get("projects", [])
        except (OSError, ValueError, AttributeError) as e:
            USER_CATALOG_ERROR = f"{USER_CATALOG} ist nicht lesbar und wird ignoriert: {e}"
            extra = []
        ids = {p["id"]: i for i, p in enumerate(projects)}
        for p in extra:
            if not isinstance(p, dict) or not p.get("id") or not p.get("name"):
                continue
            p = dict(p, user_entry=True)
            if p["id"] in ids:
                projects[ids[p["id"]]] = p
            else:
                projects.append(p)
    return [_normalize(p) for p in projects]


# ---------------- Auswahl und eigene Images ----------------
def clean_folder(name):
    """Ordnername auf dem Stick: kein Pfad, keine Sonderfälle."""
    name = str(name or "").strip().replace("/", "-").replace("\\", "-")
    return name if name not in ("", ".", "..") else OWN_FOLDER


def own_project(path, name=None, folder=None, source="pfad"):
    """Eigenes Image auf dem Rechner als Projekt. source: 'pfad' (fest eingetragen) oder 'ablage'."""
    path = Path(path).expanduser().absolute()
    pid = "eigen-" + hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:10]
    return {
        "id": pid, "name": name or path.stem, "folder": clean_folder(folder),
        "homepage": path.parent.as_uri(),
        "filename_regex": "^" + re.escape(path.name) + "$",
        "check": {"type": "local", "path": str(path)},
        "secure_boot": {"native": "unbekannt", "note": "Eigenes Image"},
        "own": source,
    }


def drop_folder(cfg):
    return Path(cfg.get("drop_folder") or DEFAULT_DROP).expanduser()


def scan_drop_folder(cfg):
    """Dateien im Ablageordner. Liegt eine Datei in einem Unterordner (z.B. Linux), ist das der Zielordner."""
    base = drop_folder(cfg)
    out = []
    if not base.is_dir():
        return out
    for f in sorted(base.iterdir()):
        if f.name.startswith("."):
            continue
        if f.is_file() and f.name.lower().endswith(IMAGE_EXT):
            out.append(own_project(f, folder=OWN_FOLDER, source="ablage"))
        elif f.is_dir():
            for g in sorted(f.iterdir()):
                if g.is_file() and not g.name.startswith(".") and g.name.lower().endswith(IMAGE_EXT):
                    out.append(own_project(g, folder=f.name, source="ablage"))
    return out


def own_projects(cfg):
    out = [own_project(o["path"], o.get("name"), o.get("folder"), "pfad") for o in cfg.get("own_images", [])]
    seen = {p["id"] for p in out}
    out += [p for p in scan_drop_folder(cfg) if p["id"] not in seen]
    return out


def active_projects(cfg=None):
    """Was das Programm verwaltet: ausgewählte Einträge der Software-Liste plus eigene Images.
    selected_projects = None heißt: alle (Verhalten wie bisher)."""
    cfg = cfg or store.load_config()
    sel = cfg.get("selected_projects")
    cat = load_catalog()
    if sel is not None:
        cat = [p for p in cat if p["id"] in set(sel)]
    return cat + own_projects(cfg)


def all_projects(cfg=None):
    cfg = cfg or store.load_config()
    return load_catalog() + own_projects(cfg)


def glob_to_regex(pattern):
    """'clonezilla-live-*-amd64.iso' -> Regex; das erste * ist die Version."""
    parts = pattern.strip().split("*")
    rx = re.escape(parts[0])
    for i, part in enumerate(parts[1:]):
        rx += ("(?P<v>.+?)" if i == 0 else ".*") + re.escape(part)
    return "^" + rx + "$"


def add_catalog_entry(name, folder, homepage, pattern):
    """Neuen Eintrag in catalog.local.json schreiben (nur Hinweis + Link, keine automatische Prüfung)."""
    data = {"projects": []}
    if USER_CATALOG.exists():
        with open(USER_CATALOG, encoding="utf-8") as f:
            data = json.load(f)  # bei Fehler lieber abbrechen als die Datei zu überschreiben
    data.setdefault("projects", [])
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "eintrag"
    ids = {p["id"] for p in load_catalog()} | {p.get("id") for p in data["projects"]}
    pid, n = base, 2
    while pid in ids:
        pid, n = f"{base}-{n}", n + 1
    data["projects"].append({
        "id": pid, "name": name.strip(), "folder": clean_folder(folder), "homepage": homepage.strip(),
        "filename_regex": glob_to_regex(pattern) if pattern.strip() else "$^",
        "check": {"type": "manual",
                  "reason": "Selbst eingetragen. Neue Versionen auf der offiziellen Seite prüfen "
                            "und über „ISO manuell hinzufügen“ übernehmen."},
        "secure_boot": {"native": "unbekannt", "note": ""},
    })
    ensure_user_catalog()
    tmp = USER_CATALOG.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(USER_CATALOG)
    return pid


def ensure_user_catalog():
    """Legt catalog.local.json mit leerer Liste an, falls sie fehlt."""
    if not USER_CATALOG.exists():
        USER_CATALOG.parent.mkdir(parents=True, exist_ok=True)
        USER_CATALOG.write_text(json.dumps({
            "_info": "Eigene Einträge für die Software-Liste. Aufbau siehe ANLEITUNG-Programm.md, Abschnitt 7.",
            "projects": []}, ensure_ascii=False, indent=2), encoding="utf-8")
    return USER_CATALOG


_HASH_LOCK = threading.Lock()


def cached_sha256(path):
    """SHA256 einer lokalen Datei; wird nur neu berechnet, wenn sich Größe oder Änderungszeit ändern."""
    cache_file = store.DATA_DIR / "hash_cache.json"
    st = path.stat()
    sig = [st.st_size, st.st_mtime_ns]
    with _HASH_LOCK:
        e = store._read_json(cache_file, {}).get(str(path))
    if e and e.get("sig") == sig:
        return e["sha256"]
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(b)
    digest = h.hexdigest()
    with _HASH_LOCK:
        cache = store._read_json(cache_file, {})
        cache[str(path)] = {"sig": sig, "sha256": digest}
        store._write_json(cache_file, cache)
    return digest


def http_get(url, timeout=30):
    """Liefert (text, endgültige_url). Wirft CheckError bei Problemen."""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(8 * 1024 * 1024)
            return raw.decode("utf-8", "replace"), r.geturl()
    except Exception as e:  # noqa: BLE001
        raise CheckError(f"Quelle nicht erreichbar: {url} ({e})") from e


def version_key(v):
    """'26.04.1' -> (26, 4, 1); '9.2-1' -> (9, 2, 1); '2026.3a' -> (2026, 3, 'a')."""
    parts = re.findall(r"\d+|[a-zA-Z]+", str(v))
    return tuple((0, int(p)) if p.isdigit() else (-1, p) for p in parts)


def is_newer(candidate, installed):
    if not installed:
        return True
    return version_key(candidate) > version_key(installed)


def parse_sums(text, single_file=None):
    """Liest SHA256-Listen im GNU-Format ('hash  datei', 'hash *datei')
    und BSD-Format ('SHA256 (datei) = hash'). Ergebnis: {dateiname: hash}."""
    result = {}
    in_sha256 = True  # ohne Abschnittsüberschriften gilt alles als SHA256
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            # Dateien mit mehreren Verfahren (z.B. GParted: SHA256SUMS, B3SUMS ...): nur SHA256-Abschnitt lesen.
            # BLAKE3 und SHA3-256 sind ebenfalls 64 Zeichen lang und dürfen nicht verwechselt werden.
            head = line.upper().replace("-", "")
            algos = ("MD5", "SHA1", "SHA224", "SHA256", "SHA384", "SHA512", "B2", "B3", "BLAKE", "SHA3", "CRC")
            if any(x in head for x in algos):
                in_sha256 = "SHA256" in head and "SHA3" not in head
            continue
        if not in_sha256:
            continue
        m = re.match(r"^SHA256 \((.+)\) = ([0-9a-fA-F]{64})$", line)
        if m:
            result[m.group(1)] = m.group(2).lower()
            continue
        parts = line.split()
        if parts and HEX64.match(parts[0]):
            if len(parts) >= 2:
                name = parts[-1].lstrip("*").split("/")[-1]
                result[name] = parts[0].lower()
            elif single_file:
                result[single_file] = parts[0].lower()
    return result


def _fmt(tpl, **kw):
    return tpl.format(**kw) if tpl else None


def _best_from_sums(sums, file_regex):
    rx = re.compile(file_regex)
    best = None
    for name, h in sums.items():
        m = rx.match(name)
        if m and (best is None or version_key(m.group("v")) > version_key(best[0])):
            best = (m.group("v"), name, h)
    return best


def _result(project, version, file, url, sha256, final_urls=(), size=None, note=None):
    chk = project["check"]
    target = _fmt(chk.get("target_name"), v=version, file=file) or file
    insecure = any(u and u.startswith("http://") for u in final_urls)
    return {
        "status": "ok",
        "version": version,
        "file": file,
        "target_name": target,
        "url": url,
        "sha256": sha256,
        "size": size,
        "archive": chk.get("archive"),
        "member_regex": chk.get("member_regex"),
        "checksum_insecure": insecure,
        "note": note,
    }


def check_sums_file(p):
    c = p["check"]
    text, final = http_get(c["sums_url"])
    best = _best_from_sums(parse_sums(text), c["file_regex"])
    if not best:
        raise CheckError("Keine passende Datei in der offiziellen Prüfsummenliste gefunden.")
    v, name, h = best
    return _result(p, v, name, _fmt(c["download_url"], file=name, v=v), h, [final])


def check_dir_then_sums(p):
    c = p["check"]
    index, _ = http_get(c["index_url"])
    dirs = sorted({m.group("v") for m in re.finditer(c["dir_regex"], index)},
                  key=version_key, reverse=True)
    if not dirs:
        raise CheckError("Keine Versionsverzeichnisse auf der offiziellen Seite gefunden.")
    last_err = None
    for d in dirs[:3]:  # neuestes Verzeichnis kann noch unvollständig sein
        try:
            text, final = http_get(_fmt(c["sums_url"], dir=d))
        except CheckError as e:
            last_err = e
            continue
        best = _best_from_sums(parse_sums(text, _fmt(c.get("single_file"), dir=d)), c["file_regex"])
        if best:
            v, name, h = best
            return _result(p, v, name, _fmt(c["download_url"], dir=d, file=name, v=v), h, [final])
    raise last_err or CheckError("Keine passende Datei mit Prüfsumme gefunden.")


def check_fedora_json(p):
    c = p["check"]
    text, _ = http_get(c["url"])
    try:
        entries = json.loads(text)
    except ValueError as e:
        raise CheckError("releases.json nicht lesbar.") from e
    best = None
    for e in entries:
        if (e.get("variant") == c["variant"] and e.get("arch") == c["arch"]
                and str(e.get("version", "")).isdigit() and str(e.get("link", "")).endswith(".iso")
                and "/test/" not in e.get("link", "") and HEX64.match(e.get("sha256", ""))):
            if best is None or int(e["version"]) > int(best["version"]):
                best = e
    if not best:
        raise CheckError("Keine stabile Version in releases.json gefunden.")
    name = best["link"].rsplit("/", 1)[-1]
    m = re.match(p["filename_regex"], name)
    v = m.group("v") if m else best["version"]
    size = int(best["size"]) if str(best.get("size", "")).isdigit() else None
    return _result(p, v, name, best["link"], best["sha256"].lower(), size=size)


def check_github_release(p):
    c = p["check"]
    text, _ = http_get(f"https://api.github.com/repos/{c['repo']}/releases/latest")
    rel = json.loads(text)
    rx = re.compile(c["asset_regex"])
    cands = []
    for a in rel.get("assets", []):
        m = rx.match(a["name"])
        if m:
            cands.append((m.groupdict().get("variant") or "", m.group("v"), a))
    if not cands:
        raise CheckError("Kein passendes ISO im neuesten offiziellen Release.")
    # Bei mehreren Varianten (z.B. Ubuntu-Basis) die alphabetisch letzte = neueste Basis
    variant, v, asset = sorted(cands, key=lambda x: x[0])[-1]
    sums = {}
    crx = re.compile(c.get("checksum_asset_regex", "(?i)sha256"))
    for a in rel.get("assets", []):
        if crx.search(a["name"]) and a["size"] < 1024 * 1024:
            t, _ = http_get(a["browser_download_url"])
            sums.update(parse_sums(t))
    sums.update({k: v2 for k, v2 in parse_sums(rel.get("body") or "").items() if k not in sums})
    return _result(p, v, asset["name"], asset["browser_download_url"], sums.get(asset["name"]),
                   size=asset.get("size"))


def check_page_regex(p):
    c = p["check"]
    text, final = http_get(c["url"])
    versions = [m.group("v") for m in re.finditer(c["version_regex"], text)]
    if not versions:
        raise CheckError("Version auf der offiziellen Seite nicht gefunden (Seite geändert?).")
    v = max(versions, key=version_key)
    h = None
    if c.get("sha256_regex"):
        m = re.search(c["sha256_regex"], text)
        if not m:
            raise CheckError("Prüfsumme auf der offiziellen Seite nicht gefunden (Seite geändert?).")
        h = m.group("h").lower()
    url = _fmt(c["download_url"], v=v)
    return _result(p, v, url.rsplit("/", 1)[-1], url, h, [final])


def check_local(p):
    """Eigenes Image: Stand ist die Änderungszeit der Datei, Prüfsumme wird lokal berechnet."""
    path = Path(p["check"]["path"])
    if not path.is_file():
        raise CheckError(f"Datei nicht gefunden: {path}")
    st = path.stat()
    v = time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))
    res = _result(p, v, path.name, str(path), cached_sha256(path), size=st.st_size,
                  note=f"Eigene Datei: {path}")
    res["local"] = True
    return res


CHECKERS = {
    "local": check_local,
    "sums_file": check_sums_file,
    "dir_then_sums": check_dir_then_sums,
    "fedora_json": check_fedora_json,
    "github_release": check_github_release,
    "page_regex": check_page_regex,
}


def check_project(p):
    t = p["check"]["type"]
    if t == "manual":
        return {"status": "manual", "note": p["check"].get("reason")}
    try:
        return CHECKERS[t](p)
    except CheckError as e:
        return {"status": "error", "note": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"status": "error", "note": f"Unerwarteter Fehler: {e}"}


# ---------------- Ventoy selbst ----------------
def check_ventoy_latest():
    text, _ = http_get("https://api.github.com/repos/ventoy/Ventoy/releases/latest")
    rel = json.loads(text)
    ver = rel["tag_name"].lstrip("v")
    tar = next((a for a in rel["assets"] if a["name"] == f"ventoy-{ver}-linux.tar.gz"), None)
    if not tar:
        raise CheckError("Linux-Paket im offiziellen Ventoy-Release nicht gefunden.")
    sums = parse_sums(rel.get("body") or "")
    for a in rel["assets"]:
        if a["name"] == "sha256.txt":
            t, _ = http_get(a["browser_download_url"])
            sums.update(parse_sums(t))
    h = sums.get(tar["name"])
    if not h:
        raise CheckError("Keine offizielle Prüfsumme für das Ventoy-Paket gefunden.")
    return {"version": ver, "url": tar["browser_download_url"], "file": tar["name"],
            "sha256": h, "notes_url": rel.get("html_url")}
