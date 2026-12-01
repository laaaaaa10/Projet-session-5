"""
test_t01_veille.py - T01 : veille et réveil de l'écran (interface T01 v1.1, §4.3 et §9).

  - GestionVeille : logique pure avec une horloge simulée ;
  - écran complet (EcranTactile en simulation, sans affichage) : page noire
    après 30 s, réveil par le radar ou un toucher, aucune veille pendant une
    transaction, radar indisponible.

Usage : python3 -m unittest prog/tests/test_t01_veille.py -v

Projet ESA - 243-557 - Automne 2026
"""
import os
from pathlib import Path
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")      # aucun écran nécessaire

RPI = Path(__file__).resolve().parents[1] / "rpi"
sys.path.insert(0, str(RPI))

from interface.src.controllers.gestion_veille import GestionVeille  # noqa: E402


class Horloge:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class TestGestionVeille(unittest.TestCase):
    def setUp(self):
        self.h = Horloge()
        self.v = GestionVeille(30, horloge=self.h)

    def avancer(self, secondes):
        self.h.t += secondes
        return self.v.mettre_a_jour()

    def test_veille_apres_30_s(self):
        self.assertFalse(self.avancer(29.9))
        self.assertFalse(self.v.en_veille)
        self.assertTrue(self.avancer(0.2))
        self.assertTrue(self.v.en_veille)
        self.assertFalse(self.avancer(10))                  # un seul changement signalé

    def test_toucher_repart_le_delai_et_reveille(self):
        self.avancer(20)
        self.assertFalse(self.v.signaler_activite())         # déjà actif
        self.assertFalse(self.avancer(20))                   # 20 s depuis le toucher
        self.assertTrue(self.avancer(11))
        self.assertTrue(self.v.signaler_activite())          # réveil
        self.assertFalse(self.v.en_veille)

    def test_presence_garde_actif_puis_depart_lance_le_delai(self):
        self.v.changer_presence(True)
        self.assertFalse(self.avancer(300))                  # présent 5 min : jamais de veille
        self.v.changer_presence(False)
        self.assertFalse(self.avancer(29))
        self.assertTrue(self.avancer(2))

    def test_arrivee_reveille(self):
        self.avancer(31)
        self.assertTrue(self.v.changer_presence(True))
        self.assertFalse(self.v.en_veille)

    def test_transaction_active_empeche_la_veille(self):
        self.v.transaction_active = True
        self.assertFalse(self.avancer(600))
        self.v.transaction_active = False
        self.assertFalse(self.avancer(29))
        self.assertTrue(self.avancer(2))

    def test_temps_avant_veille(self):
        self.avancer(10)
        self.assertAlmostEqual(self.v.temps_avant_veille(), 20)
        self.avancer(50)
        self.assertEqual(self.v.temps_avant_veille(), 0)


class TestEcranComplet(unittest.TestCase):
    """L'écran de la borne en simulation : radar simulé, aucun matériel."""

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
        self.h = Horloge()
        self.c.veille = GestionVeille(30, horloge=self.h)
        self.avancer(0)                  # première lecture du radar (absent) à t = 0

    def tearDown(self):
        self.c.minuterie_suivi.stop()
        self.app.removeEventFilter(self.c)
        self.ecran.deleteLater()
        self.services.arreter()

    def avancer(self, secondes):
        self.h.t += secondes
        self.c._suivre_radar_et_veille()

    def toucher(self, widget):
        from PyQt6.QtCore import QEvent, QPointF, Qt
        from PyQt6.QtGui import QMouseEvent
        evenement = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(10, 10), QPointF(10, 10),
                                Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                Qt.KeyboardModifier.NoModifier)
        self.app.sendEvent(widget, evenement)

    def test_page_noire_puis_reveil_par_le_radar(self):
        self.assertEqual(self.ecran.ecran_courant(), "accueil")
        self.avancer(31)
        self.assertEqual(self.ecran.ecran_courant(), "veille")
        self.services.radar.simuler_presence(True)
        self.avancer(0.1)
        self.assertEqual(self.ecran.ecran_courant(), "accueil")

    def test_reveil_par_un_toucher(self):
        self.avancer(31)
        self.toucher(self.ecran.ecran_veille)
        self.assertEqual(self.ecran.ecran_courant(), "accueil")

    def test_aucune_veille_pendant_une_transaction(self):
        from interface.src.models.session import OPERATION_DEPOT
        self.c.session.commencer(OPERATION_DEPOT, "depot-test")
        self.ecran.afficher_ecran("carte")
        self.avancer(120)
        self.assertEqual(self.ecran.ecran_courant(), "carte")

    def test_radar_indisponible_toucher_reste_possible(self):
        radar = self.services.radar
        radar.simuler_presence(True)
        radar._disponible = False                    # radar en panne
        self.avancer(31)                             # présence ignorée : veille
        self.assertEqual(self.ecran.ecran_courant(), "veille")
        self.toucher(self.ecran.ecran_veille)
        self.assertEqual(self.ecran.ecran_courant(), "accueil")


if __name__ == "__main__":
    unittest.main(verbosity=2)