"""Écran final : aucun contrôle opérateur superposé, arrêts IR toujours actifs."""
from pathlib import Path
import unittest
from unittest.mock import patch
from PyQt6.QtGui import QShortcut
from PyQt6.QtWidgets import QPushButton
import test_borne_moteurs as banc
from modules.depot import EtapeDepot
from modules.stationnement import EtatPlace
from modules.facturation import EtatTransaction
from exemples.retrait_paiement_sans_moteurs import CARTE_PAIE


class InterfaceClientFinale(unittest.TestCase):
    setUpClass = classmethod(banc.TestsBorneMoteurs.setUpClass.__func__)
    attendre, avancer = banc.TestsBorneMoteurs.attendre, banc.TestsBorneMoteurs.avancer
    reponse, commander = banc.TestsBorneMoteurs.reponse, banc.TestsBorneMoteurs.commander
    fermer = banc.TestsBorneMoteurs.fermer
    phase, nb_evenement = banc.TestsBorneMoteurs.phase, banc.TestsBorneMoteurs.nb_evenement
    confirmer_depot = banc.TestsBorneMoteurs.confirmer_depot
    rampe_reelle = ir_reels = True

    def setUp(self):
        classe = banc.BorneMoteurs
        with patch.object(banc, 'BorneMoteurs', side_effect=lambda *a, **kw: classe(*a, interface_client=True, **kw)):
            banc.TestsBorneMoteurs.setUp(self)

    def activer(self):
        self.attendre(lambda: (self.client.etat.get('maintenance') or {}).get('autorisee'))
        self.assertIsNone(self.b.services.entree.barriere.commande)  # aucun mouvement au lancement
        m = self.client.etat['maintenance']
        ident = self.client.demander('INITIALISER_MOTEURS', confirmation=True,
                                    session=m['session'], autorisation=m['autorisation'])
        self.attendre(lambda: self.reponse(ident) and self.reponse(ident)['phase'] != 'ACCEPTEE')
        self.assertEqual(self.reponse(ident)['phase'], 'TERMINEE', self.reponse(ident))
        self.assertTrue(self.b.securite_moteurs.pret)
        self.assertIs(self.b.services.entree.barriere.est_ouverte(), False)
        self.assertEqual(sum(i == 0x050 for i, d in self.physique.envoyees), 1)
        self.commander('REINITIALISER')
        self.commander('REMETTRE_EN_SERVICE')
        self.attendre(lambda: self.b.ecran.controleur.en_service)

    def test_ecran_client_sans_menu_ni_arret_superpose_et_defaut_ir_surveille(self):
        self.assertFalse(hasattr(self.b, 'bouton_operateur'))
        self.assertFalse(hasattr(self.b, 'bouton_arret'))
        self.b.panneau_operateur()
        self.assertIsNone(self.b.operateur)
        self.assertNotIn('F12', [s.key().toString() for s in self.b.ecran.findChildren(QShortcut)])
        textes = [b.text() for b in self.b.ecran.findChildren(QPushButton)]
        self.assertNotIn('Opérateur / moteurs', textes)
        self.assertNotIn('ARRÊT', textes)
        self.activer()
        self.b.ecran.grab().save(str(Path('/tmp/esa-interface-client-finale.png')))
        self.physique.validite_rampe = False
        self.attendre(lambda: self.b.service.etat == 'ARRET_VERROUILLE', 5000)
        self.assertFalse(self.b.securite_moteurs.pret)
        self.assertIn('IR rampe', self.b.securite_moteurs.incident)

    def test_pc_initialise_puis_depot_et_retrait_entierement_par_ir(self):
        self.confirmer_depot()
        e = self.b.ecran
        e.page_billet._bouton_confirmer.click()
        self.attendre(lambda: self.b.services.entree.barriere.est_ouverte() is True)
        self.assertTrue(self.b.services.depot.attend_vehicule)
        self.physique.rampe(False)
        self.attendre(lambda: self.b.services.depot.etape == EtapeDepot.TERMINE, 12000)
        self.attendre(lambda: not self.b.services.entree.active)
        self.assertEqual(self.b.t04.etat_transaction(self.numero), EtatTransaction.STATIONNEMENT)
        e.controleur.retour_accueil()
        self.attendre(lambda: self.b.retrait.gestion.verifier_disponibilite(10, avec_ir=False) == '')
        e.ecran_accueil.bouton_retrait.click()
        e.page_saisie_billet._champ.setText(str(self.numero)); e.page_saisie_billet._valider_manuel()
        self.attendre(lambda: e.ecran_courant() == 'recuperation')
        e.ecran_recuperation.bouton_confirmer.click()
        self.attendre(lambda: self.phase('ATTENTE_PAIEMENT'))
        self.b.pont.simuler_badge(CARTE_PAIE)
        self.attendre(lambda: self.b.retrait.gestion._sortie_ouverte, 12000)
        self.physique.rampe(True)
        self.attendre(lambda: self.phase('ATTENTE_RETRAIT_MANUEL'), 12000)
        self.physique.rampe(False)
        self.attendre(lambda: self.phase('TERMINE'))
        self.assertEqual(self.nb_evenement('PAYE'), 1)
        self.assertEqual(self.nb_evenement('CLOTURE'), 1)
        self.assertEqual(self.b.services.modele.etat(10), EtatPlace.LIBRE)
        self.assertFalse(any(i in (0x310, 0x311) for i, d in self.physique.envoyees))

    def test_arret_pc_pendant_fermeture_interrompt_sans_lancer_home(self):
        self.attendre(lambda: (self.client.etat.get('maintenance') or {}).get('autorisee'))
        m = self.client.etat['maintenance']
        with patch.object(self.b.services.entree.barriere, 'est_ouverte', return_value=None):
            ident = self.client.demander('INITIALISER_MOTEURS', confirmation=True,
                                        session=m['session'], autorisation=m['autorisation'])
            self.attendre(lambda: self.reponse(ident) and self.reponse(ident)['phase'] == 'ACCEPTEE')
            self.commander('ARRET_IMMEDIAT')
            self.attendre(lambda: self.reponse(ident)['phase'] == 'REFUSEE')
        self.avancer(300)
        self.assertFalse(any(i == 0x050 for i, d in self.physique.envoyees))
        self.assertIsNone(self.b.services.entree.barriere.commande)
        self.assertEqual(self.b.service.etat, 'ARRET_VERROUILLE')


if __name__ == '__main__':
    unittest.main()
