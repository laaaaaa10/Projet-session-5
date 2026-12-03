"""
test_t03_entree.py - T03 : barrière d'entrée et démarrage de T11 (modules/entree.py).

  - décodage du détecteur IR commun (0x310 transition, 0x311 resynchronisation) ;
  - condition de confirmation : véhicule devant la barrière ;
  - billet confirmé -> barrière ouverte -> véhicule sur la rampe -> barrière
    fermée -> T11 démarré avec (niveau, position) ;
  - refus : barrière absente, sécurité, T11 refuse ;
  - écran complet en simulation : billet confirmé jusqu'au rangement.

Usage : python3 -m unittest prog/tests/test_t03_entree.py -v

Projet ESA - 243-557 - Automne 2026
"""
import os
from pathlib import Path
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")      # aucun écran nécessaire

RPI = Path(__file__).resolve().parents[1] / "rpi"
sys.path.insert(0, str(RPI))

from modules.barriere import CommandeBarriere, EtatBarriere  # noqa: E402
from modules.entree import (EtapeEntree, SequenceEntree, creer_sequence_entree,  # noqa: E402
                            demander_etat_ir_entree, niveau_position)


class Horloge:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class DepotFactice:
    """GestionDepot réduit : enregistre les démarrages demandés ; fourche prête aussitôt."""

    def __init__(self, accepte=True):
        self.accepte = accepte
        self.demarrages = []
        self.sur_fourche = []
        self.annulations = 0
        self.attend_vehicule = self.occupe = False
        self.derniere_erreur = "" if accepte else "place 10 non réservée"

    def demarrer(self, transaction_id, niveau, position):
        self.demarrages.append((transaction_id, niveau, position))
        self.attend_vehicule = self.occupe = self.accepte
        return self.accepte

    def vehicule_sur_fourche(self):
        if not self.attend_vehicule:
            return False
        self.attend_vehicule = False
        self.sur_fourche.append(self.demarrages[-1][0])
        return True

    def annuler(self):
        self.annulations += 1
        self.attend_vehicule = self.occupe = False


class CanFactice:
    def __init__(self):
        self.abonnements = []
        self.envois = []

    def abonner(self, identifiants, rappel):
        self.abonnements.append((tuple(identifiants), rappel))

    def envoyer(self, identifiant, donnees):
        self.envois.append((identifiant, bytes(donnees)))


class TestSequenceEntree(unittest.TestCase):
    def setUp(self):
        self.h = Horloge()
        self.permis = (True, "")
        self.barriere = CommandeBarriere(simulation=True, horloge=self.h,
                                         verifier_securite=lambda: self.permis)
        self.depot = DepotFactice()
        self.e = SequenceEntree(self.barriere, self.depot)

    def ir(self, present, compteur):
        self.e.traiter_trame(0x310, bytes([0, int(present), compteur]))
        self.e.mettre_a_jour()

    def test_table_niveau_position(self):
        self.assertEqual(niveau_position(1), (1, 1))
        self.assertEqual(niveau_position(7), (1, 7))
        self.assertEqual(niveau_position(8), (2, 1))
        self.assertEqual(niveau_position(10), (2, 3))
        self.assertEqual(niveau_position(14), (2, 7))

    def test_confirmation_selon_ir(self):
        self.assertEqual(self.e.conditions_confirmation(),
                         (False, "détecteur IR d'entrée indisponible"))
        self.ir(False, 1)
        self.assertEqual(self.e.conditions_confirmation(),
                         (False, "aucun véhicule détecté devant la barrière"))
        self.ir(True, 2)
        self.assertEqual(self.e.conditions_confirmation(), (True, ""))

    def test_resynchronisation_0x311(self):
        self.e.traiter_trame(0x311, bytes([1, 5, 1]))           # présent, valide
        self.e.mettre_a_jour()
        self.assertTrue(self.e.vehicule_devant)
        self.e.traiter_trame(0x311, bytes([1, 6, 0]))           # validité 0 : inconnu
        self.e.mettre_a_jour()
        self.assertIsNone(self.e.vehicule_devant)

    def test_trames_mal_formees_ignorees(self):
        for ident, donnees in ((0x310, [1, 1, 3]), (0x310, [0, 2, 3]), (0x310, [0, 1]),
                               (0x311, [2, 1, 1]), (0x311, [1, 1, 7]), (0x320, [0, 1, 1])):
            self.e.traiter_trame(ident, bytes(donnees))
        self.e.mettre_a_jour()
        self.assertIsNone(self.e.vehicule_devant)

    def test_chaine_complete(self):
        self.ir(True, 1)
        self.e.billet_confirme(123456, 10)
        self.assertEqual(self.e.etape, EtapeEntree.PREPARATION)    # fourche d'abord, barrière fermée
        self.assertEqual(self.depot.demarrages, [(123456, 2, 3)])
        self.assertNotEqual(self.barriere.etat(), EtatBarriere.OUVERTURE)
        self.e.mettre_a_jour()                                 # fourche prête
        self.assertEqual(self.e.etape, EtapeEntree.BARRIERE_OUVERTE)
        self.assertEqual(self.barriere.etat(), EtatBarriere.OUVERTURE)
        self.h.t += 1
        self.assertTrue(self.barriere.est_ouverte())
        self.assertEqual(self.depot.sur_fourche, [])           # véhicule encore devant
        self.ir(False, 2)                                      # poussé sur la fourche
        self.assertEqual(self.barriere.etat(), EtatBarriere.FERMETURE)
        self.assertEqual(self.depot.sur_fourche, [123456])
        self.assertEqual(self.e.etape, EtapeEntree.DEPOT_LANCE)

    def test_resynchronisation_ne_demarre_pas_t11(self):
        self.ir(True, 1)
        self.e.billet_confirme(1, 3)
        self.e.traiter_trame(0x311, bytes([0, 2, 1]))           # absence par resynchro
        self.e.mettre_a_jour()
        self.assertEqual(self.depot.sur_fourche, [])
        self.assertEqual(self.e.etape, EtapeEntree.BARRIERE_OUVERTE)

    def test_compteur_repete_ignore(self):
        self.ir(True, 4)
        self.e.billet_confirme(1, 3)
        self.ir(False, 4)                                      # même compteur : doublon
        self.assertEqual(self.depot.sur_fourche, [])
        self.ir(False, 5)
        self.assertEqual(self.depot.sur_fourche, [1])

    def test_une_seule_entree_a_la_fois(self):
        self.ir(True, 1)
        self.e.billet_confirme(1, 3)
        self.assertEqual(self.e.conditions_confirmation(),
                         (False, "une entrée est déjà en cours"))
        self.e.billet_confirme(2, 4)                           # ignoré
        self.assertEqual(self.e.transaction_id, 1)

    def test_securite_refuse_l_ouverture(self):
        self.permis = (False, "arrêt verrouillé")
        self.ir(True, 1)
        self.e.billet_confirme(1, 3)
        self.e.mettre_a_jour()                                 # fourche prête, ouverture refusée
        self.assertEqual(self.e.etape, EtapeEntree.REFUSEE)
        self.assertEqual(self.e.derniere_raison, "arrêt verrouillé")
        self.assertEqual(self.depot.annulations, 1)            # fourche rentrée
        self.ir(False, 2)
        self.assertEqual(self.depot.sur_fourche, [])

    def test_barriere_absente(self):
        e = SequenceEntree(None, self.depot)
        e.billet_confirme(1, 3)
        self.assertEqual(e.etape, EtapeEntree.REFUSEE)
        self.assertEqual(e.derniere_raison, "barrière indisponible")
        e.arreter()                                            # sans erreur

    def test_t11_refuse(self):
        self.depot.accepte = False
        self.depot.derniere_erreur = "place 3 non réservée"
        self.ir(True, 1)
        self.e.billet_confirme(1, 3)
        self.ir(False, 2)
        self.assertEqual(self.e.etape, EtapeEntree.REFUSEE)
        self.assertEqual(self.e.derniere_raison, "place 3 non réservée")
        self.assertNotEqual(self.barriere.etat(), EtatBarriere.OUVERTURE)   # jamais ouverte

    def test_t11_interrompu_pendant_l_attente_referme(self):
        self.ir(True, 1)
        self.e.billet_confirme(1, 3)
        self.e.mettre_a_jour()
        self.assertEqual(self.e.etape, EtapeEntree.BARRIERE_OUVERTE)
        self.depot.attend_vehicule = self.depot.occupe = False     # arrêt reçu par T11
        self.depot.derniere_erreur = "arrêt reçu (ID 0x004)"
        self.e.mettre_a_jour()
        self.assertEqual(self.e.etape, EtapeEntree.REFUSEE)
        self.assertEqual(self.barriere.etat(), EtatBarriere.FERMETURE)

    def test_annuler_referme(self):
        self.ir(True, 1)
        self.e.billet_confirme(1, 3)
        self.e.mettre_a_jour()
        self.e.annuler()
        self.assertEqual(self.e.etape, EtapeEntree.INACTIVE)
        self.assertEqual(self.barriere.etat(), EtatBarriere.FERMETURE)
        self.assertEqual(self.depot.annulations, 1)            # fourche rentrée

    def test_creation_et_demande_d_etat(self):
        can = CanFactice()
        e = creer_sequence_entree(can, self.depot, simulation=True)
        self.assertEqual(can.abonnements[0][0], (0x310, 0x311))
        e.mettre_a_jour()
        self.assertTrue(e.vehicule_devant)                     # simulation : voiture devant
        demander_etat_ir_entree(can)
        self.assertEqual(can.envois, [(0x302, bytes([0x02]))])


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
        self.c._arreter_minuteries()                           # message de fin : délai de 8 s
        self.app.removeEventFilter(self.c)
        self.ecran.deleteLater()
        self.services.arreter()

    def preparer_billet(self, transaction_id=4321, place=9):
        from interface.src.models.session import OPERATION_DEPOT
        s = self.c.session
        s.commencer(OPERATION_DEPOT)
        s.transaction_id, s.place, s.en_cours = transaction_id, place, True
        depot = DepotFactice()
        self.services.entree.depot = depot
        return depot

    def test_confirmation_exige_un_vehicule(self):
        self.services.entree.mettre_a_jour()
        self.assertEqual(self.services._conditions_confirmation(), (True, ""))
        self.services.entree.simuler_ir(False)
        self.services.entree.mettre_a_jour()
        self.assertFalse(self.services._conditions_confirmation()[0])

    def test_billet_confirme_ouvre_puis_lance_t11(self):
        depot = self.preparer_billet()
        self.c.billet_confirme(4321)                           # signal de l'écran
        self.assertEqual(self.services.entree.etape, EtapeEntree.PREPARATION)
        self.assertEqual(depot.demarrages, [(4321, 2, 2)])     # fourche déployée d'abord
        self.c._suivre()
        self.assertEqual(self.services.entree.etape, EtapeEntree.BARRIERE_OUVERTE)
        self.assertIn("Poussez le véhicule", self.ecran.ecran_depot.texte.text())
        self.services.entree.simuler_ir(False)                 # véhicule sur la fourche
        self.c._suivre()
        self.assertEqual(depot.sur_fourche, [4321])
        self.assertEqual(self.services.entree.etape, EtapeEntree.DEPOT_LANCE)

    def test_entree_refusee_affiche_une_erreur(self):
        self.preparer_billet()
        self.services.entree.barriere = None
        self.c.billet_confirme(4321)
        self.c._suivre()
        self.assertEqual(self.ecran.ecran_courant(), "message")


if __name__ == "__main__":
    unittest.main(verbosity=2)
