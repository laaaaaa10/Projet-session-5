"""Vrais T01/T02/T03/T04 et préparation T12 ; RFID et matériel simulés ici."""
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

PROG = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PROG / "rpi"), str(PROG)]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from application.borne import Borne
from exemples.retrait_paiement_sans_moteurs import (
    RetraitPaiementSansMoteurs, CARTE_PAIE, CARTE_INSUFFISANTE)
from modules.facturation import FacturationT04, EtatTransaction
from modules.gestion_comptes import ServiceComptes
from modules.lecteur_nfc_rfid import EvenementRFID
from modules.stationnement import ModeleStationnement, EtatPlace
from stockage.comptes_csv import DepotComptesCSV


class Horloges:
    def __init__(self):
        self.temps = 1000.
    def monotone(self):
        return self.temps
    def murale(self):
        return 1796216400. + self.temps


class TestsFinanceLivree(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.chemin = Path(self.temp.name)
        self.h = Horloges()
        self.comptes = ServiceComptes(DepotComptesCSV(self.chemin))
        self.borne = Borne(self.comptes, Mock())
        self.t04 = FacturationT04(self.borne, dossier=self.chemin,
                                  horloge=self.h.monotone, maintenant=self.h.murale)
        self.modele = ModeleStationnement()
        self.raccord = RetraitPaiementSansMoteurs(self.t04, self.chemin, stationnement=self.modele)
        self.addCleanup(self.raccord.fermer)
        self.numero = self.raccord.numero

    def ouvrir(self, ident="retrait-test"):
        self.assertEqual(self.raccord.demander(self.numero, ident).phase, "DEMANDE")
        vue = self.raccord.confirmer(ident)
        self.assertEqual(vue.phase, "ATTENTE_PAIEMENT")
        self.assertEqual(vue.montant_centimes, 200)
        return vue

    def badge(self, carte):
        lecteur = SimpleNamespace(lire=lambda: [EvenementRFID("ACCEPTE", "SIMULATION", carte)])
        self.borne.actualiser(SimpleNamespace(lire=lambda: self.raccord.lire(lecteur)), t04=self.t04)
        self.raccord.actualiser()
        return self.raccord.vue()

    def solde(self, carte):
        return self.comptes.consulter_compte(carte).solde_centimes

    def test_refus_puis_paiement_unique_et_aucune_cloture(self):
        avant = self.solde(CARTE_PAIE)
        vue = self.ouvrir()
        refus = self.badge(CARTE_INSUFFISANTE)
        self.assertEqual(refus.phase, "ATTENTE_PAIEMENT")
        self.assertEqual(refus.expire_a, vue.expire_a)
        self.assertEqual(self.solde(CARTE_INSUFFISANTE), 100)
        self.assertEqual(self.badge(CARTE_PAIE).phase, "PAYE_ATTENTE_MECANIQUE")
        for _ in range(3):
            self.raccord.confirmer("retrait-test")
            self.badge(CARTE_PAIE)
        self.assertEqual(self.solde(CARTE_PAIE), avant - 200)
        self.assertEqual(self.t04.etat_transaction(self.numero), EtatTransaction.RETRAIT)
        self.assertEqual(self.modele.etat(10), EtatPlace.OCCUPEE)
        self.assertEqual(sum(e["type"] == "PAYE" for e in self.t04.lire_evenements()), 1)
        self.assertEqual(sum(e["type"] == "CLOTURE" for e in self.t04.lire_evenements()), 0)

    def test_expiration_exactement_60_secondes_sans_debit_et_recalcul(self):
        avant = self.solde(CARTE_PAIE)
        self.ouvrir()
        self.h.temps += 60
        self.assertEqual(self.badge(CARTE_PAIE).phase, "EXPIRE")
        self.assertEqual(self.solde(CARTE_PAIE), avant)
        self.assertEqual(self.t04.etat_transaction(self.numero), EtatTransaction.STATIONNEMENT)
        self.raccord.demander(self.numero, "seconde-demande")
        self.assertEqual(self.raccord.confirmer("seconde-demande").montant_centimes, 210)

    def test_deux_badges_du_meme_lot_separes_par_echeance(self):
        self.ouvrir()
        h = self.h
        def lot():
            yield EvenementRFID("ACCEPTE", "SIMULATION", CARTE_INSUFFISANTE)
            h.temps += 60
            yield EvenementRFID("ACCEPTE", "SIMULATION", CARTE_PAIE)
        avant = self.solde(CARTE_PAIE)
        self.borne.actualiser(SimpleNamespace(lire=lambda: self.raccord.lire(SimpleNamespace(lire=lot))),
                              t04=self.t04)
        self.raccord.actualiser()
        self.assertEqual(self.raccord.vue().phase, "EXPIRE")
        self.assertEqual(self.solde(CARTE_PAIE), avant)

    def test_debit_termine_trop_tard_reste_incertain(self):
        self.ouvrir()
        payer = self.comptes.payer
        def lent(*args):
            r = payer(*args)
            self.h.temps += 60
            return r
        with patch.object(self.comptes, "payer", lent):
            self.assertEqual(self.badge(CARTE_PAIE).phase, "INCERTAIN")
        avant = self.solde(CARTE_PAIE)
        self.badge(CARTE_PAIE)
        self.assertEqual(self.solde(CARTE_PAIE), avant)
        self.assertEqual(self.t04.etat_transaction(self.numero), EtatTransaction.INCERTAIN)

    def test_annulation_sans_debit(self):
        self.ouvrir()
        avant = self.solde(CARTE_PAIE)
        self.assertEqual(self.raccord.annuler("retrait-test").phase, "ANNULE")
        self.badge(CARTE_PAIE)
        self.assertEqual(self.solde(CARTE_PAIE), avant)
        self.assertEqual(self.t04.etat_transaction(self.numero), EtatTransaction.STATIONNEMENT)

    def test_paiement_confirme_non_annulable(self):
        self.ouvrir()
        self.badge(CARTE_PAIE)
        self.assertEqual(self.raccord.annuler("retrait-test").phase, "PAYE_ATTENTE_MECANIQUE")
        self.assertEqual(self.t04.etat_transaction(self.numero), EtatTransaction.RETRAIT)

    def test_id_inconnu_et_id_reutilise(self):
        inconnu = next(n for n in range(100000, 100020) if n != self.numero)
        self.assertEqual(self.raccord.demander(inconnu, "absent").phase, "REFUSE")
        self.ouvrir()
        with self.assertRaises(ValueError):
            self.raccord.demander(inconnu, "retrait-test")

    def test_fermeture_en_attente_annule_et_conserve_rapport(self):
        self.ouvrir()
        self.raccord.actualiser()
        self.raccord.fermer()
        lignes = [json.loads(l) for l in (self.chemin / "compte_rendu.jsonl").read_text().splitlines()]
        self.assertEqual(lignes[-1]["type"], "FIN")
        self.assertEqual(lignes[-1]["clotures"], 0)
        self.assertEqual(lignes[-1]["soldes_initial"], lignes[-1]["soldes_final"])
        with sqlite3.connect(self.chemin / "transactions_t04.sqlite3") as db:
            self.assertEqual(db.execute("SELECT etat FROM transactions").fetchone()[0], "STATIONNEMENT")


from PyQt6.QtCore import QElapsedTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QPushButton
from outils.essai_integration_paiement import BancEcran, nouveau_dossier


class TestsEcranLivre(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.b = None
        self.addCleanup(self.fermer)

    def attendre(self, condition, maximum=5000):
        t = QElapsedTimer(); t.start()
        while not condition() and t.elapsed() < maximum:
            QTest.qWait(10)
        self.assertTrue(condition(), str(self.b.erreurs if self.b else "sans banc"))

    def ouvrir(self, **kwargs):
        self.b = BancEcran(self.temp.name, afficher=lambda _: None, **kwargs)
        self.b.demarrer(afficher_fenetre=False)
        self.attendre(lambda: self.b.prets and self.b.numero is not None)
        self.assertEqual(self.b.erreurs, [])

    def fermer(self):
        if self.b is not None:
            self.b.ecran.close()
            self.attendre(lambda: not self.b.pont.en_cours)
            self.b.nettoyer()
            self.b.ecran.deleteLater()
            QTest.qWait(10)

    def test_parcours_vraie_fenetre_refus_puis_paiement(self):
        self.ouvrir()
        b = self.b
        b.ecran.ecran_accueil.bouton_retrait.click()
        self.assertEqual(b.ecran.ecran_courant(), "saisie_billet")
        page = b.ecran.page_saisie_billet
        page._champ.setText(f"{b.numero:06d}")
        page._valider_manuel()
        self.attendre(lambda: b.ecran.ecran_courant() == "recuperation")
        b.ecran.ecran_recuperation.bouton_confirmer.click()
        self.attendre(lambda: any(e.get("phase") == "ATTENTE_PAIEMENT" for e in b.evenements))
        b.pont.simuler_badge(CARTE_INSUFFISANTE)
        self.attendre(lambda: any(e["type"] == "PAIEMENT_REFUS" for e in b.t04.lire_evenements()))
        b.pont.simuler_badge(CARTE_PAIE)
        self.attendre(lambda: any(e.get("phase") == "PAYE_ATTENTE_MECANIQUE" for e in b.evenements))
        soldes = next(e["soldes"] for e in reversed(b.evenements) if e.get("phase") == "PAYE_ATTENTE_MECANIQUE")
        b.pont.simuler_badge(CARTE_PAIE)
        QTest.qWait(150)
        self.assertEqual(b.retrait._soldes(), soldes)
        self.assertEqual(b.t04.etat_transaction(b.numero), EtatTransaction.RETRAIT)
        self.assertEqual(b.services.modele.etat(10), EtatPlace.OCCUPEE)
        self.assertFalse(any(e["type"] == "CLOTURE" for e in b.t04.lire_evenements()))
        self.assertEqual(b.erreurs, [])

    def test_t03_utilise_numero_persistant_t04(self):
        self.ouvrir()
        b = self.b
        self.assertEqual(b.t04.etat_transaction(b.numero), EtatTransaction.STATIONNEMENT)
        b.services.cartes["session-test"] = CARTE_PAIE
        reservation = b.services.reservation
        self.assertTrue(reservation.reserver_place("E1.3", "session-test"))
        self.assertTrue(reservation.confirmer_depot("session-test"))
        lignes = [t for t in b.t04.lister_transactions() if t["place"] == 3]
        self.assertEqual(len(lignes), 1)
        self.assertGreaterEqual(lignes[0]["numero"], 100000)
        self.assertEqual(lignes[0]["id_uart"], CARTE_PAIE)
        self.assertEqual(lignes[0]["etat"], "RESERVATION")

    def test_depot_t03_t11_virtuel_demarre_la_vraie_facturation(self):
        self.ouvrir()
        b = self.b
        b.services.cartes["session-depot"] = CARTE_PAIE
        r = b.services.reservation
        self.assertTrue(r.reserver_place("E1.3", "session-depot"))
        numero = r.confirmer_depot("session-depot")
        self.assertGreaterEqual(numero, 100000)
        b.services.entree.billet_confirme(numero, 3)
        self.attendre(lambda: b.services.entree.barriere.est_ouverte() is True)   # fourche sortie, puis barrière
        b.services.entree.simuler_ir(False)
        self.attendre(lambda: b.t04.etat_transaction(numero) == EtatTransaction.STATIONNEMENT,
                      maximum=15000)
        self.assertEqual(b.services.modele.etat(3), EtatPlace.OCCUPEE)
        self.assertEqual(sum(e["type"] == "DEBUT_FACTURATION" and e["numero"] == numero
                             for e in b.t04.lire_evenements()), 1)

    def test_verrous_can_physique_et_barriere(self):
        self.ouvrir()
        import can
        from modules import entree
        with self.assertRaisesRegex(RuntimeError, "virtuel"):
            can.Bus(interface="socketcan", channel="can0")
        with self.assertRaisesRegex(RuntimeError, "simulée"):
            entree.CommandeBarriere(simulation=False)
        self.assertEqual(self.b.services.can._interface, "virtual")
        self.assertIsNone(self.b.services.entree.barriere._pwm)

    def test_erreur_rfid_reel_sans_repli_simule(self):
        with patch("outils.essai_integration_paiement.LecteurRFID", return_value=SimpleNamespace(
                ouvrir=lambda: (_ for _ in ()).throw(OSError("UART absent")), fermer=lambda: None)):
            self.b = BancEcran(self.temp.name, rfid_reel=True, afficher=lambda _: None)
            self.b.demarrer(afficher_fenetre=False)
            self.attendre(lambda: self.b.erreurs)
            self.attendre(lambda: not self.b.pont.en_cours)
            self.assertEqual(self.b.prets, [])
            self.assertIn("UART absent", self.b.erreurs[0].message)
            self.assertEqual(self.b.retrait._ferme, True)

    def test_dossier_existant_refuse_sans_modification(self):
        p = Path(self.temp.name) / "preuve.txt"
        p.write_text("à conserver")
        with self.assertRaises(FileExistsError):
            nouveau_dossier(self.temp.name)
        with self.assertRaises(ValueError):
            BancEcran(self.temp.name)
        self.assertEqual(p.read_text(), "à conserver")


if __name__ == "__main__":
    unittest.main()
