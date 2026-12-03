#!/usr/bin/env python3
"""Lance la borne, sans moteurs par défaut ; --moteurs-reels active le CAN moteur.

Aucun sudo, aucune modification de config.txt/SSH/auto-login. Le .desktop est
réservé à ce banc. La configuration MQTT utilisateur est conservée si présente.
"""
import argparse
from datetime import datetime
import fcntl
import json
import os
import signal
from pathlib import Path
import subprocess
import sys

MARQUE = 'X-ESA-Profil=integration-sans-moteurs'
RACINE = Path(__file__).resolve().parents[3]
DEFAUTS = {'ESA_MQTT_HOTE': '10.50.86.13', 'ESA_MQTT_PORT': '1883',
           'ESA_MQTT_PREFIXE': 'esa/Equipe_1', 'ESA_MQTT_TLS': '0'}


def configuration_base():
    return Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home() / '.config'))) / 'esa'


def configuration():
    fichier = configuration_base() / 'pi-mqtt.json'
    valeurs = dict(DEFAUTS)
    if fichier.exists():
        donnees = json.loads(fichier.read_text())
        if not isinstance(donnees, dict) or set(donnees) - set(DEFAUTS):
            raise ValueError('Configuration MQTT : clés inconnues')
        valeurs.update(donnees)
    environnement = dict(os.environ)
    for cle, valeur in valeurs.items():
        environnement.setdefault(cle, str(valeur))
    return environnement


def entree_bureau(racine=RACINE, *, persistant=False, moteurs_reels=False):
    # Chemins usuels du projet ; refus explicite des caractères qui demanderaient
    # deux niveaux d'échappement .desktop, jamais substitution dans un shell.
    chemin = str(racine / ('esa-borne-moteurs' if moteurs_reels else 'esa-borne' if persistant else 'esa-pi'))
    if any(c in chemin for c in '\\"`$%\n\r='):
        raise ValueError('Chemin incompatible avec le lanceur .desktop')
    profil = 'moteurs réels' if moteurs_reels else 'intégration sans moteurs'
    return (f'[Desktop Entry]\nType=Application\nName=ESA — {profil}\n'
            f'Exec="{chemin}" --session --operateur\nTerminal=false\n{MARQUE}\n')


def installer(*, retirer=False, persistant=False, moteurs_reels=False):
    base = configuration_base()
    fichier = base.parent / 'autostart' / 'esa-pi-integration.desktop'
    if fichier.exists() and MARQUE not in fichier.read_text():
        raise ValueError(f'Fichier existant préservé : {fichier}')
    if retirer:
        if fichier.exists():
            fichier.unlink()
        print('Démarrage automatique ESA désactivé ; configuration conservée.')
        return
    texte = entree_bureau(persistant=persistant, moteurs_reels=moteurs_reels)
    base.mkdir(parents=True, exist_ok=True)
    config = base / 'pi-mqtt.json'
    if not config.exists():
        with config.open('x') as f:
            json.dump(DEFAUTS, f, indent=2)
            f.write('\n')
    fichier.parent.mkdir(parents=True, exist_ok=True)
    fichier.write_text(texte)
    print(f'Démarrage de session installé : {fichier}')
    print('Profil moteurs réels, référencement local requis.' if moteurs_reels else
          'Profil sans moteurs, données persistantes, démarrage hors service.' if persistant else
          'Profil sans moteurs, données de test neuves, HORS_SERVICE, aucun mouvement au lancement.')
    print('Actif à la prochaine ouverture de session graphique ; auto-login non modifié.')


def executer(commande, *, env, **options):
    # Ctrl+C ne doit pas tuer brutalement Qt pendant la libération du servo.
    processus = subprocess.Popen(commande, env=env, **options)
    def transmettre(numero, _):
        if processus.poll() is None:
            processus.send_signal(numero)
    precedents = {s: signal.signal(s, transmettre) for s in (signal.SIGINT, signal.SIGTERM)}
    try:
        return processus.wait()
    finally:
        for numero, precedent in precedents.items():
            signal.signal(numero, precedent)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    choix = parser.add_mutually_exclusive_group()
    choix.add_argument('--installer-demarrage', action='store_true')
    choix.add_argument('--retirer-demarrage', action='store_true')
    parser.add_argument('--session', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--persistant', action='store_true')
    parser.add_argument('--moteurs-reels', action='store_true')
    args, suite = parser.parse_known_args(argv)
    if args.installer_demarrage or args.retirer_demarrage:
        if suite:
            parser.error('Aucun argument de banc attendu pour l’installation')
        installer(retirer=args.retirer_demarrage, persistant=args.persistant, moteurs_reels=args.moteurs_reels)
        return 0
    env = configuration()
    # SSH depuis le même utilisateur : utiliser la session Wayland locale observée.
    runtime = env.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}'
    if not env.get('WAYLAND_DISPLAY') and not env.get('DISPLAY'):
        if (Path(runtime) / 'wayland-0').exists():
            env.update(XDG_RUNTIME_DIR=runtime, WAYLAND_DISPLAY='wayland-0')
    if env.get('WAYLAND_DISPLAY') and not env.get('QT_QPA_PLATFORM'):
        env['QT_QPA_PLATFORM'] = 'wayland'
    verrou_path = Path(runtime) / 'esa-pi-integration.lock'
    if not Path(runtime).is_dir():
        raise RuntimeError('Session utilisateur absente : lancer depuis la session du Pi')
    with verrou_path.open('a') as verrou:
        try:
            fcntl.flock(verrou, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('Ce profil ESA est déjà lancé pour cet utilisateur.', file=sys.stderr)
            return 1
        commande = [sys.executable, '-B', str(RACINE / 'prog/rpi/main.py'),
                    '--integration-moteurs' if args.moteurs_reels else '--integration-sans-moteurs',
                    *(['--persistant'] if args.persistant else []), *suite]
        if args.session:
            dossier = Path.home() / 'esa-essais'
            dossier.mkdir(exist_ok=True)
            with (dossier / f'demarrage-{datetime.now():%Y%m%d-%H%M%S}.log').open('a') as journal:
                return executer(commande, env=env, stdout=journal, stderr=journal,
                                       stdin=subprocess.DEVNULL, pass_fds=(verrou.fileno(),))
        return executer(commande, env=env, pass_fds=(verrou.fileno(),))


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError) as e:
        print(f'ESA : {e}', file=sys.stderr)
        raise SystemExit(1)
