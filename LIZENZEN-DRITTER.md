# Fremde Bestandteile

Der Quellcode des Ventoy Update Centers steht unter der MIT-Lizenz (Datei `LICENSE`).
Das fertige AppImage enthält zusätzlich fremde Software unter eigenen Lizenzen:

| Bestandteil | Lizenz | Quelle |
|---|---|---|
| Qt 6 und PySide6/Shiboken6 | LGPL-3.0 | https://code.qt.io/ (Quellarchive: https://download.qt.io/official_releases/) |
| Python | PSF-2.0 | https://www.python.org/ |
| PyInstaller (Startprogramm) | GPL-2.0 mit Ausnahme für damit gebaute Programme | https://pyinstaller.org/ |
| AppImage-Laufzeit (`packaging/runtime-x86_64`) | MIT, mit eingebundenen Bibliotheken unter eigenen Lizenzen | https://github.com/AppImage/type2-runtime |
| QEMU 8.2 aus Ubuntu 24.04, für den Starttest | GPL-2.0 | Quellcode als `Quellcode-QEMU-….tar` neben jedem AppImage unter Releases, https://www.qemu.org/ |
| SeaBIOS (BIOS für den Starttest) | LGPL-3.0 | https://www.seabios.org/ |
| OVMF/EDK II (UEFI für den Starttest) | BSD-2-Clause-Patent, Teile unter eigenen Lizenzen | https://github.com/tianocore/edk2 |
| Systembibliotheken aus Ubuntu 24.04 (z.B. OpenSSL, libxcb) | je Paket verschieden | https://packages.ubuntu.com/ |

Die Lizenztexte und die genauen Versionen liegen im AppImage unter `usr/share/licenses/`. Ansehen:

    ./Ventoy-Update-Center-<Version>-x86_64.AppImage --appimage-extract 'usr/share/licenses/*'

Qt und PySide6 sind unverändert und als eigene Bibliotheksdateien enthalten. Wer sie durch eine andere Version
ersetzen will, entpackt das AppImage mit `--appimage-extract`, tauscht die Dateien unter
`usr/lib/ventoy-update-center/_internal/PySide6/` aus und startet `squashfs-root/AppRun`.
Mit `packaging/build-appimage.sh` lässt sich das AppImage auch komplett neu bauen.

Ventoy und die ISO-Dateien sind nicht enthalten. Das Programm lädt sie auf Wunsch von den offiziellen Seiten,
dort gelten die Lizenzen der jeweiligen Projekte. Das Programm ist kein offizielles Produkt des Ventoy-Projekts.
