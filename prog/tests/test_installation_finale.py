"""Livraison finale Sedrick : installation, persistance et vraie commande de boot.

Ressources système et installation des dépendances simulées ; aucun GPIO/CAN.
Les lanceurs générés sont réellement exécutés avec un interpréteur témoin.
"""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from outils import installer_final_pi, installer_pi

RACINE = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('installation_pc_finale', RACINE/'prog/pc/installer_final.py')
pc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc)


class InstallationFinale(unittest.TestCase):
    def temoin(self, racine):
        interpreteur = racine/'venv/bin/python'
        interpreteur.parent.mkdir(parents=True)
        interpreteur.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        interpreteur.chmod(0o755)
        return interpreteur

    def test_pi_final_conserve_donnees_et_demarre_avec_rampe_reelle_sans_panneau(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            runtime = root/'runtime'; runtime.mkdir()
            env = {'XDG_DATA_HOME':str(root/'data'), 'XDG_CONFIG_HOME':str(root/'config'),
                   'XDG_RUNTIME_DIR':str(runtime)}
            donnees = root/'data/esa/borne-sans-moteurs'; donnees.mkdir(parents=True)
            for nom in (*installer_pi.FICHIERS_DONNEES, 'entrees.sqlite3'):
                (donnees/nom).write_bytes(b'historique local a ne pas modifier')
            mqtt = root/'config/esa/pi-mqtt.json'; mqtt.parent.mkdir(parents=True)
            mqtt.write_text('{"ESA_MQTT_HOTE":"broker-existant.local"}')
            avant = {p.name:p.read_bytes() for p in donnees.iterdir()}
            python = self.temoin(root)
            with patch.dict(os.environ, env), patch.object(Path, 'home', return_value=root), \
                 patch('outils.installer_pi.os.geteuid', return_value=1000), \
                 patch('outils.installer_pi.subprocess.run', return_value=SimpleNamespace(returncode=0)) as run, \
                 contextlib.redirect_stdout(io.StringIO()):
                for _ in range(2):
                    self.assertEqual(installer_final_pi.main(['--mise-a-jour','--python',str(python)]), 0)
                self.assertTrue(all(c.args[0][0] != 'sudo' for c in run.call_args_list))
            lanceur = root/'data/esa/demarrer-borne.sh'
            # Exécution réelle du shell : contrôle des arguments transmis à Python.
            r = subprocess.run([str(lanceur), '--session'], capture_output=True, text=True, check=True)
            for attendu in ('--persistant', '--moteurs-reels', '--rampe\nreelle', '--session', '--interface-client'):
                self.assertIn(attendu, r.stdout)
            self.assertNotIn('--operateur', r.stdout)
            desktop = root/'config/autostart/esa-pi-integration.desktop'
            self.assertIn('--session\n', desktop.read_text())
            self.assertNotIn('--operateur', desktop.read_text())
            self.assertEqual(len(list(desktop.parent.glob('esa*.desktop'))), 1)
            self.assertEqual({p.name:p.read_bytes() for p in donnees.iterdir()}, avant)
            self.assertEqual(json.loads(mqtt.read_text())['ESA_MQTT_HOTE'], 'broker-existant.local')
            manifeste = root/'data/esa/application/VERSION_FINALE.json'
            self.assertEqual(json.loads(manifeste.read_text())['profil_cible'], 'MOTEURS_REELS_RAMPE_REELLE')

    def test_pi_final_n_accepte_pas_un_profil_simule(self):
        with patch.object(installer_pi, 'main') as installer, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                installer_final_pi.main(['--sans-moteurs'])
            with self.assertRaises(SystemExit):
                installer_final_pi.main(['--rampe','operateur'])
            installer.assert_not_called()

    def test_installation_complete_demande_configuration_systeme(self):
        with patch.object(installer_pi, 'main', return_value=0) as installer:
            self.assertEqual(installer_final_pi.main([]), 0)
            options = installer.call_args.args[0]
            self.assertNotIn('--sans-systeme', options)
            self.assertIn('--accueil', options)
            self.assertEqual(options[:3], ['--moteurs-reels','--rampe','reelle'])

    def test_pc_lanceur_reel_et_journal_preserves(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); python = self.temoin(root)
            data = root/'data'; journal = data/'esa/t13-service-sim-pc.sqlite3'
            journal.parent.mkdir(parents=True); journal.write_bytes(b'demandes existantes')
            env = {'XDG_DATA_HOME': str(data)}
            with patch.dict(os.environ, env), patch.object(Path, 'home', return_value=root), \
                 patch.object(pc.os, 'geteuid', return_value=1000), \
                 patch.object(pc.subprocess, 'run', return_value=SimpleNamespace(returncode=0)), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(pc.main(['--python', str(python)]), 0)
                self.assertEqual(pc.main(['--python', str(python)]), 0)
            lanceur = data/'esa/demarrer-supervision.sh'
            r = subprocess.run([str(lanceur),'--fenetre'], capture_output=True, text=True, check=True,
                               env=dict(os.environ, ESA_MQTT_HOTE='broker-existant.local', ESA_JOURNAL_PC=str(journal)))
            self.assertIn('prog/pc/main.py', r.stdout)
            self.assertIn('--fenetre', r.stdout)
            self.assertIn(str(journal), r.stdout)
            self.assertEqual(journal.read_bytes(), b'demandes existantes')
            self.assertTrue((data/'applications/esa-supervision.desktop').is_file())

    def test_pc_fichier_etranger_refuse_avant_dependances(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cible = root/'applications/esa-supervision.desktop'; cible.parent.mkdir()
            cible.write_text('autre logiciel')
            with patch.dict(os.environ, {'XDG_DATA_HOME': str(root)}), \
                 patch.object(pc.os, 'geteuid', return_value=1000), patch.object(pc.subprocess, 'run') as run:
                with self.assertRaises(ValueError): pc.main([])
                run.assert_not_called()
            self.assertEqual(cible.read_text(), 'autre logiciel')


if __name__ == '__main__':
    unittest.main()
