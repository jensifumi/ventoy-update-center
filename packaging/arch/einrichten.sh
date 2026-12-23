#!/usr/bin/env bash
# Richtet die Paketquelle des Ventoy Update Centers auf einem CachyOS/Arch-Rechner ein (einmalig).
# Danach kommt das Programm und jede neue Version über pacman bzw. den Paketinstaller.
set -euo pipefail
REPO_URL="__REPO_URL__"
FPR="__FPR__"
trap 'echo; echo "FEHLER: Einrichtung abgebrochen."; read -rp "Enter zum Schließen ..."' ERR

echo "== Paketquelle „ventoy-update-center“ einrichten =="
echo "Quelle:     $REPO_URL"
echo "Schlüssel:  $FPR"
echo

# 1. Signierschlüssel holen und prüfen, ob er der erwartete ist
tmp="$(mktemp)"
curl -fsSL "$REPO_URL/schluessel.asc" -o "$tmp"
got="$(gpg --show-keys --with-colons "$tmp" 2>/dev/null | awk -F: '/^fpr/{print $10; exit}')"
if [ "$got" != "$FPR" ]; then
  echo "Der heruntergeladene Schlüssel passt nicht zum erwarteten Fingerabdruck. Abbruch."
  exit 1
fi
echo "Es folgt die Passwortabfrage (sudo) für pacman."
sudo pacman-key --add "$tmp"
sudo pacman-key --lsign-key "$FPR"
rm -f "$tmp"

# 2. Paketquelle in /etc/pacman.conf eintragen (nur einmal)
if ! grep -q '^\[ventoy-update-center\]' /etc/pacman.conf; then
  sudo cp /etc/pacman.conf /etc/pacman.conf.vor-ventoy-update-center
  printf '\n[ventoy-update-center]\nServer = %s/$arch\n' "$REPO_URL" | sudo tee -a /etc/pacman.conf >/dev/null
  echo "Paketquelle eingetragen (Sicherung: /etc/pacman.conf.vor-ventoy-update-center)."
fi

# 3. Alte Installation über install.sh entfernen (Einstellungen, Verlauf und Stick bleiben)
if [ -e "$HOME/.local/bin/ventoy-update-center" ] || [ -d "$HOME/.local/share/ventoy-update-center/ventoy_update_center" ]; then
  echo "Entferne die alte Installation aus deinem Benutzerordner ..."
  rm -f "$HOME/.local/bin/ventoy-update-center" "$HOME/.local/share/applications/ventoy-update-center.desktop"
  rm -f "$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")/ventoy-update-center.desktop"
  rm -rf "$HOME/.local/share/ventoy-update-center/ventoy_update_center"
fi
# Wöchentliche Prüfung auf das Paket umstellen, falls sie eingeschaltet war
svc="$HOME/.config/systemd/user/ventoy-update-center.service"
if [ -f "$svc" ]; then
  sed -i 's|^ExecStart=.*|ExecStart=/usr/bin/ventoy-update-center --check|' "$svc"
  systemctl --user daemon-reload 2>/dev/null || true
fi

# 4. Installieren. -Syu bringt dabei auch das übrige System auf den neuesten Stand (unter Arch so vorgesehen).
sudo pacman -Syu --needed ventoy-update-center

echo
echo "Fertig. „Ventoy Update Center“ steht im Anwendungsmenü."
echo "Neue Versionen kommen ab jetzt mit den normalen Systemupdates."
read -rp "Enter zum Schließen ..."
