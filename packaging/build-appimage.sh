#!/usr/bin/env bash
# Baut das AppImage aus diesem Repository.
# Aufruf: packaging/build-appimage.sh <Ausgabeordner>
# Braucht: Python mit pyinstaller und PySide6-Essentials (Variable PYINSTALLER, sonst "pyinstaller"),
#          mksquashfs (squashfs-tools), libxcb-cursor0, Internet für die QEMU-Pakete. Läuft auf Ubuntu 24.04 (glibc-Basis 2.38).
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$(mkdir -p "$1" && cd "$1" && pwd)"
PYI="${PYINSTALLER:-pyinstaller}"
RUNTIME="$SRC/packaging/runtime-x86_64"   # offizielle AppImage-Laufzeit (github.com/AppImage/type2-runtime)
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$SRC/ventoy_update_center/__init__.py")"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# 1. Python + Qt bündeln
printf 'import sys\nfrom ventoy_update_center.__main__ import main\nsys.exit(main())\n' > "$WORK/entry.py"
"$PYI" -y --noconfirm --clean --onedir --windowed --name ventoy-update-center \
  --workpath "$WORK/pyi" --distpath "$WORK/dist" --specpath "$WORK" --paths "$SRC" \
  --add-data "$SRC/ventoy_update_center/catalog.json:ventoy_update_center" \
  --add-data "$SRC/ventoy_update_center/symbol.png:ventoy_update_center" \
  --add-data "$SRC/ANLEITUNG-Programm.md:." --add-data "$SRC/ANLEITUNG-Stick.md:." \
  --hidden-import ventoy_update_center.gui --hidden-import ventoy_update_center.core --hidden-import ssl \
  --exclude-module tkinter "$WORK/entry.py" >"$WORK/pyinstaller.log" 2>&1 || { cat "$WORK/pyinstaller.log"; exit 1; }

# 2. GTK-Theme-Plugin und nur dafür nötige Bibliotheken entfernen
I="$WORK/dist/ventoy-update-center/_internal"
rm -f "$I/PySide6/Qt/plugins/platformthemes/libqgtk3.so"
( cd "$I" && rm -f libgtk-3.so.0 libgdk-3.so.0 libatk-1.0.so.0 libatk-bridge-2.0.so.0 libatspi.so.0 \
    libcairo-gobject.so.2 libcairo.so.2 libpango-1.0.so.0 libpangocairo-1.0.so.0 libpangoft2-1.0.so.0 \
    libgdk_pixbuf-2.0.so.0 libepoxy.so.0 libthai.so.0 libdatrie.so.1 libfribidi.so.0 libpixman-1.so.0 \
    libXcomposite.so.1 libXdamage.so.1 libXinerama.so.1 libXcursor.so.1 libXrandr.so.2 libXi.so.6 )
cp -L /usr/lib/x86_64-linux-gnu/libxcb-cursor.so.0 "$I/"
missing="$(for f in $(find "$I" -name '*.so*' -type f); do LD_LIBRARY_PATH="$I" ldd "$f" 2>/dev/null | grep 'not found' || true; done | sort -u)"
if [ -n "$missing" ]; then echo "Fehlende Bibliotheken:"; echo "$missing"; exit 1; fi

# 2a. Lizenztexte der mitgelieferten Bestandteile sammeln
L="$WORK/licenses"
mkdir -p "$L/systembibliotheken"
cp "$SRC/LICENSE" "$SRC/LIZENZEN-DRITTER.md" "$L/"
cp -L /usr/share/common-licenses/LGPL-3 /usr/share/common-licenses/GPL-3 "$L/"
PYBIN="$(sed -n '1s/^#!//p' "$(command -v "$PYI")")"
"$PYBIN" - "$L" <<'PY'
import importlib.metadata as m, pathlib, shutil, sys, sysconfig
out = pathlib.Path(sys.argv[1])
lic = [p for p in (pathlib.Path(sysconfig.get_path("stdlib")) / "LICENSE.txt",
                   pathlib.Path(sys.base_prefix) / "LICENSE.txt",
                   *pathlib.Path("/usr/share/doc").glob(f"python3.{sys.version_info[1]}/copyright")) if p.is_file()]
if not lic:
    sys.exit("Python-Lizenztext nicht gefunden")
shutil.copy(lic[0], out / "Python-LICENSE.txt")
pyi = next(f for f in m.files("pyinstaller") if f.name == "COPYING.txt")
shutil.copy(pyi.locate(), out / "PyInstaller-COPYING.txt")
(out / "VERSIONEN.txt").write_text("Python " + sys.version.split()[0] + "\n" + "".join(
    f"{n} {m.version(n)}\n" for n in ("PySide6-Essentials", "shiboken6", "pyinstaller")))
PY
# Ubuntu-Pakete, aus denen Bibliotheken stammen
for f in "$I"/lib*.so*; do
  sys="$(ls /usr/lib/x86_64-linux-gnu/"$(basename "$f")" 2>/dev/null || true)"
  [ -n "$sys" ] || continue
  pkg="$( { dpkg -S "$(readlink -f "$sys")" || dpkg -S "$sys" || dpkg -S "*/$(basename "$f")"; } 2>/dev/null | grep -v "^diversion\|diversion " | head -1 | cut -d: -f1 || true)"
  if [ -n "$pkg" ] && [ -e "/usr/share/doc/$pkg/copyright" ]; then
    cp -L "/usr/share/doc/$pkg/copyright" "$L/systembibliotheken/$pkg.txt"
    dpkg-query -W -f '${Package} ${Version}\n' "$pkg" | head -1
  else
    echo "OHNE LIZENZTEXT: $(basename "$f")" >&2
  fi
done | sort -u >> "$L/VERSIONEN.txt"

# 2b. QEMU für den Starttest
bash "$SRC/packaging/bundle-qemu.sh" "$WORK/starttest" "$L" "$OUT"

# 3. AppDir
A="$WORK/AppDir"
mkdir -p "$A/usr/lib" "$A/usr/share"
cp -r "$L" "$A/usr/share/licenses"
mv "$WORK/dist/ventoy-update-center" "$A/usr/lib/ventoy-update-center"
mv "$WORK/starttest" "$A/usr/lib/starttest"
cp "$SRC/packaging/ventoy-update-center.png" "$A/ventoy-update-center.png"
ln -s ventoy-update-center.png "$A/.DirIcon"
cat > "$A/ventoy-update-center.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Ventoy Update Center
GenericName=ISO-Dateien und Ventoy aktuell halten
Comment=Ventoy-Multiboot-Stick prüfen und aktualisieren
Exec=ventoy-update-center
Icon=ventoy-update-center
Terminal=false
Categories=System;Utility;
Keywords=Ventoy;ISO;USB;Update;
X-AppImage-Version=$VERSION
EOF
cat > "$A/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/lib/ventoy-update-center/ventoy-update-center" "$@"
EOF
chmod +x "$A/AppRun"

# 4. Abbild + Laufzeit = AppImage
mksquashfs "$A" "$WORK/fs.squashfs" -root-owned -noappend -comp zstd -quiet -no-progress
TARGET="$OUT/Ventoy-Update-Center-$VERSION-x86_64.AppImage"
cat "$RUNTIME" "$WORK/fs.squashfs" > "$TARGET"
chmod +x "$TARGET"
( cd "$OUT" && sha256sum "$(basename "$TARGET")" > "$(basename "$TARGET").sha256" )
echo "Fertig: $TARGET ($(du -h "$TARGET" | cut -f1))"
