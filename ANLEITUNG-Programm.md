# Ventoy Update Center für CachyOS

Ein kleines Programm mit deutscher Oberfläche, das den Ventoy-Stick einrichtet und Ventoy sowie alle ISO-Dateien aktuell hält. Läuft lokal, ohne Konto, ohne Cloud. Technik: Python 3 mit Qt 6 (PySide6), alles Open Source, nur Pakete aus den offiziellen CachyOS/Arch-Quellen, kein AUR.

## 1. Installation

### Auf CachyOS (empfohlen): über die eigene Paketquelle

1. Auf der Projektseite `https://jensifumi.github.io/ventoy-update-center/` die Datei `einrichten.sh` herunterladen.
2. Rechtsklick → **Eigenschaften → Berechtigungen → „Ist ausführbar“**, dann Rechtsklick → **In Konsole ausführen**.
3. Das Skript prüft den Signierschlüssel, trägt die Paketquelle in `/etc/pacman.conf` ein (Sicherung: `/etc/pacman.conf.vor-ventoy-update-center`), entfernt eine alte Installation aus `install.sh` (Einstellungen, Verlauf und Stick bleiben) und installiert das Paket. Dabei wird auch das übrige System aktualisiert.
4. „Ventoy Update Center“ steht danach im Anwendungsmenü.

Ab jetzt erscheint jede neue Version wie jedes andere Update im Paketinstaller bzw. bei `sudo pacman -Syu`. Das Paket enthält das AppImage (`/opt/ventoy-update-center/`), einen Starter `/usr/bin/ventoy-update-center`, Menüeintrag und Symbol. Pakete und Paketliste sind signiert. Ein verändertes Paket lehnt pacman ab.

Entfernen: `sudo pacman -R ventoy-update-center`. Die Paketquelle bleibt eingetragen, bis du den Abschnitt `[ventoy-update-center]` aus `/etc/pacman.conf` löschst.

### Ohne Paketquelle (alter Weg)

`install.sh` im Ordner `ventoy-update-center` ausführen. Installiert in den Benutzerordner, ohne automatische Updates. Nicht zusammen mit dem Paket verwenden.

## 1a. AppImage (für andere Rechner)

`Ventoy-Update-Center-<Version>-x86_64.AppImage` ist eine einzelne Datei, die alles mitbringt (Python und Qt). Auf dem Zielrechner muss nichts installiert werden.

1. Datei an einen festen Ort legen, z.B. `~/Programme`.
2. Rechtsklick → **Eigenschaften → Berechtigungen → „Ist ausführbar“** anhaken.
3. Doppelklick startet das Programm.

Voraussetzungen auf dem Zielrechner:

- 64-Bit-Linux mit glibc 2.38 oder neuer: CachyOS/Arch, Linux Mint 22, Ubuntu 24.04, Fedora 39, Debian 13 oder neuer. Ältere Systeme (z.B. Mint 21, Debian 12) starten es nicht.
- `udisks2`, `polkit` und `lsblk` (bei Desktop-Systemen fast immer vorhanden).
- FUSE zum Starten des AppImage (meist vorhanden). Fehlt es, im Terminal starten mit `./Ventoy-Update-Center-…AppImage --appimage-extract-and-run`.
- systemd für die wöchentliche Prüfung.

Hinweise:

- Einstellungen, Verlauf und Stick-Zuordnung liegen auf jedem Rechner im eigenen Benutzerordner. Auf einem neuen Rechner einmal **Stick → Vorhandenen Ventoy-Stick zuordnen**.
- Die wöchentliche Prüfung merkt sich, wo das AppImage liegt. Nach dem Verschieben der Datei in den Einstellungen den Haken einmal aus- und wieder einschalten.
- Einen Eintrag im Anwendungsmenü legt das AppImage nicht selbst an.
- Das Aussehen ist der neutrale Qt-Stil, nicht exakt das KDE-Design.
- Die Datei ist nicht signiert. Wer sie weitergibt, kann die Prüfsumme in `…AppImage.sha256` mitgeben. Prüfen mit `sha256sum -c Ventoy-Update-Center-…AppImage.sha256`.

## 2. Startseite

Oben steht der Status: Stick (angeschlossen ja/nein, Modell, Seriennummer), Ventoy-Version auf dem Stick und aktuelle offizielle Version, Secure Boot, Zahl der ISO-Dateien, verfügbare Updates, freier Platz, letzte Prüfung, letzter erfolgreicher Update-Lauf, Ergebnis der Integritätsprüfungen.

Die Tabelle zeigt je ISO: Name, Ordner, installierte und verfügbare Version, Status, offizielle Quelle (Doppelklick öffnet sie), Prüfsummenstatus und Secure-Boot-Hinweis.

| Status | Bedeutung |
|---|---|
| Aktuell | neueste stabile Version liegt auf dem Stick |
| Update verfügbar | neuere Version mit offizieller Prüfsumme gefunden |
| Update verfügbar (ohne offizielle Prüfsumme) | Hersteller bietet keine Prüfsumme an (LinuxCNC, MemTest86). Download nur nach Rückfrage |
| Fehlt auf dem Stick | noch nicht vorhanden, kann direkt installiert werden |
| Manuelle Prüfung erforderlich | keine zuverlässige automatische Prüfung möglich (Windows 11) |
| Fehler | Quelle nicht erreichbar oder Seite geändert. Mauszeiger auf den Status zeigt den Grund |

## 3. Schaltflächen

- **Auf Updates prüfen**: fragt alle offiziellen Quellen ab. Schreibt nichts, auch ohne Stick möglich.
- **Alle Updates herunterladen**: lädt alle neuen Versionen in den Zwischenspeicher auf deinem Rechner (`~/.cache/ventoy-update-center/downloads`) und prüft sie. Auf den Stick wird dabei nichts geschrieben.
- **Ausgewählte Updates installieren**: Einträge in der ersten Spalte anhaken. Nach deiner Bestätigung (mit Liste aller Änderungen) passiert pro Datei:
  1. Download, falls noch nicht im Zwischenspeicher
  2. Prüfung gegen die offizielle Prüfsumme (bei Abweichung wird der Download verworfen)
  3. Kontrolle des freien Platzes
  4. Kopie als `.part` auf den Stick und erneute Prüfsummenkontrolle auf dem Stick
  5. erst dann Umbenennen in den endgültigen Namen, Eintrag im Ventoy-Menü, Löschen der alten Version
- **Ventoy aktualisieren**: siehe Abschnitt 5.
- **USB-Stick überprüfen**: Identität, Partitionen, Ventoy-Version, Secure Boot, freier Platz, Ordner und eine vollständige Prüfsummenkontrolle aller verwalteten Dateien.
- **Update-Verlauf anzeigen**: alle Prüfungen, Downloads, Integritätsprüfungen, Übertragungen und Fehler mit Zeitpunkt. Prüfung, Download, Integritätsprüfung und Übertragung sind getrennte Einträge.

Menü **Datei → ISO manuell hinzufügen**: für Windows 11. Projekt wählen, „Offizielle Download-Seite öffnen“, Datei herunterladen, auswählen, die SHA256-Prüfsumme von der offiziellen Seite einfügen. Stimmt sie nicht, wird nichts übernommen.

Menü **Stick → Vorhandenen Ventoy-Stick zuordnen**: falls der Stick schon mit Ventoy eingerichtet ist.

## 3a. ISO-Auswahl verwalten

Menü **Datei → ISO-Auswahl verwalten**. Hier legst du fest, welche Images das Programm verwaltet. Was du hier entfernst, bleibt auf dem Stick liegen, wird aber nicht mehr geprüft und aktualisiert.

- **Aus der Software-Liste hinzufügen**: im Dropdown einen Eintrag wählen, „Hinzufügen“.
- **Eigene Datei hinzufügen**: eine ISO- oder IMG-Datei auf deinem Rechner auswählen oder einfach in die Liste ziehen. Danach fragt das Programm nach dem Zielordner auf dem Stick. Das Programm merkt sich den Pfad. Änderst du die Datei, steht in der Tabelle „Datei geändert“, und du kannst sie wie ein Update installieren. Die Originaldatei wird nie gelöscht.
- **Ablageordner** (Standard `~/Ventoy-Ablage`): jede ISO-Datei, die du dort ablegst, wird automatisch verwendet. Direkt im Ordner → `/ISO/Eigene` auf dem Stick. In einem Unterordner, z.B. `Ventoy-Ablage/Linux/` → `/ISO/Linux`. Zum Entfernen die Datei aus dem Ordner nehmen.
- **Neuen Eintrag in die Liste**: Name, Zielordner, offizielle Seite und Dateiname (z.B. `clonezilla-live-*-amd64.iso`, `*` steht für die Version). Der Eintrag erscheint danach im Dropdown und zeigt Link und Status „Manuelle Prüfung erforderlich“. Neue Versionen übernimmst du über „ISO manuell hinzufügen“.
- **Liste als Datei bearbeiten**: öffnet `catalog.local.json` im Editor, z.B. um eine automatische Versionsprüfung einzutragen (Abschnitt 7). Danach „Liste neu laden“.

Bei eigenen Dateien gibt es keine offizielle Prüfsumme. Das Programm berechnet die Prüfsumme selbst und kontrolliert damit, dass die Kopie auf dem Stick fehlerfrei ist. Ob die Datei selbst echt ist, liegt bei dir.

Nach „OK“ prüft das Programm neu hinzugekommene Einträge sofort.

## 4. Wöchentliche Prüfung

**Datei → Einstellungen**:

- „Einmal pro Woche automatisch prüfen“: schaltet einen systemd-Benutzer-Timer ein. Bei neuen Versionen erscheint eine KDE-Benachrichtigung. Ist der Stick nicht angesteckt, werden die Updates vorgemerkt und beim nächsten Programmstart angeboten.
- „Automatisch in den Zwischenspeicher laden“: nur wenn du das ausdrücklich willst. Geladen werden nur Versionen mit offizieller Prüfsumme. Auf den Stick kommt nie etwas ohne deine Bestätigung.
- „Alte ISO-Version behalten“: lässt die Vorgängerdatei auf dem Stick liegen.

## 5. Ventoy aktualisieren

1. Programm vergleicht die Version auf dem Stick mit dem neuesten offiziellen Release.
2. Es lädt das Linux-Paket von der offiziellen Release-Seite und prüft die veröffentlichte SHA256-Prüfsumme.
3. Es zeigt Gerät, Modell, Seriennummer und Versionen und verlangt deine Bestätigung.
4. Es ruft `Ventoy2Disk.sh -u -s` auf. `-u` ist das **Update**, keine Neuinstallation: ISO-Dateien und `ventoy.json` bleiben erhalten. `-s` hält Secure Boot eingeschaltet. Nur für diesen einen Aufruf fragt das System nach deinem Passwort.
5. Danach liest es die Version erneut aus und meldet das Ergebnis.

Bei einem Sprung über Version 1.1.13 weist das Programm darauf hin, dass auf Secure-Boot-Rechnern einmal der neue Schlüssel registriert werden muss (Anleitung Stick, Abschnitt 3). Das Programm verändert selbst niemals Secure-Boot-Schlüssel oder Firmware-Einstellungen.

## 6. Sicherheit

- Der Stick wird nur über seine Seriennummer erkannt. Ein anderer Stick wird nicht beschrieben.
- Angezeigt und beschrieben werden nur USB-Datenträger. Platten, auf denen `/`, `/boot`, `/home` usw. liegen, sind ausgeschlossen.
- Formatieren nur in der Ersteinrichtung, mit Haken, Eingabe von `LÖSCHEN` und einer letzten Rückfrage.
- Administratorrechte nur für Ventoy-Installation und Ventoy-Update (über `pkexec`). ISO-Dateien werden mit normalen Benutzerrechten geschrieben (Stick über udisks eingehängt).
- Downloads ausschließlich von den in `catalog.json` hinterlegten offiziellen Adressen.

## 7. Weitere offizielle ISO-Projekte hinzufügen

Eigene Projekte gehören in `~/.config/ventoy-update-center/catalog.local.json` (wird bei Programm-Updates nicht überschrieben). Gleiche `id` wie ein Standard-Eintrag ersetzt diesen. Beispiel:

```json
{
  "projects": [
    {
      "id": "clonezilla",
      "name": "Clonezilla Live",
      "folder": "Rettung",
      "homepage": "https://clonezilla.org/downloads.php",
      "filename_regex": "^clonezilla-live-(?P<v>[0-9.-]+)-amd64\\.iso$",
      "check": {
        "type": "manual",
        "reason": "Noch nicht automatisiert"
      },
      "secure_boot": {"native": "unbekannt", "note": ""}
    }
  ]
}
```

Wichtige Felder:

- `folder`: einer der Ordner Windows, Linux, Server, Netzwerk, CNC, Rettung, Diagnose (neue Namen werden automatisch angelegt).
- `filename_regex`: erkennt die Datei auf dem Stick. Die Gruppe `(?P<v>…)` liefert die Version.
- `check.type`, einer von:
  - `sums_file`: eine Prüfsummenliste mit allen Versionen. Felder `sums_url`, `file_regex`, `download_url` (Platzhalter `{file}`, `{v}`).
  - `dir_then_sums`: Verzeichnisliste mit Versionsordnern, darin die Prüfsummen. Felder `index_url`, `dir_regex`, `sums_url` und `download_url` (Platzhalter `{dir}`), `file_regex`, optional `single_file`, wenn die Prüfsummendatei nur den Hash enthält.
  - `github_release`: Felder `repo`, `asset_regex`, `checksum_asset_regex`.
  - `page_regex`: Version (und optional SHA256 über `sha256_regex` mit Gruppe `h`) aus einer offiziellen Webseite. Anfälliger, weil sich Seiten ändern.
  - `manual`: nur Hinweis und Link.
- Optional `archive` (`bz2` oder `zip`), `member_regex` (welche Datei im ZIP) und `target_name` (Dateiname auf dem Stick, Platzhalter `{v}`).

Nur offizielle Projektseiten, offizielle Spiegel oder Release-Seiten eintragen, keine Suchmaschinen oder Download-Portale. Nach dem Speichern Programm neu starten und „Auf Updates prüfen“.

## 7a. Neue Version veröffentlichen

Der Quellcode liegt auf GitHub im Repository `ventoy-update-center`. Jede Änderung, die dort auf `main` landet, baut automatisch (Reiter **Actions**, ca. 5 Minuten): AppImage, signiertes Paket, aktualisierte Projektseite. Die Versionsnummer zählt dabei selbst hoch (z.B. `1.2.0.r14`). Größere Sprünge: `__version__` in `ventoy_update_center/__init__.py` ändern.

Der private Signierschlüssel liegt nur als Geheimnis `PAKET_SIGNIERSCHLUESSEL` bei GitHub (und in deiner Sicherung). Geht er verloren, muss ein neuer erzeugt und auf jedem Rechner neu eingerichtet werden.

## 8. Fehlerbehebung

| Problem | Lösung |
|---|---|
| Stick „Nicht angeschlossen“, obwohl er steckt | „Stick → Stick neu einlesen“. Hilft das nicht: Stick abziehen, 5 Sekunden warten, wieder einstecken |
| Status „Fehler“ bei einem Projekt | Maus auf den Status halten. Meist ist die Seite kurz nicht erreichbar oder wurde umgebaut. Später erneut prüfen; bleibt der Fehler, Eintrag in `catalog.json` anpassen |
| „Prüfsumme stimmt nicht“ | Download war beschädigt oder unterbrochen und wurde verworfen. Einfach erneut installieren. Tritt es wiederholt auf, nicht weiter versuchen und Quelle prüfen |
| „Zu wenig Platz“ | Vorher ungenutzte Dateien auf dem Stick löschen oder „Alte ISO-Version behalten“ ausschalten |
| Passwortabfrage erscheint nicht | Paket `polkit` installiert? KDE bringt den Passwortdialog normalerweise mit. Notfalls Programm abmelden/anmelden |
| Ventoy-Update meldet Fehler | Stick bleibt nutzbar, ISO-Dateien sind nicht betroffen. Ausgabe steht im Update-Verlauf (Eintrag „Ventoy-Update“) |
| Secure Boot nach Update „NICHT erkannt“ | Stick neu einlesen. Bleibt es dabei, „Ventoy aktualisieren“ erneut ausführen. Die Erkennung prüft die Dateien `grubx64_real.efi` bzw. `ENROLL_THIS_KEY_IN_MOKMANAGER.cer` auf VTOYEFI [Prüfverfahren zu bestätigen] |
| Keine Benachrichtigung | Einstellungen öffnen, Haken bei wöchentlicher Prüfung neu setzen. Status: `systemctl --user status ventoy-update-center.timer` |
| Eigene Datei: Status „Fehler“ | Datei wurde verschoben oder gelöscht. In der ISO-Auswahl entfernen und neu hinzufügen |
| Hinweis „catalog.local.json ist nicht lesbar“ | Tippfehler in der Datei (z.B. fehlendes Komma). Die Datei wird so lange ignoriert. Korrigieren, dann „Liste neu laden“ |
| pacman: „signature … is invalid“ oder „unknown trust“ | Schlüssel fehlt oder Paket beschädigt. `einrichten.sh` erneut ausführen. Bleibt der Fehler: nicht installieren, Reiter Actions bei GitHub prüfen |
| Kein Update angeboten | `sudo pacman -Syu` ausführen. Bei GitHub im Reiter Actions prüfen, ob der letzte Bau grün ist |
| Download abgebrochen | Wird beim nächsten Versuch fortgesetzt (Datei `.part` im Zwischenspeicher) |

Dateien des Programms:

- Einstellungen: `~/.config/ventoy-update-center/config.json` (enthält auch Auswahl, eigene Dateien und Ablageordner)
- Eigene Software-Liste: `~/.config/ventoy-update-center/catalog.local.json`
- Prüfsummen eigener Dateien: `~/.local/share/ventoy-update-center/hash_cache.json`
- Verlauf: `~/.local/share/ventoy-update-center/verlauf.jsonl`
- Zustand und Vormerkungen: `~/.local/share/ventoy-update-center/state.json`
- Zwischenspeicher: `~/.cache/ventoy-update-center/` (kann jederzeit gelöscht werden)
- Auf dem Stick: `/ISO/.update-center.json` (welche Version mit welcher Prüfsumme installiert ist)
