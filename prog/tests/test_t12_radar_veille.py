"""Radar/veille dans le banc de retrait : I2C simulé, Qt et MQTT local réels.

Réutilise les essais du banc imprimante pour vérifier l'isolation mécanique.
Aucune mesure matérielle n'est revendiquée par ces tests.
"""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

PROG = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PROG / "rpi"), str(PROG)]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtTest import QTest
from exemples.radar_veille_banc import RadarBancReel
from interface.src.controllers.gestion_veille import GestionVeille
from modules.radar_presence import ERREURS_AVANT_INDISPONIBLE
from outils.essai_paiement_imprimante import BancPaiementImprimante
import test_t12_imprimante as impression


class FauxI2C:
    def __init__(self):
        self.valeur, self.en_panne = 0, False
        self.lectures, self.fermetures = [], 0

    def _lire(self, methode, adresse, registre):
        self.lectures.append((methode, adresse, registre))
        if self.en_panne:
            raise OSError(121, "Erreur I2C injectée pour le test")
        return self.valeur

    def read_byte_data(self, adresse, registre):
        return self._lire("octet", adresse, registre)

    def read_i2c_block_data(self, adresse, registre, longueur):
        assert longueur == 1
        return [self._lire("bloc", adresse, registre)]

    def close(self):
        self.fermetures += 1


class TestsRadarObserve(unittest.TestCase):
    def test_les_deux_acces_lisent_uniquement_le_registre_de_presence(self):
        for mode in ("octet", "bloc"):
            with self.subTest(mode=mode):
                bus = FauxI2C()
                r = RadarBancReel(lecture=mode, ouvrir_bus=lambda n: bus)
                bus.valeur = 1
                r.lire_une_fois()
                self.assertTrue(r.est_disponible())
                self.assertTrue(r.lire_presence())
                bus.valeur = 2  # bit 0 seulement, comme dans le module T01
                r.lire_une_fois()
                self.assertFalse(r.lire_presence())
                self.assertEqual(bus.lectures, [(mode, 0x2A, 0x10)] * 2)
                self.assertEqual(r.bilan()["lectures_valides"], 2)
                r.arreter()
                self.assertEqual(bus.fermetures, 1)

    def test_erreurs_transmises_sans_presence_fabriquee_et_reprise(self):
        bus = FauxI2C()
        r = RadarBancReel(ouvrir_bus=lambda n: bus)
        bus.valeur = 1
        r.lire_une_fois()
        bus.en_panne = True
        for _ in range(ERREURS_AVANT_INDISPONIBLE):
            r.lire_une_fois()
        self.assertFalse(r.est_disponible())
        self.assertTrue(r.lire_presence())  # dernière valeur, surtout pas une mesure d'absence
        self.assertEqual(r.bilan()["erreurs_lecture"], ERREURS_AVANT_INDISPONIBLE)
        bus.en_panne, bus.valeur = False, 0
        r.lire_une_fois()
        self.assertTrue(r.est_disponible())
        self.assertFalse(r.lire_presence())
        self.assertEqual(r.derniere_erreur, "")
        r.arreter()

    def test_bus_absent_et_injection_f2_ne_simulent_pas_un_radar(self):
        def absent(numero):
            raise FileNotFoundError("I2C absent")
        r = RadarBancReel(ouvrir_bus=absent)
        r.lire_une_fois()
        r.simuler_presence(True)
        self.assertFalse(r.est_disponible())
        self.assertFalse(r.lire_presence())
        self.assertEqual(r.bilan()["erreurs_ouverture"], 1)
        self.assertEqual(r.bilan()["injections_refusees"], 1)
        r.arreter()

    def test_configuration_invalide_refusee_avant_ouverture(self):
        for options in ({"bus": 2}, {"adresse": 0x40}, {"lecture": "automatique"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                RadarBancReel(**options)


class TestsBancRadarVeille(impression.TestsParcoursImprimante):
    """Scénarios hérités exécutés aussi avec le vrai pilote radar sur un faux I2C."""
    def setUp(self):
        self.i2c = FauxI2C()
        def fabrique(dossier, **kw):
            return BancPaiementImprimante(dossier, radar_reel=True,
                options_radar={"ouvrir_bus": lambda n: self.i2c}, **kw)
        substitution = patch.object(impression, "BancPaiementImprimante", fabrique)
        substitution.start()
        self.addCleanup(substitution.stop)
        super().setUp()
        self.attendre(lambda: self.b.services.radar.est_disponible())
        self.temps_veille = 1000.0
        self.b.ecran.controleur.veille = GestionVeille(30, horloge=lambda: self.temps_veille)
        self.avancer_veille(0)

    def avancer_veille(self, secondes):
        self.temps_veille += secondes
        self.b.ecran.controleur._suivre_radar_et_veille()
        self.b._observer_veille()

    def changer_presence(self, present):
        self.i2c.valeur = int(present)
        self.attendre(lambda: self.b.services.radar.lire_presence() == present)
        self.avancer_veille(0)

    def test_veille_reveil_radar_sans_changer_service_ni_declencher_moteur(self):
        self.avancer_veille(31)
        self.assertEqual(self.b.ecran.ecran_courant(), "veille")
        self.changer_presence(True)
        self.assertEqual(self.b.ecran.ecran_courant(), "accueil")
        self.assertEqual(self.b.service.etat, "HORS_SERVICE")
        self.assertFalse(self.b.ecran.ecran_accueil.bouton_retrait.isEnabled())
        self.avancer_veille(90)
        self.assertFalse(self.b.ecran.controleur.veille.en_veille)
        self.changer_presence(False)
        self.avancer_veille(29)
        self.assertFalse(self.b.ecran.controleur.veille.en_veille)
        self.avancer_veille(2)
        self.assertEqual(self.b.ecran.ecran_courant(), "veille")
        self.assertEqual(self.can_imprimante.envoyees, [])
        self.assertEqual(self.commandes_mecaniques(), [])
        traces = [json.loads(l) for l in (self.b.dossier / "radar_veille.jsonl").read_text().splitlines()]
        self.assertTrue(any(e["en_veille"] for e in traces))
        self.assertTrue(any(e["presence"] is True for e in traces))

    def test_panne_i2c_signalee_et_toucher_reveille_sans_operation(self):
        self.changer_presence(True)
        self.i2c.en_panne = True
        self.attendre(lambda: not self.b.services.radar.est_disponible())
        self.avancer_veille(0)
        self.assertIsNone(self.b._etat_veille["presence"])
        self.assertIn("121", self.b._etat_veille["erreur"])
        self.avancer_veille(31)
        self.assertEqual(self.b.ecran.ecran_courant(), "veille")
        evenement = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(10, 10), QPointF(10, 10),
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        self.app.sendEvent(self.b.ecran.ecran_veille, evenement)
        self.assertEqual(self.b.ecran.ecran_courant(), "accueil")
        self.assertIsNone(self.b.ecran.controleur.session.operation)
        self.assertEqual(self.nb_evenement("GEL"), 0)
        self.i2c.en_panne, self.i2c.valeur = False, 0
        self.attendre(lambda: self.b.services.radar.est_disponible())
        self.avancer_veille(0)
        self.assertEqual(self.b._etat_veille["erreur"], "")
        self.assertFalse(self.b._etat_veille["presence"])

    def test_f2_ne_fabrique_pas_de_presence_dans_le_banc_mixte(self):
        self.assertTrue(self.b.services.simulation)  # mécanique virtuelle conservée
        QTest.keyClick(self.b.ecran, Qt.Key.Key_F2)
        self.assertFalse(self.b.services.radar.lire_presence())
        self.assertEqual(self.b.services.radar.bilan()["injections_refusees"], 1)
        self.assertEqual(self.commandes_mecaniques(), [])

    def test_retrait_garde_ecran_actif_jusqu_a_sortie_et_cloture_unique(self):
        self.imprimer()
        self.b.ecran.page_billet._bouton_confirmer.click()
        self.ouvrir_paiement()
        self.avancer_veille(35)
        self.assertFalse(self.b.ecran.controleur.veille.en_veille)
        self.assertEqual(self.b.ecran.ecran_courant(), "recuperation")
        self.payer()
        self.attendre(lambda: self.phase("ATTENTE_RETRAIT_MANUEL"))
        self.avancer_veille(90)
        self.assertFalse(self.b.ecran.controleur.veille.en_veille)
        self.assertEqual(self.nb_evenement("CLOTURE"), 0)
        self.b.injecter("sortie")
        self.attendre(lambda: self.phase("TERMINE"))
        self.assertEqual(self.nb_evenement("PAYE"), 1)
        self.assertEqual(self.nb_evenement("CLOTURE"), 1)
        self.assertEqual([i for i, _ in self.can_imprimante.envoyees], [0x360, 0x361])
        self.b.ecran.controleur.retour_accueil()
        self.avancer_veille(31)
        self.assertEqual(self.b.ecran.ecran_courant(), "veille")


if __name__ == "__main__":
    unittest.main()
