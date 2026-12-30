"""
Vérifie que REKA.exe se ferme sans message quand son dossier temporaire est verrouillé.

Lance l'auto-test de l'exe, garde ouvert un fichier de son dossier _MEIxxxx
(comme le ferait un programme resté ouvert), puis attend la fin. Avec la boîte
« Failed to remove temporary directory », l'exe ne se terminerait jamais.

Usage (Windows) : python test_fermeture.py REKA.exe
"""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

START_S = 60
CLOSE_S = 180


def main() -> None:
    exe = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        temp, data = Path(tmp) / "temp", Path(tmp) / "appdata"
        temp.mkdir()
        data.mkdir()
        env = {**os.environ, "TEMP": str(temp), "TMP": str(temp), "APPDATA": str(data)}
        process = subprocess.Popen([str(exe), "--selftest", str(Path(tmp) / "console.png")], env=env)
        try:
            deadline = time.monotonic() + START_S
            while not (found := list(temp.glob("_MEI*/config.json"))):
                if process.poll() is not None or time.monotonic() > deadline:
                    sys.exit("Dossier temporaire de REKA.exe introuvable")
                time.sleep(0.02)
            with open(found[0], "rb"):        # ouvert sans partage de suppression : verrouillé
                try:
                    code = process.wait(timeout=CLOSE_S)
                except subprocess.TimeoutExpired:
                    sys.exit("REKA.exe ne se ferme pas : boîte de message affichée ?")
                if not found[0].exists():
                    sys.exit("Le fichier n'était pas verrouillé : essai non valable")
            if code != 0:
                sys.exit(f"REKA.exe a renvoyé le code {code}")
            print("OK : fermeture sans message malgré un dossier temporaire verrouillé")
        finally:
            if process.poll() is None:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], check=False)


if __name__ == "__main__":
    main()
