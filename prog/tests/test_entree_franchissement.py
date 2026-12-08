"""Sedrick Noiseux : passage pendant l'ouverture, essais sans matériel."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from application.entree_interverrouillee import BarriereInterverrouillee, EntreeInterverrouillee
from application.can_moteurs import CanMoteurs, PortMoteurs
from modules.barriere import CommandeBarriere
from modules.depot import EtapeDepot
from modules.entree import EtapeEntree
from test_moteurs_reels import Capture


class FranchissementPendantOuverture(unittest.TestCase):
    def setUp(self):
        self.t = 0.
        self.presence = True
        self.permis = True
        self.traces = []
        self.servo = CommandeBarriere(simulation=True, horloge=lambda: self.t)
        self.barriere = BarriereInterverrouillee(reelle=False,
            autoriser=lambda: (self.permis, 'Service arrêté'),
            fabrique=lambda: self.servo, publier=self.traces.append)
        self.barriere.fermer(); self.t = 1.
        self.depot = SimpleNamespace(transaction_id=123456, etape=EtapeDepot.ATTENTE_VEHICULE,
            attend_vehicule=True, occupe=True, derniere_erreur='',
            demarrer=Mock(return_value=True), vehicule_sur_fourche=Mock(return_value=True), annuler=Mock())
        self.entree = EntreeInterverrouillee(self.barriere, self.depot,
            autoriser=lambda *a: (self.permis, 'Service arrêté'),
            capteurs=SimpleNamespace(presence_rampe=lambda: self.presence),
            rampe_reelle=True, injecter=Mock(), publier=self.traces.append, moteurs_reels=True)
        self.entree.preparer(123456, 2)
        self.entree.traiter_trame(0x311, bytes([1, 0, 1]))
        self.entree.billet_confirme(123456, 2)

    def ouvrir(self):
        self.entree.mettre_a_jour()
        self.assertEqual(self.entree.etape, EtapeEntree.BARRIERE_OUVERTE)
        self.assertIsNone(self.barriere.est_ouverte())
        self.traces.clear()

    def evenement(self, present, compteur):
        self.presence = present
        self.entree.traiter_trame(0x310, bytes([0, int(present), compteur]))
        self.entree.mettre_a_jour()

    def fermetures(self):
        return [e for e in self.traces if e.get('commande') == 'FERMER']

    def test_passage_pendant_ouverture_attend_fin_puis_fermeture_avant_t11(self):
        self.ouvrir(); self.t = 1.1
        self.evenement(False, 1)
        self.assertEqual(self.entree.incident, '')
        self.assertEqual(self.fermetures(), [])
        self.depot.vehicule_sur_fourche.assert_not_called()
        self.entree.preparer(123456, 2)  # répétition : ne perd pas le passage
        self.t = 1.61; self.entree.mettre_a_jour()
        self.assertEqual(len(self.fermetures()), 1)
        self.depot.vehicule_sur_fourche.assert_not_called()
        self.evenement(False, 1)  # doublon CAN
        self.t = 2.22; self.entree.mettre_a_jour()
        self.depot.vehicule_sur_fourche.assert_called_once()
        self.assertEqual(self.entree.etape, EtapeEntree.DEPOT_LANCE)
        self.entree.mettre_a_jour()
        self.assertEqual(len(self.fermetures()), 1)
        self.depot.vehicule_sur_fourche.assert_called_once()

    def test_etat_complet_seul_ne_fabrique_pas_de_passage(self):
        self.ouvrir(); self.presence = False
        self.entree.traiter_trame(0x311, bytes([0, 1, 1]))
        self.t = 2.; self.entree.mettre_a_jour()
        self.assertEqual(self.fermetures(), [])
        self.depot.vehicule_sur_fourche.assert_not_called()

    def test_passage_avant_deploiement_fourche_ne_valide_pas_entree(self):
        self.depot.attend_vehicule = False
        self.evenement(False, 1)
        self.assertEqual(self.entree.etape, EtapeEntree.PREPARATION)
        self.depot.attend_vehicule = True
        self.ouvrir(); self.t = 2.; self.entree.mettre_a_jour()
        self.assertEqual(self.fermetures(), [])
        self.depot.vehicule_sur_fourche.assert_not_called()

    def test_presence_revenue_avant_fin_ouverture_retarde_fermeture(self):
        self.ouvrir(); self.evenement(False, 1); self.evenement(True, 2)
        self.t = 2.; self.entree.mettre_a_jour()
        self.assertEqual(self.fermetures(), [])
        self.depot.vehicule_sur_fourche.assert_not_called()
        self.evenement(False, 3)
        self.assertEqual(len(self.fermetures()), 1)

    def test_ir_invalide_apres_passage_arrete_sans_reprise(self):
        self.ouvrir(); self.evenement(False, 1)
        self.presence = None; self.entree.mettre_a_jour()
        self.assertIn('IR entrée', self.entree.incident)
        self.presence = False; self.t = 2.; self.entree.mettre_a_jour()
        self.assertEqual(self.fermetures(), [])
        self.depot.vehicule_sur_fourche.assert_not_called()

    def test_arret_annule_le_passage_memorise(self):
        self.ouvrir(); self.evenement(False, 1)
        self.entree.interrompre('Arrêt PC')
        self.t = 2.; self.entree.mettre_a_jour()
        self.assertEqual(self.entree.incident, 'Arrêt PC')
        self.assertEqual(self.fermetures(), [])
        self.depot.vehicule_sur_fourche.assert_not_called()

    def test_autorisation_retiree_apres_passage_interdit_fermeture(self):
        self.ouvrir(); self.evenement(False, 1)
        self.permis = False; self.t = 2.; self.entree.mettre_a_jour()
        self.assertEqual(self.entree.incident, 'Service arrêté')
        self.assertEqual(self.fermetures(), [])
        self.depot.vehicule_sur_fourche.assert_not_called()


class ReponsesImprimante(unittest.TestCase):
    def test_230_journalise_et_transmis_sans_commande_supplementaire(self):
        capture, traces, recues = Capture(), [], []
        can = CanMoteurs(PortMoteurs(capture, publier=traces.append))
        can.abonner([0x230], lambda i, d: recues.append((i, d)))
        for d in (b'\xca\x01\x00', b'\xca\x02\x00', b'\xcb\x03\x0a'):
            capture.recevoir(0x230, d)
        self.assertEqual(len(recues), 3)
        self.assertEqual([bytes.fromhex(e['donnees']) for e in traces], [d for i, d in recues])
        self.assertTrue(all(e['ident'] == 0x230 and e['direction'] == 'RX' for e in traces))
        self.assertEqual(capture.envoyees, [])
