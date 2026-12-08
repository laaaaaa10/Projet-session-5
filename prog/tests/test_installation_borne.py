"""Installation sans hôte privilégié. Adaptation : Sedrick Noiseux."""
import json
import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_t12_lancement_pi import configuration
from outils import installer_pi
from outils.preparer_can import preparer


class TestsInstallationBorne(unittest.TestCase):
    def test_mise_a_jour_conserve_donnees_mqtt_et_installe_un_seul_lanceur(self):
        with TemporaryDirectory() as tmp:
            racine = Path(tmp)
            runtime = racine / 'runtime'; runtime.mkdir()
            config = racine / 'config'; (config / 'esa').mkdir(parents=True)
            mqtt = config / 'esa/pi-mqtt.json'
            mqtt.write_text('{"ESA_MQTT_HOTE":"mon-broker"}')
            data = racine / 'data'
            actifs = data / 'esa/borne-sans-moteurs'; actifs.mkdir(parents=True)
            comptes = actifs / 'comptes.csv'; comptes.write_text('soldes à conserver')
            environ = {'XDG_DATA_HOME': str(data), 'XDG_CONFIG_HOME': str(config),
                       'XDG_RUNTIME_DIR': str(runtime)}
            # Une installation réelle de dépendances ne doit jamais être déclenchée ici.
            with patch.dict(os.environ, environ), patch.object(Path, 'home', return_value=racine), \
                 patch('outils.installer_pi.subprocess.run', return_value=SimpleNamespace(returncode=0)) as run:
                self.assertEqual(installer_pi.main(['--sans-systeme', '--python', '/usr/bin/python3']), 0)
                version = (data / 'esa/application').resolve()
                self.assertEqual(installer_pi.main(['--sans-systeme', '--python', '/usr/bin/python3']), 0)
                self.assertEqual((data / 'esa/application').resolve(), version)
                self.assertEqual(comptes.read_text(), 'soldes à conserver')
                self.assertEqual(json.loads(mqtt.read_text())['ESA_MQTT_HOTE'], 'mon-broker')
                desktop = config / 'autostart/esa-pi-integration.desktop'
                self.assertIn('--session --operateur', desktop.read_text())
                self.assertIn('esa-borne', (data / 'esa/demarrer-borne.sh').read_text())
                self.assertTrue(all(c.args[0][0] != 'sudo' for c in run.call_args_list))
                # Activation réelle, réinstallation puis retour au profil sans
                # moteurs : même stockage et même configuration MQTT.
                base_args = ['--sans-systeme', '--python', '/usr/bin/python3']
                self.assertEqual(installer_pi.main([*base_args, '--moteurs-reels']), 0)
                lanceur = data / 'esa/demarrer-borne.sh'
                self.assertIn('esa-borne-moteurs', lanceur.read_text())
                self.assertEqual(installer_pi.main(base_args), 0)
                self.assertIn('esa-borne-moteurs', lanceur.read_text())
                self.assertEqual(comptes.read_text(), 'soldes à conserver')
                self.assertEqual(json.loads(mqtt.read_text())['ESA_MQTT_HOTE'], 'mon-broker')
                self.assertNotIn('--rampe reelle', lanceur.read_text())
                self.assertEqual(installer_pi.main([*base_args, '--rampe', 'reelle']), 0)
                self.assertIn('--rampe reelle', lanceur.read_text())
                self.assertEqual(installer_pi.main(base_args), 0)
                self.assertIn('--rampe reelle', lanceur.read_text())
                self.assertEqual(installer_pi.main([*base_args, '--rampe', 'operateur']), 0)
                self.assertNotIn('--rampe reelle', lanceur.read_text())
                self.assertEqual(installer_pi.main([*base_args, '--rampe', 'reelle']), 0)
                self.assertEqual(installer_pi.main([*base_args, '--sans-moteurs']), 0)
                self.assertNotIn('esa-borne-moteurs', lanceur.read_text())
                self.assertNotIn('--rampe reelle', lanceur.read_text())

    def test_fichier_etranger_et_import_sur_donnees_existantes_refuses(self):
        with TemporaryDirectory() as tmp:
            racine = Path(tmp)
            cible = racine / 'app.desktop'; cible.write_text('autre application')
            with self.assertRaises(ValueError):
                installer_pi.ecrire_propre(cible, installer_pi.MARQUE, installer_pi.MARQUE)
            with self.assertRaises(ValueError):
                installer_pi.importer_session(racine / 'source', racine)
            self.assertEqual(cible.read_text(), 'autre application')

    def test_import_ancien_banc_conserve_billets_soldes_et_preuves_de_depot(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / 'ancien-banc'; source.mkdir()
            for nom in installer_pi.FICHIERS_DONNEES:
                if nom.endswith('.sqlite3'):
                    with sqlite3.connect(source / nom) as db:
                        db.execute('CREATE TABLE controle (valeur TEXT)')
                else:
                    (source / nom).write_text('historique conservé')
            with sqlite3.connect(source / 'transactions_t04.sqlite3') as db:
                db.execute('CREATE TABLE transactions (numero INTEGER, place INTEGER, etat TEXT)')
                db.executemany('INSERT INTO transactions VALUES (?, ?, ?)',
                    [(123456, 4, 'STATIONNEMENT'), (234567, 5, 'RESERVATION')])
            (source / 'peripheriques.jsonl').write_text(json.dumps(
                {'type':'DEPOT_TERMINE', 'numero':123456, 'place':4}) + '\n')
            cible = Path(tmp) / 'durable'
            installer_pi.importer_session(source, cible)
            self.assertEqual((cible / 'comptes.csv').read_bytes(), (source / 'comptes.csv').read_bytes())
            with sqlite3.connect(cible / 'entrees.sqlite3') as db:
                self.assertEqual(db.execute('SELECT * FROM entrees ORDER BY numero').fetchall(),
                    [(123456, 4, 1), (234567, 5, 0)])
            self.assertFalse((source / 'entrees.sqlite3').exists())

    def test_can_actif_jamais_descendu_ou_reconfigure(self):
        def lien(debit):
            return json.dumps([{'flags': ['UP'], 'linkinfo': {'info_kind': 'can',
                'info_data': {'bittiming': {'bitrate': debit}}}}])
        commandes = []
        def run(args, **kw):
            commandes.append(args)
            return SimpleNamespace(returncode=0, stdout=lien(500000))
        preparer(run, lambda _: None)
        self.assertEqual(len(commandes), 1)
        with self.assertRaises(RuntimeError):
            preparer(lambda *a, **kw: SimpleNamespace(returncode=0, stdout=lien(250000)))

    def test_can_inactif_configure_500k_sans_emettre(self):
        commandes = []
        def run(args, **kw):
            commandes.append(args)
            return SimpleNamespace(returncode=0, stdout=json.dumps([
                {'flags': [], 'linkinfo': {'info_kind': 'can'}}]))
        preparer(run, lambda _: None)
        self.assertEqual(commandes[-2:], [
            ['ip','link','set','can0','type','can','bitrate','500000','restart-ms','100'],
            ['ip','link','set','can0','up']])
