# Ventoy Update Center für CachyOS

Ein kleines Programm mit deutscher Oberfläche, das den Ventoy-Stick einrichtet und Ventoy sowie alle ISO-Dateien aktuell hält. Läuft lokal, ohne Konto, ohne Cloud. Technik: Python 3 mit Qt 6 (PySide6), alles Open Source, nur Pakete aus den offiziellen CachyOS/Arch-Quellen, kein AUR.

## 1. Installation

Das AppImage ist eine einzelne Datei, die alles mitbringt (Python und Qt).

1. Unter `https://github.com/jensifumi/ventoy-update-center/releases/latest` die Datei `Ventoy-Update-Center-<Version>-x86_64.AppImage` herunterladen und an einen festen Ort legen, z.B. `~/Programme`.
2. Rechtsklick → **Eigenschaften → Berechtigungen → „Ist ausführbar“** anhaken.
3. Doppelklick startet das Programm.

Voraussetzungen:

- 64-Bit-Linux mit glibc 2.38 oder neuer: CachyOS/Arch, Linux Mint 22, Ubuntu 24.04, Fedora 39, Debian 13 oder neuer. Ältere Systeme (z.B. Mint 21, Debian 12) starten es nicht.
- `udisks2`, `polkit` und `lsblk` (bei Desktop-Systemen fast immer vorhanden).
- FUSE zum Starten des AppImage (meist vorhanden). Fehlt es, im Terminal starten mit `./Ventoy-Update-Center-…AppImage --appimage-extract-and-run`.
- systemd für die wöchentliche Prüfung.

Hinweise:

- Einstellungen, Verlauf und Stick-Zuordnung liegen auf jedem Rechner im eigenen Benutzerordner. Auf einem neuen Rechner einmal **Stick → Vorhandenen Ventoy-Stick zuordnen**.
- Die wöchentliche Prüfung merkt sich, wo das AppImage liegt. Nach dem Verschieben der Datei in den Einstellungen den Haken einmal aus- und wieder einschalten.
- Einen Eintrag im Anwendungsmenü legt das AppImage nicht selbst an.
- Das Aussehen ist der neutrale Qt-Stil, nicht exakt das KDE-Design.
- Die Datei ist nicht signiert. Neben jedem AppImage liegt die Prüfsumme (`….AppImage.sha256`). Prüfen mit `sha256sum -c`.

## 2. Startseite

Oben steht der Status: Stick (angeschlossen ja/nein, Modell, Seriennummer), Ventoy-Version auf dem Stick und aktuelle offizielle Version, Secure Boot, Zahl der ISO-Dateien, verfügbare Updates, freier Platz, letzte Prüfung, letzter erfolgreicher Update-Lauf, Ergebnis der Integritätsprüfungen. Der Balken **Belegung des Sticks** zeigt, wie voll er ist (ab 85 % orange, ab 95 % rot). Ein später eingesteckter Stick wird nach wenigen Sekunden von selbst erkannt. Ohne Stick steht dort der letzte bekannte Stand.

Die Tabelle zeigt je ISO: Favicon von der offiziellen Webseite (gibt es keins, ein farbiges Feld mit Kürzel), Name, Ordner, installierte und verfügbare Version, Größe, Status, Fortschritt (beim Laden und Kopieren mit Prozent, Übertragungsrate, Restmenge in MB und Restzeit), offizielle Quelle (Doppelklick öffnet sie), Prüfsummenstatus und Secure-Boot-Hinweis.

| Status | Bedeutung |
|---|---|
| Aktuell | neueste stabile Version liegt auf dem Stick |
| Update verfügbar | neuere Version mit offizieller Prüfsumme gefunden |
| Update verfügbar (ohne offizielle Prüfsumme) | Hersteller bietet keine Prüfsumme an (LinuxCNC, MemTest86). Download nur nach Rückfrage |
| Fehlt auf dem Stick | noch nicht vorhanden, kann direkt installiert werden |
| Manuelle Prüfung erforderlich | keine zuverlässige automatische Prüfung möglich (Windows 11, Lenovo Diagnostics) |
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

- **Geschwindigkeit testen** (oben im Status): schreibt bis zu 1 GB Testdaten auf den Stick, liest sie zurück und löscht sie wieder. Eine Ampel bewertet das Ergebnis, der schlechtere Wert zählt:

  | Ampel | Schreiben | Lesen |
  |---|---|---|
  | Rot, langsam | unter 20 MB/s | unter 60 MB/s |
  | Gelb, mittel | ab 20 MB/s | ab 60 MB/s |
  | Grün, schnell | ab 60 MB/s | ab 150 MB/s |

  Auch jede Übertragung ab 200 MB wird gemessen und aktualisiert die Ampel. Steckt der Stick an einem USB-2.0-Anschluss, steht das dabei, denn dann bremst der Anschluss.
- **Zeitschätzung**: Vor dem Übertragen steht im Bestätigungsfenster, wie lange Kopieren und Kontrolle voraussichtlich dauern. Grundlage ist die letzte Messung des Sticks, deshalb einmal „Geschwindigkeit testen“ ausführen. Während der Übertragung zeigt jede Zeile ihre Restzeit, unten steht die Restzeit für alles zusammen. Die Schätzung passt sich laufend an.
- **Heruntergeladene anhaken**: hakt genau die Einträge an, die fertig im Zwischenspeicher liegen und noch auf den Stick müssen. Andere Haken werden entfernt. Danach „Ausgewählte Updates installieren“.
- **Zwischenspeicher aufräumen**: zeigt, was auf dem Rechner liegt, und löscht nach deiner Wahl nur Überflüssiges (veraltet, schon auf dem Stick, nicht mehr ausgewählt) oder alles. Der Stick und eigene ISO-Dateien bleiben unverändert.

Von selbst räumt das Programm an zwei Stellen auf: Übertragene Dateien verschwinden nach dem Kopieren auf den Stick, veraltete Versionen nach jeder Prüfung auf Updates.

**Von Hand laden** (Knopf in der Tabelle, bei Windows 11 und Lenovo Diagnostics): öffnet die Webseite und zeigt, welche Datei die richtige ist und in welchen Ordner sie gehört (normalerweise dein Download-Ordner). Sobald sie fertig geladen ist, erkennt das Programm sie von selbst. Dann nur noch **Auf den Stick kopieren** klicken. Liegt schon eine Version auf dem Stick, öffnet ein Doppelklick auf die Zeile dasselbe Fenster. Die geladene Datei bleibt auf dem Rechner und kann danach gelöscht werden.

Menü **Datei → ISO manuell hinzufügen**: für alle anderen Fälle, z.B. wenn die Datei anders heißt. Projekt wählen, „Offizielle Download-Seite öffnen“, Datei herunterladen, auswählen, die SHA256-Prüfsumme von der offiziellen Seite einfügen. Stimmt sie nicht, wird nichts übernommen. Für Lenovo Diagnostics wurde keine offizielle SHA256-Prüfsumme gefunden. Dann das Feld leer lassen und die Rückfrage bestätigen. Beim Auswählen und beim Import warnt das Programm, dass diese ISO über Ventoy möglicherweise nicht startet.

Menü **Stick → Vorhandenen Ventoy-Stick zuordnen**: falls der Stick schon mit Ventoy eingerichtet ist.

## 3a. Programme auswählen und eigene Projekte

**Programme auswählen** (Knopf über der Tabelle) klappt eine Liste mit allen Programmen auf (58 ab Werk, mit Suchfeld).

- **Haken setzen**: Das Programm kommt auf den Stick.
- **Haken entfernen**: Das Programm wird vom Stick gelöscht. Dazu muss der Stick angeschlossen sein.
- Geändert wird erst nach **Übernehmen**. Vorher zeigt ein Fenster genau, was geladen und welche Datei gelöscht wird.

**Eigenes Projekt hinzufügen** trägt ein Programm ein, das nicht in der Liste steht:

1. **Name** eintragen, z.B. `Clonezilla`.
2. **Update-Link** eintragen: die Adresse, unter der neue Versionen erscheinen. Möglich sind eine Download-Seite, ein Verzeichnis (auch mit Versionsordnern), eine Prüfsummenliste, ein GitHub-Projekt oder die Adresse der ISO-Datei selbst. Nur `https://`.
3. **Link prüfen** klicken und bei **Datei** die richtige auswählen. `*` steht für die Versionsnummer.
4. **Ordner** wählen und speichern. Das Programm fragt dann, ob die Datei gleich auf den Stick soll.

Ab dann wird das Projekt wie alle anderen auf Updates geprüft. Liegt neben der Datei eine SHA256-Prüfsumme, wird sie benutzt, sonst fragt das Programm vor dem Download bzw. weist darauf hin. Nennt der Dateiname keine Version, gilt das Datum der Datei auf dem Server. Seiten, die ihre Links erst per JavaScript aufbauen, lassen sich nicht auslesen. Dann einen anderen Link des Anbieters nehmen, z.B. das Download-Verzeichnis.

Eigene Projekte lassen sich im Ausklappmenü mit **Bearbeiten** ändern und mit **Aus Liste löschen** entfernen. Ob der eingetragene Link wirklich vom Hersteller stammt, musst du selbst prüfen.

## 3b. Eigene ISO-Dateien und Ablageordner

Menü **Datei → Eigene ISO-Dateien und Ablageordner**. Für ISO-Dateien, die schon auf deinem Rechner liegen. Was du hier entfernst, bleibt auf dem Stick liegen.

- **Eigene Datei hinzufügen**: eine ISO- oder IMG-Datei auf deinem Rechner auswählen oder einfach in die Liste ziehen. Danach fragt das Programm nach dem Zielordner auf dem Stick. Das Programm merkt sich den Pfad. Änderst du die Datei, steht in der Tabelle „Datei geändert“, und du kannst sie wie ein Update installieren. Die Originaldatei wird nie gelöscht.
- **Ablageordner** (Standard `~/Ventoy-Ablage`): jede ISO-Datei, die du dort ablegst, wird automatisch verwendet. Direkt im Ordner → `/ISO/Eigene` auf dem Stick. In einem Unterordner, z.B. `Ventoy-Ablage/Linux/` → `/ISO/Linux`. Zum Entfernen die Datei aus dem Ordner nehmen.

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

## 5a. Auf einen anderen Stick umziehen

Knopf **Auf anderen Stick umziehen** (oben im Status, auch im Menü **Stick**):

1. Alten Stick stecken lassen, neuen dazustecken. Er erscheint nach wenigen Sekunden in der Liste.
2. **Geschwindigkeit testen**: misst den neuen Stick, ohne etwas zu löschen (mindestens 300 MB müssen frei sein). Die Liste vergleicht ihn mit dem aktuellen. Beide möglichst am selben Anschluss testen.
3. Zu langsam? **Verwerfen und auswerfen**: Der Stick verschwindet aus der Liste, sein Messwert bleibt zum Vergleich stehen. Dann den nächsten einstecken. **Verworfene zurückholen** macht das rückgängig.
4. Schnell genug? **Auf diesen Stick umziehen**. Ist der neue Stick noch kein Ventoy-Stick, wird er zuerst eingerichtet und dabei vollständig gelöscht (nur nach Eintippen von `LÖSCHEN`).

Kopiert werden alle Dateien der ISO-Partition samt Ventoy-Menü. Jede Datei wird auf dem neuen Stick geprüft. Danach verwendet das Programm den neuen Stick. Der alte wird nur gelesen und bleibt unverändert. Einen abgebrochenen Umzug einfach neu starten, fertige Dateien werden übersprungen.

**Woran liegt es?** Bei jeder Messung merkt sich das Programm den Anschluss und bewertet, ob der Stick oder der Anschluss bremst. Ein USB-3-Stick an einem USB-2.0-Anschluss wird erkannt, dann lohnt ein neuer Test an USB 3.

**Echtheit prüfen**: füllt den freien Platz komplett, liest alles zurück und leert ihn wieder. So fallen Sticks auf, die weniger Speicher haben, als sie angeben. Dauert je nach Stick Minuten bis Stunden. Auf einem gefälschten Stick können dabei vorhandene Dateien kaputtgehen, deshalb vorher sichern. Der aktuell verwendete Stick lässt sich nicht prüfen.

**Als Reserve abgleichen**: bringt einen zweiten Stick auf den Stand des aktuellen und kopiert nur Geändertes. Veraltete Dateien, die das Programm dort selbst angelegt hat, werden gelöscht, andere bleiben. Der aktuelle Stick bleibt eingestellt.

Beschädigte Dateien des alten Sticks werden gemeldet und nicht mitgenommen. Sticks ohne eigene Seriennummer oder mit doppelter Seriennummer lehnt das Programm ab, weil sie verwechselt werden könnten.

## 5b. Starttest

Knopf **Starttest**: startet den ganzen Stick mit Ventoy-Menü oder eine einzelne ISO in einem Fenster, ohne Neustart. Auf den Stick wird nichts geschrieben. Für den ganzen Stick fragt das System einmal nach dem Passwort, das Leserecht endet mit dem Test. QEMU ist im AppImage enthalten, es muss nichts installiert werden. Internet gibt es im Testfenster auch. Nicht getestet werden Secure Boot und die echte Hardware.

## 5c. Live-System mit Speicher

Knopf **Live-Speicher**: legt für ein Live-System einen Speicher auf dem Stick an, damit Einstellungen und Dateien den Neustart überstehen. Ventoy fragt beim Start, ob mit oder ohne Speicher gestartet wird. Geeignet: Linux Mint, Ubuntu und Varianten, Arch, CachyOS, EndeavourOS, MX Linux, Fedora (dort zusätzlich die Startoption `selinux=0`). Der Speicher ist **nicht verschlüsselt**. Nach einem Update der ISO bleibt er erhalten, passt aber nicht immer zur neuen Version. Dann ohne Speicher starten oder neu anlegen.

## 5d. Von Hand kopierte Dateien

Das Programm findet startbare Dateien in allen Ordnern des Sticks. Bei Windows liest es Version, Sprache und Build aus der ISO, egal wie die Datei heißt. Windows 11 erscheint in der normalen Zeile, wenn es ausgewählt ist, alles andere am Ende der Tabelle als „Von Hand kopiert“. Solche Dateien werden nur angezeigt, nicht verändert und nicht automatisch aktualisiert.

## 5e. Auswahl und eigene Projekte mitnehmen

Menü **Datei → Auswahl und eigene Projekte speichern** bzw. **laden**. Die Datei enthält die ausgewählten Programme, eigene Projekte und die Einstellungen, aber keine Stick-Zuordnung und keine eigenen ISO-Dateien. Nur Dateien von Leuten laden, denen du vertraust.

## 5f. Sprache

Menü **Sprache / Language**: Deutsch, Englisch, Französisch, Chinesisch (Mandarin) und Japanisch. Ohne Auswahl gilt die Sprache des Systems. Eine Änderung gilt nach dem Neustart des Programms. Für Chinesisch und Japanisch muss eine passende Schriftart installiert sein, sonst nennt das Programm den Befehl dafür. Die Ordnernamen auf dem Stick und die Anleitungen bleiben deutsch. Die Übersetzungen hat eine KI erstellt, sie sind nicht von Muttersprachlern geprüft.

## 6. Sicherheit

- Der Stick wird nur über seine Seriennummer erkannt. Ein anderer Stick wird nicht beschrieben.
- Angezeigt und beschrieben werden nur USB-Datenträger. Platten, auf denen `/`, `/boot`, `/home` usw. liegen, sind ausgeschlossen.
- Formatieren nur in der Ersteinrichtung und beim Umzug auf einen neuen Stick, mit Eingabe von `LÖSCHEN` und einer letzten Rückfrage.
- Administratorrechte nur für Ventoy-Installation und Ventoy-Update (über `pkexec`). ISO-Dateien werden mit normalen Benutzerrechten geschrieben (Stick über udisks eingehängt).
- Downloads ausschließlich von den in `catalog.json` hinterlegten offiziellen Adressen.

## 7. Software-Liste als Datei bearbeiten (für Fortgeschrittene)

Normalerweise reicht „Eigenes Projekt hinzufügen“ (Abschnitt 3a). Die Datei öffnet sich über **Datei → Software-Liste als Datei bearbeiten**. Eigene Projekte gehören in `~/.config/ventoy-update-center/catalog.local.json` (wird bei Programm-Updates nicht überschrieben). Gleiche `id` wie ein Standard-Eintrag ersetzt diesen. Beispiel:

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
  - `github_release`: Felder `repo`, `asset_regex`, `checksum_asset_regex`. Gibt es nur Vorabversionen: zusätzlich `prerelease: true` und `tag_regex` (Version aus dem Tag).
  - `page_regex`: Version (und optional SHA256 über `sha256_regex` mit Gruppe `h`) aus einer offiziellen Webseite. Anfälliger, weil sich Seiten ändern.
  - `auto_link`: Felder `url` und `file_regex`. Das trägt „Eigenes Projekt hinzufügen“ ein.
  - `manual`: nur Hinweis und Link.
- Optional `file_hint`: Name der richtigen Datei, wird bei „Von Hand laden“ angezeigt.
- Optional `warning`: Warnung, die beim Auswählen und beim manuellen Hinzufügen bestätigt werden muss.
- Optional `archive` (`bz2` oder `zip`), `member_regex` (welche Datei im ZIP) und `target_name` (Dateiname auf dem Stick, Platzhalter `{v}`).

Nur offizielle Projektseiten, offizielle Spiegel oder Release-Seiten eintragen, keine Suchmaschinen oder Download-Portale. Nach dem Speichern Programm neu starten und „Auf Updates prüfen“.

## 7a. Neue Version veröffentlichen

Der Quellcode liegt auf GitHub im Repository `jensifumi/ventoy-update-center`. Jede Änderung, die dort auf `main` landet, baut automatisch ein neues AppImage (Reiter **Actions**, wenige Minuten) und legt es unter **Releases** ab. Die letzte Stelle der Versionsnummer zählt dabei selbst hoch (z.B. `1.2.5`). Für größere Sprünge die ersten beiden Stellen von `__version__` in `ventoy_update_center/__init__.py` ändern.

## 8. Fehlerbehebung

| Problem | Lösung |
|---|---|
| Stick „Nicht angeschlossen“, obwohl er steckt | „Stick → Stick neu einlesen“. Hilft das nicht: Stick abziehen, 5 Sekunden warten, wieder einstecken |
| Status „Fehler“ bei einem Projekt | Maus auf den Status halten. Meist ist die Seite kurz nicht erreichbar oder wurde umgebaut. Später erneut prüfen; bleibt der Fehler, Eintrag in `catalog.json` anpassen |
| „Prüfsumme stimmt nicht“ | Download war beschädigt oder unterbrochen und wurde verworfen. Einfach erneut installieren. Tritt es wiederholt auf, nicht weiter versuchen und Quelle prüfen |
| „Zu wenig Platz“ | Vorher ungenutzte Dateien auf dem Stick löschen oder „Alte ISO-Version behalten“ ausschalten |
| Starttest: kein Fenster zu sehen | Beim ganzen Stick zuerst nach dem Passwortfenster suchen, es kann verdeckt sein. Solange „Warte auf das Passwort“ dort steht, hat der Test noch nicht begonnen |
| Passwortabfrage erscheint nicht | Paket `polkit` installiert? KDE bringt den Passwortdialog normalerweise mit. Notfalls Programm abmelden/anmelden |
| Ventoy-Update meldet Fehler | Stick bleibt nutzbar, ISO-Dateien sind nicht betroffen. Ausgabe steht im Update-Verlauf (Eintrag „Ventoy-Update“) |
| Secure Boot nach Update „NICHT erkannt“ | Stick neu einlesen. Bleibt es dabei, „Ventoy aktualisieren“ erneut ausführen. Die Erkennung prüft die Dateien `grubx64_real.efi` bzw. `ENROLL_THIS_KEY_IN_MOKMANAGER.cer` auf VTOYEFI [Prüfverfahren zu bestätigen] |
| Keine Benachrichtigung | Einstellungen öffnen, Haken bei wöchentlicher Prüfung neu setzen. Status: `systemctl --user status ventoy-update-center.timer` |
| Eigene Datei: Status „Fehler“ | Datei wurde verschoben oder gelöscht. Unter „Eigene ISO-Dateien und Ablageordner“ entfernen und neu hinzufügen |
| Hinweis „catalog.local.json ist nicht lesbar“ | Tippfehler in der Datei (z.B. fehlendes Komma). Die Datei wird so lange ignoriert. Korrigieren, dann das Programm neu starten |
| Download abgebrochen | Wird beim nächsten Versuch fortgesetzt (Datei `.part` im Zwischenspeicher) |

Dateien des Programms:

- Einstellungen: `~/.config/ventoy-update-center/config.json` (enthält auch Auswahl, eigene Dateien und Ablageordner)
- Eigene Software-Liste: `~/.config/ventoy-update-center/catalog.local.json`
- Prüfsummen eigener Dateien: `~/.local/share/ventoy-update-center/hash_cache.json`
- Verlauf: `~/.local/share/ventoy-update-center/verlauf.jsonl`
- Zustand und Vormerkungen: `~/.local/share/ventoy-update-center/state.json`
- Zwischenspeicher: `~/.cache/ventoy-update-center/` (kann jederzeit gelöscht werden)
- Auf dem Stick: `/ISO/.update-center.json` (welche Version mit welcher Prüfsumme installiert ist)
