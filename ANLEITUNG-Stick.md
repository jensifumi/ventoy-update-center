# Ventoy-Multiboot-Stick (128 GB, Secure Boot)

Stand: 24.11.2026. Diese Anleitung beschreibt den Stick. Das Programm zur Pflege steht in `ANLEITUNG-Programm.md`.

## 1. Aufbau des Sticks

| Eigenschaft | Festlegung |
|---|---|
| Software | Ventoy (aktuell 1.1.18), nur aus der offiziellen Quelle (ventoy.net, Downloads über GitHub ventoy/Ventoy) |
| Secure Boot | eingeschaltet (`Ventoy2Disk.sh -s`) |
| Partitionen | MBR (Ventoy-Standard, beste Kompatibilität mit alten BIOS-Rechnern). Partition 1 „Ventoy“ (exFAT, ISO-Dateien), Partition 2 „VTOYEFI“ (32 MB, Bootloader) |
| Startmodi | UEFI und Legacy-BIOS |
| Offline | Alle Systeme liegen vollständig auf dem Stick. Debian ist bewusst als DVD-1 gewählt, damit die Installation ohne Internet geht |

Ordner auf Partition 1:

```
/ISO/Windows/   Windows 11, LiberNT (falls ausgewählt)
/ISO/Linux/     Linux Mint Cinnamon, CachyOS, Debian, Ubuntu, Kali, Fedora
/ISO/Server/    Proxmox VE, Proxmox Backup Server
/ISO/Netzwerk/  OPNsense
/ISO/CNC/       LinuxCNC
/ISO/Rettung/   Rescuezilla, SystemRescue, GParted Live, Hiren's BootCD PE
/ISO/Diagnose/  MemTest86, Memtest86+, Lenovo Diagnostics (falls ausgewählt)
/ventoy/ventoy.json   Anzeigenamen im Ventoy-Menü (vom Programm gepflegt)
```

Die ISO-Dateien bleiben unverändert. Ventoy zeigt alle Dateien in allen Unterordnern automatisch an. Die lesbaren Namen im Menü (z. B. „Linux Mint Cinnamon 22.3“) kommen aus dem Ventoy-Plugin `menu_alias`. Mit F3 lässt sich im Menü zwischen Liste und Ordneransicht wechseln.

## 2. Einrichtung (einmalig, per Mausklick)

Die Einrichtung erledigt das Ventoy Update Center (Menü **Stick → Ersteinrichtung**):

1. Stick einstecken, „Neu suchen“. Es erscheinen nur USB-Datenträger. Interne Platten und alles, worauf das laufende System liegt, sind ausgeschlossen.
2. Modell, Kapazität und Seriennummer kontrollieren. Weicht die Größe deutlich von 128 GB ab, erscheint eine rote Warnung.
3. Optional „Daten sichern“: kopiert alle Dateien des Sticks nach `~/Ventoy-Sicherung-<Datum>`.
4. Haken setzen, `LÖSCHEN` eintippen, letzte Rückfrage bestätigen. **Der Stick wird vollständig gelöscht.**
5. Das Programm lädt das offizielle Ventoy-Paket, prüft dessen SHA256-Prüfsumme und installiert Ventoy mit Secure-Boot-Unterstützung. Das System fragt einmal nach deinem Passwort.
6. Danach legt es die Ordner an und merkt sich den Stick anhand der Seriennummer.
7. Im Hauptfenster „Auf Updates prüfen“, alle Einträge anhaken, „Ausgewählte Updates installieren“. Jede Datei wird geladen, gegen die offizielle Prüfsumme geprüft, auf den Stick kopiert und dort noch einmal geprüft.
8. Windows 11 lädst du selbst herunter und übernimmst es über **Datei → ISO manuell hinzufügen** (siehe Abschnitt 4).

Benötigter Platz: rund 50 bis 55 GB [zu bestätigen nach dem ersten Lauf, „USB-Stick überprüfen“ zeigt den genauen Wert]. Es bleibt also reichlich Platz für Erweiterungen.

## 3. Erster Start auf einem Rechner mit Secure Boot

Secure Boot bleibt eingeschaltet. Pro Rechner ist einmal ein Schlüssel zu registrieren:

1. Vom Stick starten (Boot-Menü meist mit F12, F11, F8 oder Esc).
2. Es erscheint ein blauer Bildschirm (MokManager), oft mit „Verification failed“. **OK** drücken.
3. **Enroll key from disk** wählen.
4. Den Datenträger **VTOYEFI** auswählen, dann die Datei **ENROLL_THIS_KEY_IN_MOKMANAGER.cer**.
5. **Continue**, dann **Yes**, dann **Reboot**.
6. Nach dem Neustart erscheint das Ventoy-Menü. Ab jetzt startet der Stick auf diesem Rechner direkt.

Wichtig:

- Seit Ventoy 1.1.13 gibt es wegen der neuen Microsoft-Zertifikate (UEFI CA 2023) einen **neuen Schlüssel**. Rechner, die schon einen älteren Ventoy-Schlüssel kennen, verlangen den Schritt nach einem Update auf 1.1.13 oder neuer noch einmal.
- Erscheint statt des blauen Bildschirms eine andere Fehlermeldung, funktioniert das Verfahren auf diesem Rechner nicht. Dann zuerst im BIOS die Option „Microsoft 3rd Party UEFI CA erlauben“ suchen und aktivieren. Hilft das nicht, Secure Boot nur für diesen Start ausschalten und danach wieder einschalten.
- Ventoy umgeht nach der Registrierung standardmäßig die Signaturprüfung für die gestarteten ISO-Dateien. Deshalb starten auch nicht signierte Systeme. Die Spalte „nativ signiert“ unten zeigt, welche Systeme auch ohne diese Umgehung gültig signiert sind.

## 4. ISO-Übersicht mit Secure-Boot-Hinweisen

| Projekt | Ordner | Update-Prüfung | Prüfsumme | nativ signiert | Hinweis |
|---|---|---|---|---|---|
| Windows 11 | Windows | manuell | SHA256 auf der Microsoft-Seite, beim Import eintragen | ja | Download nur im Browser möglich |
| Linux Mint Cinnamon | Linux | automatisch | SHA256 (sha256sum.txt) | ja | Reparaturumgebung, siehe Abschnitt 5 |
| CachyOS | Linux | automatisch | SHA256 (.sha256) | nein | startet über Ventoy-Umgehung |
| Debian DVD-1 | Linux | automatisch | SHA256SUMS | ja | offline installierbar |
| Ubuntu Desktop LTS | Linux | automatisch | SHA256SUMS | ja | nur LTS-Versionen |
| Kali Linux Live | Linux | automatisch | SHA256SUMS | [zu bestätigen] | |
| Fedora Workstation | Linux | automatisch | SHA256 aus offizieller releases.json | ja | |
| Proxmox VE | Server | automatisch | SHA256SUMS | ja (ab 8.1) | |
| Proxmox Backup Server | Server | automatisch | SHA256SUMS | ja (ab 3.1) | |
| OPNsense | Netzwerk | automatisch | SHA256 (Checksummendatei), .bz2 wird entpackt | nein | FreeBSD; Start über Ventoy [zu bestätigen] |
| LinuxCNC | CNC | automatisch | **keine offizielle Prüfsumme** | [zu bestätigen] | Debian 13 mit PREEMPT-RT-Kernel |
| Rescuezilla | Rettung | automatisch (GitHub-Release) | aus dem Release [zu bestätigen] | [zu bestätigen] | |
| SystemRescue | Rettung | automatisch | SHA256 (.sha256) | [zu bestätigen] | |
| GParted Live | Rettung | automatisch | SHA256 (CHECKSUMS.TXT) | ja | laut Projekt Secure-Boot-fähig |
| Hiren's BootCD PE | Rettung | automatisch (Seitenauswertung) | SHA256 von der Download-Seite | [zu bestätigen] | |
| MemTest86 | Diagnose | automatisch (Seitenauswertung) | **keine offizielle Prüfsumme** | [zu bestätigen] | nur UEFI, liegt als .img vor; Start über Ventoy [zu bestätigen] |
| Memtest86+ | Diagnose | automatisch | SHA256 (sha256sum.txt), .zip wird entpackt | teilweise | ab v9.00 signiert, aber nicht von Microsoft |
| Lenovo Diagnostics (auswählbar) | Diagnose | manuell | **keine offizielle SHA256-Prüfsumme gefunden** | [zu bestätigen] | Nur für Lenovo-Geräte. Start über Ventoy nicht gesichert: 4.53 und 4.57 [starteten nicht](https://github.com/ventoy/Ventoy/issues/2891), 5.4.1 ungetestet. Ausweg: ISO-Inhalt auf einen eigenen FAT32-Stick entpacken (nur UEFI) |
| LiberNT (auswählbar) | Windows | automatisch (GitHub, nur Vorabversionen) | SHA256 von GitHub, .zip wird entpackt | [zu bestätigen] | Frühe Testversion, nur für virtuelle Maschinen oder Rechner ohne wichtige Daten. Start über Ventoy ungetestet, beim Vorgänger ReactOS ist ein [Fehler gemeldet](https://jira.reactos.org/browse/CORE-17928) |

Die mit [zu bestätigen] markierten Punkte ließen sich in den offiziellen Quellen nicht eindeutig belegen. Am sichersten klärst du sie durch einen Teststart auf einem Rechner mit Secure Boot.

## 5. Linux Mint als Reparaturumgebung

Für eine Mint-Installation, die nach einem fehlgeschlagenen Upgrade nicht mehr startet:

1. **Mint Live starten** (Ventoy-Menü → Linux Mint Cinnamon, „Start Linux Mint“). Nichts wird installiert.
2. **Daten sichern zuerst**: Im Dateimanager links die Festplatte anklicken, sie wird eingehängt. Wichtige Ordner aus `/home/<name>` auf eine externe Platte kopieren.
3. **Festplatte prüfen**: Programm „Laufwerke“ öffnen, Partition wählen, Zahnrad → „Dateisystem prüfen“. Die Partition darf dabei nicht eingehängt sein. Alternativ GParted → Partition → Überprüfen.
4. **Timeshift-Snapshots ansehen und zurückspielen**: Timeshift ist im Live-System enthalten. Beim Start fragt es, auf welchem Datenträger die Snapshots liegen. Snapshot aus der Zeit vor dem Upgrade wählen → „Wiederherstellen“ → als Ziel die bisherige Systempartition angeben. Danach neu starten.
5. **Wenn kein Snapshot da ist, Reparatur vorbereiten**: Ein abgebrochenes Upgrade lässt sich meist im Terminal des Live-Systems abschließen. Partitionsname aus „Laufwerke“ übernehmen (Beispiel `/dev/sda2`):
   ```
   sudo mount /dev/sda2 /mnt
   for d in dev proc sys run; do sudo mount --rbind /$d /mnt/$d; done
   sudo chroot /mnt
   dpkg --configure -a
   apt -f install
   update-grub
   exit
   ```
   Bei getrennter EFI-Partition vor `chroot` zusätzlich `sudo mount /dev/sda1 /mnt/boot/efi`.
6. Ist nur GRUB oder der EFI-Eintrag kaputt, reicht meist `update-grub` aus Schritt 5. Boot-Repair-Disk, Rescatux und Ultimate Boot CD wurden bewusst weggelassen (keine Weiterentwicklung, keine Prüfsummen).

## 6. Abschlussprüfung

Nach der Einrichtung im Programm „USB-Stick überprüfen“ anklicken. Der Bericht beantwortet:

| Nr. | Frage | Wo sichtbar |
|---|---|---|
| 1 | Wird der Stick korrekt erkannt? | Gerät, Modell und Seriennummer im Bericht |
| 2 | Startet Ventoy im UEFI-Modus? | nur durch echten Teststart prüfbar. Ventoy zeigt unten im Menü „UEFI“ bzw. „Legacy BIOS“ |
| 3 | Ist Secure-Boot-Unterstützung aktiviert? | Bericht und Startseite |
| 4 | Ist der Schlüsselimport dokumentiert? | Abschnitt 3 dieser Anleitung |
| 5 | Werden alle ISO-Dateien angezeigt? | Zahl der startbaren Dateien im Bericht, Sichtkontrolle im Ventoy-Menü |
| 6 | Sind die Dateien vollständig und geprüft? | jede Datei wird erneut per SHA256 kontrolliert |
| 7 | Welche Secure-Boot-Einschränkungen bestehen? | Tabelle in Abschnitt 4 und Spalte „Secure Boot“ im Programm |
| 8 | Wie viel Speicherplatz ist frei? | Bericht und Startseite |
