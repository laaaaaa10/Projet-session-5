"""
test_t01_luminosite.py - T01 : luminosité de l'écran (interface T01 v1.1, §6, §8 et §9).

  - GestionLuminosite : conversion ADC → %, sens, fondu, hystérésis,
    mesures invalides, perte et reprise ;
  - CAN : décodage 0x320 (DB0 | DB1 << 8), trame SYNCHRO 0x080 ;
  - chaîne complète sur bus virtuel avec le STM32 Borne simulé (si python-can) ;
  - rétroéclairage /sys/class/backlight simulé dans un dossier temporaire ;
  - écran complet : voile logiciel et démarrage du radar.

Usage : python3 -m unittest prog/tests/test_t01_luminosite.py -v

Projet ESA - 243-557 - Automne 2026
"""
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

RPI = Path(__file__).resolve().parents[1] / "rpi"
sys.path.insert(0, str(RPI))

from modules.luminosite import (ID_LUMINOSITE_ETAT, ID_SYNCHRO_CMD,  # noqa: E402
                                GestionLuminosite, RetroEclairage)

try:
    import can  # noqa: F401
    CAN_DISPONIBLE = True
except ImportError:
    CAN_DISPONIBLE = False


class Horloge:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class TestGestionLuminosite(unittest.TestCase):
    def setUp(self):
        self.h = Horloge()
        self.appliquees = []
        self.lum = GestionLuminosite(appliquer=self.appliquees.append, horloge=self.h)

    def test_conversion_bornes(self):
        self.assertEqual(self.lum.convertir(0), 20)
        self.assertEqual(self.lum.convertir(4095), 100)
        self.assertEqual(self.lum.convertir(2048), 60)

    def test_sens_inverse(self):
        self.lum.inverse = True
        self.assertEqual(self.lum.convertir(0), 100)
        self.assertEqual(self.lum.convertir(4095), 20)

    def test_premiere_mesure_appliquee_directement(self):
        self.assertEqual(self.lum.obtenir_luminosite_ecran(), 100)     # avant toute mesure
        self.lum.traiter_luminosite(0)
        self.assertEqual(self.lum.obtenir_luminosite_ecran(), 20)
        self.assertEqual(self.appliquees, [20])

    def test_fondu_progressif(self):
        self.lum.traiter_luminosite(0)                  # 20 %
        self.lum.traiter_luminosite(4095)               # cible 100 %
        self.assertEqual(self.lum.obtenir_cible(), 100)
        self.assertEqual(self.lum.obtenir_luminosite_ecran(), 20)   # pas de saut brusque
        self.lum.mettre_a_jour()
        self.assertEqual(self.lum.obtenir_luminosite_ecran(), 22)   # pas de 2 %
        for _ in range(39):
            self.lum.mettre_a_jour()
        self.assertEqual(self.lum.obtenir_luminosite_ecran(), 100)  # 40 pas = 4 s
        self.lum.mettre_a_jour()
        self.assertEqual(self.appliquees[-1], 100)
        self.assertEqual(len(self.appliquees), 41)                  # rien de plus une fois arrivé

    def test_hysteresis_petites_variations(self):
        self.lum.traiter_luminosite(2048)               # 60 %
        self.appliquees.clear()
        for adc in (2060, 2030, 2070, 2040):            # ±1 % : cible et écran inchangés
            self.lum.traiter_luminosite(adc)
            self.lum.mettre_a_jour()
        self.assertEqual(self.appliquees, [])
        self.assertEqual(self.lum.obtenir_cible(), 60)
        self.assertEqual(self.lum.obtenir_luminosite_ecran(), 60)

    def test_mesures_invalides_ignorees(self):
        self.lum.traiter_luminosite(2048)
        for invalide in (-1, 4096, 70000, 12.5, None):
            self.lum.traiter_luminosite(invalide)
        self.assertEqual(self.lum.mesures_invalides, 5)
        self.assertEqual(self.lum.derniere_mesure, 2048)
        self.assertEqual(self.lum.obtenir_luminosite_ecran(), 60)

    def test_perte_et_reprise(self):
        self.assertFalse(self.lum.est_disponible())     # aucune mesure encore
        self.lum.traiter_luminosite(1000)
        self.assertTrue(self.lum.est_disponible())
        self.h.t += 151
        self.assertFalse(self.lum.est_disponible())     # plus de 150 s sans mesure
        consigne = self.lum.obtenir_luminosite_ecran()  # dernière valeur gardée
        self.lum.traiter_luminosite(1000)
        self.assertTrue(self.lum.est_disponible())
        self.assertEqual(self.lum.obtenir_luminosite_ecran(), consigne)

    def test_erreur_d_application_sans_effet(self):
        def appliquer_en_erreur(_pourcentage):
            raise OSError("écran")
        lum = GestionLuminosite(appliquer=appliquer_en_erreur)
        lum.traiter_luminosite(0)
        self.assertEqual(lum.obtenir_luminosite_ecran(), 20)


class TestTramesCAN(unittest.TestCase):
    def setUp(self):
        self.lum = GestionLuminosite()

    def test_decodage_little_endian(self):
        self.lum.traiter_trame(ID_LUMINOSITE_ETAT, bytes([0xFF, 0x0F]))     # 4095
        self.assertEqual(self.lum.derniere_mesure, 4095)
        self.lum.traiter_trame(ID_LUMINOSITE_ETAT, bytes([0x34, 0x02]))     # 0x234 = 564
        self.assertEqual(self.lum.derniere_mesure, 564)

    def test_trames_ignorees(self):
        self.lum.traiter_trame(0x321, bytes([0x10, 0x00]))                  # autre ID
        self.lum.traiter_trame(ID_LUMINOSITE_ETAT, bytes([0x10]))           # DLC 1
        self.lum.traiter_trame(ID_LUMINOSITE_ETAT, bytes([0x00, 0x10]))     # 4096 : hors plage
        self.assertIsNone(self.lum.derniere_mesure)
        self.assertEqual(self.lum.mesures_invalides, 1)

    def test_trame_synchro(self):
        self.assertEqual(GestionLuminosite.trame_synchro(), bytes([0x01]))
        self.assertEqual(ID_SYNCHRO_CMD, 0x080)


class TestRetroEclairage(unittest.TestCase):
    def test_sans_pilote(self):
        with tempfile.TemporaryDirectory() as vide:
            retro = RetroEclairage(dossier=None) if not os.path.isdir("/sys/class/backlight") \
                else RetroEclairage(dossier=os.path.join(vide, "absent"))
            self.assertFalse(retro.disponible)
            retro.appliquer(50)                         # aucune exception

    def test_ecriture_dans_sysfs_simule(self):
        with tempfile.TemporaryDirectory() as dossier:
            Path(dossier, "max_brightness").write_text("255")
            Path(dossier, "brightness").write_text("255")
            retro = RetroEclairage(dossier=dossier)
            self.assertTrue(retro.disponible)
            retro.appliquer(20)
            self.assertEqual(Path(dossier, "brightness").read_text(), "51")


@unittest.skipUnless(CAN_DISPONIBLE, "python-can non installé")
class TestBusVirtuel(unittest.TestCase):
    """SYNCHRO → STM32 Borne simulé → 0x320 → consigne, puis variation de lumière."""

    def test_chaine_complete(self):
        from communications.can_bus import ServiceCAN
        from exemples.simulateur_stm32_borne import SimulateurStm32Borne
        from modules.luminosite import creer_gestion_luminosite, demander_synchro

        simulateur = SimulateurStm32Borne(channel="test-t01-lum", adc_luminosite=0,
                                          periode_luminosite_s=3600)
        service = ServiceCAN(interface="virtual", channel="test-t01-lum")
        simulateur.demarrer()
        try:
            lum = creer_gestion_luminosite(service)
            service.demarrer()
            self.assertTrue(demander_synchro(service))
            self.attendre(lambda: lum.derniere_mesure is not None)
            self.assertEqual(lum.obtenir_luminosite_ecran(), 20)
            simulateur.changer_luminosite(4095)
            self.attendre(lambda: lum.derniere_mesure == 4095)
            self.assertEqual(lum.obtenir_cible(), 100)
        finally:
            service.arreter()
            simulateur.arreter()

    @staticmethod
    def attendre(condition, delai=3.0):
        limite = time.monotonic() + delai
        while not condition() and time.monotonic() < limite:
            time.sleep(0.02)


class TestEcranComplet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from interface.ecran_tactile import EcranTactile
        from interface.src.hardware.services import Services
        self.services = Services(simulation=True)
        self.ecran = EcranTactile(self.services)
        self.c = self.ecran.controleur

    def tearDown(self):
        self.c.minuterie_suivi.stop()
        self.app.removeEventFilter(self.c)
        self.ecran.deleteLater()
        self.services.arreter()

    def test_voile_suit_la_consigne(self):
        self.assertEqual(self.ecran.voile.pourcentage, 100)
        self.services.luminosite.traiter_luminosite(0)          # salle sombre : 20 %
        self.c._suivre_luminosite()
        self.assertEqual(self.ecran.voile.pourcentage, 20)
        self.assertFalse(self.ecran.voile.isHidden())

    def test_demarrer_lance_le_radar_meme_avec_le_can(self):
        demarres = []
        self.services.radar.demarrer = lambda: demarres.append("radar")
        self.services.pont_t02.demarrer = lambda: demarres.append("t02")
        self.services.demarrer()
        self.assertEqual(self.services.erreur_can, "")
        self.assertEqual(demarres, ["radar", "t02"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
