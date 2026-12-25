<img src="packaging/ventoy-update-center.png" width="128" alt="Symbol des Ventoy Update Centers">

# Ventoy Update Center

**English version: [see below](#english)**

Programm, das einen Ventoy-Multiboot-Stick einrichtet und Ventoy sowie die ISO-Dateien aktuell hält. Oberfläche auf Deutsch, Englisch, Französisch, Chinesisch (Mandarin) und Japanisch. Anleitung: [ANLEITUNG-Programm.md](ANLEITUNG-Programm.md), Stick: [ANLEITUNG-Stick.md](ANLEITUNG-Stick.md).

## Download

**[AppImage herunterladen](https://github.com/jensifumi/ventoy-update-center/releases/latest)**

Für 64-Bit-Linux mit glibc 2.38 oder neuer. Datei ausführbar machen und starten.

## Haftung

Das Programm kann USB-Sticks löschen (nur in der Ersteinrichtung oder beim Umzug und nach mehrfacher Rückfrage). Nutzung auf eigene Gefahr, vorher Daten sichern. Kein offizielles Produkt des Ventoy-Projekts.

## Lizenz

[MIT](LICENSE), Copyright (c) 2026 jensifumi. Fremde Bestandteile im AppImage: [LIZENZEN-DRITTER.md](LIZENZEN-DRITTER.md).

---

<a id="english"></a>

# Ventoy Update Center (English)

A program for Linux that sets up a Ventoy multiboot USB stick and keeps Ventoy and the ISO files on it up to date. Interface in German, English, French, Chinese (Mandarin) and Japanese. The language follows the system and can be changed in the menu **Language**. The translations were made by an AI and have not been reviewed by native speakers. The manuals ([program](ANLEITUNG-Programm.md), [stick](ANLEITUNG-Stick.md)) are currently only available in German.

## What it does

- Offers 58 preset programs (Linux distributions, rescue, diagnostic and server systems) and checks them for new versions, always at the official sources. Windows 11 and Lenovo Diagnostics are added by hand.
- Compares downloads with the official checksum where one is published, and checks every file again after copying it to the stick.
- Updates Ventoy itself without deleting the ISO files.
- Measures the speed of the stick and shows whether the stick or the USB port is the bottleneck.
- Moves everything to another stick or keeps a second one as a backup.
- Tests whether a stick really has the storage it claims.
- Starts the stick in a window to test it (nothing to install, QEMU is included in the AppImage).
- Creates persistent storage for suitable live systems.

## Download

**[Download the AppImage](https://github.com/jensifumi/ventoy-update-center/releases/latest)**

For 64-bit Linux with glibc 2.38 or newer. Make the file executable and start it.

## Disclaimer

The program can erase USB sticks (only during first setup or when moving to a new stick, and only after several confirmations). Use at your own risk and back up your data first. Not an official product of the Ventoy project.

## License

[MIT](LICENSE), Copyright (c) 2026 jensifumi. Third-party components in the AppImage: [LIZENZEN-DRITTER.md](LIZENZEN-DRITTER.md).
