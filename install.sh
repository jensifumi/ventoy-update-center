#!/usr/bin/env bash
# Installiert das Ventoy Update Center für den aktuellen Benutzer (ohne AUR, nur offizielle Pakete).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/.local/share/ventoy-update-center"
BIN="$HOME/.local/bin"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$HERE/ventoy_update_center/__init__.py")"
echo "== Ventoy Update Center $VERSION: Installation =="
trap 'echo; echo "FEHLER: Installation abgebrochen."; read -rp "Enter zum Schließen ..."' ERR

need=()
for pkg in python pyside6 udisks2 polkit libnotify; do
  pacman -Qi "$pkg" >/dev/null 2>&1 || need+=("$pkg")
done
if ((${#need[@]})); then
  echo "Fehlende Pakete aus den offiziellen CachyOS/Arch-Quellen: ${need[*]}"
  echo "Es folgt die Passwortabfrage für pacman."
  sudo pacman -S --needed "${need[@]}"
fi

mkdir -p "$APP" "$BIN" "$HOME/.local/share/applications" "$HOME/.config/systemd/user"
rm -rf "$APP/ventoy_update_center"
cp -r "$HERE/ventoy_update_center" "$APP/"
cp "$HERE"/ANLEITUNG-*.md "$HERE/LICENSE" "$APP/" 2>/dev/null || true

cat > "$BIN/ventoy-update-center" <<SH
#!/bin/sh
cd "$APP" && exec python3 -m ventoy_update_center "\$@"
SH
chmod +x "$BIN/ventoy-update-center"

sed "s|@BIN@|$BIN|g; s|@SYMBOL@|$APP/ventoy_update_center/symbol.png|" "$HERE/packaging/ventoy-update-center.desktop" > "$HOME/.local/share/applications/ventoy-update-center.desktop"
cp "$HOME/.local/share/applications/ventoy-update-center.desktop" "$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")/" 2>/dev/null || true
chmod +x "$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")/ventoy-update-center.desktop" 2>/dev/null || true
sed "s|@BIN@|$BIN|g" "$HERE/packaging/ventoy-update-center.service" > "$HOME/.config/systemd/user/ventoy-update-center.service"
cp "$HERE/packaging/ventoy-update-center.timer" "$HOME/.config/systemd/user/"
systemctl --user daemon-reload || true
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

echo
echo "Fertig: Version $VERSION ist installiert. Start über das Anwendungsmenü oder die Verknüpfung auf dem Schreibtisch: „Ventoy Update Center“."
echo "Die wöchentliche Prüfung schaltest du im Programm unter Datei → Einstellungen ein."
echo
read -rp "Enter zum Schließen ..."
