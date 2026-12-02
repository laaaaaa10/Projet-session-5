"""Installation de session dans un dossier temporaire, sans toucher au Pi."""
import os
import signal
import subprocess
import time
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'rpi'))
from outils.lancer_borne import installer, configuration, entree_bureau


class TestsDemarragePi(unittest.TestCase):
    def test_installation_conserve_configuration_et_retrait_seulement_fichier_esa(self):
        with TemporaryDirectory() as racine, patch.dict(os.environ,{'XDG_CONFIG_HOME':racine}):
            config=Path(racine)/'esa'/'pi-mqtt.json'
            config.parent.mkdir(); config.write_text('{"ESA_MQTT_HOTE":"broker-test.local"}')
            installer()
            fichier=Path(racine)/'autostart'/'esa-pi-integration.desktop'
            texte=fichier.read_text()
            self.assertIn('--session --operateur',texte)
            self.assertEqual(configuration()['ESA_MQTT_HOTE'],os.environ.get('ESA_MQTT_HOTE','broker-test.local'))
            installer(); self.assertEqual(fichier.read_text(),texte)
            installer(retirer=True)
            self.assertFalse(fichier.exists()); self.assertTrue(config.exists())

    def test_fichier_etranger_preserve_et_chemins_non_interpretes_par_shell(self):
        with TemporaryDirectory() as racine, patch.dict(os.environ,{'XDG_CONFIG_HOME':racine}):
            fichier=Path(racine)/'autostart'/'esa-pi-integration.desktop'
            fichier.parent.mkdir(); fichier.write_text('travail existant')
            with self.assertRaises(ValueError): installer()
            with self.assertRaises(ValueError): installer(retirer=True)
            self.assertEqual(fichier.read_text(),'travail existant')
        for chemin in ('/tmp/test$danger','/tmp/test%f','/tmp/test\nligne'):
            with self.assertRaises(ValueError): entree_bureau(Path(chemin))
        self.assertIn('Exec="/tmp/mon projet/esa-pi"',entree_bureau(Path('/tmp/mon projet')))

    def test_signal_transmis_permet_arret_propre_du_processus_graphique(self):
        with TemporaryDirectory() as dossier:
            pret = Path(dossier) / 'pret'
            ferme = Path(dossier) / 'ferme'
            enfant = ("import signal,time; from pathlib import Path; "
                      f"signal.signal(signal.SIGTERM,lambda *a:(Path({str(ferme)!r}).write_text('libere'),exit(0))); "
                      f"Path({str(pret)!r}).write_text('pret'); time.sleep(30)")
            parent = ("import os,sys; from outils.lancer_borne import executer; "
                      f"sys.exit(executer([sys.executable,'-c',{enfant!r}],env=dict(os.environ)))")
            env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'rpi'))
            processus = subprocess.Popen([sys.executable, '-c', parent], env=env)
            try:
                fin = time.monotonic() + 5
                while not pret.exists() and time.monotonic() < fin:
                    time.sleep(0.01)
                self.assertTrue(pret.exists())
                processus.send_signal(signal.SIGTERM)
                self.assertEqual(processus.wait(timeout=5), 0)
                self.assertEqual(ferme.read_text(), 'libere')
            finally:
                if processus.poll() is None:
                    processus.kill(); processus.wait()
