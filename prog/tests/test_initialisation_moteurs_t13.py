"""Durabilité et interverrouillage de l'initialisation PC ; mécanique doublée."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from application.initialisation_moteurs_t13 import InitialisationMoteursT13
from commun.t13.protocole import nouvelle_commande, valider_commande
from exemples.systeme_t13_simule import SystemeT13Simule
from modules.service_t13 import GestionServiceT13
from test_t13_service_mqtt import PontSimule
from PyQt6.QtWidgets import QApplication, QMessageBox
from pc.fenetre import FenetreSupervision


class InitialisationDurable(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.temps = 100.
        self.clock = lambda: self.temps
        self.adaptateur = SystemeT13Simule(horloge=self.clock)
        self.chemin = Path(self.temp.name) / 'service.sqlite3'
        self.service = GestionServiceT13(self.adaptateur, self.chemin, horloge=self.clock)
        self.service.traiter(nouvelle_commande('ARRET_IMMEDIAT'))
        self.addCleanup(lambda: self.service.fermer())
        self.barriere = SimpleNamespace(interrompue=False, erreur='', derniere_raison='',
            fermer_sur_intervention=Mock(return_value=True), liberer=Mock(), est_ouverte=Mock(return_value=None))
        self.sec = SimpleNamespace(_verrou=RLock(), origine=None, mouvement=None, pret=False,
            numero_arret=0, incident='', _hb_frais=Mock(return_value=True), _etats_frais=Mock(return_value=True),
            boucle_vivante=Mock(return_value=True), horloge=self.clock, _autre_pi=float('-inf'),
            can=SimpleNamespace(presence_rampe=Mock(return_value=False)),
            etats={0x210: (self.temps, bytes([0, 2, 0, 0]))}, entree=SimpleNamespace(barriere=self.barriere))
        def referencer():
            self.sec.origine = {'debut': self.temps}
        def arreter(*a, **k):
            self.sec.numero_arret += 1
            self.sec.origine = None; self.sec.pret = False
        self.sec.referencer, self.sec.arreter = Mock(side_effect=referencer), Mock(side_effect=arreter)
        self.init = InitialisationMoteursT13(self.service, self.sec, session='session-test', horloge=self.clock)

    def demande(self):
        etat = self.init.instantane()
        return nouvelle_commande('INITIALISER_MOTEURS', confirmation=True,
            session=etat['session'], autorisation=etat['autorisation'])

    def test_fermeture_auto_avant_home_et_doublons_sans_second_mouvement(self):
        demande = self.demande()
        self.assertEqual(self.init.traiter(demande)[-1]['phase'], 'ACCEPTEE')
        self.init.actualiser()
        self.sec.referencer.assert_not_called()
        self.assertTrue(self.init.traiter(demande)[-1]['donnees']['deja_traitee'])
        self.barriere.est_ouverte.return_value = False
        self.init.actualiser()
        self.sec.referencer.assert_called_once()
        self.sec.origine = None; self.sec.pret = True
        self.assertEqual(self.init.actualiser()[-1]['code'], 'MOTEURS_INITIALISES')
        self.assertTrue(self.init.traiter(demande)[-1]['donnees']['deja_traitee'])
        self.barriere.fermer_sur_intervention.assert_called_once()
        self.sec.referencer.assert_called_once()

    def test_intention_durable_avant_fermeture_et_redemarrage_ne_rejoue_rien(self):
        demande = self.demande()
        def fermer():
            self.assertIsNotNone(self.service.db.execute('SELECT id FROM commandes WHERE id=?',
                                                       (demande['id_commande'],)).fetchone())
            return True
        self.barriere.fermer_sur_intervention.side_effect = fermer
        self.init.traiter(demande)
        self.service.fermer()
        self.service = GestionServiceT13(self.adaptateur, self.chemin, horloge=self.clock)
        apres = InitialisationMoteursT13(self.service, self.sec, session='autre-session', horloge=self.clock)
        self.assertEqual(apres.traiter(demande)[-1]['code'], 'REDEMARRAGE_INTERROMPU')
        self.barriere.fermer_sur_intervention.assert_called_once()
        self.sec.referencer.assert_not_called()

    def test_confirmation_expiree_autre_session_et_jeton_utilise_refuses(self):
        demande = self.demande(); self.temps += 11
        self.assertEqual(self.init.traiter(demande)[-1]['code'], 'AUTORISATION_EXPIREE')
        demande = self.demande(); demande['parametres']['session'] = 'autre-session'
        self.assertEqual(self.init.traiter(demande)[-1]['code'], 'AUTORISATION_EXPIREE')
        demande['id_commande'] += '-bis'; demande['parametres']['session'] = 'session-test'
        self.assertEqual(self.init.traiter(demande)[-1]['code'], 'AUTORISATION_EXPIREE')
        self.barriere.fermer_sur_intervention.assert_not_called()

    def test_presence_ir_refuse_et_defaut_pendant_fermeture_interrompt_sans_home(self):
        self.sec.can.presence_rampe.return_value = True
        self.assertEqual(self.init.traiter(self.demande())[-1]['phase'], 'REFUSEE')
        self.barriere.fermer_sur_intervention.assert_not_called()
        self.sec.can.presence_rampe.return_value = False
        self.init.traiter(self.demande())
        self.sec.can.presence_rampe.return_value = None
        self.assertEqual(self.init.actualiser()[-1]['code'], 'INITIALISATION_INTERROMPUE')
        self.sec.referencer.assert_not_called()
        self.barriere.liberer.assert_called_once()

    def test_arret_recu_entre_acceptation_durable_et_action_bloque(self):
        memoriser = self.init._memoriser
        def memoriser_et_arreter(*a):
            resultat = memoriser(*a)
            self.sec.numero_arret += 1
            return resultat
        with patch.object(self.init, '_memoriser', side_effect=memoriser_et_arreter):
            resultat = self.init.traiter(self.demande())
        self.assertEqual(resultat[-1]['phase'], 'REFUSEE')
        self.barriere.fermer_sur_intervention.assert_not_called()

    def test_transaction_en_cours_et_perte_can_bloquent(self):
        conditions = self.adaptateur.conditions()
        with patch.object(self.adaptateur, 'conditions', return_value=replace(conditions, transaction='CONFIRMEE')):
            self.assertEqual(self.init.traiter(self.demande())[-1]['phase'], 'REFUSEE')
        self.sec._hb_frais.return_value = False
        self.assertEqual(self.init.traiter(self.demande())[-1]['phase'], 'REFUSEE')
        self.barriere.fermer_sur_intervention.assert_not_called()

    def test_confirmation_obligatoire_dans_le_protocole(self):
        for invalide in (False, 1, 'oui', None):
            demande = self.demande(); demande['parametres']['confirmation'] = invalide
            with self.assertRaises(ValueError):
                valider_commande(demande)

    def test_demande_retardee_apres_un_nouvel_arret_ne_rearme_pas(self):
        demande = self.demande()
        self.sec.numero_arret += 1
        self.assertEqual(self.init.traiter(demande)[-1]['code'], 'AUTORISATION_EXPIREE')
        self.barriere.fermer_sur_intervention.assert_not_called()


class ConfirmationPC(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_confirmation_requise_et_revalidee_apres_changement_de_session(self):
        pont = PontSimule(); fen = FenetreSupervision(pont)
        pont.arret.connect(pont.termine.emit); self.addCleanup(fen.close)
        emissions = []; pont.requete.connect(lambda *args: emissions.append(args))
        vue = {'statut': 'A_JOUR', 'demandes': [], 'etat': {'session': 'a',
            'etat_service': 'ARRET_VERROUILLE', 'disponibilite': {'service': True},
            'maintenance': {'disponible': True, 'autorisee': True, 'en_cours': False,
                            'session': 'a', 'autorisation': 'jeton'}}}
        fen.actualiser(vue)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
            fen.initialiser_moteurs.click()
        self.assertEqual(emissions, [])
        def changer(*a):
            fen.actualiser({**vue, 'etat': {**vue['etat'], 'session': 'b'}})
            return QMessageBox.StandardButton.Yes
        with patch.object(QMessageBox, 'question', side_effect=changer):
            fen.initialiser_moteurs.click()
        self.assertEqual(emissions, [])
        fen.actualiser(vue)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            fen.initialiser_moteurs.click()
        self.assertEqual(emissions, [('INITIALISER_MOTEURS',
            {'confirmation': True, 'session': 'a', 'autorisation': 'jeton'})])
        fen.resize(1440, 900); fen.afficher_page(4); fen.show(); self.app.processEvents()
        fen.grab().save('/tmp/esa-supervision-finale.png')


if __name__ == '__main__':
    unittest.main()
