#!/usr/bin/env python3
"""Banc tactile/RFID/T04/T12/T13 avec MQTT réel, CAN et mécanique virtuels.

Données isolées, dépôt désactivé, départ manuel de rampe injecté par l'opérateur.
Le lancement normal de l'application et les fichiers partenaires sont inchangés.
"""
import argparse
from contextlib import ExitStack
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
from application.raccordement_service_t13 import raccorder_service_t13
from commun.t13.configuration import ConfigurationMQTT
from commun.t13.transport import TransportMQTT
from exemples.banc_retrait import TABLE_IR_SIMULEE
from exemples.retrait_paiement_mqtt import RetraitBancMQTT, SupervisionBancPaiement
from exemples.simulateur_retrait_virtuel import SimulateurRetraitVirtuel
from modules.demande_retrait import GestionDemandeRetrait
from modules.lecteur_nfc_rfid import lire_arguments
from modules.reservation import GestionReservation
from modules.reservations_service_t13 import ReservationsServiceT13
from modules.retrait import creer_gestion_retrait
from outils.essai_integration_paiement import BancEcran, nouveau_dossier


class _ReservationsRetraitSeulement(ReservationsServiceT13):
    """Le passage billet/barrière/T11 n'est pas couvert par ce banc de retrait."""
    def reserver_place(self, place, session_id):
        self.derniere_raison = "Banc de retrait : dépôt désactivé"
        return False

    def obtenir_places(self):
        return {p: dict(v, selectionnable=False) for p, v in super().obtenir_places().items()}


class BancEcranMQTT(BancEcran):
    def __init__(self, dossier, *, configuration, duree_mouvement=0.6, **options):
        self.configuration = configuration
        self.commandes = SimpleQueue()
        self.simulateur = self.supervision = self.service = None
        self._extensions = ExitStack()
        self._duree = duree_mouvement
        try:
            self._extensions.enter_context(patch("interface.src.hardware.services.GestionReservation",
                lambda *a, **kw: _ReservationsRetraitSeulement(GestionReservation(*a, **kw))))
            super().__init__(dossier, **options)  # conserve les verrous CAN/barrière et le vrai RFID
            self.patches.enter_context(patch("application.integration_t13.creer_module_t13",
                                              self._creer_supervision))
            self.patches.enter_context(patch("exemples.simulateur_ascenseur.SimulateurAscenseur",
                                              self._creer_simulateur))
            self.ecran.evenements.sig_etat_service.connect(self._etat_ecran)
            self.ecran.evenements.etat_service(False, "HORS_SERVICE")
            self.ecran.ecran_accueil.bouton_depot.clicked.disconnect()
        except BaseException:
            if hasattr(self, "patches"):
                self.patches.close()
            self._extensions.close()
            raise

    def _etat_ecran(self, permis, etat):
        self.ecran.ecran_accueil.bouton_depot.setEnabled(False)
        self.ecran.ecran_accueil.bouton_depot.setToolTip("Banc de retrait : dépôt désactivé")

    def _creer_simulateur(self, *, channel):
        self.simulateur = SimulateurRetraitVirtuel(channel=channel,
            duree_mouvement=self._duree, publier=self.file.put)
        return self.simulateur

    def _creer_supervision(self, comptes):
        transport = TransportMQTT(self.configuration, "pi")
        self.supervision = SupervisionBancPaiement(comptes, transport, periode=0.5)
        transport.demarrer()
        return self.supervision

    def _creer_retrait(self, t04, *, dossier, can, stationnement, depot, t13):
        self.t04 = t04
        if self.services.erreur_can or self.simulateur is None or self.simulateur.bus is None:
            raise RuntimeError("CAN virtuel indisponible : " + self.services.erreur_can)
        demande = GestionDemandeRetrait(t04, Path(dossier) / "demandes_banc.sqlite3")
        gestion = creer_gestion_retrait(can, stationnement, t04, demande=demande,
            securite=self.simulateur.securite, journal=Path(dossier) / "mecanique.sqlite3",
            table_ir=TABLE_IR_SIMULEE, ordre_sortie="elevation_rotation")
        self.retrait = RetraitBancMQTT(gestion, t04=t04, dossier=dossier,
            simulateur=self.simulateur, supervision=t13, commandes=self.commandes,
            publier=self.file.put)
        t13.facturation, t13.modele = t04, stationnement
        self.service = raccorder_service_t13(t13, retrait=self.retrait, depot=depot,
            reservations=self.services.reservation, securite=self.simulateur.service,
            journal=Path(dossier) / "service.sqlite3", simulation=True, horloge=time.monotonic,
            notifier_etat=self.ecran.evenements.etat_service)
        return self.retrait

    def injecter(self, action):
        """File uniquement ; aucun SQLite, moteur ou appel Qt depuis le terminal."""
        self.commandes.put(action.strip().lower())

    def _vue(self, vue):
        pass  # T01 affiche déjà les phases de la vraie machine mécanique T12.

    def _lire_evenements(self):
        self._etat_ecran(False, "")  # T01 peut réafficher l’accueil après un badge ou une annulation.
        while True:
            try:
                e = self.file.get_nowait()
            except Empty:
                break
            self.evenements.append(e)
            if e["type"] == "DEBUT":
                self.numero = e["numero"]
                self.afficher(f"BILLET T04 DE TEST : {self.numero:06d}, place 10 — dépôt initial simulé.")
                self.afficher("PC : Remettre en service. Pi : Récupérer, saisir le billet, confirmer, puis badge.")
                if self.panneau is not None:
                    self.etiquette.setText(f"BANC MQTT — billet {self.numero:06d}\nMatériel mécanique SIMULÉ")
            elif e["type"] == "ETAT":
                self.afficher(f"T12={e['phase']} | T13={e['service']} | MQTT={e['mqtt']} | "
                              f"montant={e['montant']} | clôtures={e['clotures']}")
                if e["phase"] == "ATTENTE_RETRAIT_MANUEL":
                    self.afficher("Rampe SIMULÉE occupée. Saisir sortie + Entrée pour injecter le départ manuel.")
                if e["phase"] == "TERMINE":
                    self.afficher("Clôture T04 reçue. Limite : la place du modèle reste occupée (raccord manquant).")
            elif e["type"] == "CAN_SIMULE":
                self.afficher(f"CAN VIRTUEL | 0x{e['ident']:03X} [{e['donnees']}]")
            elif e["type"] in ("INJECTION", "INJECTION_REFUSEE"):
                self.afficher(f"{e['type']} | {e['action']} | {e.get('raison', 'banc uniquement')}")
            elif e["type"] == "FERMER":
                self.ecran.close()
            elif e["type"] == "FIN":
                self.afficher(f"FIN | phase={e['phase_avant_fermeture']} | clôtures={e['clotures']} | "
                              f"place logique={e['place_logique']}")

    def demarrer(self, *, afficher_fenetre=True, plein_ecran=True):
        c = self.configuration
        self.afficher("BANC : vrais T01/T02/T04/T11/T12/T13 ; MQTT RÉEL sur données de test.")
        self.afficher("SIMULÉS : dépôt initial, CAN, STM32, moteurs, IR, barrière, sécurité, radar et imprimante.")
        self.afficher("CAN physique interdit. Dépôt désactivé. RFID : " + ("RÉEL" if self.rfid_reel else "SIMULÉ"))
        self.afficher(f"MQTT : {c.hote}:{c.port}/{c.prefixe}. Un seul Pi actif sur ce préfixe.")
        self.afficher(f"Données de test : {self.dossier}")
        self.afficher("Terminal : sortie | couper | reconnecter | intervention | perte-heartbeats | perte-fin-can | fin (+ Entrée)")
        self.afficher("Démarrage HORS_SERVICE : utiliser la console PC ./esa pour remettre en service.")
        if afficher_fenetre:
            self.ecran.demarrer(plein_ecran=plein_ecran)
            if not self.rfid_reel:
                self._creer_panneau()
        self.services.demarrer()

    def _creer_panneau(self):
        super()._creer_panneau()
        self.panneau.setWindowTitle("Banc MQTT — injections SIMULÉES")
        for texte, action in (("Départ manuel SIMULÉ", "sortie"),
                               ("Couper ce client MQTT Pi", "couper"),
                               ("Reconnecter ce client MQTT Pi", "reconnecter"),
                               ("Intervention SIMULÉE après arrêt", "intervention")):
            bouton = QPushButton(texte)
            bouton.clicked.connect(lambda _, a=action: self.injecter(a))
            self.panneau.layout().addWidget(bouton)

    def nettoyer(self):
        try:
            super().nettoyer()
        finally:
            self._extensions.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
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
    banc = BancEcranMQTT(dossier, configuration=config, rfid_reel=args.rfid_reel,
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
