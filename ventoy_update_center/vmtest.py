"""Starttest: ISO oder ganzen Stick in einem QEMU-Fenster starten. Geschrieben wird dabei nie auf Stick oder ISO."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import store
from .updater import Cancelled, UpdateError
from .i18n import tr

FIRMWARE = [   # (Code, Vorlage für Einstellungen)
    ("/usr/share/edk2/x64/OVMF_CODE.4m.fd", "/usr/share/edk2/x64/OVMF_VARS.4m.fd"),       # Arch, CachyOS
    ("/usr/share/OVMF/OVMF_CODE_4M.fd", "/usr/share/OVMF/OVMF_VARS_4M.fd"),               # Debian, Ubuntu, Mint
    ("/usr/share/OVMF/OVMF_CODE.fd", "/usr/share/OVMF/OVMF_VARS.fd"),
    ("/usr/share/edk2/ovmf/OVMF_CODE.fd", "/usr/share/edk2/ovmf/OVMF_VARS.fd"),           # Fedora
    ("/usr/share/qemu/ovmf-x86_64-code.bin", "/usr/share/qemu/ovmf-x86_64-vars.bin"),     # openSUSE
]
DEVICE = re.compile(r"^/dev/(sd[a-z]+|nvme\d+n\d+|mmcblk\d+)$")
# Leserecht nur für die Dauer des Tests: endet, sobald die Eingabe geschlossen wird (auch bei Absturz)
GRANT = ('setfacl -m "u:$1:r" "$2" || exit 3; echo bereit; cat >/dev/null; setfacl -x "u:$1" "$2"')


def bundle():
    """Ordner mit dem mitgelieferten QEMU (nur im AppImage) oder None."""
    d = Path(sys.executable).resolve().parent.parent / "starttest" if getattr(sys, "frozen", False) else None
    return d if d and (d / "bin/qemu-system-x86_64").is_file() else None


def environment():
    """Umgebung für QEMU. Das mitgelieferte zeichnet ohne Grafiktreiber, damit es auf jedem Rechner läuft."""
    env = dict(os.environ)
    b = bundle()
    if b:
        env.update(LD_LIBRARY_PATH=str(b / "lib"), QEMU_MODULE_DIR=str(b / "modules"),
                   SDL_VIDEODRIVER="x11,wayland", SDL_RENDER_DRIVER="software", SDL_FRAMEBUFFER_ACCELERATION="0")
    return env


def qemu():
    b = bundle()
    return str(b / "bin/qemu-system-x86_64") if b else shutil.which("qemu-system-x86_64")


def display():
    """Fensterausgabe von QEMU: 'gtk', 'sdl' oder None. Ohne sie liefe QEMU unsichtbar weiter (nur VNC)."""
    if not qemu():
        return None
    if bundle():
        return "sdl"
    try:
        out = subprocess.run([qemu(), "-display", "help"], capture_output=True, text=True, timeout=20).stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        return None
    return next((d for d in ("gtk", "sdl") if d in out), None)


def firmware():
    b = bundle()
    if b:
        return str(b / "data/OVMF_CODE_4M.fd"), str(b / "data/OVMF_VARS_4M.fd")
    return next((f for f in FIRMWARE if all(os.path.isfile(x) for x in f)), None)


def has_kvm():
    return os.access("/dev/kvm", os.R_OK | os.W_OK)


def distro():
    """'arch', 'debian', 'fedora' oder ''."""
    try:
        text = Path("/etc/os-release").read_text(encoding="utf-8")
    except OSError:
        text = ""
    ids = " ".join(re.findall(r'^ID(?:_LIKE)?="?([^"\n]+)', text, re.M))
    return ("arch" if "arch" in ids else "debian" if "debian" in ids or "ubuntu" in ids
            else "fedora" if "fedora" in ids or "rhel" in ids else "")


def install_hint():
    """Befehl zum Nachinstallieren aus den offiziellen Paketquellen."""
    d = distro()
    if d == "arch":
        return "sudo pacman -S qemu-desktop edk2-ovmf"
    if d == "debian":
        return "sudo apt install qemu-system-x86 qemu-system-gui ovmf"
    if d == "fedora":
        return "sudo dnf install qemu-kvm edk2-ovmf"
    return tr("Pakete „QEMU“ (x86) und „OVMF“ über die Paketverwaltung installieren")


def _memory_mb():
    try:
        total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 1024 ** 2
    except (ValueError, OSError):
        total = 4096
    return max(1024, min(4096, total // 2))


def command(path, as_disk, uefi_vars=None, extra=(), window="gtk"):
    """QEMU-Aufruf. as_disk: als USB-Stick anschließen (sonst als DVD). uefi_vars: Kopie der UEFI-Einstellungen."""
    f = str(path).replace(",", ",,")
    cmd = [qemu() or "qemu-system-x86_64", "-name", tr("Starttest"), "-m", str(_memory_mb()),
           "-smp", str(max(1, min(4, os.cpu_count() or 1))), "-vga", "std", "-machine", "q35", "-display", window]
    if bundle():   # Netzwerk ohne Start-ROM, das wird nicht mitgeliefert
        cmd += ["-L", str(bundle() / "data"), "-netdev", "user,id=netz",
                "-device", "e1000e,netdev=netz,romfile="]
    cmd += ["-enable-kvm", "-cpu", "host"] if has_kvm() else ["-cpu", "max"]
    if uefi_vars:
        cmd += ["-drive", f"if=pflash,format=raw,readonly=on,file={firmware()[0]}",
                "-drive", f"if=pflash,format=raw,file={str(uefi_vars).replace(',', ',,')}"]
    cmd += ["-device", "qemu-xhci", "-device", "usb-tablet"]
    if as_disk:   # snapshot=on: Änderungen landen in einer Wegwerfdatei
        cmd += ["-drive", f"if=none,id=stick,format=raw,snapshot=on,file={f}",
                "-device", "usb-storage,drive=stick,removable=on,bootindex=1"]
    else:
        cmd += ["-drive", f"if=none,id=dvd,media=cdrom,format=raw,readonly=on,file={f}",
                "-device", "ide-cd,drive=dvd,bootindex=1"]
    return cmd + list(extra)


class ReadAccess:
    """Liest den ganzen Stick mit normalen Benutzerrechten. Fragt einmal nach dem Passwort."""
    def __init__(self, device):
        if not DEVICE.match(device):
            raise UpdateError(tr("Ungültiger Gerätepfad: {0}", device))
        self.device, self.proc = device, None

    def __enter__(self):
        if os.access(self.device, os.R_OK):
            return self
        self.proc = subprocess.Popen(["pkexec", "/bin/sh", "-c", GRANT, "sh", str(os.getuid()), self.device],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if self.proc.stdout.readline().strip() != "bereit":
            err = self.proc.stderr.read().strip()
            rc = self.proc.wait()
            self.proc = None
            raise UpdateError((tr("Kein Leserecht für den Stick.") + " ") + (tr("Passwortabfrage abgebrochen.") if rc in (126, 127)
                                                                 else err))
        return self

    def __exit__(self, *_a):
        if self.proc:
            self.proc.stdin.close()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                pass


def run(path, as_disk, uefi, cancel=None, extra=(), opened=None):
    """Startet QEMU und wartet, bis das Fenster geschlossen wird. Gibt die Laufzeit in Sekunden zurück."""
    if not qemu():
        raise UpdateError(tr("QEMU ist nicht installiert."))
    window = display()
    if not window:
        raise UpdateError(tr("QEMU kann kein Fenster öffnen, die Fensterausgabe fehlt.") + "\n" + install_hint())
    if uefi and not firmware():
        raise UpdateError(tr("Die UEFI-Firmware (OVMF) ist nicht installiert."))
    store.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="starttest-", dir=store.CACHE_DIR) as tmp:
        uvars = None
        if uefi:
            uvars = Path(tmp) / "vars.fd"
            shutil.copyfile(firmware()[1], uvars)
        t0 = time.monotonic()
        with open(Path(tmp) / "ausgabe.txt", "w+", encoding="utf-8", errors="replace") as out:
            p = subprocess.Popen(command(path, as_disk, uvars, extra, window), stdin=subprocess.DEVNULL, stdout=out,
                                 stderr=subprocess.STDOUT, env={**environment(), "TMPDIR": tmp})
            while p.poll() is None:
                if opened and time.monotonic() - t0 > 1:   # läuft noch, also ist das Fenster da
                    opened()
                    opened = None
                if cancel and cancel():
                    p.terminate()
                    try:
                        p.wait(5)
                    except subprocess.TimeoutExpired:
                        p.kill()
                        p.wait()
                    raise Cancelled()
                time.sleep(0.2)
            out.seek(0)
            text = out.read().strip()
        if p.returncode:
            raise UpdateError((tr("Der Starttest konnte nicht laufen:") + "\n") + (text[-800:] or f"Code {p.returncode}"))
        return time.monotonic() - t0
