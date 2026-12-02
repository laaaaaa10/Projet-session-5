"""T04 : transactions et facturation, avec le VRAI T02 (comptes CSV temporaires).

Couvre la démonstration individuelle du document maître : création unique,
début de facturation, calcul d'une durée connue, paiement valide ou insuffisant,
deuxième carte, expiration et recalcul, absence de double débit, redémarrage
et clôture unique. Le contrat T12 est vérifié avec le vrai GestionDemandeRetrait.
Horloges contrôlées ; aucun matériel, aucun CAN.
"""

from datetime import datetime, timedelta
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock

RPI = Path(__file__).resolve().parents[1] / "rpi"
sys.path.insert(0, str(RPI))

from api.mecanique_retrait import SortieCloturee
from api.paiements import InterfacePaiement
from api.retrait import RetraitRefuse, StatutRetrait, TransactionRetrait
from application.borne import Borne
from modules.demande_retrait import EtapeDemandeRetrait as E, GestionDemandeRetrait
from modules.facturation import EtatTransaction as T, FacturationT04, NOM_BASE
from modules.gestion_comptes import ServiceComptes
from modules.lecteur_nfc_rfid import EvenementRFID
from stockage.comptes_csv import DepotComptesCSV

CARTE_A, CARTE_B = "0000000001", "0000000002"     # 1,50 $ et 5,00 $
DEBUT = datetime(2026, 12, 2, 9, 0, 0).timestamp()


class Horloges:
    """Monotone (fenêtre de 60 s) et murale (durées facturées), avancées ensemble."""

    def __init__(self):
        self.mono = 1000.0
        self.mur = DEBUT

    def monotone(self):
        return self.mono

    def murale(self):
        return self.mur

    def avancer(self, secondes):
        self.mono += secondes
        self.mur += secondes


class BancT04(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="esa-test-t04-")
        self.addCleanup(self.temp.cleanup)
        self.racine = Path(self.temp.name)
        modele = self.racine / "modele.csv"
        modele.write_text("id_uart,nom,solde_centimes\n"
                          f"{CARTE_A},Carte A,150\n{CARTE_B},Carte B,500\n", encoding="utf-8")
        self.comptes = ServiceComptes(DepotComptesCSV(self.racine / "comptes", modele))
        self.borne = Borne(self.comptes, Mock())
        self.h = Horloges()
        self.t04 = self.nouveau_t04()

    def nouveau_t04(self):
        t04 = FacturationT04(self.borne, dossier=self.racine / "comptes",
                             horloge=self.h.monotone, maintenant=self.h.murale)
        self.addCleanup(t04.fermer)
        return t04

    def redemarrer(self):
        """Nouvelle borne T02 (attentes perdues) et nouveau T04 sur les mêmes fichiers."""
        self.t04.fermer()
        self.borne = Borne(self.comptes, Mock())
        self.t04 = self.nouveau_t04()

    def deposer(self, place=10, carte=CARTE_B):
        numero = self.t04.creer_transaction(place, carte)
        self.assertIsNotNone(numero)
        self.assertTrue(self.t04.demarrer_facturation(numero, datetime.fromtimestamp(self.h.mur)))
        return numero

    def badge(self, carte=CARTE_B):
        admis = self.t04.avant_presentation()
        if admis:
            try:
                self.borne.traiter_evenement(EvenementRFID("ACCEPTE", "Banc T04", carte))
            finally:
                self.t04.apres_presentation()
        self.t04.actualiser()
        return admis

    def solde(self, carte):
        return self.comptes.consulter_compte(carte).solde_centimes


# =========================================================== création unique
class TestsCreation(BancT04):
    def test_numero_unique_a_six_chiffres(self):
        numeros = [self.t04.creer_transaction(p, CARTE_B) for p in range(1, 15)]
        self.assertEqual(len(set(numeros)), 14)
        for n in numeros:
            self.assertTrue(100_000 <= n <= 999_999)
            self.assertEqual(self.t04.etat_transaction(n), T.RESERVATION)

    def test_place_deja_associee_refusee_puis_liberee_par_annulation(self):
        n = self.t04.creer_transaction(3, CARTE_B)
        self.assertIsNone(self.t04.creer_transaction(3, CARTE_A))
        self.assertTrue(self.t04.annuler_transaction(n))
        self.assertEqual(self.t04.etat_transaction(n), T.ANNULEE)
        autre = self.t04.creer_transaction(3, CARTE_A)
        self.assertIsNotNone(autre)
        self.assertNotEqual(autre, n)

    def test_parametres_invalides(self):
        for place in (0, 15, "3", 3.0, True):
            with self.assertRaises(ValueError):
                self.t04.creer_transaction(place)
        with self.assertRaises(ValueError):
            self.t04.creer_transaction(1, "pas-une-carte")

    def test_transaction_conservee_apres_redemarrage(self):
        n = self.t04.creer_transaction(5, CARTE_B)
        self.redemarrer()
        self.assertEqual(self.t04.etat_transaction(n), T.RESERVATION)
        self.assertEqual(self.t04.donnees_billet(n)["place"], 5)
        self.assertIsNone(self.t04.creer_transaction(5))

    def test_construction_sans_aucun_appel_a_t02(self):
        paiements = Mock()
        with TemporaryDirectory() as dossier:
            t04 = FacturationT04(paiements, dossier=dossier)
            t04.fermer()
            self.assertTrue((Path(dossier) / NOM_BASE).exists())
        self.assertEqual(paiements.mock_calls, [])

    def test_contrats_t02(self):
        self.assertIsInstance(self.borne, InterfacePaiement)
        for nom in ("actualiser", "identifier_transaction", "figer_montant", "consulter_retrait",
                    "annuler_retrait", "avant_presentation", "apres_presentation",
                    "cloturer_sortie", "consulter_sortie"):
            self.assertTrue(callable(getattr(self.t04, nom)), nom)


# ============================================== début de facturation (T11)
class TestsFacturation(BancT04):
    def test_debut_une_seule_fois(self):
        n = self.t04.creer_transaction(10, CARTE_B)
        depot = datetime.fromtimestamp(self.h.mur)
        self.assertTrue(self.t04(n, depot))                     # signature T11 : facturation(id, horodatage)
        self.h.avancer(300)
        self.assertFalse(self.t04.demarrer_facturation(n, datetime.fromtimestamp(self.h.mur)))
        self.assertEqual(self.t04.etat_transaction(n), T.STATIONNEMENT)
        self.assertEqual(self.t04.montant_courant(n), 50)       # toujours depuis le PREMIER dépôt

    def test_transaction_inconnue_ou_annulee(self):
        with self.assertRaises(ValueError):
            self.t04.demarrer_facturation(123456, datetime.now())
        n = self.t04.creer_transaction(2)
        self.t04.annuler_transaction(n)
        with self.assertRaises(ValueError):
            self.t04.demarrer_facturation(n, datetime.now())

    def test_minute_commencee(self):
        calc = FacturationT04.calculer_montant
        self.assertEqual(calc(0, 10), 0)
        self.assertEqual(calc(0.001, 10), 10)
        self.assertEqual(calc(60, 10), 10)
        self.assertEqual(calc(60.001, 10), 20)
        self.assertEqual(calc(3600, 10), 600)
        self.assertEqual(calc(-5, 10), 0)        # horloge reculée : jamais négatif

    def test_duree_connue_montant_fige(self):
        n = self.deposer()
        self.h.avancer(125)                       # 2 min 05 s → 3 minutes commencées
        suivi = self.t04.figer_montant(n, "retrait-1")
        self.assertEqual(suivi.fenetre.montant_centimes, 30)
        self.assertEqual(suivi.statut, StatutRetrait.ATTENTE)
        self.assertAlmostEqual(suivi.fenetre.expire_a - suivi.fenetre.ouverte_a, 60.0)
        self.assertEqual(self.t04.etat_transaction(n), T.PAIEMENT)
        self.h.avancer(30)                        # le montant reste figé pendant la fenêtre
        self.assertEqual(self.t04.consulter_retrait("retrait-1").fenetre.montant_centimes, 30)

    def test_tarif_configurable_pour_les_nouvelles_transactions(self):
        ancienne = self.deposer(place=1)
        self.t04.definir_tarif(25)
        nouvelle = self.deposer(place=2)
        self.h.avancer(61)
        self.assertEqual(self.t04.montant_courant(ancienne), 20)   # tarif du billet : 10 ¢
        self.assertEqual(self.t04.montant_courant(nouvelle), 50)
        self.redemarrer()
        self.assertEqual(self.t04.tarif_centimes_par_minute, 25)
        with self.assertRaises(ValueError):
            self.t04.definir_tarif(-1)


# ======================================================= paiement (T02, T12)
class TestsPaiement(BancT04):
    def test_paiement_valide(self):
        n = self.deposer()
        self.h.avancer(119)                       # 2 minutes → 20 ¢
        self.t04.figer_montant(n, "r1")
        self.h.avancer(5)
        self.assertTrue(self.badge(CARTE_B))
        suivi = self.t04.consulter_retrait("r1")
        self.assertEqual(suivi.statut, StatutRetrait.PAYE)
        self.assertEqual(suivi.paiement.montant_centimes, 20)
        self.assertEqual(self.solde(CARTE_B), 480)
        self.assertEqual(self.t04.etat_transaction(n), T.RETRAIT)

    def test_insuffisant_puis_deuxieme_carte_sans_cumul(self):
        n = self.deposer()
        self.h.avancer(1200)                      # 20 minutes → 2,00 $ : la carte A (1,50 $) ne suffit pas
        premier = self.t04.figer_montant(n, "r1")
        self.badge(CARTE_A)
        apres_refus = self.t04.consulter_retrait("r1")
        self.assertEqual(apres_refus.statut, StatutRetrait.ATTENTE)
        self.assertEqual(apres_refus.fenetre, premier.fenetre)      # même montant, même échéance
        self.assertEqual(self.solde(CARTE_A), 150)                  # aucun débit partiel
        self.badge(CARTE_B)
        self.assertEqual(self.t04.consulter_retrait("r1").statut, StatutRetrait.PAYE)
        self.assertEqual((self.solde(CARTE_A), self.solde(CARTE_B)), (150, 300))

    def test_carte_inconnue_laisse_la_fenetre_ouverte(self):
        n = self.deposer()
        self.t04.figer_montant(n, "r1")
        self.badge("FFFFFFFFFF")
        self.assertEqual(self.t04.consulter_retrait("r1").statut, StatutRetrait.ATTENTE)
        self.assertEqual(self.solde(CARTE_B), 500)

    def test_59999_ms_accepte_60_s_refuse(self):
        n = self.deposer(place=1)
        self.t04.figer_montant(n, "r1")
        self.h.avancer(59.999)
        self.assertTrue(self.badge())
        self.assertEqual(self.t04.consulter_retrait("r1").statut, StatutRetrait.PAYE)
        m = self.deposer(place=2)
        self.t04.figer_montant(m, "r2")
        self.h.avancer(60)
        self.assertFalse(self.badge())
        self.assertEqual(self.t04.consulter_retrait("r2").statut, StatutRetrait.EXPIRE)

    def test_debit_acheve_apres_echeance_reste_incertain(self):
        n = self.deposer()
        self.t04.figer_montant(n, "r1")
        self.h.avancer(59.9)
        self.assertTrue(self.t04.avant_presentation())
        self.borne.traiter_evenement(EvenementRFID("ACCEPTE", "Banc", CARTE_B))
        self.h.avancer(0.2)                       # l'écriture T02 se termine après 60 s
        self.t04.apres_presentation()
        self.t04.actualiser()
        self.assertEqual(self.t04.consulter_retrait("r1").statut, StatutRetrait.INCERTAIN)
        self.assertEqual(self.t04.etat_transaction(n), T.INCERTAIN)
        with self.assertRaises(RetraitRefuse):    # jamais un second débit
            self.t04.figer_montant(n, "r2")

    def test_expiration_puis_recalcul_depuis_le_depot_initial(self):
        n = self.deposer()
        self.h.avancer(90)                        # 2 minutes commencées
        self.assertEqual(self.t04.figer_montant(n, "r1").fenetre.montant_centimes, 20)
        self.h.avancer(60)
        self.t04.actualiser()
        self.assertEqual(self.t04.consulter_retrait("r1").statut, StatutRetrait.EXPIRE)
        self.assertEqual(self.t04.etat_transaction(n), T.STATIONNEMENT)
        self.assertFalse(self.badge())            # plus aucune carte acceptée pour r1
        self.assertEqual(self.solde(CARTE_B), 500)
        # 150 s depuis le dépôt : 3 minutes, sans minute gratuite
        self.assertEqual(self.t04.figer_montant(n, "r2").fenetre.montant_centimes, 30)

    def test_annulation_par_l_usager(self):
        n = self.deposer()
        self.t04.figer_montant(n, "r1")
        suivi = self.t04.annuler_retrait("r1")
        self.assertEqual(suivi.statut, StatutRetrait.ANNULE)
        self.assertEqual(self.t04.etat_transaction(n), T.STATIONNEMENT)
        self.assertFalse(self.badge())
        self.borne.traiter_evenement(EvenementRFID("ACCEPTE", "Banc", CARTE_B))  # simple consultation
        self.assertEqual(self.solde(CARTE_B), 500)
        self.assertEqual(self.t04.annuler_retrait("r1").statut, StatutRetrait.ANNULE)   # même ID : sans effet

    def test_annulation_apres_debit_conserve_le_paiement(self):
        n = self.deposer()
        self.t04.figer_montant(n, "r1")
        self.assertTrue(self.t04.avant_presentation())
        self.borne.traiter_evenement(EvenementRFID("ACCEPTE", "Banc", CARTE_B))
        self.t04.apres_presentation()             # résultat T02 pas encore lu par T04
        self.assertEqual(self.t04.annuler_retrait("r1").statut, StatutRetrait.PAYE)

    def test_un_seul_paiement_a_la_fois(self):
        a, b = self.deposer(place=1), self.deposer(place=2)
        self.t04.figer_montant(a, "ra")
        with self.assertRaises(RetraitRefuse):
            self.t04.figer_montant(b, "rb")
        self.t04.annuler_retrait("ra")
        self.assertEqual(self.t04.figer_montant(b, "rb").statut, StatutRetrait.ATTENTE)

    def test_refus_avant_depot_et_numero_inconnu(self):
        n = self.t04.creer_transaction(4, CARTE_B)
        self.assertIsNone(self.t04.identifier_transaction(n))       # aucun véhicule déposé
        with self.assertRaises(RetraitRefuse):
            self.t04.figer_montant(n, "r1")
        self.assertIsNone(self.t04.identifier_transaction(111111))
        with self.assertRaises(RetraitRefuse):
            self.t04.figer_montant(111111, "r2")

    def test_actualiser_ignore_les_resultats_inconnus(self):
        self.borne._publier(Mock(type_operation="PAIEMENT", id_transaction="autre-client"))
        self.t04.actualiser()
        self.assertEqual(self.borne.lire_resultats_paiement(), [])   # T04 a vidé la file


# ======================================================== double débit
class TestsDoubleDebit(BancT04):
    def test_repetitions_sans_second_debit(self):
        n = self.deposer()
        self.h.avancer(200)
        self.t04.figer_montant(n, "r1")
        self.assertTrue(self.badge())
        for _ in range(3):
            self.assertEqual(self.t04.figer_montant(n, "r1").statut, StatutRetrait.PAYE)
            self.assertFalse(self.badge())
        with self.assertRaises(RetraitRefuse):
            self.t04.figer_montant(n, "r-autre")              # transaction déjà payée
        self.assertEqual(self.solde(CARTE_B), 460)

    def test_id_de_retrait_reutilise_pour_une_autre_transaction(self):
        a, b = self.deposer(place=1), self.deposer(place=2)
        self.t04.figer_montant(a, "r1")
        with self.assertRaises(RetraitRefuse):
            self.t04.figer_montant(b, "r1")


# ============================================================= redémarrage
class TestsRedemarrage(BancT04):
    def test_transaction_payee_reste_payee(self):
        n = self.deposer()
        self.h.avancer(60)
        self.t04.figer_montant(n, "r1")
        self.badge()
        self.redemarrer()
        self.assertEqual(self.t04.etat_transaction(n), T.RETRAIT)
        self.assertEqual(self.t04.consulter_retrait("r1").statut, StatutRetrait.PAYE)
        with self.assertRaises(RetraitRefuse):
            self.t04.figer_montant(n, "r2")
        self.assertFalse(self.badge())
        self.assertEqual(self.solde(CARTE_B), 490)
        self.assertEqual(self.t04.cloturer_sortie("r1", n, 10), SortieCloturee("r1", n, 10))

    def test_fenetre_ouverte_au_redemarrage_est_fermee_sans_paiement(self):
        n = self.deposer()
        self.t04.figer_montant(n, "r1")
        self.redemarrer()
        self.assertEqual(self.t04.consulter_retrait("r1").statut, StatutRetrait.EXPIRE)
        self.assertEqual(self.t04.etat_transaction(n), T.STATIONNEMENT)
        self.assertFalse(self.badge())
        self.assertEqual(self.t04.figer_montant(n, "r2").statut, StatutRetrait.ATTENTE)

    def test_debit_avant_redemarrage_bloque_tout_nouveau_debit(self):
        n = self.deposer()
        self.h.avancer(30)                        # 1 minute commencée → 10 ¢
        self.t04.figer_montant(n, "r1")
        self.assertTrue(self.t04.avant_presentation())
        self.borne.traiter_evenement(EvenementRFID("ACCEPTE", "Banc", CARTE_B))
        # Panne avant apres_presentation() et avant la lecture du résultat par T04
        self.redemarrer()
        self.assertEqual(self.t04.etat_transaction(n), T.INCERTAIN)
        self.assertEqual(self.t04.consulter_retrait("r1").statut, StatutRetrait.INCERTAIN)
        with self.assertRaises(RetraitRefuse):
            self.t04.figer_montant(n, "r2")
        self.assertEqual(self.solde(CARTE_B), 500 - 10)        # un seul débit

    def test_facturation_continue_depuis_le_depot_apres_redemarrage(self):
        n = self.deposer()
        self.redemarrer()
        self.h.avancer(3600)
        self.assertEqual(self.t04.montant_courant(n), 600)


# ================================================================ clôture
class TestsCloture(BancT04):
    def payer(self, place=10):
        n = self.deposer(place=place)
        self.h.avancer(30)
        self.t04.figer_montant(n, f"r{place}")
        self.badge()
        return n

    def test_cloture_unique_et_meme_recu(self):
        n = self.payer()
        recu = self.t04.cloturer_sortie("r10", n, 10)
        self.assertEqual(recu, SortieCloturee("r10", n, 10))
        self.assertEqual(self.t04.cloturer_sortie("r10", n, 10), recu)
        self.assertEqual(self.t04.consulter_sortie("r10"), recu)
        self.assertEqual(self.t04.etat_transaction(n), T.CLOTUREE)
        clotures = [e for e in self.t04.lire_evenements() if e["type"] == "CLOTURE"]
        self.assertEqual(len(clotures), 1)
        with self.assertRaises(RetraitRefuse):
            self.t04.cloturer_sortie("r-autre", n, 10)
        self.assertIsNone(self.t04.identifier_transaction(n))
        self.assertIsNotNone(self.t04.creer_transaction(10))   # place libérée

    def test_cloture_refusee_sans_paiement_ou_avec_mauvaise_place(self):
        n = self.deposer()
        self.t04.figer_montant(n, "r1")
        with self.assertRaises(RetraitRefuse):
            self.t04.cloturer_sortie("r1", n, 10)
        self.badge()
        with self.assertRaises(RetraitRefuse):
            self.t04.cloturer_sortie("r1", n, 11)
        self.assertIsNone(self.t04.consulter_sortie("r1"))

    def test_cloture_conservee_apres_redemarrage(self):
        n = self.payer()
        self.t04.cloturer_sortie("r10", n, 10)
        self.redemarrer()
        self.assertEqual(self.t04.consulter_sortie("r10"), SortieCloturee("r10", n, 10))
        self.assertEqual(self.t04.cloturer_sortie("r10", n, 10), SortieCloturee("r10", n, 10))


# ================================================ contrat T12 de bout en bout
class TestsAvecT12(BancT04):
    def setUp(self):
        super().setUp()
        self.t12 = GestionDemandeRetrait(self.t04, self.racine / "retraits.sqlite3")
        self.addCleanup(self.t12.fermer)
        self.t12.autoriser_nouvelles(True)

    def badge_t12(self, carte=CARTE_B):
        admis = self.badge(carte)
        self.t12.mettre_a_jour()
        return admis

    def test_parcours_complet_jusqu_a_la_cloture(self):
        n = self.deposer()
        self.h.avancer(15 * 60)                   # 15 minutes → 1,50 $
        self.assertTrue(self.t12.demander_retrait(n, id_demande="u-1"))
        self.assertEqual(self.t12.etape, E.DEMANDE)
        self.assertEqual(self.solde(CARTE_B), 500)          # la lecture du billet ne gèle rien
        self.assertTrue(self.t12.confirmer_retrait_et_figer_montant("u-1"))
        self.assertEqual(self.t12.etape, E.ATTENTE)
        self.badge_t12(CARTE_B)
        self.assertEqual(self.t12.etape, E.PAYE)
        self.assertEqual(self.solde(CARTE_B), 350)
        recu = self.t04.cloturer_sortie("u-1", n, 10)
        self.t12.enregistrer_sortie("u-1")
        self.assertEqual(self.t12.etape, E.CLOTURE)
        self.assertEqual(recu, SortieCloturee("u-1", n, 10))

    def test_refus_puis_autre_carte_vu_par_t12(self):
        n = self.deposer()
        self.h.avancer(20 * 60)
        self.t12.demander_retrait(n, id_demande="u-1")
        self.t12.confirmer_retrait_et_figer_montant("u-1")
        self.badge_t12(CARTE_A)
        self.assertEqual(self.t12.etape, E.ATTENTE)
        self.badge_t12(CARTE_B)
        self.assertEqual(self.t12.etape, E.PAYE)

    def test_expiration_vue_par_t12_puis_nouvelle_demande(self):
        n = self.deposer()
        self.t12.demander_retrait(n, id_demande="u-1")
        self.t12.confirmer_retrait_et_figer_montant("u-1")
        self.h.avancer(60)
        self.t12.mettre_a_jour()
        self.assertEqual(self.t12.etape, E.EXPIRE)
        self.assertTrue(self.t12.demander_retrait(n, id_demande="u-2"))
        self.assertTrue(self.t12.confirmer_retrait_et_figer_montant("u-2"))
        self.assertEqual(self.t12.etape, E.ATTENTE)

    def test_annulation_t12(self):
        n = self.deposer()
        self.t12.demander_retrait(n, id_demande="u-1")
        self.t12.confirmer_retrait_et_figer_montant("u-1")
        self.assertTrue(self.t12.annuler("u-1"))
        self.assertEqual(self.t12.etape, E.ANNULE)

    def test_numero_inconnu_refuse_par_t12(self):
        self.assertFalse(self.t12.demander_retrait(222222, id_demande="u-1"))
        self.assertEqual(self.t12.derniere_erreur, "Transaction inconnue")


# ====================================== raccordements T01 (T03 et T11 réels)
class TestsRaccordement(BancT04):
    def setUp(self):
        super().setUp()
        from application import integration_t04
        self.integration = integration_t04
        self.addCleanup(setattr, integration_t04, "_actif", None)

    def test_sans_t04_aucune_transaction_et_facturation_signalee(self):
        from interface.src.hardware import raccordements
        self.integration._actif = None
        self.assertIsNone(raccordements.creer_transaction(1, CARTE_B))
        with self.assertRaises(RuntimeError):
            raccordements.facturation(123456, datetime.now())

    def test_creer_module_place_la_base_a_cote_des_comptes(self):
        t04 = self.integration.creer_module_t04(self.borne)
        self.addCleanup(t04.fermer)
        self.assertEqual(t04.chemin_base, self.racine / "comptes" / NOM_BASE)
        self.assertIs(self.integration.module_actif(), t04)

    def test_t03_reel_puis_t11_par_les_raccordements(self):
        from interface.src.hardware import raccordements
        from modules.reservation import GestionReservation
        from modules.stationnement import ModeleStationnement, Presence
        t04 = self.integration.creer_module_t04(self.borne)
        self.addCleanup(t04.fermer)
        modele = ModeleStationnement()
        modele.changer_presence(10, Presence.ABSENT)
        t03 = GestionReservation(modele, lambda place, session: raccordements.creer_transaction(place, CARTE_B))
        self.assertTrue(t03.reserver_place("E2.3", "session-1"))
        numero = t03.confirmer_depot("session-1")
        self.assertIsNotNone(numero)
        self.assertEqual(t03.confirmer_depot("session-1"), numero)     # T03 : même transaction
        self.assertEqual(t04.etat_transaction(numero), T.RESERVATION)
        raccordements.facturation(numero, datetime.now())             # appel de T11 (GestionDepot)
        self.assertEqual(t04.etat_transaction(numero), T.STATIONNEMENT)
        self.assertEqual(t04.identifier_transaction(numero), TransactionRetrait(numero, 10))


# ==================================================== appels de deux fils
class TestsFils(BancT04):
    def test_t03_et_t11_depuis_un_autre_fil_pendant_actualiser(self):
        erreurs, numeros = [], []

        def interface():
            try:
                for place in range(1, 8):
                    n = self.t04.creer_transaction(place, CARTE_B)
                    self.t04.demarrer_facturation(n, datetime.now() - timedelta(minutes=1))
                    numeros.append(n)
            except Exception as erreur:      # pragma: no cover - diagnostic
                erreurs.append(erreur)

        fil = threading.Thread(target=interface)
        fil.start()
        for _ in range(200):
            self.t04.actualiser()
        fil.join()
        self.assertEqual(erreurs, [])
        self.assertEqual(len(set(numeros)), 7)
        self.assertTrue(all(self.t04.etat_transaction(n) == T.STATIONNEMENT for n in numeros))


if __name__ == "__main__":
    unittest.main()
