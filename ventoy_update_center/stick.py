"""Erkennung des Ventoy-Sticks. Liest nur, schreibt nichts außer über eingehängte Dateisysteme.
Interne Datenträger werden grundsätzlich ausgeschlossen (nur USB-Transport)."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from .i18n import tr

FOLDERS = ["Windows", "Linux", "Server", "Netzwerk", "CNC", "Rettung", "Diagnose"]
ISO_EXT = (".iso", ".img", ".wim", ".vhd", ".vhdx", ".efi", ".vtoy")
MANIFEST = "ISO/.update-center.json"
SYSTEM_MOUNTS = ("/", "/boot", "/boot/efi", "/efi", "/home", "/usr", "/var", "[SWAP]")


class StickError(Exception):
    pass


def _run(cmd, check=True):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise StickError(f"{' '.join(cmd)}: {r.stderr.strip() or r.stdout.strip()}")
    return r


def _lsblk():
    r = _run(["lsblk", "-J", "-b", "-o",
              "NAME,PATH,SIZE,TYPE,TRAN,RM,HOTPLUG,MODEL,SERIAL,VENDOR,LABEL,FSTYPE,MOUNTPOINTS,PARTLABEL"])
    return json.loads(r.stdout).get("blockdevices", [])


def _mounts(dev):
    mps = [m for m in (dev.get("mountpoints") or []) if m]
    for ch in dev.get("children") or []:
        mps += _mounts(ch)
    return mps


def usb_disks():
    """Alle USB-Datenträger, die gefahrlos in Frage kommen. Systemplatten fallen heraus."""
    out = []
    for d in _lsblk():
        if d.get("type") != "disk" or d.get("tran") != "usb":
            continue
        mps = _mounts(d)
        if any(m in SYSTEM_MOUNTS for m in mps):
            continue
        parts = d.get("children") or []
        out.append({
            "path": d["path"],
            "size": int(d.get("size") or 0),
            "model": (d.get("model") or "").strip(),
            "vendor": (d.get("vendor") or "").strip(),
            "serial": (d.get("serial") or "").strip(),
            "partitions": [{"path": p["path"], "label": p.get("label"), "fstype": p.get("fstype"),
                            "size": int(p.get("size") or 0),
                            "mounts": [m for m in (p.get("mountpoints") or []) if m]} for p in parts],
            "is_ventoy": _looks_like_ventoy(parts),
        })
    return out


def _looks_like_ventoy(parts):
    return (len(parts) >= 2 and parts[1].get("label") == "VTOYEFI"
            and (parts[0].get("fstype") or "") in ("exfat", "ntfs", "ext4", "vfat"))


def find_stick(serial):
    """Den zugeordneten Stick anhand der Seriennummer finden (oder None)."""
    if not serial:
        return None
    for d in usb_disks():
        if d["serial"] == serial:
            return d
    return None


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024
    return str(n)


def mount(part_path, readonly=False):
    """Hängt eine Partition über udisks ein (ohne Root) und gibt den Einhängepunkt zurück."""
    for d in _lsblk():
        for p in d.get("children") or []:
            if p["path"] == part_path:
                mps = [m for m in (p.get("mountpoints") or []) if m]
                if mps:
                    return mps[0]
    cmd = ["udisksctl", "mount", "--no-user-interaction", "-b", part_path]
    if readonly:
        cmd += ["-o", "ro"]
    r = _run(cmd, check=False)
    if r.returncode != 0:
        raise StickError(tr("Einhängen von {0} fehlgeschlagen: {1}", part_path, r.stderr.strip()))
    m = re.search(r" at (.+?)\.?$", r.stdout.strip())
    if not m:
        raise StickError(tr("Einhängepunkt nicht erkannt: {0}", r.stdout.strip()))
    return m.group(1)


def unmount_all(disk):
    for p in disk["partitions"]:
        if p["mounts"]:
            _run(["udisksctl", "unmount", "--no-user-interaction", "-b", p["path"]])


def eject(disk):
    """Sicher auswerfen: aushängen und abschalten."""
    now = next((d for d in usb_disks() if d["path"] == disk["path"] and d["serial"] == disk["serial"]), None)
    if not now:
        return
    unmount_all(now)
    _run(["udisksctl", "power-off", "--no-user-interaction", "-b", now["path"]])


def ventoy_info(disk):
    """Ventoy-Version und Secure-Boot-Status aus der VTOYEFI-Partition lesen (nur lesend)."""
    info = {"version": None, "secure_boot": None}
    if not disk or not disk["is_ventoy"]:
        return info
    try:
        mp = Path(mount(disk["partitions"][1]["path"], readonly=True))
    except StickError:
        return info
    try:
        cfg = (mp / "grub/grub.cfg").read_text(encoding="utf-8", errors="replace")
        m = re.search(r'VENTOY_VERSION="?([0-9.]+)', cfg)
        if m:
            info["version"] = m.group(1)
    except OSError:
        pass
    info["secure_boot"] = ((mp / "EFI/BOOT/grubx64_real.efi").exists()
                           or (mp / "ENROLL_THIS_KEY_IN_MOKMANAGER.cer").exists())
    return info


def data_mount(disk):
    """Einhängepunkt der großen ISO-Partition (Partition 1)."""
    if not disk or not disk["is_ventoy"]:
        raise StickError(tr("Der Stick ist (noch) kein Ventoy-Stick."))
    return Path(mount(disk["partitions"][0]["path"]))


def free_space(path):
    return shutil.disk_usage(path).free


def usage(path):
    """(gesamt, frei) in Bytes."""
    u = shutil.disk_usage(path)
    return u.total, u.free


def port_info(disk):
    """(Verbindung in Mbit/s, USB-Version des Sticks). Verbindung: 480 = USB 2.0, 5000 und mehr = USB 3.
    Version: Ein USB-3-Stick meldet an einem USB-2.0-Anschluss 2.1, ein reiner USB-2.0-Stick 2.0."""
    try:
        p = Path("/sys/class/block", Path(disk["path"]).name).resolve()
        for d in p.parents:
            if (d / "speed").is_file() and (d / "idVendor").is_file():
                ver = (d / "version").read_text().strip() if (d / "version").is_file() else ""
                return float((d / "speed").read_text().strip()), float(ver) if ver else None
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None, None


def port_speed(disk):
    return port_info(disk)[0]


def ensure_folders(root):
    for f in FOLDERS:
        (Path(root) / "ISO" / f).mkdir(parents=True, exist_ok=True)


def list_images(root):
    """Alle startbaren Dateien, egal in welchem Ordner. Ventoy zeigt sie auch alle im Startmenü."""
    root = Path(root)
    out = []
    for dirpath, dirs, files in os.walk(root):
        if Path(dirpath) == root:
            dirs[:] = [d for d in dirs if not d.startswith((".", "$")) and d.lower() not in (
                "ventoy", "persistence", "system volume information", "lost+found")]
        for name in files:
            if name.lower().endswith(ISO_EXT):
                p = Path(dirpath) / name
                if name.startswith(".") or not p.is_file():
                    continue
                out.append({"rel": "/" + str(p.relative_to(root)), "name": name,
                            "folder": p.parent.name, "size": p.stat().st_size,
                            "mtime": p.stat().st_mtime})
    return out


def read_manifest(root):
    try:
        with open(Path(root) / MANIFEST, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_manifest(root, data):
    path = Path(root) / MANIFEST
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
