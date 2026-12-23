#!/usr/bin/env bash
# Entfernt das Programm. Einstellungen, Verlauf und der USB-Stick bleiben unverändert.
systemctl --user disable --now ventoy-update-center.timer 2>/dev/null || true
rm -f "$HOME/.config/systemd/user/ventoy-update-center."{service,timer}
rm -f "$HOME/.local/bin/ventoy-update-center" "$HOME/.local/share/applications/ventoy-update-center.desktop"
rm -f "$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")/ventoy-update-center.desktop"
rm -rf "$HOME/.local/share/ventoy-update-center/ventoy_update_center"
systemctl --user daemon-reload 2>/dev/null || true
echo "Entfernt. Daten liegen weiter in ~/.config/ventoy-update-center und ~/.local/share/ventoy-update-center."
