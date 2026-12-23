# Ventoy Update Center

Programm mit deutscher Oberfläche, das einen Ventoy-Multiboot-Stick einrichtet und Ventoy sowie die ISO-Dateien aktuell hält. Anleitung: [ANLEITUNG-Programm.md](ANLEITUNG-Programm.md), Stick: [ANLEITUNG-Stick.md](ANLEITUNG-Stick.md).

## Installation

- **CachyOS:** Package Installer öffnen, links **AppImage**, dann **Von GitHub …** und `https://github.com/jensifumi/ventoy-update-center` eintragen. Neue Versionen zeigt der Package Installer danach selbst an.
- **Andere Distributionen:** AppImage unter [Releases](https://github.com/jensifumi/ventoy-update-center/releases/latest) herunterladen, ausführbar machen, starten (64 Bit, glibc 2.38 oder neuer).

## Haftung

Das Programm kann USB-Sticks löschen (nur in der Ersteinrichtung und nach mehrfacher Rückfrage). Nutzung auf eigene Gefahr, vorher Daten sichern. Kein offizielles Produkt des Ventoy-Projekts.

## Wie Updates entstehen

Jede Änderung auf `main` startet `.github/workflows/appimage.yml`: AppImage bauen (`packaging/build-appimage.sh`) und als Release veröffentlichen. Die Versionsnummer besteht aus den ersten beiden Stellen von `__version__` in `ventoy_update_center/__init__.py` und der Anzahl der Commits (z.B. `1.2.5`), steigt also mit jeder Änderung.

## Lizenz

[MIT](LICENSE), Copyright (c) 2026 jensifumi. Fremde Bestandteile im AppImage: [LIZENZEN-DRITTER.md](LIZENZEN-DRITTER.md).
