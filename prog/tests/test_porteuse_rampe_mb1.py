"""Integration Sedrick : porteuse MB1 independante des timers moteurs."""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

PROG = Path(__file__).resolve().parents[1]
HAUT = PROG/'stm32_haut'


@unittest.skipUnless(shutil.which('gcc'), 'gcc requis')
class PorteuseRampe(unittest.TestCase):
    def compiler(self):
        xml = ET.parse(HAUT/'.cproject')
        includes = list(dict.fromkeys(str(HAUT/v.attrib['value'].removeprefix('../'))
                        for o in xml.findall('.//option') if o.attrib.get('valueType') == 'includePath'
                        for v in o.findall('listOptionValue')))
        return ['gcc', '-std=c11', '-DSTM32F407xx', '-DUSE_HAL_DRIVER',
                '-DESA_NOEUD=ESA_NOEUD_HAUT', '-Wall', '-Wextra', '-Werror',
                '-Wno-int-to-pointer-cast', '-Wno-pointer-to-int-cast', *[f'-I{p}' for p in includes]]

    def lancer(self, commande):
        r = subprocess.run(commande, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_hal_reel_sortie_complementaire_et_independance_moteurs(self):
        hal = HAUT/'Drivers/STM32F4xx_HAL_Driver/Src'
        sources = [HAUT/'Core/Src/porteuse_rampe.c', PROG/'tests/t06/test_porteuse_rampe_mmio.c',
                   *[hal/n for n in ('stm32f4xx_hal_tim.c', 'stm32f4xx_hal_tim_ex.c', 'stm32f4xx_hal_gpio.c')]]
        with TemporaryDirectory() as t:
            exe = str(Path(t)/'porteuse')
            # Sur hote 64 bits, les constantes UL des HAL ont 64 bits ; les
            # complements de masques se tronquent normalement aux registres 32 bits.
            self.lancer(self.compiler() + ['-Wno-error=overflow', '-ffunction-sections', '-fdata-sections',
                        '-Wl,--gc-sections', *map(str, sources), '-o', exe])
            self.assertIn('TIM3/TIM5 et autres broches preserves', self.lancer([exe]))

    def test_syntaxe_et_demarrage_sans_home_automatique(self):
        for nom in ('main.c', 'stm32f4xx_hal_msp.c', 'porteuse_rampe.c'):
            self.lancer(self.compiler() + ['-fsyntax-only', str(HAUT/'Core/Src'/nom)])
        main = (HAUT/'Core/Src/main.c').read_text()
        init = main.split('/* USER CODE BEGIN 2 */', 1)[1].split('/* USER CODE END 2 */', 1)[0]
        self.assertNotIn('ParkingHigh_Home()', init)
        self.assertIn('ParkingHigh_Init(&hi2c1)', init)
        self.assertIn('T06_Pcb04_Init(&s_rampe_pcb04, &hi2c3,', init)
        self.assertNotIn('scan_rampe.h', main)


if __name__ == '__main__':
    unittest.main()
