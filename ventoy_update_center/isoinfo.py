"""Schaut in ISO-Dateien hinein, die von Hand auf den Stick kopiert wurden. Liest nur wenige Kilobyte.
Windows: Produkt, Version, Build und Sprache stehen in sources/install.wim (oder .esd) und boot.wim."""
import re
import struct
from pathlib import Path

from . import store
from .i18n import tr

SECTOR = 2048
# Build -> Versionsname (Microsoft). Unbekannte Builds werden nur mit Nummer angezeigt.
WIN11 = {22000: "21H2", 22621: "22H2", 22631: "23H2", 26100: "24H2", 26200: "25H2"}
WIN10 = {19041: "2004", 19042: "20H2", 19043: "21H1", 19044: "21H2", 19045: "22H2"}


class _Udf:
    """Kleiner Leser für das UDF-Dateisystem von Windows-DVDs."""

    def __init__(self, f):
        self.f = f
        a = self._sec(256)
        if struct.unpack_from("<H", a)[0] != 2:
            raise ValueError("kein UDF")
        length, loc = struct.unpack_from("<II", a, 16)
        self.start, fsd = None, None
        for i in range(min(length // SECTOR, 64)):
            d = self._sec(loc + i)
            tag = struct.unpack_from("<H", d)[0]
            if tag == 5 and self.start is None:
                self.start = struct.unpack_from("<I", d, 188)[0]
            elif tag == 6:
                if struct.unpack_from("<I", d, 212)[0] != SECTOR or d[440] != 1:
                    raise ValueError("UDF-Variante nicht unterstützt")
                fsd = struct.unpack_from("<I", d, 252)[0]
            elif tag == 8:
                break
        if self.start is None or fsd is None:
            raise ValueError("UDF unvollständig")
        root = self._sec(self.start + fsd)
        if struct.unpack_from("<H", root)[0] != 256:
            raise ValueError("UDF-Wurzel fehlt")
        self.root = struct.unpack_from("<I", root, 404)[0]

    def _sec(self, n):
        self.f.seek(n * SECTOR)
        d = self.f.read(SECTOR)
        if len(d) != SECTOR:
            raise ValueError("Datei zu kurz")
        return d

    def _entry(self, block):
        """(Größe, Daten direkt oder None, [(Byteposition, Länge)])"""
        d = self._sec(self.start + block)
        tag = struct.unpack_from("<H", d)[0]
        if tag not in (261, 266):
            raise ValueError("kein Dateieintrag")
        kind = struct.unpack_from("<H", d, 34)[0] & 7
        size = struct.unpack_from("<Q", d, 56)[0]
        lea, lad = struct.unpack_from("<II", d, 168 if tag == 261 else 208)
        pos = (176 if tag == 261 else 216) + lea
        ad = d[pos:pos + lad]
        if kind == 3:
            return size, ad[:size], []
        step, out = (8 if kind == 0 else 16), []
        for i in range(0, len(ad) - step + 1, step):
            ln, blk = struct.unpack_from("<II", ad, i)
            if not ln & 0x3FFFFFFF:
                break
            out.append(((self.start + blk) * SECTOR, ln & 0x3FFFFFFF))
        return size, None, out

    def read(self, entry, offset, count):
        size, inline, extents = entry
        if inline is not None:
            return inline[offset:offset + count]
        out = b""
        count = min(count, max(size - offset, 0))
        for pos, ln in extents:
            if offset < ln and count:
                n = min(count, ln - offset)
                self.f.seek(pos + offset)
                out += self.f.read(n)
                offset, count = 0, count - n
            else:
                offset -= min(ln, offset)
        return out

    def _dir(self, block):
        e = self._entry(block)
        d, i, out = self.read(e, 0, min(e[0], 1 << 20)), 0, {}
        while i + 38 <= len(d) and struct.unpack_from("<H", d, i)[0] == 257:
            flags, lfi = d[i + 18], d[i + 19]
            icb, liu = struct.unpack_from("<I", d, i + 24)[0], struct.unpack_from("<H", d, i + 36)[0]
            raw = d[i + 38 + liu:i + 38 + liu + lfi]
            if raw and not flags & 12:   # nicht gelöscht, nicht „..“
                out[raw[1:].decode("utf-16-be" if raw[0] == 16 else "latin-1", "replace").lower()] = icb
            i += (38 + liu + lfi + 3) & ~3
        return out

    def find(self, *path):
        block = self.root
        for name in path:
            block = self._dir(block).get(name)
            if block is None:
                return None
        return self._entry(block)


def _wim_xml(udf, entry):
    h = udf.read(entry, 0, 208)
    if h[:8] != b"MSWIM\0\0\0":
        return ""
    size, off = struct.unpack_from("<Q", h, 72)[0] & (2 ** 56 - 1), struct.unpack_from("<Q", h, 80)[0]
    if not 0 < size < 4_000_000:
        return ""
    return udf.read(entry, off, size).decode("utf-16", "replace")


def _windows(f):
    udf = _Udf(f)
    if not udf.find("sources", "boot.wim") and not udf.find("bootmgr"):
        return None
    xml = ""
    for name in ("install.wim", "install.esd", "install.swm", "boot.wim"):
        e = udf.find("sources", name)
        xml = _wim_xml(udf, e) if e else ""
        if xml:
            break

    def tag(t):
        m = re.search(rf"<{t}>([^<]*)</{t}>", xml)
        return m.group(1).strip() if m else ""
    build = int(tag("BUILD")) if tag("BUILD").isdigit() else 0
    names = " ".join(re.findall(r"<(?:NAME|DISPLAYNAME)>([^<]*)<", xml))
    server = re.search(r"Server (\d{4}(?: R2)?)", names)
    old = re.search(r"Windows (7|8\.1|8|10|11)\b", names)
    if server:
        product, ver = f"Windows Server {server.group(1)}", ""
    elif build >= 22000:
        product, ver = "Windows 11", WIN11.get(build, "")
    elif build >= 10240:
        product, ver = "Windows 10", WIN10.get(build, "")
    else:
        product, ver = f"Windows {old.group(1)}" if old else "Windows", ""
    arch = {"0": "32 Bit", "9": "64 Bit", "12": "ARM64"}.get(tag("ARCH"), "")
    return {"kind": "windows", "product": product, "version": ver or (f"Build {build}" if build else "unbekannt"),
            "build": build, "lang": tag("LANGUAGE") or tag("DEFAULT"), "arch": arch}


def identify(path):
    """Ergebnis: {kind: 'windows'|'iso'|'unbekannt', ...}. Wirft nie."""
    try:
        with open(path, "rb") as f:
            try:
                w = _windows(f)
                if w:
                    return w
            except (ValueError, struct.error, IndexError, UnicodeError):
                pass
            f.seek(16 * SECTOR)
            d = f.read(SECTOR)
            if d[1:6] == b"CD001":
                return {"kind": "iso", "label": d[40:72].decode("ascii", "replace").strip(" \0")}
    except OSError:
        pass
    return {"kind": "unbekannt"}


def cached(root, image):
    """Wie identify, merkt sich das Ergebnis je Datei. image: Eintrag aus stick.list_images."""
    cache_file = store.DATA_DIR / "erkannt.json"
    key = f"{image['rel']}|{image['size']}|{int(image.get('mtime', 0))}"
    cache = store._read_json(cache_file, {})
    if key not in cache:
        cache[key] = identify(Path(root) / image["rel"].lstrip("/"))
        if len(cache) > 500:
            cache = dict(list(cache.items())[-250:])
        store._write_json(cache_file, cache)
    return cache[key]


def describe(info, name):
    """(Anzeigename, Version) für die Tabelle."""
    if info["kind"] == "windows":
        extra = ", ".join(x for x in (info["lang"], tr(info["arch"])) if x)
        return info["product"] + (f" ({extra})" if extra else ""), info["version"]
    return Path(name).stem, "-"
