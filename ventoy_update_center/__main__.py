import os
import sys


def _clean_env():
    """Im AppImage (PyInstaller) zeigt LD_LIBRARY_PATH auf die mitgelieferten Bibliotheken.
    Systemwerkzeuge wie lsblk, udisksctl oder xdg-open sollen die Bibliotheken des Systems nutzen."""
    if not getattr(sys, "frozen", False):
        return
    for var in ("LD_LIBRARY_PATH", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH"):
        orig = os.environ.pop(var + "_ORIG", None)
        if orig is not None:
            os.environ[var] = orig
        else:
            os.environ.pop(var, None)
    # Mitgeliefertes OpenSSL kennt den Zertifikatsort des jeweiligen Systems nicht.
    if not os.environ.get("SSL_CERT_FILE"):
        for ca in ("/etc/ssl/certs/ca-certificates.crt",   # Arch/CachyOS, Debian, Ubuntu, Mint
                   "/etc/pki/tls/certs/ca-bundle.crt",     # Fedora, RHEL
                   "/etc/ssl/ca-bundle.pem",               # openSUSE
                   "/etc/ssl/cert.pem"):
            if os.path.isfile(ca):
                os.environ["SSL_CERT_FILE"] = ca
                break


def main():
    _clean_env()
    if "--check" in sys.argv:          # wöchentliche Prüfung im Hintergrund (systemd-Timer)
        from .core import background_check
        return background_check()
    from .gui import main as gui_main
    return gui_main()


if __name__ == "__main__":
    sys.exit(main())
