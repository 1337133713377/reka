"""
Construit le chargeur (bootloader) de REKA.exe sans son message de fermeture.

Quand un exe PyInstaller « onefile » ne peut pas supprimer son dossier
temporaire (antivirus, programme encore ouvert…), son chargeur affiche une
boîte « Failed to remove temporary directory » et reste ouvert derrière. Il
n'a pas d'option pour s'en passer : on le recompile sans ce message. REKA
supprime lui-même les dossiers restants (core/launch.py).

Usage (Windows, Visual Studio) : python bootloader_silencieux.py DOSSIER
  DOSSIER/runw.exe : chargeur à copier dans PyInstaller/bootloader/Windows-64bit-intel
"""

import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

REQUIREMENTS = Path(__file__).resolve().parents[2] / "reaper_mixer" / "requirements.txt"
WARNING = 'PYI_WARNING("Failed to remove temporary directory'
SILENT = 'PYI_DEBUG("Failed to remove temporary directory'


def main() -> None:
    out = Path(sys.argv[1]).resolve()
    # Même version que celle qui construit l'exe : le chargeur et l'archive vont ensemble
    version = re.search(r"^pyinstaller==([\d.]+)", REQUIREMENTS.read_text(encoding="utf-8"),
                        re.MULTILINE).group(1)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        subprocess.run([sys.executable, "-m", "pip", "download", f"pyinstaller=={version}",
                        "--no-deps", "--no-binary", "pyinstaller", "-d", tmp], check=True)
        with tarfile.open(next(Path(tmp).glob("pyinstaller-*.tar.gz"))) as archive:
            archive.extractall(tmp, filter="data")
        root = Path(tmp) / f"pyinstaller-{version}"
        source = root / "bootloader" / "src" / "pyi_main.c"
        text = source.read_text(encoding="utf-8")
        if text.count(WARNING) != 1:
            sys.exit(f"PyInstaller {version} : message introuvable dans pyi_main.c")
        source.write_text(text.replace(WARNING, SILENT), encoding="utf-8")
        subprocess.run([sys.executable, "./waf", "distclean", "all", "--target-arch=64bit"],
                       cwd=root / "bootloader", check=True)
        out.mkdir(parents=True, exist_ok=True)
        built = root / "PyInstaller" / "bootloader" / "Windows-64bit-intel" / "runw.exe"
        shutil.copy2(built, out / "runw.exe")
        print(f"Chargeur PyInstaller {version} : {out / 'runw.exe'}")


if __name__ == "__main__":
    main()
