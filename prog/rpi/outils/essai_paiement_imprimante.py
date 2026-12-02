#!/usr/bin/env python3
"""Banc T04/T05/T12/T13 : billet papier réel, MQTT et RFID ; moteurs simulés.

Le dépôt initial reste injecté. « imprimer » affiche la vraie page T05 avec le
vrai numéro T04, puis permet sa saisie dans le parcours de retrait existant.
Aucun passage billet/barrière/dépôt réel n'est activé.
"""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from queue import Empty, SimpleQueue
import signal
import sys
from threading import Thread
import time
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1]),
                str(Path(__file__).resolve().parents[2])]

from PyQt6.QtWidgets import QApplication, QPushButton
from communications.can_bus import ServiceCAN
from commun.t13.configuration import ConfigurationMQTT
from commun.t13.transport import TransportMQTT
from exemples.impression_t04_banc import BilletsT04Banc, CanImpressionSeule, SupervisionBancImprimante
from modules.facturation import EtatTransaction
from modules.lecteur_nfc_rfid import lire_arguments
from outils.essai_integration_paiement import nouveau_dossier
from outils.essai_paiement_mqtt import BancEcranMQTT


class BancPaiementImprimante(BancEcranMQTT):
    def __init__(self, dossier, *, port_impression=None, **options):
        self._actions_impression, self._traces_impression = SimpleQueue(), SimpleQueue()
        self._billet_demande = False
        self._patch_impression = ExitStack()
        self._journal_impression = None
        self.port_impression = port_impression or CanImpressionSeule(ServiceCAN())
        self.port_impression.publier = self._traces_impression.put
        # Ouvrir explicitement cet unique port avant la garde virtuelle du banc.
        # Il n'est fourni QU'A T05, via la liste fermée 0x360/0x361 -> 0x230.
        # T11/T12 gardent le port virtuel et ne peuvent pas obtenir ce port réel.
        try:
            self.port_impression.demarrer()
            self._patch_impression.enter_context(patch(
                "interface.src.hardware.services.creer_gestion_billets", self._creer_billets))
            super().__init__(dossier, **options)
            self._journal_impression = (self.dossier / "impression.jsonl").open("x", encoding="utf-8")
            self.ecran.page_billet.billet_confirme.connect(self._billet_confirme)
        except BaseException:
            self.port_impression.arreter()
            self._patch_impression.close()
            raise

    def _creer_supervision(self, comptes):
        transport = TransportMQTT(self.configuration, "pi")
        self.supervision = SupervisionBancImprimante(comptes, transport, periode=0.5,
            imprimante_simulee=self.port_impression.simulation)
        transport.demarrer()
        return self.supervision

    def _creer_billets(self, can_virtuel):
        self.billets_impression = BilletsT04Banc(self.port_impression, self._donnees_billet,
            self._impression_autorisee, publier=self._traces_impression.put)
        return self.billets_impression

    def _impression_autorisee(self):
        return (not self._ferme and not self.ecran._fermeture_demandee
                and self.pont.en_cours and bool(self.prets) and not self.erreurs
                and self.service is not None and self.service.etat == "EN_SERVICE"
                and self.ecran.controleur.session.operation is None
                and self.t04 is not None and self.numero is not None
                and self.t04.etat_transaction(self.numero) == EtatTransaction.STATIONNEMENT)

    def _donnees_billet(self, numero):
        if self.t04 is None or numero != self.numero:
            return None
        return self.t04.donnees_billet(numero)

    def injecter(self, action):
        if action.strip().lower() == "imprimer":
            self._actions_impression.put("imprimer")  # traité dans le GUI, jamais dans le fil stdin
        else:
            super().injecter(action)

    def _afficher_billet(self):
        if not self._impression_autorisee():
            self._traces_impression.put({"type": "T05_REFUS", "raison":
                "Attendre EN_SERVICE, sans retrait en cours, avec une transaction facturable"})
            return
        self.ecran.afficher_ecran("billet")
        if self._billet_demande:
            self.afficher("Billet déjà demandé : aucune émission ajoutée. Réimprimer reste une action explicite à l'écran.")
            return
        self._billet_demande = True
        self.ecran.page_billet.afficher_billet(self.numero, 10)

    def _billet_confirme(self, numero):
        # Le contrôleur T01 ignore ce signal sans session de dépôt ; cette page
        # ne crée aucune session T03 et n'émet pas l'autorisation de barrière.
        self._traces_impression.put({"type": "T05_CONFIRMATION_OPERATEUR", "numero": numero})
        self.ecran.afficher_ecran("accueil")
        self.afficher("Numéro confirmé. Récupérer -> saisir ce billet -> confirmer -> présenter la carte.")

    def _lire_evenements(self):
        super()._lire_evenements()
        for _ in range(8):
            try:
                self._actions_impression.get_nowait()
            except Empty:
                break
            self._afficher_billet()
        self._vider_traces_impression()

    def _vider_traces_impression(self):
        while True:
            try:
                evenement = self._traces_impression.get_nowait()
            except Empty:
                break
            evenement = {"a_monotone": time.monotonic(), **evenement}
            if self._journal_impression is not None:
                self._journal_impression.write(json.dumps(evenement, ensure_ascii=False) + "\n")
                self._journal_impression.flush()
            self.afficher("IMPRIMANTE | " + json.dumps(evenement, ensure_ascii=False))

    def demarrer(self, *, afficher_fenetre=True, plein_ecran=True):
        self.afficher("BANC : vrais T01/T02/T04/T05/T11/T12/T13 ; MQTT réel, données de test.")
        self.afficher("IMPRIMANTE : " + ("SIMULÉE (tests automatiques)" if self.port_impression.simulation
                                            else "RÉELLE via ServiceCAN -> STM32 Borne -> UART"))
        self.afficher("SIMULÉS : dépôt initial, CAN mécanique, moteurs, IR, barrière, sécurité, radar et luminosité.")
        self.afficher("CAN imprimante : seules 0x360/0x361 autorisées ; aucun heartbeat RPi ou ordre moteur.")
        self.afficher("RFID : " + ("RÉEL" if self.rfid_reel else "SIMULÉ"))
        c = self.configuration
        self.afficher(f"MQTT : {c.hote}:{c.port}/{c.prefixe}. Un seul Pi actif sur ce préfixe.")
        self.afficher(f"Données de test : {self.dossier}")
        self.afficher("PC : Remettre en service ; terminal Pi : imprimer + Entrée ; vérifier le billet papier.")
        self.afficher("Autres commandes : sortie | couper | reconnecter | intervention | fin (+ Entrée)")
        if afficher_fenetre:
            self.ecran.demarrer(plein_ecran=plein_ecran)
            if not self.rfid_reel:
                self._creer_panneau()
        self.services.demarrer()

    def _creer_panneau(self):
        super()._creer_panneau()
        bouton = QPushButton("Afficher / imprimer le billet T04")
        bouton.clicked.connect(lambda _: self.injecter("imprimer"))
        self.panneau.layout().addWidget(bouton)

    def nettoyer(self):
        if self.pont.en_cours:
            raise RuntimeError("Attendre la fermeture du travailleur Qt")
        try:
            super().nettoyer()
        finally:
            try:
                self.port_impression.arreter()
                self._vider_traces_impression()
            finally:
                if self._journal_impression is not None:
                    self._journal_impression.close()
                    self._journal_impression = None
                self._patch_impression.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--imprimante-reelle", action="store_true", required=True,
                        help="ouvrir can0, réservé aux seules trames d'impression")
    parser.add_argument("--rfid-reel", action="store_true")
    parser.add_argument("--fenetre", action="store_true")
    parser.add_argument("--dossier", type=Path)
    args, autres = parser.parse_known_args(argv)
    options = vars(lire_arguments(autres))
    try:
        config = ConfigurationMQTT.depuis_environnement()
        dossier = nouveau_dossier(args.dossier)
    except (ValueError, OSError) as erreur:
        parser.error(str(erreur))
    app = QApplication.instance() or QApplication([sys.argv[0]])
    banc = BancPaiementImprimante(dossier, configuration=config, rfid_reel=args.rfid_reel,
                                options_lecteur=options, afficher=lambda t: print(t, flush=True))
    def terminal():
        for ligne in sys.stdin:
            banc.injecter(ligne)
    Thread(target=terminal, daemon=True, name="injections-banc").start()
    precedent = signal.signal(signal.SIGINT, lambda *_: banc.ecran.close())
    try:
        banc.demarrer(plein_ecran=not args.fenetre)
        code = app.exec()
    finally:
        signal.signal(signal.SIGINT, precedent)
        banc.nettoyer()
    return 1 if banc.erreurs else code


if __name__ == "__main__":
    raise SystemExit(main())
