"""Contrat CAN du code C de Javier sur PC ; aucune preuve matérielle.
Adaptation et intégration : Sedrick Noiseux.
"""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

PROG = Path(__file__).resolve().parents[1]


class TestsFirmwareHaut(unittest.TestCase):
    @unittest.skipUnless(shutil.which('gcc'), 'gcc nécessaire au contrat C hôte')
    def test_parcours_can_et_rearmement_du_firmware_javier(self):
        haut = PROG / 'stm32_haut'
        banc = PROG / 'tests/haut'
        includes = [banc / 'fake_hal', haut / 'Core/Inc', *sorted((haut / 'Drivers/BSP').iterdir())]
        with TemporaryDirectory(prefix='esa-haut-c-') as tmp:
            exe = Path(tmp) / 'contrat-moteurs'
            commande = ['gcc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O1',
                        *[f'-I{p}' for p in includes if p.is_dir()],
                        str(haut / 'Core/Src/parking_high.c'),
                        str(haut / 'Core/Src/parking_high_can.c'),
                        str(banc / 'contrat_moteurs.c'), '-o', str(exe)]
            compilation = subprocess.run(commande, text=True, capture_output=True, timeout=30)
            self.assertEqual(compilation.returncode, 0, compilation.stdout + compilation.stderr)
            essai = subprocess.run([str(exe)], text=True, capture_output=True, timeout=10)
            self.assertEqual(essai.returncode, 0, essai.stdout + essai.stderr)
            self.assertIn('depots 1/10/14 et retrait 10 : OK', essai.stdout)
            self.assertIn('angle perdu : OK', essai.stdout)
