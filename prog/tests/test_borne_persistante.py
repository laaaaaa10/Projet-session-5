"""Reprise de la borne : vrais Qt/T02/T04/MQTT, matériel explicitement simulé.

Adaptation et intégration : Sedrick Noiseux.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_t12_peripheriques import TestsParcoursPeripheriques as Parcours
from outils.essai_peripheriques import BancPeripheriques
from application.persistance_borne import JournalEntrees
from application.can_peripheriques import PortPeripheriques
from modules.stationnement import ModeleStationnement, EtatPlace, Presence
from modules.facturation import EtatTransaction


class TestsJournal(unittest.TestCase):
    def test_fichier_financier_disparu_ne_recree_pas_des_soldes_initiaux(self):
        with TemporaryDirectory() as dossier:
            racine = Path(dossier)
            j = JournalEntrees(racine)
            for nom in JournalEntrees.REQUIS:
                if not (racine / nom).exists():
                    (racine / nom).touch()
            j.initialisation_terminee()
            j.fermer()
            (racine / 'comptes.csv').unlink()
            with self.assertRaisesRegex(ValueError, 'comptes.csv'):
                JournalEntrees(racine)
            self.assertFalse((racine / 'comptes.csv').exists())

    def test_redemarrage_ne_rejoue_pas_le_depot_et_ne_restaure_pas_ir(self):
        with TemporaryDirectory() as dossier:
            j = JournalEntrees(dossier)
            j.noter({'type': 'DEPOT_PREPARE', 'numero': 123456, 'place': 3})
            with self.assertRaises(RuntimeError):
                JournalEntrees(dossier)
            j.fermer()
            j = JournalEntrees(dossier)
            modele = ModeleStationnement()
            incidents = j.restaurer(modele, [dict(numero=123456, place=3, etat='STATIONNEMENT')])
            self.assertEqual(len(incidents), 1)
            self.assertEqual(modele.etat(3), EtatPlace.DEFAUT)
            self.assertEqual(modele.presence(3), Presence.INCONNU)
            j.fermer()

    def test_transactions_contradictoires_refusees(self):
        with TemporaryDirectory() as dossier:
            j = JournalEntrees(dossier)
            try:
                with self.assertRaises(ValueError):
                    j.restaurer(ModeleStationnement(), [dict(numero=n, place=1, etat='STATIONNEMENT')
                                                       for n in (123456, 234567)])
            finally:
                j.fermer()


class TestsBornePersistante(unittest.TestCase):
    ir_reels = False
    setUpClass = classmethod(Parcours.setUpClass.__func__)
    attendre = Parcours.attendre
    avancer = Parcours.avancer
    reponse = Parcours.reponse
    commander = Parcours.commander
    phase = Parcours.phase
    nb_evenement = Parcours.nb_evenement
    solde = Parcours.solde
    fermer = Parcours.fermer
    activer = Parcours.activer
    confirmer_depot = Parcours.confirmer_depot
    ranger = Parcours.ranger
    paiement = Parcours.paiement

    def setUp(self):
        def construire(dossier, **options):
            self.options = options
            self.donnees = Path(dossier).parent / 'donnees-durables'
            return BancPeripheriques(dossier, dossier_donnees=self.donnees, **options)
        with patch('test_t12_peripheriques.BancPeripheriques', construire):
            Parcours.setUp(self)

    def redemarrer(self):
        self.fermer()
        self.mouvements.clear()
        self.physique = type(self.physique)(self.physique._channel)
        self.options['port'] = PortPeripheriques(self.physique, simulation=True)
        self.redemarrages = getattr(self, 'redemarrages', 0) + 1
        self.b = BancPeripheriques(self.racine / f'redemarrage-{self.redemarrages}',
                                  dossier_donnees=self.donnees, **self.options)
        self.b.demarrer(afficher_fenetre=False)
        self.b.ecran.show()
        self.attendre(lambda: self.b.prets and self.client.frais)
        self.assertEqual(self.b.erreurs, [])
        self.assertEqual(self.mouvements, [])

    def test_voiture_stationnee_retrouvee_puis_retrait_apres_redemarrage(self):
        self.confirmer_depot()
        self.ranger()
        avant = self.solde()
        self.redemarrer()
        self.assertEqual(self.b.service.etat, 'HORS_SERVICE',
            (self.b.incidents_reprise, self.b.service.adaptateur._erreur,
             self.b.retrait.gestion.derniere_erreur, self.b.services.entree.incident,
             self.b.services.depot.derniere_erreur, self.b.evenements[-5:]))
        self.assertEqual(self.b.services.modele.etat(10), EtatPlace.OCCUPEE)
        self.assertEqual(self.b.t04.etat_transaction(self.numero), EtatTransaction.STATIONNEMENT)
        self.assertEqual(self.solde(), avant)
        self.activer()
        self.paiement()
        self.b.injecter('sortie')
        self.attendre(lambda: self.phase('TERMINE'))
        self.assertEqual(self.nb_evenement('PAYE'), 1)
        self.assertEqual(self.nb_evenement('CLOTURE'), 1)
        self.assertEqual(self.b.services.modele.etat(10), EtatPlace.LIBRE)
        apres = self.solde()
        self.redemarrer()
        self.assertEqual(self.solde(), apres)
        self.assertEqual(self.nb_evenement('PAYE'), 1)
        self.assertEqual(self.b.services.modele.etat(10), EtatPlace.LIBRE)

    def test_paiement_valide_conserve_sans_reprise_mecanique(self):
        self.confirmer_depot()
        self.ranger()
        self.paiement()
        apres = self.solde()
        self.redemarrer()
        self.attendre(lambda: self.b.service.etat == 'ARRET_VERROUILLE')
        self.assertEqual(self.solde(), apres)
        self.assertEqual(self.nb_evenement('PAYE'), 1)
        self.assertEqual(self.nb_evenement('CLOTURE'), 0)
        self.assertEqual(self.b.t04.etat_transaction(self.numero), EtatTransaction.RETRAIT)
        self.assertEqual(self.b.services.modele.etat(10), EtatPlace.DEFAUT)

    def test_depot_interrompu_conserve_et_borne_verrouillee(self):
        self.confirmer_depot()
        self.redemarrer()
        self.attendre(lambda: self.b.service.etat == 'ARRET_VERROUILLE')
        self.assertEqual(self.b.services.modele.etat(10), EtatPlace.DEFAUT)
        self.assertEqual(self.b.t04.etat_transaction(self.numero), EtatTransaction.RESERVATION)
        self.assertTrue(self.b.incidents_reprise)
        self.assertEqual(self.nb_evenement('PAYE'), 0)

    def test_panneau_operateur_reste_dans_la_fenetre(self):
        self.b.panneau_operateur()
        self.assertIs(self.b.operateur.parentWidget(), self.b.ecran)
        self.assertFalse(self.b.operateur.isWindow())
        self.b.ecran.setFixedSize(1024, 600)
        self.b.ecran.showFullScreen()
        self.avancer(100)
        self.assertTrue(self.b.operateur.isVisible())
        self.assertLessEqual(self.b.operateur.geometry().bottom(), self.b.ecran.height())
