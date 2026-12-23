N=r"(?P<v>[0-9][0-9.]*)"
def sums(u,rx,d): return {"type":"sums_file","sums_url":u,"file_regex":rx,"download_url":d}
def dirs(i,dr,su,rx,d,**k): return dict({"type":"dir_then_sums","index_url":i,"dir_regex":dr,"sums_url":su,"file_regex":rx,"download_url":d},**k)
def auto(u,rx): return {"type":"auto_link","url":u,"file_regex":rx}
LTS=r'href="(?P<v>[0-9][02468]\.04(?:\.[0-9]+)*)/"'
def flavor(f):
    b=f"https://cdimage.ubuntu.com/{f}/releases/"; return [dirs(b,LTS,b+"{dir}/release/SHA256SUMS",rf"^{f}-(?P<v>[0-9]+\.04(?:\.[0-9]+)*)-desktop-amd64\.iso$",b+"{dir}/release/{file}")]
SF="https://sourceforge.net/projects/"
C=[
("arch","Arch Linux","Linux",[sums("https://geo.mirror.pkgbuild.com/iso/latest/sha256sums.txt",r"^archlinux-(?P<v>[0-9]{4}\.[0-9.]+)-x86_64\.iso$","https://geo.mirror.pkgbuild.com/iso/latest/{file}")]),
("endeavouros","EndeavourOS","Linux",[auto("https://mirror.alpix.eu/endeavouros/iso/",r"^EndeavourOS_.*?(?P<v>[0-9]{4}\.[0-9]{2}\.[0-9]{2})\.iso$"),auto("https://github.com/endeavouros-team/ISO",r"^EndeavourOS_.*?(?P<v>[0-9]{4}\.[0-9]{2}\.[0-9]{2})\.iso$"),auto("https://endeavouros.com/",r"^EndeavourOS_.*?(?P<v>[0-9]{4}\.[0-9]{2}\.[0-9]{2})\.iso$")]),
("manjaro","Manjaro KDE","Linux",[auto("https://gitlab.manjaro.org/web/iso-info/-/raw/master/file-info.json",r"^manjaro-kde-(?P<v>[0-9.]+-[0-9]+)-linux[0-9]+\.iso$"),auto("https://manjaro.org/products/download/x86",r"^manjaro-kde-(?P<v>[0-9.]+-[0-9]+)-linux[0-9]+\.iso$")]),
("tumbleweed","openSUSE Tumbleweed","Linux",[sums("https://download.opensuse.org/tumbleweed/iso/openSUSE-Tumbleweed-DVD-x86_64-Current.iso.sha256",r"^openSUSE-Tumbleweed-DVD-x86_64-Snapshot(?P<v>[0-9]+)-Media\.iso$","https://download.opensuse.org/tumbleweed/iso/{file}")]),
("popos","Pop!_OS","Linux",[auto("https://api.pop-os.org/builds/24.04/generic",r"^pop-os_(?P<v>[0-9.]+)_amd64_generic_[0-9]+\.iso$"),auto("https://api.pop-os.org/builds/24.04/intel",r"^pop-os_(?P<v>[0-9.]+)_amd64_.*\.iso$")]),
("zorin","Zorin OS Core","Linux",[auto(SF+"zorin-os/files/18/",r"^Zorin-OS-(?P<v>[0-9.]+)-Core-64-bit.*\.iso$"),auto("https://help.zorin.com/docs/getting-started/check-the-integrity-of-your-copy-of-zorin-os/",r"^Zorin-OS-(?P<v>[0-9.]+)-Core-64-bit.*\.iso$")]),
("mxlinux","MX Linux (Xfce)","Linux",[auto(SF+"mx-linux/files/Final/Xfce/",r"^MX-(?P<v>[0-9.]+)_(?:Xfce_)?x64\.iso$"),auto("https://mirrors.edge.kernel.org/mxlinux-iso/MX/Final/Xfce/",r"^MX-(?P<v>[0-9.]+)_.*x64\.iso$")]),
("kubuntu","Kubuntu (LTS)","Linux",flavor("kubuntu")),("xubuntu","Xubuntu (LTS)","Linux",flavor("xubuntu")),("lubuntu","Lubuntu (LTS)","Linux",flavor("lubuntu")),("ubuntu-mate","Ubuntu MATE (LTS)","Linux",flavor("ubuntu-mate")),
("ubuntu-server","Ubuntu Server (LTS)","Server",[dirs("https://releases.ubuntu.com/",LTS,"https://releases.ubuntu.com/{dir}/SHA256SUMS",r"^ubuntu-(?P<v>[0-9]+\.04(?:\.[0-9]+)*)-live-server-amd64\.iso$","https://releases.ubuntu.com/{dir}/{file}")]),
("debian-netinst","Debian Netinst (klein, braucht Internet)","Linux",[sums("https://cdimage.debian.org/debian-cd/current/amd64/iso-cd/SHA256SUMS",rf"^debian-{N}-amd64-netinst\.iso$","https://cdimage.debian.org/debian-cd/current/amd64/iso-cd/{file}")]),
("debian-live-kde","Debian Live KDE","Linux",[sums("https://cdimage.debian.org/debian-cd/current-live/amd64/iso-hybrid/SHA256SUMS",rf"^debian-live-{N}-amd64-kde\.iso$","https://cdimage.debian.org/debian-cd/current-live/amd64/iso-hybrid/{file}")]),
("lmde","LMDE (Linux Mint auf Debian-Basis)","Linux",[sums("https://mirrors.edge.kernel.org/linuxmint/debian/sha256sum.txt",r"^lmde-(?P<v>[0-9]+)-cinnamon-64bit\.iso$","https://mirrors.edge.kernel.org/linuxmint/debian/{file}")]),
("fedora-kde","Fedora KDE Plasma","Linux",[{"type":"fedora_json","url":"https://fedoraproject.org/releases.json","variant":v,"arch":"x86_64"} for v in("KDE","KDE Desktop","KDE Plasma Desktop")]),
("rocky","Rocky Linux (DVD)","Server",[dirs("https://download.rockylinux.org/pub/rocky/",r'href="(?P<v>[0-9]+)/"',"https://download.rockylinux.org/pub/rocky/{dir}/isos/x86_64/CHECKSUM",rf"^Rocky-{N}-x86_64-dvd1?\.iso$","https://download.rockylinux.org/pub/rocky/{dir}/isos/x86_64/{file}")]),
("alma","AlmaLinux (DVD)","Server",[dirs("https://repo.almalinux.org/almalinux/",r'href="(?P<v>[0-9]+)/"',"https://repo.almalinux.org/almalinux/{dir}/isos/x86_64/CHECKSUM",rf"^AlmaLinux-{N}-x86_64-dvd\.iso$","https://repo.almalinux.org/almalinux/{dir}/isos/x86_64/{file}")]),
("bazzite","Bazzite (Gaming)","Linux",[auto("https://download.bazzite.gg/bazzite-stable-amd64.iso",r"^bazzite-stable-amd64\.iso$"),auto("https://download.bazzite.gg/bazzite-stable.iso",r"^bazzite-stable\.iso$"),auto("https://download.bazzite.gg/bazzite-stable-live-amd64.iso",r"^bazzite-stable-live-amd64\.iso$")]),
("nobara","Nobara (Gaming)","Linux",[auto("https://nobaraproject.org/download.html",r"^Nobara-(?P<v>[0-9]+)-Official-.*\.iso$"),auto("https://nobaraproject.org/download-nobara/",r"^Nobara-(?P<v>[0-9]+)-Official-.*\.iso$")]),
("garuda","Garuda Linux","Linux",[auto("https://iso.builds.garudalinux.org/iso/latest/garuda/mokka/latest.iso",r"^latest\.iso$"),auto("https://garudalinux.org/editions",r"^garuda-mokka-.*?(?P<v>[0-9]{6})\.iso$")]),
("kdeneon","KDE neon","Linux",[auto("https://files.kde.org/neon/images/user/current/",r"^neon-user-(?P<v>[0-9]{8}-[0-9]+)\.iso$")]),
("nixos","NixOS","Linux",[auto("https://channels.nixos.org/nixos-26.11/latest-nixos-graphical-x86_64-linux.iso",r"^latest-nixos-graphical-x86_64-linux\.iso$"),auto("https://nixos.org/download/",r"^latest-nixos-graphical-x86_64-linux\.iso$")]),
("alpine","Alpine Linux","Linux",[auto("https://dl-cdn.alpinelinux.org/alpine/latest-stable/releases/x86_64/",r"^alpine-standard-(?P<v>[0-9.]+)-x86_64\.iso$")]),
("void","Void Linux (Xfce)","Linux",[sums("https://repo-default.voidlinux.org/live/current/sha256sum.txt",r"^void-live-x86_64-(?P<v>[0-9]{8})-xfce\.iso$","https://repo-default.voidlinux.org/live/current/{file}")]),
("parrot","Parrot Security","Linux",[auto("https://deb.parrot.sh/parrot/iso/",r"^Parrot-security-(?P<v>[0-9.]+)_amd64\.iso$"),auto("https://deb.parrot.sh/parrot/iso/current/",r"^Parrot-security-(?P<v>[0-9.]+)_amd64\.iso$")]),
("qubes","Qubes OS","Linux",[auto("https://mirrors.edge.kernel.org/qubes/iso/",r"^Qubes-R(?P<v>[0-9.]+)-x86_64\.iso$"),auto("https://www.qubes-os.org/downloads/",r"^Qubes-R(?P<v>[0-9.]+)-x86_64\.iso$")]),
("solus","Solus Budgie","Linux",[auto("https://getsol.us/download/",r"^Solus-Budgie-Release-(?P<v>[0-9-]+)\.iso$")]),
("linuxlite","Linux Lite","Linux",[auto(SF+"linux-lite/files/",r"^linux-lite-(?P<v>[0-9.]+)-64bit\.iso$"),auto("https://www.linuxliteos.com/download.php",r"^linux-lite-(?P<v>[0-9.]+)-64bit\.iso$")]),
("antix","antiX (alte Rechner)","Linux",[auto(SF+"antix-linux/files/Final/",r"^antiX-(?P<v>[0-9.]+)_x64-full\.iso$")]),
("tuxedo","TUXEDO OS","Linux",[auto("https://os.tuxedocomputers.com/",r"^TUXEDO-OS[_-].*?(?P<v>[0-9]{8,})\.iso$"),auto("https://os.tuxedocomputers.com/TUXEDO-OS_current.iso",r"^TUXEDO-OS_current\.iso$")]),
("freebsd","FreeBSD (DVD)","Server",[dirs("https://download.freebsd.org/releases/ISO-IMAGES/",r'href="(?P<v>[0-9]+\.[0-9]+)/"',"https://download.freebsd.org/releases/ISO-IMAGES/{dir}/CHECKSUM.SHA256-FreeBSD-{dir}-RELEASE-amd64",r"^FreeBSD-(?P<v>[0-9.]+)-RELEASE-amd64-dvd1\.iso$","https://download.freebsd.org/releases/ISO-IMAGES/{dir}/{file}")]),
("truenas","TrueNAS","Server",[auto("https://www.truenas.com/download/",r"^TrueNAS-SCALE-(?P<v>[0-9.]+)\.iso$"),auto("https://www.truenas.com/download-truenas-community-edition/",r"^TrueNAS-SCALE-(?P<v>[0-9.]+)\.iso$")]),
("omv","OpenMediaVault (NAS)","Server",[auto(SF+"openmediavault/files/iso/",r"^openmediavault_(?P<v>[0-9.]+(?:-[0-9]+)?)-amd64\.iso$"),auto("https://www.openmediavault.org/download.html",r"^openmediavault_(?P<v>[0-9.]+(?:-[0-9]+)?)-amd64\.iso$")]),
("xcpng","XCP-ng (Virtualisierung)","Server",[auto("https://updates.xcp-ng.org/isos/",r"^xcp-ng-(?P<v>[0-9.]+(?:-[0-9]+)?)\.iso$"),auto("https://xcp-ng.org/",r"^xcp-ng-(?P<v>[0-9.]+(?:-[0-9]+)?)\.iso$")]),
("ipfire","IPFire (Firewall)","Netzwerk",[auto("https://www.ipfire.org/downloads",r"^ipfire-(?P<v>[0-9.]+-core[0-9]+)-x86_64\.iso$"),auto("https://downloads.ipfire.org/releases/ipfire-2.x/",r"^ipfire-(?P<v>[0-9.]+-core[0-9]+)-x86_64\.iso$")]),
("clonezilla","Clonezilla Live","Rettung",[sums("https://clonezilla.org/downloads/stable/data/CHECKSUMS.TXT",r"^clonezilla-live-(?P<v>[0-9.]+-[0-9]+)-amd64\.iso$","https://downloads.sourceforge.net/project/clonezilla/clonezilla_live_stable/{v}/{file}"),auto("https://clonezilla.org/downloads/stable/checksums-contents.php",r"^clonezilla-live-(?P<v>[0-9.]+-[0-9]+)-amd64\.iso$"),auto(SF+"clonezilla/files/clonezilla_live_stable/",r"^clonezilla-live-(?P<v>[0-9.]+-[0-9]+)-amd64\.iso$")]),
("netbootxyz","netboot.xyz (Systeme übers Netz starten)","Netzwerk",[auto("https://github.com/netbootxyz/netboot.xyz",r"^netboot\.xyz\.iso$")]),
("shredos","ShredOS (löscht Festplatten)","Diagnose",[auto("https://github.com/PartialVolume/shredos.x86_64",r"^shredos-(?P<v>[0-9.]+(?:_[0-9]+)?)_.*x86[-_]64.*\.iso$")]),
("supergrub","Super GRUB2 Disk","Rettung",[auto(SF+"supergrub2/files/",r"^supergrub2-(?:classic-)?(?P<v>[0-9.s]+?)-multiarch-CD\.iso$"),auto("https://www.supergrubdisk.org/category/download/supergrub2diskdownload/super-grub2-disk-stable/",r"^supergrub2-(?:classic-)?(?P<v>[0-9.s]+?)-multiarch-CD\.iso$")]),
("grml","Grml (Rettung für Admins)","Rettung",[auto("https://download.grml.org/",r"^grml-full-(?P<v>[0-9.]+)-amd64\.iso$"),auto("https://grml.org/download/",r"^grml-full-(?P<v>[0-9.]+)-amd64\.iso$")]),
("finnix","Finnix","Rettung",[auto("https://www.finnix.org/",r"^finnix-(?P<v>[0-9]+)\.iso$"),auto("https://www.finnix.org/releases/current/",r"^finnix-(?P<v>[0-9]+)\.iso$")]),
]
