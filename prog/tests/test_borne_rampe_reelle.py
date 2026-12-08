"""Parcours Qt/MQTT complet avec IR et firmware DOUBLES, sans matériel.
Adaptation et intégration : Sedrick Noiseux, 2026-12-07.
"""
import unittest
from PyQt6.QtWidgets import QPushButton
import test_borne_moteurs as banc
from modules.depot import EtapeDepot
from modules.stationnement import EtatPlace
from modules.facturation import EtatTransaction
from exemples.retrait_paiement_sans_moteurs import CARTE_PAIE


class TestsBorneRampeReelle(unittest.TestCase):
    setUpClass = classmethod(banc.TestsBorneMoteurs.setUpClass.__func__)
    setUp = banc.TestsBorneMoteurs.setUp
    activer = banc.TestsBorneMoteurs.activer
    attendre, avancer = banc.TestsBorneMoteurs.attendre, banc.TestsBorneMoteurs.avancer
    reponse, commander = banc.TestsBorneMoteurs.reponse, banc.TestsBorneMoteurs.commander
    phase, nb_evenement = banc.TestsBorneMoteurs.phase, banc.TestsBorneMoteurs.nb_evenement
    fermer, solde = banc.TestsBorneMoteurs.fermer, banc.TestsBorneMoteurs.solde
    confirmer_depot = banc.TestsBorneMoteurs.confirmer_depot
    rampe_reelle = ir_reels = True

    def test_passage_pendant_ouverture_termine_le_depot_sans_arret(self):
        from modules.barriere import EtatBarriere
        self.confirmer_depot()
        self.b.ecran.page_billet._bouton_confirmer.click()
        barriere = self.b.services.entree.barriere
        self.attendre(lambda: barriere.commande is not None
                      and barriere.commande.etat() == EtatBarriere.OUVERTURE)
        self.assertTrue(self.b.services.depot.attend_vehicule)
        self.physique.rampe(False)
        self.attendre(lambda: self.b.services.depot.etape == EtapeDepot.TERMINE, 12000)
        self.attendre(lambda: not self.b.services.entree.active)
        self.assertEqual(self.b.services.entree.incident, '')
        self.assertEqual(self.b.service.etat, 'EN_SERVICE')
        self.assertEqual(self.b.t04.etat_transaction(self.numero), EtatTransaction.STATIONNEMENT)
        self.assertFalse(any(i in (0x310, 0x311) for i, _ in self.physique.envoyees))

    def test_depot_retrait_complet_sans_confirmations_operateur(self):
        self._depot_retrait_complet()

    def test_fluctuation_ir_a_l_arrivee_puis_retrait_complet(self):
        self._depot_retrait_complet(fluctuation=True)

    def _depot_retrait_complet(self, *, fluctuation=False):
        self.confirmer_depot()
        self.b.panneau_operateur()
        textes = [b.text() for b in self.b.operateur.findChildren(QPushButton)]
        self.assertNotIn('Franchissement effectué', textes)
        self.assertNotIn('Voiture arrivée en sortie', textes)
        self.b.operateur.hide()
        e = self.b.ecran
        e.page_billet._bouton_confirmer.click()
        self.attendre(lambda: self.b.services.entree.barriere.est_ouverte() is True)
        self.assertTrue(self.b.services.depot.attend_vehicule)
        self.assertEqual(self.physique.bras, 2)
        self.b.injecter('avance')
        self.attendre(lambda: 'désactivée' in self.b.retrait.message_operateur)
        self.assertTrue(self.b.services.depot.attend_vehicule)
        self.physique.rampe(False)
        self.attendre(lambda: self.b.services.depot.etape == EtapeDepot.TERMINE, 12000)
        self.attendre(lambda: not self.b.services.entree.active)
        self.assertEqual(self.b.t04.etat_transaction(self.numero), EtatTransaction.STATIONNEMENT)
        self.assertEqual(self.b.services.modele.etat(10), EtatPlace.OCCUPEE)
        e.controleur.retour_accueil()
        self.attendre(lambda: self.b.retrait.gestion.verifier_disponibilite(10, avec_ir=False) == '')
        e.ecran_accueil.bouton_retrait.click()
        e.page_saisie_billet._champ.setText(str(self.numero)); e.page_saisie_billet._valider_manuel()
        self.attendre(lambda: e.ecran_courant() == 'recuperation')
        e.ecran_recuperation.bouton_confirmer.click()
        self.attendre(lambda: self.phase('ATTENTE_PAIEMENT'))
        if fluctuation:
            envoyer = self.physique.envoyer
            def bloquer_abaissement(ident, data):
                if ident == 0x100 and data[1] == 4 and self.physique.rotation == 0:
                    self.physique.bloquer_fin = True
                envoyer(ident, data)
            self.physique.envoyer = bloquer_abaissement
        self.b.pont.simuler_badge(CARTE_PAIE)
        self.attendre(lambda: self.b.retrait.gestion._sortie_ouverte, 12000)
        self.physique.rampe(True)
        if fluctuation:
            g = self.b.retrait.gestion
            self.attendre(lambda: g.arrivee_sortie)
            self.physique.rampe(False)
            self.attendre(lambda: g.sortie is False)
            self.assertFalse(g.depart_confirme)
            self.physique.rampe(True)
            self.attendre(lambda: g.sortie is True)
            self.assertEqual(g.derniere_erreur, '')
            self.assertEqual(self.nb_evenement('CLOTURE'), 0)
            self.assertEqual(g._cmd.marque, 'sortie')
            self.physique.bloquer_fin = False
            self.physique.etat(0x200, g._cmd.sequence, 2)
        self.attendre(lambda: self.phase('ATTENTE_RETRAIT_MANUEL'), 12000)
        self.assertEqual(self.nb_evenement('CLOTURE'), 0)
        self.assertFalse(self.b.retrait.gestion.sortie_operateur)
        self.physique.rampe(False)
        self.attendre(lambda: self.phase('TERMINE'))
        self.assertEqual(self.nb_evenement('PAYE'), 1)
        self.assertEqual(self.nb_evenement('CLOTURE'), 1)
        self.assertEqual(self.b.services.modele.etat(10), EtatPlace.LIBRE)
        self.assertFalse(any(i in (0x310, 0x311) for i, _ in self.physique.envoyees))

    def test_perte_ir_pendant_entree_arrete_sans_faux_depot_ni_reprise(self):
        self.confirmer_depot()
        self.b.ecran.page_billet._bouton_confirmer.click()
        self.attendre(lambda: self.b.services.entree.barriere.est_ouverte() is True)
        self.physique.repondre_rampe = False
        self.attendre(lambda: self.b.service.etat == 'ARRET_VERROUILLE', 5000)
        self.assertFalse(self.b.securite_moteurs.pret)
        self.assertEqual(self.nb_evenement('DEBUT_FACTURATION'), 0)
        self.assertIn('IR rampe', self.b.securite_moteurs.incident)
        self.physique.repondre_rampe = True
        self.attendre(lambda: self.b.can_mixte.presence_rampe() is True)
        self.avancer(500)
        self.assertFalse(self.b.securite_moteurs.pret)
        self.assertEqual(self.nb_evenement('DEBUT_FACTURATION'), 0)

    def test_etat_complet_ne_remplace_pas_le_franchissement_perdu(self):
        self.confirmer_depot()
        self.b.ecran.page_billet._bouton_confirmer.click()
        self.attendre(lambda: self.b.services.entree.barriere.est_ouverte() is True)
        # Perte du 0x310 : le prochain 0x311 ne doit pas lancer la prise.
        self.physique.presence_rampe = False
        self.physique.compteur_rampe += 1
        self.attendre(lambda: self.b.service.etat == 'ARRET_VERROUILLE')
        self.assertIn('Changement IR rampe manquant', self.b.securite_moteurs.incident)
        self.assertEqual(self.nb_evenement('DEBUT_FACTURATION'), 0)
