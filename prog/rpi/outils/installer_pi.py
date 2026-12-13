#!/usr/bin/env python3
"""Installer la borne durable et son lancement au démarrage de Raspberry Pi OS.

Adaptation et intégration : Sedrick Noiseux. Données hors des versions du code.
Le programme tourne comme l'utilisateur, jamais en root. Aucun redémarrage forcé.
"""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

RACINE = Path(__file__).resolve().parents[3]
MARQUE = '# ESA — installation Sedrick Noiseux'
DEPENDANCES = 'import PyQt6.QtWidgets, can, serial, paho.mqtt.client, smbus2, lgpio, evdev'
FICHIERS_DONNEES = ('comptes.csv', 'operations.csv', 'transactions_t04.sqlite3',
    'demandes.sqlite3', 'mecanique.sqlite3', 'service.sqlite3', 'liberations.sqlite3')


def importer_session(source, destination):
    """Import explicite d'un banc arrêté, sans jamais fusionner deux historiques."""
    source, destination = Path(source).resolve(), Path(destination).resolve()
    if destination.exists() and any(destination.iterdir()):
        raise ValueError('Données durables déjà présentes : import refusé, aucune donnée écrasée')
    for nom in FICHIERS_DONNEES:
        if not (source / nom).is_file():
            raise ValueError(f'Session incomplète : {source / nom}')
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporaire = Path(tempfile.mkdtemp(prefix='import-', dir=destination.parent))
    try:
        for nom in (*FICHIERS_DONNEES, 'entrees.sqlite3'):
            origine = source / nom
            if not origine.exists():
                continue
            if nom.endswith('.sqlite3'):
                with sqlite3.connect(origine.as_uri() + '?mode=ro', uri=True) as lecture:
                    with sqlite3.connect(temporaire / nom) as copie:
                        lecture.backup(copie)
                        if copie.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                            raise ValueError('Base SQLite invalide : ' + nom)
            else:
                shutil.copy2(origine, temporaire / nom)
        # Les anciens bancs n'avaient pas ce journal. Une session importée dont
        # la fermeture n'est pas attestée garde ses dépôts en attente d'examen.
        if not (temporaire / 'entrees.sqlite3').exists():
            traces = source / 'peripheriques.jsonl'
            terminees = set()
            if traces.exists():
                for ligne in traces.read_text(encoding='utf-8').splitlines():
                    try:
                        e = json.loads(ligne)
                    except ValueError:
                        continue
                    if e.get('type') == 'DEPOT_TERMINE':
                        terminees.add(e['numero'])
            with sqlite3.connect(temporaire / 'transactions_t04.sqlite3') as db:
                transactions = db.execute("SELECT numero, place FROM transactions WHERE etat NOT IN ('ANNULEE','CLOTUREE')").fetchall()
            with sqlite3.connect(temporaire / 'entrees.sqlite3') as db:
                db.execute('CREATE TABLE entrees (numero INTEGER PRIMARY KEY, place INTEGER NOT NULL, terminee INTEGER NOT NULL)')
                db.executemany('INSERT INTO entrees VALUES (?, ?, ?)',
                    [(n, p, int(n in terminees)) for n, p in transactions])
        (temporaire / 'import.json').write_text(json.dumps({'source': str(source)}, indent=2) + '\n')
        if destination.exists():
            destination.rmdir()  # seulement le répertoire vide vérifié plus haut
        temporaire.rename(destination)
    finally:
        if temporaire.exists():
            shutil.rmtree(temporaire)


def copier_version(source, base):
    """Version immuable du logiciel ; aucun fichier actif n'est embarqué."""
    fichiers = [source / n for n in ('esa', 'esa-pi', 'esa-borne', 'esa-borne-moteurs')]
    if (source / 'VERSION_FINALE.json').is_file():
        fichiers.append(source / 'VERSION_FINALE.json')
    for sous in ('rpi', 'pc', 'commun'):
        fichiers += [p for p in (source / 'prog' / sous).rglob('*') if p.is_file()
                     and not any(n in p.relative_to(source).parts for n in ('__pycache__', '.venv', 'actives'))
                     and p.suffix not in ('.pyc', '.sqlite3', '.jsonl', '.log', '.db')]
    empreinte = hashlib.sha256()
    for p in sorted(fichiers):
        empreinte.update(str(p.relative_to(source)).encode() + b'\0' + p.read_bytes())
    version = base / 'versions' / empreinte.hexdigest()[:16]
    if not version.exists():
        version.parent.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix='copie-', dir=version.parent))
        try:
            for p in fichiers:
                cible = stage / p.relative_to(source)
                cible.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, cible)
            for n in ('esa', 'esa-pi', 'esa-borne', 'esa-borne-moteurs'):
                (stage / n).chmod(0o755)
            stage.rename(version)
        finally:
            if stage.exists():
                shutil.rmtree(stage)
    return version


def ecrire_propre(fichier, texte, marque):
    if fichier.exists() and marque not in fichier.read_text():
        raise ValueError(f'Fichier non ESA conservé : {fichier}')
    fichier.parent.mkdir(parents=True, exist_ok=True)
    temporaire = fichier.with_name(fichier.name + '.tmp')
    temporaire.write_text(texte, encoding='utf-8')
    temporaire.replace(fichier)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--importer-session', type=Path, help='dossier explicite d’un banc fermé')
    parser.add_argument('--sans-systeme', action='store_true', help='session seulement ; ni sudo, ni CAN, ni auto-login')
    parser.add_argument('--accueil', action='store_true',
                        help='ouvrir l’accueil au démarrage ; panneau Opérateur accessible par son bouton')
    parser.add_argument('--interface-client', action='store_true',
                        help='borne finale sans les contrôles opérateur sur l’écran client')
    profil = parser.add_mutually_exclusive_group()
    profil.add_argument('--moteurs-reels', dest='moteurs_reels', action='store_true', default=None)
    profil.add_argument('--sans-moteurs', dest='moteurs_reels', action='store_false')
    parser.add_argument('--rampe', choices=('operateur', 'reelle'),
                        help='avec moteurs réels ; sans option, conserver le choix installé')
    parser.add_argument('--python', type=Path, default=Path.home() / '.venvs/esa-t13/bin/python')
    args = parser.parse_args(argv)
    if os.geteuid() == 0:
        parser.error('Lancer comme etudiant, sans sudo ; les étapes système demanderont sudo elles-mêmes')
    base = Path(os.environ.get('XDG_DATA_HOME', str(Path.home() / '.local/share'))) / 'esa'
    config = Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home() / '.config')))
    runtime = Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}'))
    ancien = base / 'demarrer-borne.sh'
    ancien_texte = ancien.read_text() if ancien.exists() else ''
    if args.moteurs_reels is None:
        args.moteurs_reels = 'esa-borne-moteurs' in ancien_texte
    if args.rampe == 'reelle' and not args.moteurs_reels:
        parser.error('--rampe reelle nécessite --moteurs-reels')
    if args.rampe is None:
        args.rampe = 'reelle' if args.moteurs_reels and '--rampe reelle' in ancien_texte else 'operateur'
    if args.interface_client and (not args.moteurs_reels or args.rampe != 'reelle'):
        parser.error('--interface-client exige --moteurs-reels --rampe reelle')
    if not runtime.is_dir():
        parser.error('Session utilisateur absente')
    with (runtime / 'esa-pi-integration.lock').open('a') as verrou:
        try:
            fcntl.flock(verrou, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error('Fermer la borne avant de l’installer ou de la mettre à jour')
        if not args.sans_systeme:
            modele = Path('/proc/device-tree/model')
            if not modele.exists() or 'Raspberry Pi' not in modele.read_text():
                parser.error('Installation système réservée au Raspberry Pi')
            if not Path('/etc/init.d/lightdm').exists() or not shutil.which('raspi-config'):
                parser.error('Raspberry Pi OS avec bureau et LightDM requis')
        # Refuser les collisions avant de publier une nouvelle version.
        propres = ((config / 'autostart/esa-pi-integration.desktop', 'X-ESA-Profil=integration-sans-moteurs'),
                   (Path.home() / '.local/share/applications/esa-borne.desktop', 'X-ESA-Profil=integration-sans-moteurs'),
                   (base / 'demarrer-borne.sh', MARQUE))
        if not args.sans_systeme:
            propres += ((Path('/etc/systemd/system/esa-can.service'), 'Sedrick Noiseux'),
                        (Path('/usr/local/lib/esa/preparer_can.py'), 'Sedrick Noiseux'))
        for existant, marque in propres:
            if existant.exists() and marque not in existant.read_text():
                raise ValueError(f'Fichier non ESA conservé : {existant}')
        python = args.python.expanduser().absolute()
        valide = python.is_file() and subprocess.run([str(python), '-c', DEPENDANCES], capture_output=True).returncode == 0
        if not valide:
            if args.sans_systeme:
                parser.error('Environnement Python incomplet ; utiliser le venv testé avec les périphériques')
            subprocess.run(['sudo', 'apt-get', 'update'], check=True)
            subprocess.run(['sudo', 'apt-get', 'install', '-y', 'python3-venv', 'python3-dev',
                            'build-essential', 'qt6-wayland', 'libxcb-cursor0', 'can-utils', 'iproute2'], check=True)
            if not python.is_file():
                subprocess.run(['python3', '-m', 'venv', str(python.parent.parent)], check=True)
            subprocess.run([str(python), '-m', 'pip', 'install', '-r',
                            str(RACINE / 'prog/requirements-peripheriques.txt')], check=True)
            subprocess.run([str(python), '-c', DEPENDANCES], check=True)
        # Import avant publication du lanceur : aucune sélection implicite parmi les essais.
        if args.importer_session:
            importer_session(args.importer_session, base / 'borne-sans-moteurs')
        version = copier_version(RACINE, base)
        courant = base / 'application'
        if courant.exists() and not courant.is_symlink():
            raise ValueError(f'Chemin existant non géré : {courant}')
        provisoire = base / 'application.nouvelle'
        provisoire.unlink(missing_ok=True)
        provisoire.symlink_to(version, target_is_directory=True)
        provisoire.replace(courant)
        # .desktop et shell : pas de substitution de caractères spéciaux.
        for p in (courant, python):
            if any(c in str(p) for c in '\\"`$%\n\r'):
                raise ValueError('Chemin non pris en charge : ' + str(p))
        lanceur = base / 'demarrer-borne.sh'
        executable = 'esa-borne-moteurs' if args.moteurs_reels else 'esa-borne'
        option_rampe = ' --rampe reelle' if args.moteurs_reels and args.rampe == 'reelle' else ''
        option_interface = ' --interface-client' if args.interface_client else ''
        ecrire_propre(lanceur, f'#!/bin/sh\n{MARQUE}\nexport ESA_PYTHON="{python}"\n'
                      f'exec "{courant}/{executable}"{option_rampe}{option_interface} "$@"\n', MARQUE)
        lanceur.chmod(0o755)
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from outils.lancer_borne import MARQUE as MARQUE_BUREAU, DEFAUTS
        nom_profil = 'moteurs réels' if args.moteurs_reels else 'sans moteurs'
        ouverture = '' if args.accueil or args.interface_client else ' --operateur'
        desktop = (f'[Desktop Entry]\nType=Application\nName=ESA — {nom_profil}\n'
                   f'Exec="{lanceur}" --session{ouverture}\nTerminal=false\n{MARQUE_BUREAU}\n')
        mqtt = config / 'esa/pi-mqtt.json'
        mqtt.parent.mkdir(parents=True, exist_ok=True)
        if not mqtt.exists():
            mqtt.write_text(json.dumps(DEFAUTS, indent=2) + '\n')
        ecrire_propre(config / 'autostart/esa-pi-integration.desktop', desktop, MARQUE_BUREAU)
        ecrire_propre(Path.home() / '.local/share/applications/esa-borne.desktop', desktop, MARQUE_BUREAU)
        if not args.sans_systeme:
            # Fichier système propre à ESA. Pas de modification de l’overlay SPI,
            # des paramètres d’oscillateur CAN ou des services d’autres projets.
            cible = Path('/etc/systemd/system/esa-can.service')
            script = Path('/usr/local/lib/esa/preparer_can.py')
            for existant in (cible, script):
                if existant.exists() and 'Sedrick Noiseux' not in existant.read_text():
                    raise ValueError(f'Fichier système non ESA conservé : {existant}')
            unite = (MARQUE + '\n[Unit]\nDescription=ESA CAN 500 kbit/s\nAfter=local-fs.target\n'
                     'Before=display-manager.service\n[Service]\nType=oneshot\nRemainAfterExit=yes\n'
                     'ExecStart=/usr/bin/python3 /usr/local/lib/esa/preparer_can.py\nTimeoutStartSec=20\n'
                     '[Install]\nWantedBy=multi-user.target\n')
            with tempfile.TemporaryDirectory() as tmp:
                fichier = Path(tmp) / 'esa-can.service'
                fichier.write_text(unite)
                subprocess.run(['sudo', 'install', '-D', '-m', '644', str(fichier), str(cible)], check=True)
                subprocess.run(['sudo', 'install', '-D', '-m', '644',
                                str(RACINE / 'prog/rpi/outils/preparer_can.py'), str(script)], check=True)
            subprocess.run(['sudo', 'systemctl', 'daemon-reload'], check=True)
            subprocess.run(['sudo', 'systemctl', 'enable', 'esa-can.service'], check=True)
            # Préparer sans descendre un bus déjà actif ni démarrer l'application.
            subprocess.run(['sudo', '/usr/bin/python3', str(script)], check=True)
            groupes = [g for g in ('dialout', 'gpio', 'i2c', 'input')
                       if subprocess.run(['getent', 'group', g], capture_output=True).returncode == 0]
            if groupes:
                import getpass
                subprocess.run(['sudo', 'usermod', '-aG', ','.join(groupes), getpass.getuser()], check=True)
            raspi = Path(shutil.which('raspi-config')).read_text()
            if 'do_boot_target()' in raspi and 'do_autologin()' in raspi:
                subprocess.run(['sudo', 'raspi-config', 'nonint', 'do_boot_target', 'B2'], check=True)
                subprocess.run(['sudo', 'raspi-config', 'nonint', 'do_autologin', '2'], check=True)
            else:
                subprocess.run(['sudo', 'raspi-config', 'nonint', 'do_boot_behaviour', 'B4'], check=True)
        print(f'Application installée : {version}')
        print(f'Comptes et stationnements : {base / "borne-sans-moteurs"}')
        if args.interface_client:
            print('Écran client final. PC → Diagnostic → Initialiser les moteurs : fermeture automatique puis référencement.')
        else:
            print('MQTT conservé. Moteurs réels : référencement local obligatoire, rampe ' + args.rampe + '.'
                  if args.moteurs_reels else 'MQTT conservé. Démarrage hors service, barrière réelle, moteurs et IR de rampe simulés.')
        print('Prêt pour la prochaine session.' if args.sans_systeme else
              'Prêt pour le prochain démarrage. Quand la borne est libre : sudo reboot')
        return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, subprocess.CalledProcessError) as erreur:
        print(f'Installation ESA incomplète : {erreur}', file=sys.stderr)
        raise SystemExit(1)
