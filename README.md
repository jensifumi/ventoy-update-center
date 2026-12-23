# Ventoy Update Center

Programm mit deutscher Oberfläche, das einen Ventoy-Multiboot-Stick einrichtet und Ventoy sowie die ISO-Dateien aktuell hält. Anleitung: [ANLEITUNG-Programm.md](ANLEITUNG-Programm.md), Stick: [ANLEITUNG-Stick.md](ANLEITUNG-Stick.md).

## Installation

- **CachyOS / Arch:** `einrichten.sh` von der Projektseite (GitHub Pages dieses Repositorys) herunterladen und einmal ausführen. Updates kommen danach über pacman.
- **Andere Distributionen:** AppImage von der Projektseite (glibc 2.38 oder neuer).

## Haftung

Das Programm kann USB-Sticks löschen (nur in der Ersteinrichtung und nach mehrfacher Rückfrage). Nutzung auf eigene Gefahr, vorher Daten sichern. Kein offizielles Produkt des Ventoy-Projekts.

## Wie Updates entstehen

Jede Änderung auf `main` startet `.github/workflows/paket.yml`: AppImage bauen (`packaging/build-appimage.sh`), pacman-Paket bauen und signieren (`packaging/arch/build-repo.sh`), Paketquelle auf GitHub Pages veröffentlichen. Die Versionsnummer ist `__version__` aus `ventoy_update_center/__init__.py` plus `.r<Anzahl Commits>`, steigt also mit jeder Änderung.

Benötigtes Geheimnis: `PAKET_SIGNIERSCHLUESSEL` (privater GPG-Schlüssel, ASCII-Format).

## Lizenz

[MIT](LICENSE), Copyright (c) 2026 jensifumi. Fremde Bestandteile im AppImage: [LIZENZEN-DRITTER.md](LIZENZEN-DRITTER.md).
