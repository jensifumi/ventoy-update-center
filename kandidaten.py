N=r"(?P<v>[0-9][0-9.]*)"
def sums(u,rx,d): return {"type":"sums_file","sums_url":u,"file_regex":rx,"download_url":d}
def dirs(i,dr,su,rx,d,**k): return dict({"type":"dir_then_sums","index_url":i,"dir_regex":dr,"sums_url":su,"file_regex":rx,"download_url":d},**k)
def auto(u,rx): return {"type":"auto_link","url":u,"file_regex":rx}
LTS=r'href="(?P<v>[0-9][02468]\.04(?:\.[0-9]+)*)/"'
def flavor(f):
    b=f"https://cdimage.ubuntu.com/{f}/releases/"; return [dirs(b,LTS,b+"{dir}/release/SHA256SUMS",rf"^{f}-(?P<v>[0-9]+\.04(?:\.[0-9]+)*)-desktop-amd64\.iso$",b+"{dir}/release/{file}")]
SF="https://sourceforge.net/projects/"
C=[
("mxlinux","MX Linux (Xfce)","Linux",[auto(SF+"mx-linux/files/Final/Xfce/",r"^MX-(?P<v>[0-9.]+)_(?:Xfce_)?x64\.iso$"),auto("https://mirrors.edge.kernel.org/mxlinux-iso/MX/Final/Xfce/",r"^MX-(?P<v>[0-9.]+)_.*x64\.iso$")]),
("linuxlite","Linux Lite","Linux",[auto(SF+"linux-lite/files/",r"^linux-lite-(?P<v>[0-9.]+)-64bit\.iso$"),auto("https://www.linuxliteos.com/download.php",r"^linux-lite-(?P<v>[0-9.]+)-64bit\.iso$")]),
("antix","antiX (alte Rechner)","Linux",[auto(SF+"antix-linux/files/Final/",r"^antiX-(?P<v>[0-9.]+)_x64-full\.iso$")]),
("omv","OpenMediaVault (NAS)","Server",[auto(SF+"openmediavault/files/iso/",r"^openmediavault_(?P<v>[0-9.]+(?:-[0-9]+)?)-amd64\.iso$"),auto("https://www.openmediavault.org/download.html",r"^openmediavault_(?P<v>[0-9.]+(?:-[0-9]+)?)-amd64\.iso$")]),
("clonezilla","Clonezilla Live","Rettung",[sums("https://clonezilla.org/downloads/stable/data/CHECKSUMS.TXT",r"^clonezilla-live-(?P<v>[0-9.]+-[0-9]+)-amd64\.iso$","https://downloads.sourceforge.net/project/clonezilla/clonezilla_live_stable/{v}/{file}"),auto("https://clonezilla.org/downloads/stable/checksums-contents.php",r"^clonezilla-live-(?P<v>[0-9.]+-[0-9]+)-amd64\.iso$"),auto(SF+"clonezilla/files/clonezilla_live_stable/",r"^clonezilla-live-(?P<v>[0-9.]+-[0-9]+)-amd64\.iso$")]),
("nobara","Nobara","Linux",[auto("https://nobaraproject.org/download.html",r"^Nobara-[0-9]+-Desktop-(?P<v>[0-9-]+)\.iso$")]),
("popos","Pop","Linux",[auto("https://api.pop-os.org/builds/24.04/generic",r"^pop-os_(?P<v>[0-9.]+_amd64_generic_[0-9]+)\.iso$")]),
("nixos","NixOS","Linux",[auto("https://nixos.org/download/",r"^latest-nixos-graphical-x86_64-linux\.iso$")]),
("kdeneon","KDE neon","Linux",[auto(u,r"^neon-user-(?P<v>[0-9]{8}-?[0-9]*)\.iso$") for u in ("https://neon.kde.org/download","https://files.kde.org/neon/images/user/","https://files.kde.org/neon/images/")]),
("zorin","Zorin","Linux",[auto(u,r"^Zorin-OS-(?P<v>[0-9.]+)-Core-64-bit.*\.iso$") for u in ("https://sourceforge.net/projects/zorin-os/files/","https://zorin.com/os/download/","https://zorin.com/os/download/18/core/")]),
("supergrub","SG2D","Rettung",[auto("https://sourceforge.net/projects/supergrub2/files/",r"^supergrub2-(?:classic-)?(?P<v>[0-9.s]+?)-multiarch-CD\.iso$")]),
("garuda","Garuda","Linux",[dict(auto("https://iso.builds.garudalinux.org/iso/latest/garuda/mokka/latest.iso",r"^latest\.iso$"),target_name="garuda-mokka-{v}.iso")]),
("lmcnc","LinuxCNC","CNC",[auto("https://linuxcnc.org/downloads/",r"^linuxcnc_(?P<v>[0-9.]+)-amd64\.hybrid\.iso$"),auto("http://www.linuxcnc.org/iso/".replace("http:","https:"),r"^linuxcnc_(?P<v>[0-9.]+)-amd64\.hybrid\.iso$")]),
]
