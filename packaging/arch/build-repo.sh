#!/usr/bin/env bash
# Baut aus dem AppImage das signierte pacman-Paket und die Webseite mit der Paketquelle.
# Aufruf (als normaler Benutzer, Signierschlüssel im GPG-Schlüsselbund):
#   build-repo.sh <AppImage> <Version> <Ausgabeordner> <Adresse der Seite> <Fingerabdruck>
set -euo pipefail
APPIMAGE="$(readlink -f "$1")"; VER="$2"; OUT="$3"; URL="${4%/}"; FPR="$5"
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$(cd "$HERE/../.." && pwd)"
REPO=ventoy-update-center
W="$(mktemp -d)"
trap 'rm -rf "$W"' EXIT

# 1. Paket bauen und signieren
cp "$HERE/PKGBUILD" "$HERE/ventoy-update-center.sh" "$HERE/ventoy-update-center.desktop" "$W/"
cp "$SRC/packaging/ventoy-update-center.png" "$SRC/LICENSE" "$SRC/LIZENZEN-DRITTER.md" "$W/"
cp "$APPIMAGE" "$W/Ventoy-Update-Center.AppImage"
sed -i "s/^pkgver=.*/pkgver=$VER/; s|^url=.*|url=\"$URL\"|" "$W/PKGBUILD"
# Nicht "pkg" nennen: diesen Ordner benutzt und sperrt makepkg selbst
mkdir -p "$W/fertig"
( cd "$W" && PKGDEST="$W/fertig" PKGEXT=".pkg.tar.zst" makepkg --nodeps --sign --key "$FPR" --noconfirm >"$W/makepkg.log" 2>&1 ) \
  || { cat "$W/makepkg.log"; exit 1; }

# 2. Paketquelle (nur die neueste Version) mit signierter Datenbank
mkdir -p "$OUT/x86_64"
cp "$W"/fertig/*.pkg.tar.zst "$W"/fertig/*.pkg.tar.zst.sig "$OUT/x86_64/"
( cd "$OUT/x86_64" && repo-add --sign --key "$FPR" "$REPO.db.tar.gz" ./*.pkg.tar.zst >/dev/null )
# Webseiten speichern keine symbolischen Links: durch echte Dateien ersetzen
for f in "$OUT"/x86_64/*; do
  if [ -L "$f" ]; then cp --remove-destination "$(readlink -f "$f")" "$f"; fi
done

cp "$SRC/LICENSE" "$OUT/LICENSE.txt"

# 3. Schlüssel, Einrichtungsskript, AppImage für andere Distributionen, Startseite
gpg --armor --export "$FPR" > "$OUT/schluessel.asc"
sed "s|__REPO_URL__|$URL|; s|__FPR__|$FPR|" "$HERE/einrichten.sh" > "$OUT/einrichten.sh"
mkdir -p "$OUT/appimage"
NAME="Ventoy-Update-Center-$VER-x86_64.AppImage"
cp "$APPIMAGE" "$OUT/appimage/$NAME"
( cd "$OUT/appimage" && sha256sum "$NAME" > "$NAME.sha256" )
sed "s|__VER__|$VER|g; s|__URL__|$URL|g; s|__FPR__|$FPR|g; s|__APPIMAGE__|$NAME|g" "$HERE/index.html" > "$OUT/index.html"
echo "Paketquelle fertig: $OUT (Version $VER)"
