#!/usr/bin/env python3
"""Installer la supervision PC Linux et son raccourci sans toucher au journal MQTT.

Intégration : Sedrick Noiseux, 8 décembre 2026. Le dépôt reste la source du
client ; le lanceur conserve les variables ESA_MQTT_* et le journal existant.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

RACINE = Path(__file__).resolve().parents[2]
MARQUE = 'ESA — supervision finale Sedrick Noiseux'


def ecrire(path, texte, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, nom = tempfile.mkstemp(prefix='.esa-pc-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(texte)
        os.chmod(nom, mode)
        os.replace(nom, path)
    finally:
        Path(nom).unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--python', type=Path, default=Path.home()/'.venvs/esa-t13/bin/python')
    args = parser.parse_args(argv)
    if os.geteuid() == 0:
        parser.error('Lancer comme utilisateur du PC, sans sudo.')
    python = args.python.expanduser().absolute()
    data = Path(os.environ.get('XDG_DATA_HOME', str(Path.home()/'.local/share')))
    lanceur = data/'esa/demarrer-supervision.sh'
    desktop = data/'applications/esa-supervision.desktop'
    for p in (RACINE, python, lanceur):
        if any(c in str(p) for c in '\\"`$%\n\r'):
            parser.error('Chemin non pris en charge : ' + str(p))
    for p in (lanceur, desktop):
        if p.exists() and MARQUE not in p.read_text():
            raise ValueError('Fichier existant non ESA conservé : ' + str(p))
    if not python.is_file():
        if python.name != 'python' or python.parent.name != 'bin':
            parser.error('Pour créer un venv, utiliser un chemin .../bin/python.')
        if python.parent.parent.exists():
            parser.error('Venv incomplet existant : le réparer ou choisir un autre --python.')
        subprocess.run([sys.executable, '-m', 'venv', str(python.parent.parent)], check=True)
    verifie = subprocess.run([str(python), '-c', 'import PyQt6.QtWidgets, paho.mqtt.client'], capture_output=True)
    if verifie.returncode:
        subprocess.run([str(python), '-m', 'pip', 'install', '-r', str(RACINE/'prog/pc/requirements.txt')], check=True)
        subprocess.run([str(python), '-c', 'import PyQt6.QtWidgets, paho.mqtt.client'], check=True)
    # Les clients ne sont pas démarrés par l'installation. Le dossier de
    # demandes n'est ni ouvert ni migré : identifiants et crédits conservés.
    ecrire(lanceur, '#!/bin/sh\n# '+MARQUE+'\n'
           f'export ESA_PYTHON="{python}"\nexec /bin/sh "{RACINE}/esa" "$@"\n', 0o755)
    ecrire(desktop, '[Desktop Entry]\nType=Application\nName=ESA — Supervision\n'
           f'Exec="{lanceur}"\nTerminal=false\nCategories=Education;\nComment={MARQUE}\n', 0o644)
    print('Supervision installée :', lanceur)
    print('Raccourci : ESA — Supervision. Configuration MQTT et journal existants conservés.')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f'Installation PC incomplète : {exc}', file=sys.stderr)
        raise SystemExit(1)
