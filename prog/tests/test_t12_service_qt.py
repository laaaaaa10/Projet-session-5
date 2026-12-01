"""Raccord de service injecté dans la vraie fenêtre T01, fichiers T01/T02 inchangés.

Réutilise les scénarios de parcours existants avec le nouvel adaptateur.
CAN, sécurité, T04, RFID et MQTT restent explicitement simulés.
"""
from pathlib import Path
import os
import sys
from threading import get_ident
import unittest

PROG = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PROG / "rpi"), str(PROG)]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import test_t12_raccordement as parcours
from application.acces_comptes import AccesComptes
from application.integration_t12 import RaccordementRetrait
from application.raccordement_service_t13 import raccorder_service_t13
from commun.t13.protocole import encoder, nouvelle_commande
from commun.t13.transport import MessageMQTT
from exemples.banc_retrait import SecuriteSimulee, TABLE_IR_SIMULEE
from exemples.banc_service_t12 import SecuriteServiceSimulee, TransportServiceSimule
from modules.demande_retrait import GestionDemandeRetrait
from modules.reservation import GestionReservation
from modules.reservations_service_t13 import ReservationsServiceT13
from modules.retrait import creer_gestion_retrait
from modules.stationnement import EtatPlace
from modules.supervision import SupervisionT13


class TestsParcoursNouveauService(parcours.TestsParcoursQtRetrait):
    def ouvrir(self, **options):
        # Injection de test avant construction des pages ; aucun monkeypatch
        # au démarrage normal de l'application.
        self.modifier("interface.src.hardware.services.GestionReservation",
            lambda *a, **kw: ReservationsServiceT13(GestionReservation(*a, **kw)))
        super().ouvrir(**options)

    def fabrique_t12(self, t04, *, dossier, can, stationnement, depot, t13):
        self.threads.append(get_ident())
        self.assertIs(can, self.services.can)
        self.assertIs(depot, self.services.depot)
        stationnement.changer_etat(10, EtatPlace.OCCUPEE)
        demande = GestionDemandeRetrait(t04, Path(dossier) / "demande.sqlite3")
        securite = SecuriteSimulee(self.horloge)
        g = self.gestion = creer_gestion_retrait(can, stationnement, t04,
            demande=demande, securite=securite, journal=Path(dossier) / "mecanique.sqlite3",
            table_ir=TABLE_IR_SIMULEE, ordre_sortie="rotation_elevation", horloge=self.horloge)
        can.surveillance(); can.synchroniser_ir(); g.mettre_a_jour()
        transport = self.transport = TransportServiceSimule()
        supervision = SupervisionT13(AccesComptes(t04.paiements.comptes),
                                    transport, horloge=self.horloge)

        class RaccordementBanc(RaccordementRetrait):
            def actualiser(self):
                # Ici le vrai travailleur a t13=None : un seul propriétaire
                # de progression, aucun second timer ni second consommateur T04.
                supervision.actualiser()
                super().actualiser()

            def fermer(self):
                try:
                    super().fermer()
                finally:
                    supervision.fermer()

        retrait = RaccordementBanc(g, t04=t04)
        self.service = raccorder_service_t13(supervision, retrait=retrait, depot=depot,
            reservations=self.services.reservation,
            securite=SecuriteServiceSimulee(securite, can, self.horloge),
            journal=Path(dossier) / "service.sqlite3", simulation=True,
            horloge=self.horloge, notifier_etat=self.f.evenements.etat_service)
        if self.activer:
            self.service.traiter(nouvelle_commande("REMETTRE_EN_SERVICE"))
        return retrait

    def test_mise_hors_service_differee_attend_depart_manuel(self):
        # La confirmation de retrait est le PAIEMENT, pas l'ouverture de sa fenêtre.
        self.ouvrir(); self.confirmer(); self.payer()
        self.commandes.put(lambda: self.service.traiter(nouvelle_commande("METTRE_HORS_SERVICE")))
        self.attendre(lambda: self.service.etat == "MISE_HORS_SERVICE")
        self.finir_mecanique()
        self.assertEqual(self.service.etat, "MISE_HORS_SERVICE")
        self.can.ir_sortie(False)
        self.attendre(lambda: self.service.etat == "HORS_SERVICE")
        self.assertEqual(self.t04.nombre_clotures, 1)
        self.assertFalse(self.f.controleur.en_service)

    def test_hors_service_refuse_nouvelle_demande(self):
        self.ouvrir(activer=False)
        self.attendre(lambda: not self.f.controleur.en_service)
        self.f.controleur.commencer_retrait()
        self.assertIsNone(self.f.controleur.session.operation)
        self.pont.demander_retrait(123456, "hors-service")
        self.attendre(lambda: bool(self.vues))
        self.assertEqual(self.vues[-1].phase, "REFUSE")
        self.assertEqual(self.t04.gels, 0)

    def test_commande_mqtt_du_banc_verrouille_et_notifie_ecran(self):
        self.ouvrir(); self.confirmer(); self.payer()
        demande = nouvelle_commande("ARRET_IMMEDIAT")
        self.transport.file.append(MessageMQTT(self.transport.config.topic("commande"), encoder(demande)))
        self.attendre(lambda: self.service.etat == "ARRET_VERROUILLE")
        self.attendre(lambda: not self.f.controleur.en_service)
        self.attendre(lambda: self.vues[-1].phase == "INTERROMPU")
        reponses = [r for nom, r, _ in self.transport.publications
                    if nom == "commande/reponse" and r["id_commande"] == demande["id_commande"]]
        self.assertEqual(reponses[-1]["phase"], "TERMINEE")
        self.assertEqual(self.t04.nombre_clotures, 0)

    def test_garde_t03_est_bien_celui_des_pages(self):
        self.ouvrir(activer=False)
        self.assertFalse(self.services.reservation.reserver_place("E1.1", "s"))
        self.commandes.put(lambda: self.service.traiter(nouvelle_commande("REMETTRE_EN_SERVICE")))
        self.attendre(lambda: self.f.controleur.en_service)
        self.assertTrue(self.services.reservation.reserver_place("E1.1", "s"))
        self.commandes.put(lambda: self.service.traiter(nouvelle_commande("METTRE_HORS_SERVICE")))
        self.attendre(lambda: self.service.etat == "HORS_SERVICE")
        self.assertIsNone(self.services.reservation.place_de("s"))
        self.assertEqual(self.services.modele.etat(1), EtatPlace.LIBRE)


if __name__ == "__main__":
    unittest.main()
