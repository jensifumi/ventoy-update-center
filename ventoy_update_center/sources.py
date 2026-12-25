"""Versionsprüfung über die offiziellen Quellen aus catalog.json."""
import hashlib
import html
import json
import re
import threading
import time
import urllib.parse
import urllib.request
from email.utils import parsedate_to_datetime
from pathlib import Path

from . import store
from .i18n import tr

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
    p.setdefault("check", {"type": "manual", "reason": tr("Keine automatische Prüfung hinterlegt.")})
    sb = p.get("secure_boot") or {}
    p["secure_boot"] = {"native": sb.get("native", "unbekannt"), "note": tr(sb.get("note", ""))}
    if p["check"].get("reason"):
        p["check"] = dict(p["check"], reason=tr(p["check"]["reason"]))
    if p.get("warning"):
        p["warning"] = tr(str(p["warning"]))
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
            USER_CATALOG_ERROR = tr("{0} ist nicht lesbar und wird ignoriert: {1}", USER_CATALOG, e)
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
    # Mitgelieferte Namen übersetzen, selbst eingetragene nie
    return [_normalize(p if p.get("user_entry") else dict(p, name=tr(p["name"]))) for p in projects]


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
        "secure_boot": {"native": "unbekannt", "note": tr("Eigenes Image")},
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
    selected_projects = None heißt: alle Standard-Einträge."""
    cfg = cfg or store.load_config()
    cat = load_catalog()
    sel = selected_ids(cfg, cat)
    return [p for p in cat if p["id"] in sel] + own_projects(cfg)


def selected_ids(cfg, catalog=None):
    """IDs der angehakten Einträge. Ohne gespeicherte Auswahl: alle außer denen mit "optional"."""
    sel = cfg.get("selected_projects")
    if sel is not None:
        return set(sel)
    return {p["id"] for p in (catalog or load_catalog()) if not p.get("optional")}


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


def _read_user_catalog():
    data = {"projects": []}
    if USER_CATALOG.exists():
        with open(USER_CATALOG, encoding="utf-8") as f:
            data = json.load(f)  # bei Fehler lieber abbrechen als die Datei zu überschreiben
    data.setdefault("projects", [])
    return data


def _write_user_catalog(data):
    ensure_user_catalog()
    tmp = USER_CATALOG.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(USER_CATALOG)


def save_user_project(name, folder, link, pattern, pid=None):
    """Eigenes Projekt anlegen oder (mit pid) ändern. Mit Link und Dateiname wird es automatisch geprüft."""
    data = _read_user_catalog()
    name, link, pattern = name.strip(), link.strip(), pattern.strip()
    rx = glob_to_regex(pattern) if pattern else "$^"
    if link and pattern:
        check = {"type": "auto_link", "url": link, "file_regex": rx}
    else:
        check = {"type": "manual", "reason": "Kein Update-Link eingetragen. Neue Versionen über "
                                             "„ISO manuell hinzufügen“ übernehmen."}
    entry = {"id": pid, "name": name, "folder": clean_folder(folder), "homepage": link,
             "filename_regex": rx, "pattern": pattern, "check": check,
             "secure_boot": {"native": "unbekannt", "note": "Selbst eingetragen"}}
    if pid:
        for i, p in enumerate(data["projects"]):
            if p.get("id") == pid:
                data["projects"][i] = entry
                break
        else:
            raise ValueError(tr("Der Eintrag wurde nicht gefunden."))
    else:
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "eintrag"
        ids = {p["id"] for p in load_catalog()} | {p.get("id") for p in data["projects"]}
        pid, n = base, 2
        while pid in ids:
            pid, n = f"{base}-{n}", n + 1
        entry["id"] = pid
        data["projects"].append(entry)
    _write_user_catalog(data)
    return pid


def delete_user_project(pid):
    data = _read_user_catalog()
    data["projects"] = [p for p in data["projects"] if p.get("id") != pid]
    _write_user_catalog(data)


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
        raise CheckError(tr("Quelle nicht erreichbar: {0} ({1})", url, e)) from e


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
        raise CheckError(tr("Keine passende Datei in der offiziellen Prüfsummenliste gefunden."))
    v, name, h = best
    return _result(p, v, name, _fmt(c["download_url"], file=name, v=v), h, [final])


def check_dir_then_sums(p):
    c = p["check"]
    index, _ = http_get(c["index_url"])
    dirs = sorted({m.group("v") for m in re.finditer(c["dir_regex"], index)},
                  key=version_key, reverse=True)
    if not dirs:
        raise CheckError(tr("Keine Versionsverzeichnisse auf der offiziellen Seite gefunden."))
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
    raise last_err or CheckError(tr("Keine passende Datei mit Prüfsumme gefunden."))


def check_fedora_json(p):
    c = p["check"]
    text, _ = http_get(c["url"])
    try:
        entries = json.loads(text)
    except ValueError as e:
        raise CheckError(tr("releases.json nicht lesbar.")) from e
    best = None
    for e in entries:
        if (e.get("variant") == c["variant"] and e.get("arch") == c["arch"]
                and str(e.get("version", "")).isdigit() and str(e.get("link", "")).endswith(".iso")
                and "/test/" not in e.get("link", "") and HEX64.match(e.get("sha256", ""))):
            if best is None or int(e["version"]) > int(best["version"]):
                best = e
    if not best:
        raise CheckError(tr("Keine stabile Version in releases.json gefunden."))
    name = best["link"].rsplit("/", 1)[-1]
    m = re.match(p["filename_regex"], name)
    v = m.group("v") if m else best["version"]
    size = int(best["size"]) if str(best.get("size", "")).isdigit() else None
    return _result(p, v, name, best["link"], best["sha256"].lower(), size=size)


def _newest_prerelease(c):
    """Projekte, die nur Vorabversionen veröffentlichen ("prerelease": true). Dort gibt es kein "latest".
    Gesucht ist das Release mit der höchsten Version im Tag, das eine passende Datei enthält."""
    text, _ = http_get(f"https://api.github.com/repos/{c['repo']}/releases?per_page=100")
    best = None
    for rel in json.loads(text):
        m = re.match(c["tag_regex"], rel.get("tag_name") or "")
        if (not m or rel.get("draft")
                or not any(re.match(c["asset_regex"], a["name"]) for a in rel.get("assets", []))):
            continue
        if best is None or version_key(m.group("v")) > version_key(best[0]):
            best = (m.group("v"), rel)
    if not best:
        raise CheckError(tr("Kein passendes ISO im neuesten offiziellen Release."))
    return best


def check_github_release(p):
    c = p["check"]
    tag_version = None
    if c.get("prerelease"):
        tag_version, rel = _newest_prerelease(c)
    else:
        text, _ = http_get(f"https://api.github.com/repos/{c['repo']}/releases/latest")
        rel = json.loads(text)
    rx = re.compile(c["asset_regex"])
    cands = []
    for a in rel.get("assets", []):
        m = rx.match(a["name"])
        if m:
            cands.append((m.groupdict().get("variant") or "", tag_version or m.group("v"), a))
    if not cands:
        raise CheckError(tr("Kein passendes ISO im neuesten offiziellen Release."))
    # Bei mehreren Varianten (z.B. Ubuntu-Basis) die alphabetisch letzte = neueste Basis
    variant, v, asset = sorted(cands, key=lambda x: x[0])[-1]
    sums = {}
    crx = re.compile(c.get("checksum_asset_regex", "(?i)sha256"))
    for a in rel.get("assets", []):
        if crx.search(a["name"]) and a["size"] < 1024 * 1024:
            t, _ = http_get(a["browser_download_url"])
            sums.update(parse_sums(t))
    sums.update({k: v2 for k, v2 in parse_sums(rel.get("body") or "").items() if k not in sums})
    # Ohne Prüfsummendatei: GitHub nennt zu jeder Datei selbst einen SHA256-Wert
    d = str(asset.get("digest") or "")
    digest = d[7:].lower() if d.startswith("sha256:") and HEX64.match(d[7:]) else None
    return _result(p, v, asset["name"], asset["browser_download_url"], sums.get(asset["name"]) or digest,
                   size=asset.get("size"))


def check_page_regex(p):
    c = p["check"]
    text, final = http_get(c["url"])
    versions = [m.group("v") for m in re.finditer(c["version_regex"], text)]
    if not versions:
        raise CheckError(tr("Version auf der offiziellen Seite nicht gefunden (Seite geändert?)."))
    v = max(versions, key=version_key)
    h = None
    if c.get("sha256_regex"):
        m = re.search(c["sha256_regex"], text)
        if not m:
            raise CheckError(tr("Prüfsumme auf der offiziellen Seite nicht gefunden (Seite geändert?)."))
        h = m.group("h").lower()
    url = _fmt(c["download_url"], v=v)
    return _result(p, v, url.rsplit("/", 1)[-1], url, h, [final])


# ---------------- Selbst eingetragener Update-Link ----------------
_IMG_TOKEN = re.compile(r"""[^\s"'<>()|\\,=]+?\.(?:iso|img)(?!\.?[\w-])(?:/download)?""", re.I)
_UNSTABLE = re.compile(r"(?i)(?:^|[^a-z])(?:alpha|beta|rc|test|testing|dev|nightly|daily|snapshot)(?![a-z])")
_VERSION = re.compile(r"(?<![A-Za-z0-9])v?(\d+(?:[._-]\d+)*[a-z]?)(?![A-Za-z0-9])")
_GITHUB = re.compile(r"^https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/releases(?:/latest)?)?/?$")


def pattern_from_name(name):
    """'tails-amd64-7.6.iso' -> 'tails-amd64-*.iso'. Ohne erkennbare Version bleibt der Name."""
    stem, dot, ext = name.rpartition(".")
    masked = re.sub(r"(?i)x86[_-]64|x86|amd64|arm64|i[3-6]86|(?:64|32)-?bit", lambda m: "x" * len(m.group(0)), stem)
    hits = list(_VERSION.finditer(masked))
    if not hits:
        return name
    m = max(hits, key=lambda h: len(h.group(1)))
    return stem[:m.start(1)] + "*" + stem[m.end(1):] + dot + ext


def _file_of(url):
    path = urllib.parse.urlsplit(url).path
    if path.endswith("/download"):   # SourceForge
        path = path[:-len("/download")]
    return urllib.parse.unquote(path.rsplit("/", 1)[-1])


def _sourceforge(url, base):
    """SourceForge nennt in seinen Seiten auch bloße Pfade. Daraus die offizielle Download-Adresse bilden."""
    m = re.match(r"https://sourceforge\.net/projects/([^/]+)/files/", base)
    if not m or not url.startswith("https://sourceforge.net/"):
        return url
    path = re.sub(r"^/projects/[^/]+/files/", "/", urllib.parse.urlsplit(url).path)
    if path.endswith("/download"):
        path = path[:-len("/download")]
    return f"https://downloads.sourceforge.net/project/{m.group(1)}{path}"


def _json_hashes(node, out):
    """Prüfsummen aus JSON: Objekte, die eine Datei und daneben einen sha256-Wert nennen (z.B. Tails)."""
    if isinstance(node, dict):
        h = node.get("sha256") or node.get("sha_sum") or node.get("sha256sum")
        if isinstance(h, str) and HEX64.match(h):
            for v in node.values():
                if isinstance(v, str) and v.lower().endswith((".iso", ".img")):
                    out[_file_of(v)] = h.lower()
        for v in node.values():
            _json_hashes(v, out)
    elif isinstance(node, list):
        for v in node:
            _json_hashes(v, out)


def _images_in(text, base):
    """Alle ISO/IMG-Dateien, die in einem Text (Webseite, Verzeichnis, Prüfsummenliste, JSON) vorkommen."""
    found, sums = {}, parse_sums(text)
    try:
        _json_hashes(json.loads(text), sums)
    except ValueError:
        pass
    for m in _IMG_TOKEN.finditer(html.unescape(text)):
        token = m.group(0).lstrip("*")
        if base.startswith("https://sourceforge.net/projects/") and not token.startswith(("http", "/")):
            token = "/" + token   # vollständiger Pfad im Projekt, nicht relativ zur Seite
        url = _sourceforge(urllib.parse.urljoin(base, token), base)
        name = _file_of(url)
        if name.startswith(".") or "/" in name or "\\" in name or not url.startswith("https://"):
            continue
        # Ein echter Link (mit Pfad) ist verlässlicher als der bloße Dateiname im Text
        if name not in found or "/" in m.group(0) and "/" not in found[name]["raw"]:
            found[name] = {"name": name, "url": url, "raw": m.group(0), "size": None}
    for name, f in found.items():
        f["sha256"] = sums.get(name)
    return found


def _head(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA}, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.headers
    except Exception as e:  # noqa: BLE001
        raise CheckError(tr("Datei nicht erreichbar: {0} ({1})", url, e)) from e


def find_images(link):
    """Sucht hinter einem Update-Link nach ISO/IMG-Dateien. Der Link darf sein: ein GitHub-Projekt,
    eine Download-Seite, ein Verzeichnis (auch mit Versionsordnern), eine Prüfsummenliste, eine
    JSON-Datei oder direkt die Datei. Ergebnis: Liste {name, url, sha256, size, date}."""
    link = link.strip()
    if not link.startswith("https://"):
        raise CheckError(tr("Der Update-Link muss mit https:// beginnen."))
    gh = _GITHUB.match(link)
    if gh:
        text, _ = http_get(f"https://api.github.com/repos/{gh.group(1)}/{gh.group(2)}/releases/latest")
        rel = json.loads(text)
        out, sums = [], parse_sums(rel.get("body") or "")
        for a in rel.get("assets", []):
            if re.search(r"(?i)sha256", a["name"]) and a.get("size", 0) < 1024 * 1024:
                sums.update(parse_sums(http_get(a["browser_download_url"])[0]))
        for a in rel.get("assets", []):
            if a["name"].lower().endswith((".iso", ".img")):
                d = str(a.get("digest") or "")
                h = d[7:].lower() if d.startswith("sha256:") and HEX64.match(d[7:]) else sums.get(a["name"])
                out.append({"name": a["name"], "url": a["browser_download_url"], "sha256": h,
                            "size": a.get("size"), "date": str(rel.get("published_at") or "")[:10] or None})
        if not out:
            raise CheckError(tr("Im neuesten GitHub-Release gibt es keine ISO- oder IMG-Datei."))
        return out
    if _file_of(link).lower().endswith((".iso", ".img")):
        h = _head(link)
        size = h.get("Content-Length")
        try:
            date = parsedate_to_datetime(h.get("Last-Modified")).strftime("%Y-%m-%d")
        except (TypeError, ValueError):
            date = None
        f = {"name": _file_of(link), "url": link, "date": date, "sha256": None,
             "size": int(size) if size and size.isdigit() else None}
        f["sha256"] = _neighbour_sum(f)
        return [f]
    text, final = http_get(link)
    base = final if final.startswith("https://") else link
    found = _images_in(text, base)
    if not found:   # Verzeichnis mit Versionsordnern: die neuesten Ordner ansehen
        here = urllib.parse.urlsplit(base)
        dirs = {}
        for m in re.finditer(r"""href=["']([^"'?#]+/)["']""", html.unescape(text)):
            u = urllib.parse.urljoin(base, m.group(1))
            t = urllib.parse.urlsplit(u)
            v = _VERSION.search(urllib.parse.unquote(t.path.rstrip("/").rsplit("/", 1)[-1]))
            if v and t.scheme == "https" and t.netloc == here.netloc and t.path.startswith(here.path) \
                    and t.path != here.path and not _UNSTABLE.search(m.group(1)):
                dirs[u] = v.group(1)
        for u in sorted(dirs, key=lambda x: version_key(dirs[x]), reverse=True)[:3]:
            try:
                sub, f2 = http_get(u)
            except CheckError:
                continue
            for name, f in _images_in(sub, f2 if f2.startswith("https://") else u).items():
                found.setdefault(name, f)
    if not found:
        raise CheckError(tr("Hinter dem Update-Link wurde keine ISO- oder IMG-Datei gefunden."))
    return [{"name": f["name"], "url": f["url"], "sha256": f["sha256"], "size": f["size"], "date": None}
            for f in found.values()]


def _neighbour_sum(f):
    """Prüfsummendatei im selben Verzeichnis suchen."""
    folder = f["url"].split("?")[0].rsplit("/", 1)[0] + "/"
    if f["url"].endswith("/download"):
        return None
    for name in (f["name"] + ".sha256", "SHA256SUMS", "sha256sum.txt", "SHA256SUMS.txt", f["name"] + ".sha256sum",
                 f["name"] + "-CHECKSUM", "CHECKSUM", "sha256sums.txt", f["name"] + ".sha256.txt"):
        try:
            text, _ = http_get(folder + urllib.parse.quote(name), timeout=15)
        except CheckError:
            continue
        if text.lstrip()[:1] == "<":   # Fehlerseite statt Prüfsummen
            continue
        got = parse_sums(text, f["name"])
        h = got.get(f["name"])
        if not h and name.startswith(f["name"]) and len(got) == 1:
            h = next(iter(got.values()))   # eigene Prüfsummendatei, nennt aber den ausführlichen Dateinamen
        if h:
            return h
    return None


def check_auto_link(p):
    c = p["check"]
    rx = re.compile(c["file_regex"])
    best = None
    for f in find_images(c["url"]):
        m = rx.match(f["name"])
        if not m:
            continue
        v = m.groupdict().get("v")
        if v is not None and (not re.match(r"v?\d", v) or _UNSTABLE.search(v)):
            continue   # Vorabversionen und zufällige Treffer
        v = v or f["date"] or "unbekannt"
        if best is None or version_key(v) > version_key(best[0]):
            best = (v, f)
    if not best:
        raise CheckError(tr("Hinter dem Update-Link liegt keine Datei, die zum eingetragenen Dateinamen passt."))
    v, f = best
    if v == "unbekannt":   # Dateiname ohne Version: Datum der Datei auf dem Server
        try:
            v = parsedate_to_datetime(_head(f["url"]).get("Last-Modified")).strftime("%Y-%m-%d")
        except (CheckError, TypeError, ValueError):
            pass
    if v == "unbekannt":
        raise CheckError(tr("Weder der Dateiname noch der Server nennt eine Version oder ein Datum."))
    h = f["sha256"] or _neighbour_sum(f)
    return _result(p, v, f["name"], f["url"], h, size=f["size"],
                   note=None if h else tr("Keine Prüfsumme neben der Datei gefunden."))


def check_local(p):
    """Eigenes Image: Stand ist die Änderungszeit der Datei, Prüfsumme wird lokal berechnet."""
    path = Path(p["check"]["path"])
    if not path.is_file():
        raise CheckError(tr("Datei nicht gefunden: {0}", path))
    st = path.stat()
    v = time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))
    res = _result(p, v, path.name, str(path), cached_sha256(path), size=st.st_size,
                  note=tr("Eigene Datei: {0}", path))
    res["local"] = True
    return res


CHECKERS = {
    "local": check_local,
    "sums_file": check_sums_file,
    "dir_then_sums": check_dir_then_sums,
    "fedora_json": check_fedora_json,
    "github_release": check_github_release,
    "page_regex": check_page_regex,
    "auto_link": check_auto_link,
}


def _remote_size(url):
    """Dateigröße beim Server erfragen. Nur für die Anzeige: ohne Antwort bleibt sie leer."""
    try:
        h = _head(url, timeout=12)
        n = h.get("Content-Length") or ""
        if n.isdigit() and int(n) > 0 and not (h.get("Content-Type") or "").lower().startswith("text/html"):
            return int(n)
    except CheckError:
        pass
    return None


def check_project(p):
    t = p["check"]["type"]
    if t == "manual":
        return {"status": "manual", "note": p["check"].get("reason")}
    try:
        res = CHECKERS[t](p)
        if res.get("status") == "ok" and not res.get("size") and str(res.get("url", "")).startswith("http"):
            res["size"] = _remote_size(res["url"])
        return res
    except CheckError as e:
        return {"status": "error", "note": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"status": "error", "note": tr("Unerwarteter Fehler: {0}", e)}


# ---------------- Ventoy selbst ----------------
def check_ventoy_latest():
    text, _ = http_get("https://api.github.com/repos/ventoy/Ventoy/releases/latest")
    rel = json.loads(text)
    ver = rel["tag_name"].lstrip("v")
    tar = next((a for a in rel["assets"] if a["name"] == f"ventoy-{ver}-linux.tar.gz"), None)
    if not tar:
        raise CheckError(tr("Linux-Paket im offiziellen Ventoy-Release nicht gefunden."))
    sums = parse_sums(rel.get("body") or "")
    for a in rel["assets"]:
        if a["name"] == "sha256.txt":
            t, _ = http_get(a["browser_download_url"])
            sums.update(parse_sums(t))
    h = sums.get(tar["name"])
    if not h:
        raise CheckError(tr("Keine offizielle Prüfsumme für das Ventoy-Paket gefunden."))
    return {"version": ver, "url": tar["browser_download_url"], "file": tar["name"],
            "sha256": h, "notes_url": rel.get("html_url")}
