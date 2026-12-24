"""Auswahl und eigene Projekte in eine Datei speichern und auf einem anderen Rechner laden.
Nicht enthalten: Stick-Zuordnung, eigene ISO-Dateien, Verlauf und Messwerte."""
import json
import re
from pathlib import Path

from . import __version__, sources, store
from .i18n import tr

FORMAT = "ventoy-update-center-einstellungen"
FLAGS = ("weekly_check", "auto_download", "keep_old_versions")


def export(path):
    cfg = store.load_config()
    data = {"format": FORMAT, "stand": 1, "programm": __version__,
            "auswahl": sorted(sources.selected_ids(cfg)),
            "eigene_projekte": sources._read_user_catalog()["projects"],
            "einstellungen": {k: bool(cfg.get(k)) for k in FLAGS}}
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def _urls(node):
    if isinstance(node, dict):
        for v in node.values():
            yield from _urls(v)
    elif isinstance(node, list):
        for v in node:
            yield from _urls(v)
    elif isinstance(node, str) and re.match(r"(?i)[a-z][a-z0-9+.-]*://", node):
        yield node


def read(path):
    """Liest und prüft eine Datei. Wirft ValueError mit verständlichem Text."""
    p = Path(path)
    if p.stat().st_size > 5_000_000:
        raise ValueError(tr("Die Datei ist zu groß für eine Einstellungsdatei."))
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        raise ValueError(tr("Das ist keine lesbare Einstellungsdatei.")) from e
    if not isinstance(d, dict) or d.get("format") != FORMAT:
        raise ValueError(tr("Das ist keine Einstellungsdatei des Ventoy Update Centers."))
    if d.get("stand") != 1:
        raise ValueError(tr("Die Datei stammt aus einer neueren Programmversion. Bitte zuerst das Programm "
        "aktualisieren."))
    sel, own, flags = d.get("auswahl"), d.get("eigene_projekte"), d.get("einstellungen")
    if (not isinstance(sel, list) or not all(isinstance(x, str) for x in sel) or not isinstance(own, list)
            or not isinstance(flags, dict)):
        raise ValueError(tr("Die Einstellungsdatei ist unvollständig."))
    for e in own:
        if (not isinstance(e, dict) or not isinstance(e.get("id"), str) or not e["id"]
                or not isinstance(e.get("name"), str) or not e["name"].strip()
                or not isinstance(e.get("check", {}), dict) or e.get("own")
                or (e.get("check") or {}).get("type", "manual") not in {*sources.CHECKERS, "manual"} - {"local"}):
            raise ValueError(tr("Ein eigenes Projekt in der Datei ist fehlerhaft."))
        if any(not u.startswith("https://") for u in _urls(e)):
            raise ValueError(tr("„{0}“ enthält eine unsichere Adresse (nicht https). Nichts übernommen.", e['name']))
        for k, v in [("filename_regex", e.get("filename_regex")), *(e.get("check") or {}).items()]:
            if k.endswith("regex") and v:
                try:
                    re.compile(v)
                except (re.error, TypeError) as err:
                    raise ValueError(tr("„{0}“ enthält ein fehlerhaftes Suchmuster.", e['name'])) from err
    return d


def apply(d):
    """Übernimmt eine geprüfte Datei. Vorhandene eigene Projekte bleiben, gleiche Kennungen werden ersetzt."""
    user = sources._read_user_catalog()
    new = {e["id"]: e for e in d["eigene_projekte"]}
    user["projects"] = [e for e in user["projects"] if e.get("id") not in new] + list(new.values())
    sources._write_user_catalog(user)
    known = {p["id"] for p in sources.load_catalog()}
    cfg = store.load_config()
    cfg["selected_projects"] = [x for x in d["auswahl"] if x in known]
    cfg.update({k: bool(d["einstellungen"].get(k, cfg.get(k))) for k in FLAGS})
    store.save_config(cfg)
    return [x for x in d["auswahl"] if x not in known]
