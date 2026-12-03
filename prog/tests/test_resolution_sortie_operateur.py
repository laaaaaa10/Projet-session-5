"""Vrais T02/T04 et fichiers temporaires ; aucun matériel ni paiement rejoué.
Adaptation et intégration : Sedrick Noiseux.
"""
from contextlib import closing
from hashlib import sha256
import json
import sqlite3
from unittest.mock import patch

from test_t04_facturation import BancT04, CARTE_B
from application.persistance_borne import JournalEntrees
from application.sortie_stationnement import LiberationPlace
from modules.demande_retrait import GestionDemandeRetrait
from modules.facturation import NOM_BASE
from modules.stationnement import ModeleStationnement, EtatPlace, Presence
from outils.resoudre_sortie_operateur import resoudre, ERREUR_ATTENDUE, RESOLUTION


class BancResolution(BancT04):
    place = 5

    def setUp(self):
        super().setUp()
        self.donnees = self.racine / 'comptes'
        self.numero = self.deposer(place=self.place)
        self.h.avancer(65)
        self.demande = GestionDemandeRetrait(self.t04, self.donnees / 'demandes.sqlite3')
        self.demande.autoriser_nouvelles(True)
        self.id = 'retrait-operateur'
        self.assertTrue(self.demande.demander_retrait(self.numero, id_demande=self.id))
        self.assertTrue(self.demande.confirmer_retrait_et_figer_montant(self.id))
        self.assertTrue(self.badge())
        self.demande.mettre_a_jour()
        self.assertTrue(self.demande.paiement_valide)
        self.demande.arreter()
        self.demande.fermer()
        self.t04.fermer()
        self.details = dict(place_liberee=True, arrivee_sortie=False, depart_confirme=False,
                            erreur=ERREUR_ATTENDUE, sequence=None)
        with closing(sqlite3.connect(self.donnees / 'mecanique.sqlite3')) as db, db:
            db.execute('CREATE TABLE retraits (id TEXT PRIMARY KEY, transaction_id INTEGER NOT NULL, '
                       'place INTEGER NOT NULL, etape TEXT NOT NULL, details TEXT NOT NULL)')
            db.execute("INSERT INTO retraits VALUES (?, ?, ?, 'DEFAUT', ?)",
                       (self.id, self.numero, self.place, json.dumps(self.details)))
        with closing(sqlite3.connect(self.donnees / 'service.sqlite3')) as db, db:
            db.execute('CREATE TABLE service (etat TEXT)')
            db.execute("INSERT INTO service VALUES ('ARRET_VERROUILLE')")
        lib = LiberationPlace(ModeleStationnement(), None, self.donnees / 'liberations.sqlite3')
        lib.fermer()
        j = JournalEntrees(self.donnees)
        j.noter(dict(type='DEPOT_PREPARE', numero=self.numero, place=self.place))
        j.noter(dict(type='DEPOT_TERMINE', numero=self.numero, place=self.place))
        j.initialisation_terminee()
        j.fermer()

    def empreintes(self):
        return {p.name: sha256(p.read_bytes()).hexdigest() for p in self.donnees.iterdir() if p.is_file()}

    def lire(self, nom, requete):
        with closing(sqlite3.connect(self.donnees / nom)) as db:
            return db.execute(requete).fetchall()

    def appliquer(self, **kw):
        return resoudre(self.donnees, self.numero, self.place, appliquer=True,
                        sortie_manuelle_confirmee=True, **kw)


class TestsResolutionSortie(BancResolution):
    def test_diagnostic_necrit_pas(self):
        avant = self.empreintes()
        resultat = resoudre(self.donnees, self.numero, 5)
        self.assertFalse(resultat['applique'])
        self.assertEqual(resultat['etape'], 'DEFAUT')
        self.assertEqual(resultat['montant_deja_paye_centimes'], 20)
        self.assertEqual(self.empreintes(), avant)

    def test_cloture_sauvegarde_sans_debit_ni_rearmement_et_idempotence(self):
        avant = self.empreintes()
        # Le moindre accès à un transport réseau serait une régression.
        with patch('socket.socket', side_effect=AssertionError('aucun transport')):
            resultat = self.appliquer()
        self.assertTrue(resultat['applique'])
        apres = self.empreintes()
        for nom in ('comptes.csv', 'operations.csv', 'service.sqlite3', 'entrees.sqlite3'):
            self.assertEqual(avant[nom], apres[nom])
        from pathlib import Path
        sauvegarde = Path(resultat['sauvegarde'])
        self.assertTrue(all((sauvegarde / n).is_file() for n in JournalEntrees.REQUIS))
        self.assertEqual(self.lire(NOM_BASE, "SELECT etat FROM transactions"), [('CLOTUREE',)])
        self.assertEqual(self.lire(NOM_BASE, "SELECT count(*) FROM evenements WHERE type='CLOTURE'"), [(1,)])
        self.assertEqual(self.lire('demandes.sqlite3', 'SELECT etape FROM demandes'), [('CLOTURE',)])
        etape, details = self.lire('mecanique.sqlite3', 'SELECT etape, details FROM retraits')[0]
        self.assertEqual(etape, 'TERMINE')
        details = json.loads(details)
        self.assertEqual({k: details[k] for k in self.details}, self.details)
        self.assertEqual(details['resolution_operateur']['type'], RESOLUTION)
        self.assertTrue(self.appliquer()['deja_resolu'])
        self.assertEqual(self.empreintes(), apres)
        # Au prochain démarrage, seule une nouvelle observation peut donner une
        # présence physique ; le journal financier libère la place logique.
        j = JournalEntrees(self.donnees)
        try:
            modele = ModeleStationnement()
            self.assertEqual(j.restaurer(modele, [dict(numero=self.numero, place=5, etat='CLOTUREE')]), [])
            self.assertEqual(modele.etat(5), EtatPlace.LIBRE)
            self.assertEqual(modele.presence(5), Presence.INCONNU)
        finally:
            j.fermer()

    def test_coupure_apres_t04_reprise_explicite_sans_deuxieme_cloture(self):
        with patch('outils.resoudre_sortie_operateur._terminer_journaux', side_effect=OSError('coupure')):
            with self.assertRaises(OSError):
                self.appliquer()
        self.assertEqual(self.lire('mecanique.sqlite3', 'SELECT etape FROM retraits'), [('DEFAUT',)])
        self.assertEqual(self.lire(NOM_BASE, 'SELECT etat FROM transactions'), [('CLOTUREE',)])
        self.appliquer()
        self.assertEqual(self.lire(NOM_BASE, "SELECT count(*) FROM evenements WHERE type='CLOTURE'"), [(1,)])
        self.assertEqual(self.lire('mecanique.sqlite3', 'SELECT etape FROM retraits'), [('TERMINE',)])

    def test_refuse_si_borne_ouverte(self):
        j = JournalEntrees(self.donnees)
        try:
            avant = self.empreintes()
            with self.assertRaisesRegex(RuntimeError, 'Fermer la borne'):
                self.appliquer()
            self.assertEqual(self.empreintes(), avant)
        finally:
            j.fermer()

    def test_echec_ecriture_t12_annule_les_trois_journaux(self):
        with closing(sqlite3.connect(self.donnees / 'mecanique.sqlite3')) as db, db:
            db.execute("CREATE TRIGGER disque_indisponible BEFORE UPDATE ON retraits "
                       "BEGIN SELECT RAISE(ABORT, 'disque indisponible'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.appliquer()
        self.assertEqual(self.lire('demandes.sqlite3', 'SELECT etape FROM demandes'), [('INTERROMPU',)])
        self.assertEqual(self.lire('liberations.sqlite3', 'SELECT * FROM liberations'), [])
        self.assertEqual(self.lire('mecanique.sqlite3', 'SELECT etape FROM retraits'), [('DEFAUT',)])
        with closing(sqlite3.connect(self.donnees / 'mecanique.sqlite3')) as db, db:
            db.execute('DROP TRIGGER disque_indisponible')
        self.appliquer()
        self.assertEqual(self.lire(NOM_BASE, "SELECT count(*) FROM evenements WHERE type='CLOTURE'"), [(1,)])

    def test_refuse_sans_confirmation_physique_ou_mauvaise_place(self):
        avant = self.empreintes()
        with self.assertRaisesRegex(ValueError, 'Confirmer'):
            resoudre(self.donnees, self.numero, 5, appliquer=True)
        with self.assertRaisesRegex(ValueError, 'Place différente'):
            resoudre(self.donnees, self.numero, 6, appliquer=True, sortie_manuelle_confirmee=True)
        self.assertEqual(self.empreintes(), avant)

    def test_refuse_autre_defaut_mecanique(self):
        details = {**self.details, 'erreur': 'Fin de mouvement manquante'}
        with closing(sqlite3.connect(self.donnees / 'mecanique.sqlite3')) as db, db:
            db.execute('UPDATE retraits SET details=?', (json.dumps(details),))
        avant = self.empreintes()
        with self.assertRaisesRegex(ValueError, 'uniquement le délai de sortie'):
            self.appliquer()
        self.assertEqual(self.empreintes(), avant)

    def test_refuse_paiement_incomplet(self):
        with closing(sqlite3.connect(self.donnees / NOM_BASE)) as db, db:
            db.execute("UPDATE retraits SET statut='INCERTAIN'")
        avant = self.empreintes()
        with self.assertRaisesRegex(ValueError, 'Paiement intégral'):
            self.appliquer()
        self.assertEqual(self.empreintes(), avant)

    def test_refuse_preuve_de_paiement_different(self):
        with closing(sqlite3.connect(self.donnees / 'demandes.sqlite3')) as db, db:
            db.execute("UPDATE demandes SET paiement='{}'")
        avant = self.empreintes()
        with self.assertRaisesRegex(ValueError, 'Preuves de paiement'):
            self.appliquer()
        self.assertEqual(self.empreintes(), avant)
