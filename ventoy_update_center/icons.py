"""Symbole der Programme: das offizielle Favicon von der Webseite des Programms (wie bei Lesezeichen im Browser).
Bis es geladen ist, oder wenn es keins gibt: farbiges Feld mit Kürzel.
Die Favicons liegen nur im Zwischenspeicher dieses Rechners, nicht im Programm."""
import hashlib
import re
import threading
import time
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

from PySide6.QtCore import QBuffer, QByteArray, QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QImageReader, QPainter, QPixmap

from . import sources, store

SIZE = 64
ICON_DIR = store.CACHE_DIR / "symbole"
RETRY_DAYS = 7
# Diese Seiten zeigen ihr eigenes Favicon, nicht das des Programms
SHARED_HOSTS = ("github.com", "gitlab.com", "sourceforge.net", "codeberg.org")
COLORS = ("#1565c0", "#2e7d32", "#ad1457", "#6a1b9a", "#c62828", "#00695c", "#4e342e", "#283593", "#9e4b00", "#37474f")


def short_name(name):
    words = [w for w in re.split(r"[^0-9A-Za-zÄÖÜäöüß]+", re.sub(r"\(.*?\)", "", name)) if w]
    if not words:
        return "?"
    return (words[0][:2] if len(words) == 1 else words[0][0] + words[1][0]).upper()


def badge(project):
    """Farbiges Feld mit zwei Buchstaben, für jedes Programm immer gleich."""
    img = QImage(SIZE, SIZE, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(COLORS[zlib.crc32(project["id"].encode()) % len(COLORS)]))
    p.drawRoundedRect(QRectF(2, 2, SIZE - 4, SIZE - 4), 13, 13)
    f = QFont()
    f.setPixelSize(30)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("white"))
    p.drawText(QRectF(0, 0, SIZE, SIZE), Qt.AlignCenter, short_name(project["name"]))
    p.end()
    return QIcon(QPixmap.fromImage(img))


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        rel = a.get("rel", "").lower().split()
        if tag != "link" or not a.get("href") or not {"icon", "apple-touch-icon"} & set(rel):
            return
        m = re.search(r"\d+", a.get("sizes", ""))
        px = int(m.group()) if m else 180 if "apple-touch-icon" in rel else 32
        if a["href"].lower().split("?")[0].endswith(".svg"):
            px = 200
        self.found.append((px, a["href"]))


def candidates(homepage):
    """Adressen möglicher Favicons, die größten zuerst."""
    base, out = homepage, []
    try:
        text, base = sources.http_get(homepage, timeout=15)
        p = _Links()
        p.feed(text[:600_000])
        out = [urllib.parse.urljoin(base, h) for _, h in sorted(p.found, key=lambda x: -min(x[0], 256))]
    except (sources.CheckError, ValueError):
        pass
    root = [urllib.parse.urljoin(u, "/favicon.ico") for u in (base, homepage)]
    urls = [u for u in dict.fromkeys(out) if u.startswith("https://")][:5]
    return list(dict.fromkeys(urls + [u for u in root if u.startswith("https://")]))


def decode(data):
    """Bilddaten lesen. SVG wird in voller Größe gezeichnet, aus ICO-Dateien das größte Bild genommen."""
    buf = QBuffer()
    buf.setData(QByteArray(data))
    buf.open(QBuffer.ReadOnly)
    rd = QImageReader(buf)
    if bytes(rd.format()).startswith(b"svg"):
        size = rd.size()
        rd.setScaledSize(size.scaled(SIZE, SIZE, Qt.KeepAspectRatio) if size.isValid() else QSize(SIZE, SIZE))
        return rd.read()
    best = QImage()
    for i in range(max(rd.imageCount(), 1)):
        if i and not rd.jumpToImage(i):
            break
        img = rd.read()
        if img.width() > best.width():
            best = img
    return best


def _load(url):
    req = urllib.request.Request(url, headers={"User-Agent": sources.UA})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = r.read(1_000_001)
    if len(data) > 1_000_000:
        return None
    img = decode(data)
    if img.isNull() or min(img.width(), img.height()) < 16:
        return None
    return img.scaled(SIZE, SIZE, Qt.KeepAspectRatio, Qt.SmoothTransformation)


def cache_file(project):
    key = hashlib.sha256(project["homepage"].encode()).hexdigest()[:10]
    return ICON_DIR / f"{re.sub(r'[^0-9A-Za-z._-]', '_', project['id'])}-{key}.png"


def fetch(project):
    """Lädt das Favicon einmal und merkt es sich. True, wenn danach eins vorhanden ist."""
    f = cache_file(project)
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    for url in candidates(project["homepage"]):
        try:
            img = _load(url)
        except Exception:  # noqa: BLE001  Favicon ist nur Zierde
            continue
        if img and img.save(str(f), "PNG"):
            return True
    return False


def wanted(project):
    """Lohnt sich ein Abruf? Nicht bei eigenen Dateien, Sammelseiten oder kürzlich erfolglosem Versuch."""
    url = project.get("homepage") or ""
    host = (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.")
    if project.get("own") or not url.startswith("https://") or host in SHARED_HOSTS:
        return False
    f = cache_file(project)
    if f.exists():
        return False
    try:
        return time.time() - f.with_suffix(".fehlt").stat().st_mtime > RETRY_DAYS * 86400
    except OSError:
        return True


class IconStore(QObject):
    """Liefert sofort ein Symbol und meldet sich, wenn das Favicon geladen wurde."""
    ready = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.icons, self.tried = {}, set()

    def get(self, project):
        f = cache_file(project) if project.get("homepage") else None
        key = (project["id"], project["name"], str(f), bool(f and f.exists()))
        if key not in self.icons:
            pm = QPixmap(str(f)) if key[3] else QPixmap()
            self.icons[key] = badge(project) if pm.isNull() else QIcon(pm)
        return self.icons[key]

    def load_missing(self, projects):
        todo = [p for p in projects if (p["id"], p.get("homepage")) not in self.tried and wanted(p)]
        if not todo:
            return
        self.tried.update((p["id"], p["homepage"]) for p in todo)

        def one(p):
            try:
                ok = fetch(p)
                if ok:
                    self.ready.emit(p["id"])
                return ok
            except Exception:  # noqa: BLE001  z.B. Programm wird gerade beendet
                return False

        def run():
            with ThreadPoolExecutor(4) as ex:
                got = list(ex.map(one, todo))
            if any(got):   # sonst vermutlich kein Internet: beim nächsten Start erneut versuchen
                for p, ok in zip(todo, got):
                    if not ok:
                        cache_file(p).with_suffix(".fehlt").touch()
        threading.Thread(target=run, daemon=True).start()
