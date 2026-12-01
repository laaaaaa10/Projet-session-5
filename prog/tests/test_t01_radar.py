"""
test_t01_radar.py - T01 : tests du module RadarPresence (sans matériel).

Le bus I2C est remplacé par un faux bus : on choisit ce que « répond » le radar.

Usage : python3 -m unittest prog/tests/test_t01_radar.py -v

Projet ESA - 243-557 - Automne 2026
"""
from pathlib import Path
import sys
import time
import unittest

RPI = Path(__file__).resolve().parents[1] / "rpi"
sys.path.insert(0, str(RPI))

from modules.radar_presence import (ERREURS_AVANT_INDISPONIBLE,  # noqa: E402
                                    REG_RESULTAT, RadarPresence)


class FauxBus:
    """Imite smbus2.SMBus : renvoie self.valeur, ou lève OSError si self.panne."""

    def __init__(self):
        self.valeur = 0
        self.panne = False
        self.lectures = []
        self.ferme = False

    def read_byte_data(self, adresse, registre):
        self.lectures.append((adresse, registre))
        if self.panne:
            raise OSError(121, "Remote I/O error")
        return self.valeur

    def close(self):
        self.ferme = True


class TestRadar(unittest.TestCase):
    def setUp(self):
        self.bus = FauxBus()
        self.ouvertures = 0
        self.changements = []

        def ouvrir(_numero):
            self.ouvertures += 1
            return self.bus

        self.radar = RadarPresence(rappel=self.changements.append, ouvrir_bus=ouvrir)

    def test_lit_le_bon_registre(self):
        self.radar.lire_une_fois()
        self.assertEqual(self.bus.lectures, [(0x2A, REG_RESULTAT)])

    def test_presence_puis_absence(self):
        self.bus.valeur = 0x01
        self.radar.lire_une_fois()
        self.assertTrue(self.radar.lire_presence())
        self.assertTrue(self.radar.est_disponible())
        self.bus.valeur = 0x00
        self.radar.lire_une_fois()
        self.assertFalse(self.radar.lire_presence())

    def test_seul_le_bit_0_compte(self):
        self.bus.valeur = 0xFE               # autres bits à 1, bit 0 à 0
        self.radar.lire_une_fois()
        self.assertFalse(self.radar.lire_presence())

    def test_rappel_seulement_aux_changements(self):
        for valeur in (1, 1, 1, 0, 0, 1):
            self.bus.valeur = valeur
            self.radar.lire_une_fois()
        self.assertEqual(self.changements, [True, False, True])

    def test_panne_ne_devient_pas_une_absence(self):
        self.bus.valeur = 1
        self.radar.lire_une_fois()
        self.bus.panne = True
        for _ in range(ERREURS_AVANT_INDISPONIBLE):
            self.radar.lire_une_fois()
        self.assertFalse(self.radar.est_disponible())
        self.assertTrue(self.radar.lire_presence())     # dernière valeur valide gardée
        self.assertEqual(self.changements, [True])      # aucune « absence » inventée
        self.assertIn("lecture 0x2A", self.radar.derniere_erreur)

    def test_une_erreur_isolee_est_toleree(self):
        self.radar.lire_une_fois()
        self.bus.panne = True
        self.radar.lire_une_fois()
        self.assertTrue(self.radar.est_disponible())

    def test_reprise_apres_panne(self):
        self.bus.panne = True
        for _ in range(ERREURS_AVANT_INDISPONIBLE):
            self.radar.lire_une_fois()
        self.assertTrue(self.bus.ferme)                 # bus refermé...
        self.bus.panne = False
        self.bus.valeur = 1
        self.radar.lire_une_fois()                      # ... et rouvert
        self.assertTrue(self.radar.est_disponible())
        self.assertTrue(self.radar.lire_presence())
        self.assertEqual(self.ouvertures, 2)

    def test_bus_absent(self):
        def ouvrir_impossible(_numero):
            raise FileNotFoundError("/dev/i2c-1")
        radar = RadarPresence(ouvrir_bus=ouvrir_impossible)
        for _ in range(ERREURS_AVANT_INDISPONIBLE):
            radar.lire_une_fois()
        self.assertFalse(radar.est_disponible())
        self.assertIn("ouverture du bus I2C 1", radar.derniere_erreur)

    def test_erreur_du_rappel_n_arrete_pas_le_radar(self):
        def rappel_en_erreur(_present):
            raise RuntimeError("interface")
        radar = RadarPresence(rappel=rappel_en_erreur, ouvrir_bus=lambda n: self.bus)
        self.bus.valeur = 1
        radar.lire_une_fois()
        self.assertTrue(radar.lire_presence())

    def test_fil_de_lecture(self):
        self.radar = RadarPresence(rappel=self.changements.append,
                                   ouvrir_bus=lambda n: self.bus, periode_s=0.01)
        self.radar.demarrer()
        try:
            self.bus.valeur = 1
            limite = time.monotonic() + 1
            while not self.changements and time.monotonic() < limite:
                time.sleep(0.01)
            self.assertEqual(self.changements, [True])
        finally:
            self.radar.arreter()
        self.assertTrue(self.bus.ferme)


class TestSimulation(unittest.TestCase):
    def test_simulation_sans_i2c(self):
        changements = []

        def ouvrir_interdit(_numero):
            raise AssertionError("aucun accès I2C en simulation")

        radar = RadarPresence(rappel=changements.append, simulation=True,
                              ouvrir_bus=ouvrir_interdit)
        radar.demarrer()                     # ne lance rien
        self.assertTrue(radar.est_disponible())
        radar.simuler_presence(True)
        radar.simuler_presence(False)
        self.assertEqual(changements, [True, False])
        radar.arreter()


if __name__ == "__main__":
    unittest.main(verbosity=2)