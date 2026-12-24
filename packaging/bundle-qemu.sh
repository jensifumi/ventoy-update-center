#!/usr/bin/env bash
# Legt QEMU für den Starttest in einen Ordner, damit nichts installiert werden muss.
# Aufruf: packaging/bundle-qemu.sh <Zielordner> <Lizenzordner> <Ordner für den QEMU-Quellcode>
# Läuft auf Ubuntu 24.04, die Pakete kommen aus den Ubuntu-Paketquellen.
set -euo pipefail
Z="$1"; L="$2"; S="$3"
LIB=/usr/lib/x86_64-linux-gnu
SUDO=""; [ "$(id -u)" = 0 ] || SUDO=sudo
if ! dpkg -s qemu-system-x86 qemu-system-gui ovmf seabios >/dev/null 2>&1; then
  $SUDO apt-get install -y -q --no-install-recommends qemu-system-x86 qemu-system-gui ovmf seabios >/dev/null
fi
mkdir -p "$Z/bin" "$Z/lib" "$Z/modules" "$Z/data" "$L/systembibliotheken" "$S"

cp -L /usr/bin/qemu-system-x86_64 "$Z/bin/"
cp -L "$LIB/qemu/ui-sdl.so" "$LIB/qemu/ui-opengl.so" "$LIB/qemu/accel-tcg-x86_64.so" "$Z/modules/"   # tcg: für Rechner ohne KVM
for f in bios-256k.bin vgabios-stdvga.bin kvmvapic.bin linuxboot_dma.bin; do
  src="$(find -L /usr/share/seabios /usr/share/qemu -name "$f" -type f | head -1)"
  [ -n "$src" ] || { echo "Fehlt: $f"; exit 1; }
  cp -L "$src" "$Z/data/"
done
cp -L /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_VARS_4M.fd "$Z/data/"

# Bibliotheken mitnehmen. Ausgenommen: glibc und alles, was zum Grafiksystem des Rechners passen muss.
SKIP='^(ld-linux.*|lib(c|m|dl|rt|pthread|resolv|util|stdc\+\+|gcc_s|GL|EGL|GLX|GLdispatch|OpenGL|gbm|drm|X11|X11-xcb|xcb|asound|wayland-(client|server|egl|cursor))\.so.*)$'
ldd "$Z/bin/qemu-system-x86_64" "$Z/modules/"*.so | awk '/=> \//{print $1}' | sort -u | while read -r n; do
  [[ "$n" =~ $SKIP || "$n" == libpulsecommon-* ]] && continue
  [ -e "$LIB/$n" ] || { echo "Fehlt: $n"; exit 1; }
  cp -L "$LIB/$n" "$Z/lib/"
done
# libpulse sucht seine zweite Hälfte in einem Unterordner
find "$LIB/pulseaudio" -name 'libpulsecommon-*.so' -exec cp -L {} "$Z/lib/" \; 2>/dev/null || true
strip --strip-unneeded "$Z/lib/"*.so* 2>/dev/null || true

# Lizenztexte und Versionen
{ for p in qemu-system-x86 qemu-system-gui qemu-system-modules-opengl seabios ovmf; do echo "$p"; done
  for f in "$Z/lib/"*; do
    b="$(basename "$f")"
    { dpkg -S "$(readlink -f "$LIB/$b")" || dpkg -S "$LIB/$b" || dpkg -S "*/$b"; } 2>/dev/null | grep -v diversion | head -1 | cut -d: -f1
  done; } | sort -u | while read -r p; do
    [ -e "/usr/share/doc/$p/copyright" ] || { echo "OHNE LIZENZTEXT: $p" >&2; exit 1; }
    cp -L "/usr/share/doc/$p/copyright" "$L/systembibliotheken/$p.txt"
    dpkg-query -W -f '${Package} ${Version}\n' "$p" | head -1
  done > "$L/VERSIONEN-QEMU.txt"
cp -L /usr/share/common-licenses/GPL-2 "$L/"

# QEMU steht unter der GPL 2: Der Quellcode genau dieser Version wird neben dem AppImage angeboten.
V="$(dpkg-query -W -f '${source:Version}' qemu-system-x86)"
T="$(mktemp -d)"
printf 'Types: deb-src\nURIs: http://archive.ubuntu.com/ubuntu\nSuites: noble noble-updates noble-security\nComponents: main universe\nSigned-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n' > "$T/src.sources"
mkdir -p "$T/lists/partial" "$T/q"
O=(-o Dir::Etc::SourceList=/dev/null -o Dir::Etc::SourceParts="$T/parts" -o Dir::State::Lists="$T/lists" -o APT::Sandbox::User=root)
mkdir "$T/parts"; mv "$T/src.sources" "$T/parts/"
apt-get "${O[@]}" -o Debug::NoLocking=1 update -q >/dev/null
( cd "$T/q" && apt-get "${O[@]}" source -q --download-only "qemu=$V" >/dev/null )
tar -C "$T/q" -cf "$S/Quellcode-QEMU-${V#*:}.tar" .
rm -rf "$T"
echo "QEMU ${V#*:} eingepackt: $(du -sh "$Z" | cut -f1), Quellcode $(du -h "$S"/Quellcode-QEMU-*.tar | cut -f1)"
