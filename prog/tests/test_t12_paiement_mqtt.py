"""Vrai réseau MQTT local, vrai T04 et vrai parcours Qt ; matériel simulé.

Mosquitto requis : un prérequis manquant fait échouer la suite, sans test ignoré.
"""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

PROG = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PROG / "rpi"), str(PROG)]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QElapsedTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from banc_broker_t13 import BancBroker
from commun.t13.configuration import ConfigurationMQTT
from commun.t13.transport import TransportMQTT
from exemples.retrait_paiement_sans_moteurs import CARTE_PAIE, CARTE_INSUFFISANTE
from modules.facturation import EtatTransaction
from modules.stationnement import EtatPlace, Presence
from outils.essai_paiement_mqtt import BancEcranMQTT
from pc.client import ClientSupervision
from pc.demandes import JournalDemandes


class TestsPaiementMQTT(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.racine = Path(self.temp.name)
        self.broker = BancBroker()
        self.broker.demarrer()
        self.addCleanup(self.broker.fermer)
        self.config = ConfigurationMQTT("127.0.0.1", self.broker.port, "esa/Equipe_1", False)
        self.transport = TransportMQTT(self.config, "pc")
        self.journal = JournalDemandes(self.racine / "pc.sqlite3", "banc-paiement-mqtt")
        self.client = ClientSupervision(self.transport, self.journal, repetition=0.2)
        self.transport.demarrer()
        self.addCleanup(self.client.fermer)
        self.b = BancEcranMQTT(self.racine / "pi", configuration=self.config,
                              duree_mouvement=0.08, afficher=lambda _: None)
        self.addCleanup(self.fermer)
        self.b.demarrer(afficher_fenetre=False)
        self.attendre(lambda: self.b.prets and self.b.numero is not None and self.client.frais)
        self.assertEqual(self.b.erreurs, [])

    def attendre(self, condition, maximum=6000):
        t = QElapsedTimer(); t.start()
        while t.elapsed() < maximum:
            self.client.actualiser()
            if condition():
                return
            QTest.qWait(10)
        self.fail(f"Condition absente ; erreurs={self.b.erreurs}; derniers états={self.b.evenements[-5:]}")

    def avancer(self, millisecondes=150):
        t = QElapsedTimer(); t.start()
        while t.elapsed() < millisecondes:
            self.client.actualiser()
            QTest.qWait(10)

    def fermer(self):
        self.b.ecran.close()
        self.attendre(lambda: not self.b.pont.en_cours)
        self.b.nettoyer()
        self.b.ecran.deleteLater()
        QTest.qWait(10)

    def reponse(self, ident):
        return next(l["reponse"] for l in self.journal.historique()
                    if l["demande"]["id_commande"] == ident)

    def commander(self, action, phase="TERMINEE"):
        ident = self.client.demander(action)
        self.attendre(lambda: self.reponse(ident) and self.reponse(ident)["phase"] == phase)
        return ident

    def activer(self):
        self.commander("REMETTRE_EN_SERVICE")
        self.attendre(lambda: self.b.ecran.controleur.en_service)

    def ouvrir_paiement(self):
        self.activer()
        b = self.b
        b.ecran.ecran_accueil.bouton_retrait.click()
        self.assertEqual(b.ecran.ecran_courant(), "saisie_billet")
        page = b.ecran.page_saisie_billet
        page._champ.setText(f"{b.numero:06d}")
        page._valider_manuel()
        self.attendre(lambda: b.ecran.ecran_courant() == "recuperation")
        b.ecran.ecran_recuperation.bouton_confirmer.click()
        self.attendre(lambda: self.phase("ATTENTE_PAIEMENT"))

    def phase(self, phase):
        return any(e.get("phase") == phase for e in self.b.evenements)

    def nb_evenement(self, nom):
        return sum(e["type"] == nom for e in self.b.t04.lire_evenements())

    def solde(self, carte=CARTE_PAIE):
        return self.b.t04.paiements.comptes.consulter_compte(carte).solde_centimes

    def commandes_mecaniques(self):
        return [e for e in self.b.evenements if e["type"] == "CAN_SIMULE"
                and e["ident"] in (0x100, 0x110, 0x120)]

    def payer(self):
        self.b.pont.simuler_badge(CARTE_PAIE)
        self.attendre(lambda: self.nb_evenement("PAYE") == 1)

    def test_hors_service_mqtt_reel_isolation_et_depot_desactive(self):
        self.assertEqual(self.client.etat["etat_service"], "HORS_SERVICE")
        self.assertTrue(self.client.etat["service_simule"])
        self.assertTrue(self.client.etat["disponibilite"]["T04"])
        self.assertFalse(self.b.ecran.controleur.en_service)
        self.b.pont.demander_retrait(self.b.numero, "hors-service")
        self.avancer()
        self.assertEqual(self.nb_evenement("GEL"), 0)
        self.assertEqual(self.commandes_mecaniques(), [])
        self.activer()
        self.assertFalse(self.b.ecran.ecran_accueil.bouton_depot.isEnabled())
        self.assertFalse(self.b.services.reservation.reserver_place("E1.1", "non"))
        self.assertTrue(all(not p["selectionnable"]
                            for p in self.b.services.reservation.obtenir_places().values()))
        import can
        from modules import entree
        with self.assertRaisesRegex(RuntimeError, "virtuel"):
            can.Bus(interface="socketcan", channel="can0")
        with self.assertRaisesRegex(RuntimeError, "simulée"):
            entree.CommandeBarriere(simulation=False)
        self.assertIs(self.b.retrait.gestion.arbitre, self.b.services.depot._arbitre)
        self.assertEqual(self.b.services.can._interface, "virtual")
        self.assertIsNone(self.b.services.entree.barriere._pwm)
        self.assertEqual(self.client.messages_invalides, 0)

    def test_paiement_mecanique_et_cloture_unique_sans_liberation_inventee(self):
        self.ouvrir_paiement()
        avant = self.solde()
        self.b.pont.simuler_badge(CARTE_INSUFFISANTE)
        self.attendre(lambda: self.nb_evenement("PAIEMENT_REFUS") == 1)
        self.assertEqual(self.solde(CARTE_INSUFFISANTE), 100)
        self.assertEqual(self.commandes_mecaniques(), [])
        montant = next(e["montant"] for e in self.b.evenements if e.get("phase") == "ATTENTE_PAIEMENT")
        self.payer()
        self.b.pont.simuler_badge(CARTE_PAIE)
        self.attendre(lambda: self.phase("ATTENTE_RETRAIT_MANUEL"))
        self.assertEqual(self.solde(), avant - montant)
        self.assertEqual(self.nb_evenement("CLOTURE"), 0)
        self.assertEqual(self.b.services.modele.etat(10), EtatPlace.OCCUPEE)
        self.assertEqual(self.b.services.modele.presence(10), Presence.ABSENT)
        self.b.injecter("sortie")
        self.attendre(lambda: self.phase("TERMINE"))
        compte = len(self.commandes_mecaniques())
        self.assertEqual(compte, 14)
        self.assertEqual(self.nb_evenement("CLOTURE"), 1)
        self.assertEqual(self.b.t04.etat_transaction(self.b.numero), EtatTransaction.CLOTUREE)
        self.b.injecter("sortie")  # déjà terminé : pas de nouvel événement IR ni de clôture
        self.b.pont.simuler_badge(CARTE_PAIE)
        self.avancer(300)
        self.assertEqual(self.nb_evenement("PAYE"), 1)
        self.assertEqual(self.nb_evenement("CLOTURE"), 1)
        self.assertEqual(len(self.commandes_mecaniques()), compte)
        self.assertEqual(self.b.services.modele.etat(10), EtatPlace.OCCUPEE)
        self.attendre(lambda: any(a["code"] == "MODELE_PLACE_NON_LIBERE" for a in self.client.etat["anomalies"]))
        self.assertEqual(self.b.erreurs, [])

    def test_mise_hors_service_avant_paiement_annule_sans_debit(self):
        self.ouvrir_paiement()
        avant = self.solde()
        self.commander("METTRE_HORS_SERVICE")
        self.attendre(lambda: self.phase("ANNULE"))
        self.b.pont.simuler_badge(CARTE_PAIE)
        self.avancer()
        self.assertEqual(self.solde(), avant)
        self.assertEqual(self.b.t04.etat_transaction(self.b.numero), EtatTransaction.STATIONNEMENT)
        self.assertEqual(self.commandes_mecaniques(), [])
        self.assertEqual(self.nb_evenement("CLOTURE"), 0)

    def test_differe_coupure_reconnexion_et_retransmission_meme_id(self):
        self.ouvrir_paiement()
        self.payer()
        ident = self.commander("METTRE_HORS_SERVICE", phase="ACCEPTEE")
        self.assertLess(len(self.commandes_mecaniques()), 14)
        self.assertEqual(self.b.service.etat, "MISE_HORS_SERVICE")
        self.assertEqual(self.nb_evenement("CLOTURE"), 0)
        self.b.injecter("couper")
        self.attendre(lambda: not self.b.supervision.transport.etat[0])
        self.attendre(lambda: self.phase("ATTENTE_RETRAIT_MANUEL"))
        self.assertEqual(len(self.commandes_mecaniques()), 14)
        self.assertEqual(self.nb_evenement("CLOTURE"), 0)
        self.b.injecter("sortie")
        self.attendre(lambda: self.phase("TERMINE"))
        self.attendre(lambda: self.b.service.etat == "HORS_SERVICE")
        self.assertEqual(self.reponse(ident)["phase"], "ACCEPTEE")
        self.b.injecter("reconnecter")
        self.attendre(lambda: self.client.frais and self.reponse(ident)["phase"] == "TERMINEE", 12000)
        commandes = len(self.commandes_mecaniques())
        # Transport brut : même demande persistée, sans nouvel ID PC.
        self.transport.publier("commande", self.journal.demande(ident))
        self.b.pont.simuler_badge(CARTE_PAIE)
        self.avancer(300)
        self.assertEqual(self.nb_evenement("PAYE"), 1)
        self.assertEqual(self.nb_evenement("CLOTURE"), 1)
        self.assertEqual(len(self.commandes_mecaniques()), commandes)
        self.assertEqual(self.b.service.etat, "HORS_SERVICE")
        self.assertFalse(self.b.ecran.controleur.en_service)
        self.assertEqual(self.client.messages_invalides, 0)

    def test_arret_immediat_et_rearmement_ne_rejouent_pas_le_retrait(self):
        self.ouvrir_paiement()
        self.payer()
        self.commander("ARRET_IMMEDIAT")
        self.attendre(lambda: self.b.service.etat == "ARRET_VERROUILLE" and self.phase("INTERROMPU"))
        self.assertEqual(self.nb_evenement("CLOTURE"), 0)
        self.avancer(100)
        commandes = len(self.commandes_mecaniques())
        self.commander("REINITIALISER", phase="REFUSEE")
        self.assertEqual(self.b.service.etat, "ARRET_VERROUILLE")
        self.b.injecter("intervention")
        self.attendre(lambda: any(e["type"] == "INJECTION" and e["action"] == "intervention"
                                  for e in self.b.evenements))
        self.commander("REINITIALISER")
        self.attendre(lambda: self.b.service.etat == "HORS_SERVICE")
        self.avancer(200)
        self.assertEqual(len(self.commandes_mecaniques()), commandes)
        self.assertEqual(self.nb_evenement("PAYE"), 1)
        self.assertEqual(self.nb_evenement("CLOTURE"), 0)
        self.assertFalse(self.b.ecran.controleur.en_service)
        self.assertEqual(self.b.erreurs, [])

    def test_perte_surveillance_arrete_sans_reprise(self):
        self.ouvrir_paiement()
        self.payer()
        self.b.injecter("perte-heartbeats")
        self.attendre(lambda: self.b.service.etat == "ARRET_VERROUILLE")
        self.avancer(150)
        commandes = len(self.commandes_mecaniques())
        self.avancer(300)
        self.assertEqual(len(self.commandes_mecaniques()), commandes)
        self.assertEqual(self.nb_evenement("CLOTURE"), 0)
        self.assertTrue(any(e["type"] == "CAN_SIMULE" and e["ident"] == 0x004
                            for e in self.b.evenements))

    def test_acceptation_can_sans_fin_arrete_au_delai_sans_mouvement_suivant(self):
        self.ouvrir_paiement()
        self.b.injecter("perte-fin-can")
        self.attendre(lambda: any(e["type"] == "INJECTION" and e["action"] == "perte-fin-can"
                                  for e in self.b.evenements))
        self.payer()
        self.attendre(lambda: self.phase("ACCES"))
        self.avancer(300)
        self.assertEqual(len(self.commandes_mecaniques()), 4)  # trois lectures puis un déplacement accepté
        self.assertEqual(self.nb_evenement("CLOTURE"), 0)
        self.attendre(lambda: self.b.service.etat == "ARRET_VERROUILLE", maximum=33000)
        self.avancer(150)
        self.assertEqual(len(self.commandes_mecaniques()), 4)
        self.assertEqual(self.nb_evenement("CLOTURE"), 0)

    def test_sortie_precoce_refusee_et_journal_local(self):
        self.b.injecter("sortie")
        self.attendre(lambda: any(e["type"] == "INJECTION_REFUSEE" for e in self.b.evenements))
        self.assertEqual(self.b.simulateur.moteur.compteur_sortie, 0)
        self.assertEqual(self.nb_evenement("CLOTURE"), 0)
        lignes = [json.loads(l) for l in (self.racine / "pi" / "compte_rendu.jsonl").read_text().splitlines()]
        self.assertTrue(any(e["type"] == "DEBUT" and e["materiel"] == "SIMULE" for e in lignes))
        self.assertTrue(any(e["type"] == "INJECTION_REFUSEE" for e in lignes))


if __name__ == "__main__":
    unittest.main()
