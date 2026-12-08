"""Intégration Sedrick Noiseux : pilotes C réels, registres et HAL simulés.

Ces essais ne prouvent pas le fonctionnement sur la maquette.
"""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

PROG = Path(__file__).resolve().parents[1]
HAUT = PROG / 'stm32_haut'


@unittest.skipUnless(shutil.which('gcc'), 'gcc requis')
class TestsIntegrationRampe(unittest.TestCase):
    def lancer(self, args):
        r = subprocess.run(args, text=True, capture_output=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_partage_des_registres_ir_feu_et_capteurs_etage(self):
        includes = [PROG / 'tests/t06/fake_registres', HAUT / 'Core/Inc',
                    *sorted((HAUT / 'Drivers/BSP').iterdir())]
        sources = [HAUT / 'Core/Src' / f for f in
                   ('t06_rampe.c', 't06_feu.c', 't06_pcb04.c', 'parking_high.c')]
        sources += [HAUT / 'Drivers/BSP' / f for f in
                    ('TCA6416A/tca6416a.c', 'ClickBoard_IO_MUX/clickboard_io_mux.c',
                     'InductiveSensor/inductive_sensor.c')]
        sources.append(PROG / 'tests/t06/test_rampe_partage_pcb04.c')
        with TemporaryDirectory() as tmp:
            exe = Path(tmp) / 'integration'
            self.lancer(['gcc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                         '-ffunction-sections', '-fdata-sections', '-Wl,--gc-sections',
                         *[f'-I{p}' for p in includes if p.is_dir()],
                         *map(str, sources), '-o', str(exe)])
            self.assertIn('sans faux passage', self.lancer([str(exe)]))

    def test_syntaxe_avec_les_entetes_stm32_du_projet(self):
        xml = ET.parse(HAUT / '.cproject')
        includes = list(dict.fromkeys(
            str(HAUT / v.attrib['value'].removeprefix('../'))
            for o in xml.findall('.//option') if o.attrib.get('valueType') == 'includePath'
            for v in o.findall('listOptionValue')))
        base = ['gcc', '-std=c11', '-DSTM32F407xx', '-DUSE_HAL_DRIVER',
                '-DESA_NOEUD=ESA_NOEUD_HAUT', *[f'-I{p}' for p in includes]]
        for nom in ('main.c', 'noeud.c', 't06_rampe.c', 't06_feu.c', 't06_pcb04.c'):
            with self.subTest(nom=nom):
                self.lancer(base + ['-Wall', '-Wextra', '-Werror',
                                    '-Wno-int-to-pointer-cast', '-Wno-pointer-to-int-cast',
                                    '-fsyntax-only', str(HAUT / 'Core/Src' / nom)])
