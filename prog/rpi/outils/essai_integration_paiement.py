#!/usr/bin/env python3
"""Banc T01/T02/T03/T04/T12 : écran et RFID, sans aucun actionneur réel.

CAN, barrière, dépôt, IR, imprimante et radar sont simulés. MQTT désactivé.
T04 et la préparation financière T12 sont réels sur de nouvelles données de test.
PAYE est la fin de cet essai, sans clôture ni libération logique de la place.
"""
import argparse
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from queue import Empty, SimpleQueue
import signal
import sys
from tempfile import mkdtemp
from unittest.mock import patch
from uuid import uuid4

sys.path[:0] = [str(Path(__file__).resolve().parents[1]),
                str(Path(__file__).resolve().parents[2])]

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication, QLabel, QPushButton, QVBoxLayout, QWidget

from exemples.retrait_paiement_sans_moteurs import RetraitPaiementSansMoteurs
from interface.ecran_tactile import EcranTactile
from interface.src.hardware.services import Services
from modules.lecteur_nfc_rfid import LecteurRFID, lire_arguments, numero_badge
from stockage.comptes_csv import DOSSIER_ACTIF


def nouveau_dossier(chemin=None):
    if chemin is None:
        parent = Path.home() / "esa-essais"
        parent.mkdir(parents=True, exist_ok=True)
        return Path(mkdtemp(prefix=f"paiement-{datetime.now():%Y%m%d-%H%M%S}-", dir=parent))
    dossier = Path(chemin).expanduser().resolve()
    actif = DOSSIER_ACTIF.resolve()
    if dossier == actif or actif in dossier.parents:
        raise ValueError("Les données actives du projet sont interdites pour ce banc")
    dossier.mkdir(parents=True, exist_ok=False)
    return dossier


class BancEcran:
    """Assemblage de test isolé. Les substitutions n'existent que dans ce processus."""
    def __init__(self, dossier, *, rfid_reel=False, options_lecteur=None, afficher=print,
                 dossier_donnees=None):
        self.dossier, self.rfid_reel = Path(dossier), rfid_reel
        # Adaptation et intégration : Sedrick Noiseux. Le banc garde ses données
        # neuves ; la borne peut fournir un stockage durable distinct des traces.
        self.dossier_donnees = Path(dossier_donnees) if dossier_donnees is not None else self.dossier
        self.afficher = afficher
        self.file, self.evenements, self.erreurs = SimpleQueue(), [], []
        self.numero, self.retrait, self.t04 = None, None, None
        self.prets = []
        self.patches = ExitStack()
        self._ferme = False
        self.panneau = None
        self.dossier.mkdir(parents=True, exist_ok=True)
        if any(self.dossier.iterdir()):
            raise ValueError("Un dossier vide propre au banc est requis")
        if (self.dossier.resolve() == DOSSIER_ACTIF.resolve()
                or DOSSIER_ACTIF.resolve() in self.dossier.resolve().parents):
            raise ValueError("Données actives interdites")

        # Toute tentative d'ouvrir un CAN physique est refusée avant l'ouverture.
        import can
        bus_original = can.Bus
        def bus_virtuel(*args, **kwargs):
            if args or kwargs.get("interface") != "virtual":
                raise RuntimeError("Banc sans moteurs : seul le CAN virtuel est permis")
            return bus_original(**kwargs)
        self.patches.enter_context(patch("can.Bus", bus_virtuel))
        self.patches.enter_context(patch("application.integration_t13.creer_module_t13", lambda _: None))
        self.patches.enter_context(patch("application.integration_t12.creer_module_t12", self._creer_retrait))
        self.patches.enter_context(patch("interface.src.hardware.services.CANAL_SIMULATION",
                                         "esa-paiement-" + uuid4().hex))
        # Empêche aussi la construction d'une barrière physique par le chemin T03.
        from modules.barriere import CommandeBarriere
        def barriere_simulee(*args, **kwargs):
            if args or kwargs.get("simulation") is not True:
                raise RuntimeError("Banc sans moteurs : barrière simulée obligatoire")
            return CommandeBarriere(**kwargs)
        self.patches.enter_context(patch("modules.entree.CommandeBarriere", barriere_simulee))
        options = dict(options_lecteur or {})
        fabrique = (lambda: LecteurRFID(**options)) if rfid_reel else None
        try:
            # Services normal : vrais numéros T04, pas ServicesSimules et ses numéros fictifs.
            self.services = Services(simulation=True, dossier_donnees=self.dossier_donnees,
                                     options_lecteur=options, fabrique_lecteur=fabrique)
            self.ecran = EcranTactile(self.services)
            self.pont = self.services.pont_t02
            self.pont.pret.connect(self.prets.append)
            self.pont.erreur.connect(self._erreur)
            self.pont.resultat_paiement.connect(self._resultat)
            self.pont.retrait_modifie.connect(self._vue)
            self.ecran.evenements.billet_confirme.connect(self._franchissement_simule)
            self.echap = QShortcut(QKeySequence("Escape"), self.ecran, activated=self.ecran.close)
            self.timer = QTimer(self.ecran)
            self.timer.timeout.connect(self._lire_evenements)
            self.timer.start(100)
        except BaseException:
            self.patches.close()
            raise

    def _creer_retrait(self, t04, *, dossier, stationnement, **_):
        # Appelé dans le vrai travailleur Qt, propriétaire du journal financier T12.
        self.t04 = t04
        self.retrait = RetraitPaiementSansMoteurs(t04, dossier, stationnement=stationnement,
                                                publier=self.file.put,
                                                mode_rfid="REEL" if self.rfid_reel else "SIMULE")
        return self.retrait

    def _erreur(self, incident):
        self.erreurs.append(incident)
        self.afficher(f"ERREUR | {incident.action} : {incident.message}")

    def _resultat(self, resultat):
        # Observation du signal Qt ; aucun deuxième consommateur des résultats T02.
        self.afficher(f"T02 | {resultat.statut.value} ; montant {resultat.montant_centimes} centimes ; "
                      f"badge {numero_badge(resultat.id_uart)}")

    def _vue(self, vue):
        if vue.phase == "PAYE_ATTENTE_MECANIQUE":
            self.ecran.ecran_recuperation.afficher_etat(
                "Paiement validé.\nFin de l’essai sans mouvement.")

    def _franchissement_simule(self, numero, place):
        self.afficher(f"SIMULATION | billet T04 {numero:06d}, place {place} ; "
                      "franchissement IR injecté dans 3 s, barrière et T11 virtuels.")
        QTimer.singleShot(3000, self._injecter_franchissement)

    def _injecter_franchissement(self):
        if not self._ferme:
            self.services.entree.simuler_ir(False)

    def _lire_evenements(self):
        while True:
            try:
                evenement = self.file.get_nowait()
            except Empty:
                break
            self.evenements.append(evenement)
            if evenement["type"] == "DEBUT":
                self.numero = evenement["numero"]
                self.afficher(f"\nBILLET DE TEST T04 : {self.numero:06d} — dépôt initial SIMULÉ, place 10.")
                self.afficher("1. Sur l'écran : Récupérer, saisir ce numéro, puis confirmer.")
                self.afficher("2. Le montant est figé 60 s. Lucia = 1,00 $ dans ce banc ; Jason = compte modèle.")
                self.afficher("3. Présenter Lucia : refus sans débit partiel ; retirer la carte.")
                self.afficher("4. Présenter Jason avant l'échéance : paiement intégral, puis FIN sans mouvement.")
                self.afficher("Autres essais : laisser expirer 60 s, ou annuler ; la même transaction reste facturable.")
                self.afficher("Après PAYE, représenter la carte : aucun nouveau débit. Échap / Ctrl+C pour terminer.")
                if self.panneau is not None:
                    self.etiquette.setText(f"BANC SANS MOTEURS — billet {self.numero:06d}\n"
                                           "Lucia : refus attendu ; Jason : paiement intégral.")
            elif evenement["type"] == "RETRAIT":
                self.afficher(f"T12 financier | {evenement['phase']} ; montant={evenement['montant']} ; "
                              f"soldes de test={evenement['soldes']}")
            elif evenement["type"] == "FIN":
                self.afficher(f"FIN | phase avant fermeture={evenement['phase_avant_fermeture']} ; "
                              f"clôtures={evenement['clotures']} ; soldes={evenement['soldes_final']}")

    def demarrer(self, *, afficher_fenetre=True, plein_ecran=True):
        self.afficher("BANC : vrais T01/T02/T03/T04 et préparation financière T12.")
        self.afficher("SIMULÉS : dépôt initial, CAN, STM32, IR, barrière, moteurs T11, radar et imprimante.")
        self.afficher("Aucun can0, MQTT ou servo réel ; aucune clôture ni mécanique de retrait T12.")
        self.afficher("RFID : " + ("RÉEL — toute erreur d'ouverture arrête le lecteur, sans repli simulé."
                                   if self.rfid_reel else "SIMULÉ — boutons du panneau."))
        self.afficher(f"Données de test : {self.dossier}")
        if afficher_fenetre:
            self.ecran.demarrer(plein_ecran=plein_ecran)
            if not self.rfid_reel:
                self._creer_panneau()
        self.services.demarrer()

    def _creer_panneau(self):
        self.panneau = QWidget()
        self.panneau.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.panneau.setWindowTitle("Banc paiement — cartes simulées")
        disposition = QVBoxLayout(self.panneau)
        self.etiquette = QLabel("Démarrage du banc…")
        disposition.addWidget(self.etiquette)
        for nom, carte in (("Lucia : solde insuffisant", "1100823734"),
                           ("Jason : paiement complet", "11008827F9"),
                           ("Carte inconnue", "1100880F2D")):
            bouton = QPushButton(nom)
            bouton.clicked.connect(lambda _, c=carte: self.pont.simuler_badge(c) if self.prets else None)
            disposition.addWidget(bouton)
        quitter = QPushButton("Fermer l'essai")
        quitter.clicked.connect(self.ecran.close)
        disposition.addWidget(quitter)
        self.panneau.show()

    def nettoyer(self):
        if self._ferme:
            return
        if self.pont.en_cours:
            raise RuntimeError("Attendre l'arrêt du travailleur Qt avant le nettoyage")
        self._ferme = True
        self.timer.stop()
        controleur = self.ecran.controleur
        for valeur in vars(controleur).values():
            if isinstance(valeur, QTimer):
                valeur.stop()
        for timer in self.ecran.findChildren(QTimer):
            timer.stop()
        QApplication.instance().removeEventFilter(controleur)
        self._lire_evenements()
        try:
            self.services.arreter()
        finally:
            if self.panneau is not None:
                self.panneau.close()
            self.patches.close()
        self.afficher(f"Compte rendu : {self.dossier / 'compte_rendu.jsonl'}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rfid-reel", action="store_true", help="utiliser le lecteur du Pi, sans repli simulé")
    parser.add_argument("--fenetre", action="store_true", help="fenêtre 1024×600 au lieu du plein écran")
    parser.add_argument("--dossier", type=Path, help="nouveau dossier vide de test ; jamais les données actives")
    args, options = parser.parse_known_args(argv)
    lecteur = vars(lire_arguments(options))
    try:
        dossier = nouveau_dossier(args.dossier)
    except (OSError, ValueError) as erreur:
        parser.error(str(erreur))
    app = QApplication.instance() or QApplication([sys.argv[0]])
    banc = BancEcran(dossier, rfid_reel=args.rfid_reel, options_lecteur=lecteur,
                    afficher=lambda t: print(t, flush=True))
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
