#!/usr/bin/env python3
"""Installation finale : moteurs et rampe réels, données conservées, accueil au boot.

Intégration : Sedrick Noiseux, 8 décembre 2026.
Réutilise l'installation durable : CAN, dépendances, session et verrou unique.
Aucun lancement de l'application, aucun mouvement, aucune remise à zéro.
"""
import argparse
from pathlib import Path
import subprocess
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from outils import installer_pi


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mise-a-jour', action='store_true',
                        help='Pi déjà installé : conserver CAN et auto-login, actualiser application et autostart')
    parser.add_argument('--python', type=Path, help='interpréteur du venv ESA déjà préparé')
    args = parser.parse_args(argv)
    options = ['--moteurs-reels', '--rampe', 'reelle', '--accueil', '--interface-client']
    if args.mise_a_jour:
        options.append('--sans-systeme')
    if args.python is not None:
        options += ['--python', str(args.python)]
    return installer_pi.main(options)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f'Installation finale incomplète : {exc}', file=sys.stderr)
        raise SystemExit(1)
