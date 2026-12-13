"""Intervention après retrait payé interrompu : fichiers synthétiques, aucun CAN.

Adaptation et intégration : Sedrick Noiseux.
"""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from unittest.mock import patch

from test_resolution_sortie_operateur import BancResolution
from application.persistance_borne import JournalEntrees
from modules.facturation import NOM_BASE
from modules.stationnement import ModeleStationnement, EtatPlace, Presence
from outils.resoudre_sortie_operateur import resoudre, RESOLUTION, RESOLUTION_MANUELLE


class TestsResolutionManuelle(BancResolution):
    place = 2

    def setUp(self):
        super().setUp()
        # Même état mécanique que le journal reçu après le redémarrage du Pi.
        self.details = dict(place_liberee=False, arrivee_sortie=False,
            depart_confirme=False, erreur='Arrêt demandé',
            absence_place_observee=False, prise_terminee=False, sequence=None)
        with closing(sqlite3.connect(self.donnees / 'mecanique.sqlite3')) as db, db:
            db.execute("UPDATE retraits SET etape='INTERROMPU', details=?", (json.dumps(self.details),))

    def test_diagnostic_manuel_lit_paiement_sans_ecrire(self):
        avant = self.empreintes()
        r = resoudre(self.donnees, self.numero, 2, retrait_manuel=True)
        self.assertFalse(r['applique'])
        self.assertEqual(r['etape'], 'INTERROMPU')
        self.assertEqual(r['montant_deja_paye_centimes'], 20)
        self.assertEqual(self.empreintes(), avant)

    def test_commande_operateur_avec_alias_confirmation(self):
        commande = [sys.executable, '-m', 'outils.resoudre_sortie_operateur',
            '--donnees', str(self.donnees), '--transaction', str(self.numero),
            '--place', '2', '--retrait-manuel', '--appliquer', '--confirmer-vehicule-retire']
        r = subprocess.run(commande, check=True, capture_output=True, text=True)
        self.assertEqual(json.loads(r.stdout)['etape'], 'TERMINE')
        self.assertEqual(self.lire(NOM_BASE, "SELECT count(*) FROM evenements WHERE type='CLOTURE'"), [(1,)])

    def test_mode_historique_refuse_toujours_ce_cas(self):
        avant = self.empreintes()
        with self.assertRaisesRegex(ValueError, 'uniquement le délai de sortie'):
            self.appliquer()
        self.assertEqual(self.empreintes(), avant)

    def test_confirmation_physique_requise_et_place_exacte(self):
        avant = self.empreintes()
        with self.assertRaisesRegex(ValueError, 'Confirmer'):
            resoudre(self.donnees, self.numero, 2, appliquer=True, retrait_manuel=True)
        with self.assertRaisesRegex(ValueError, 'Place différente'):
            resoudre(self.donnees, self.numero, 3, appliquer=True,
                     retrait_manuel=True, sortie_manuelle_confirmee=True)
        self.assertEqual(self.empreintes(), avant)

    def test_cloture_unique_conserve_mesures_paiement_comptes_et_arret(self):
        avant = self.empreintes()
        with patch('socket.socket', side_effect=AssertionError('Aucun transport')):
            r = self.appliquer(retrait_manuel=True)
        self.assertEqual(r['etape'], 'TERMINE')
        apres = self.empreintes()
        for nom in ('comptes.csv', 'operations.csv', 'service.sqlite3', 'entrees.sqlite3'):
            self.assertEqual(avant[nom], apres[nom])
        sauvegarde = Path(r['sauvegarde'])
        self.assertTrue(all((sauvegarde / n).is_file() for n in JournalEntrees.REQUIS))
        with closing(sqlite3.connect(sauvegarde / 'mecanique.sqlite3')) as db:
            self.assertEqual(db.execute('SELECT etape FROM retraits').fetchone()[0], 'INTERROMPU')
        self.assertEqual(self.lire(NOM_BASE, 'SELECT etat FROM transactions'), [('CLOTUREE',)])
        self.assertEqual(self.lire(NOM_BASE, "SELECT statut FROM retraits"), [('PAYE',)])
        self.assertEqual(self.lire(NOM_BASE, "SELECT count(*) FROM evenements WHERE type='CLOTURE'"), [(1,)])
        etape, details = self.lire('mecanique.sqlite3', 'SELECT etape, details FROM retraits')[0]
        details = json.loads(details)
        self.assertEqual(etape, 'TERMINE')
        self.assertEqual({k: details[k] for k in self.details}, self.details)
        self.assertEqual(details['resolution_operateur']['type'], RESOLUTION_MANUELLE)
        self.assertIn('Véhicule retiré manuellement', self.lire('demandes.sqlite3', 'SELECT message FROM demandes')[0][0])
        self.assertTrue(self.appliquer(retrait_manuel=True)['deja_resolu'])
        self.assertEqual(self.empreintes(), apres)
        journal = JournalEntrees(self.donnees)
        try:
            modele = ModeleStationnement()
            self.assertEqual(journal.restaurer(modele, [dict(numero=self.numero, place=2, etat='CLOTUREE')]), [])
            self.assertEqual(modele.etat(2), EtatPlace.LIBRE)
            self.assertEqual(modele.presence(2), Presence.INCONNU)
        finally:
            journal.fermer()

    def test_paiement_incertain_ne_peut_pas_etre_cloture_manuellement(self):
        with closing(sqlite3.connect(self.donnees / NOM_BASE)) as db, db:
            db.execute("UPDATE retraits SET statut='INCERTAIN'")
        avant = self.empreintes()
        with self.assertRaisesRegex(ValueError, 'Paiement intégral'):
            self.appliquer(retrait_manuel=True)
        self.assertEqual(self.empreintes(), avant)

    def test_preuve_paiement_differente_refusee(self):
        with closing(sqlite3.connect(self.donnees / 'demandes.sqlite3')) as db, db:
            db.execute("UPDATE demandes SET paiement='{}'")
        avant = self.empreintes()
        with self.assertRaisesRegex(ValueError, 'Preuves de paiement'):
            self.appliquer(retrait_manuel=True)
        self.assertEqual(self.empreintes(), avant)

    def test_aucune_intervention_pendant_une_prise_en_cours(self):
        with closing(sqlite3.connect(self.donnees / 'mecanique.sqlite3')) as db, db:
            db.execute("UPDATE retraits SET etape='PRISE'")
        avant = self.empreintes()
        with self.assertRaisesRegex(ValueError, 'non interrompu'):
            self.appliquer(retrait_manuel=True)
        self.assertEqual(self.empreintes(), avant)

    def test_aucune_intervention_si_application_ouverte(self):
        journal = JournalEntrees(self.donnees)
        try:
            avant = self.empreintes()
            with self.assertRaisesRegex(RuntimeError, 'Fermer la borne'):
                self.appliquer(retrait_manuel=True)
            self.assertEqual(self.empreintes(), avant)
        finally:
            journal.fermer()

    def test_coupure_apres_cloture_financiere_se_reprend_sans_recloturer(self):
        with patch('outils.resoudre_sortie_operateur._terminer_journaux', side_effect=OSError('coupure')):
            with self.assertRaises(OSError):
                self.appliquer(retrait_manuel=True)
        self.assertEqual(self.lire(NOM_BASE, 'SELECT etat FROM transactions'), [('CLOTUREE',)])
        self.assertEqual(self.lire('mecanique.sqlite3', 'SELECT etape FROM retraits'), [('INTERROMPU',)])
        self.appliquer(retrait_manuel=True)
        self.assertEqual(self.lire(NOM_BASE, "SELECT count(*) FROM evenements WHERE type='CLOTURE'"), [(1,)])
        self.assertEqual(self.lire('mecanique.sqlite3', 'SELECT etape FROM retraits'), [('TERMINE',)])

    def test_resolution_deja_commencee_ne_change_pas_de_nature(self):
        with closing(sqlite3.connect(self.donnees / 'mecanique.sqlite3')) as db, db:
            db.execute('CREATE TABLE interventions_sortie (id TEXT PRIMARY KEY, details TEXT, terminee INTEGER)')
            db.execute('INSERT INTO interventions_sortie VALUES (?, ?, 0)',
                       (self.id, json.dumps(dict(type=RESOLUTION))))
        avant = self.empreintes()
        with self.assertRaisesRegex(ValueError, 'résolution différente'):
            self.appliquer(retrait_manuel=True)
        self.assertEqual(self.empreintes(), avant)
