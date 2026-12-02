"""
ecran_tactile.py

Interface - Écran tactile (Magedok T007-2, 7 po, relié au Raspberry Pi 5
par HDMI pour la vidéo et USB pour le tactile).

T01 : fenêtre principale de la borne. Elle contient les écrans de T01 et
les pages des autres tâches (T03, T05), gère la navigation entre eux et
crée une seule fois les objets partagés (bus CAN, pont T02, modules).

Lancement (depuis la racine du dépôt) :
    python3 -B prog/rpi/interface/ecran_tactile.py   (sudo -E avec le vrai lecteur RFID)
Options du lecteur RFID : --port --gpio --chip --delai-ms (comme main.py).

Branchement des autres tâches : voir src/hardware/evenements.py (crochets
et signaux) et src/hardware/raccordements.py (T04, T06, T13).
Les usagers ne voient aucune erreur technique : la borne affiche
« Hors service » et la raison est écrite dans le terminal. Quitter : Alt+F4.

 Created on: 25 nov. 2026
      Author: Javier Bolduc
"""

import logging
import sys
from pathlib import Path

if __package__ in (None, ""):          # lancement direct : racine prog/rpi
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PyQt6.QtCore import Qt                                                   # noqa: E402
from PyQt6.QtWidgets import (QApplication, QMainWindow, QPushButton,         # noqa: E402
                             QStackedWidget, QVBoxLayout, QWidget)

from interface.qt.pages_billet import PageBillet, PageSaisieBillet           # noqa: E402
from interface.qt.pages_reservation import (PageCarte, PageConfirmationDepot,  # noqa: E402
                                             PageReservation)
from interface.src.config import HAUTEUR_ECRAN, LARGEUR_ECRAN, PLEIN_ECRAN   # noqa: E402
from interface.src.config import SIMULATION  # noqa: E402                    # SIMULATION
from interface.src.controllers.controleur_interface import ControleurInterface  # noqa: E402
from interface.src.hardware.evenements import EvenementsBorne                # noqa: E402
from interface.src.hardware.services import Services                         # noqa: E402
from interface.src.views.cadre_page import CadrePage                         # noqa: E402
from interface.src.views.composants import EnTete, Progression               # noqa: E402
from interface.src.views.ecran_accueil import EcranAccueil                   # noqa: E402
from interface.src.views.ecran_depot import EcranDepot                       # noqa: E402
from interface.src.views.ecran_message import EcranMessage                   # noqa: E402
from interface.src.views.ecran_recuperation import EcranRecuperation         # noqa: E402
from interface.src.views.ecran_veille import EcranVeille                     # noqa: E402
from interface.src.views.styles import STYLE_APP, charger_polices, palette_sombre  # noqa: E402
from interface.src.views.voile_luminosite import VoileLuminosite             # noqa: E402
from modules.lecteur_nfc_rfid import lire_arguments                          # noqa: E402

JOURNAL = logging.getLogger(__name__)

ETAPES_DEPOT = ("Carte", "Place", "Confirmation", "Billet", "Rangement")
ETAPES_RETRAIT = ("Billet", "Paiement", "Récupération")
# écran -> (étapes affichées sous l'en-tête, étape en cours)
PARCOURS = {
    "carte": (ETAPES_DEPOT, 0), "reservation": (ETAPES_DEPOT, 1), "confirmation": (ETAPES_DEPOT, 2),
    "billet": (ETAPES_DEPOT, 3), "depot": (ETAPES_DEPOT, 4),
    "saisie_billet": (ETAPES_RETRAIT, 0), "recuperation": (ETAPES_RETRAIT, 1),
}
# Rôle visuel des boutons des pages des autres tâches (repérés par leur texte)
ROLES_BOUTONS = {"Annuler": "annuler", "Choisir une place": "primaire", "Confirmer le dépôt": "primaire",
                 "J'ai reçu mon billet": "primaire", "OK": "primaire"}


class EcranTactile(QMainWindow):
    """Fenêtre principale : contient les écrans et gère la navigation entre eux."""

    def __init__(self, services):
        super().__init__()
        self.services = services
        self.setWindowTitle("Borne ESA")
        charger_polices()
        QApplication.setStyle("Fusion")
        QApplication.setPalette(palette_sombre())
        self.setStyleSheet(STYLE_APP)
        self._fermeture_demandee = False

        # Écrans de T01
        self.ecran_accueil = EcranAccueil()
        self.ecran_depot = EcranDepot()
        self.ecran_recuperation = EcranRecuperation()
        self.ecran_message = EcranMessage()
        self.ecran_veille = EcranVeille()

        # Pages des autres tâches
        self.page_carte = PageCarte()                                      # T03
        self.page_reservation = PageReservation(services.reservation)      # T03
        self.page_confirmation = PageConfirmationDepot(services.reservation)  # T03
        self.page_billet = PageBillet(services.billets)                    # T05
        self.page_saisie_billet = PageSaisieBillet()                       # T05

        # Pages placées dans la mise en page de T01 ; « Annuler » ajouté à celles qui n'en ont pas
        self.cadre_reservation = CadrePage(self.page_reservation, annuler=True, centrer=True)
        self.cadre_saisie_billet = CadrePage(self.page_saisie_billet, annuler=True, centrer=True, largeur=620)
        for page in (self.page_carte, self.page_reservation, self.page_confirmation,
                     self.page_billet, self.page_saisie_billet):
            for bouton in page.findChildren(QPushButton):
                bouton.setProperty("role", ROLES_BOUTONS.get(bouton.text(), ""))

        self.ecrans = {
            "accueil": self.ecran_accueil,
            "carte": CadrePage(self.page_carte),
            "reservation": self.cadre_reservation,
            "confirmation": CadrePage(self.page_confirmation),
            "billet": CadrePage(self.page_billet),
            "depot": self.ecran_depot,
            "saisie_billet": self.cadre_saisie_billet,
            "recuperation": self.ecran_recuperation,
            "message": self.ecran_message,
            "veille": self.ecran_veille,
        }
        # Écran des usagers : aucune information technique (voir le terminal)
        self.pile = QStackedWidget()
        for ecran in self.ecrans.values():
            self.pile.addWidget(ecran)
        self.entete = EnTete()
        self.progression = Progression()
        centre = QWidget()
        centre.setObjectName("app")
        disposition = QVBoxLayout(centre)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.setSpacing(0)
        disposition.addWidget(self.entete)
        disposition.addWidget(self.progression)
        disposition.addWidget(self.pile, 1)
        self.setCentralWidget(centre)
        self.voile = VoileLuminosite(self)       # T01 : luminosité logicielle (par-dessus tout)

        self.evenements = EvenementsBorne()
        self.controleur = ControleurInterface(self, services, self.evenements)

    def resizeEvent(self, evenement):
        """Le voile de luminosité couvre toujours toute la fenêtre."""
        super().resizeEvent(evenement)
        self.voile.setGeometry(self.rect())
        self.voile.raise_()

    def afficher_ecran(self, nom):
        """Affiche l'écran demandé (une clé de self.ecrans) et son étape."""
        if self.ecrans[nom] is self.pile.currentWidget():
            return                                   # même écran : l'étape avancée reste
        self.pile.setCurrentWidget(self.ecrans[nom])
        self.entete.setVisible(nom != "veille")      # veille : page entièrement noire
        self.progression.afficher(*PARCOURS.get(nom, ((), 0)))

    def avancer_etape(self):
        """Étape suivante sans changer d'écran (ex. paiement accepté)."""
        self.progression.avancer()

    def ecran_courant(self):
        """Nom de l'écran affiché."""
        return next(nom for nom, ecran in self.ecrans.items() if ecran is self.pile.currentWidget())

    def demarrer(self, plein_ecran=PLEIN_ECRAN):
        """Ouvre la fenêtre sur le T007-2 (écran en 1024 x 600, sinon l'écran principal)."""
        if self.services.erreur_can:
            JOURNAL.error("Bus CAN indisponible : %s", self.services.erreur_can)
        if self.services.entree.barriere is None:
            JOURNAL.error("Barrière indisponible (T03)")
        ecran = next((e for e in QApplication.screens()
                      if (e.size().width(), e.size().height()) == (LARGEUR_ECRAN, HAUTEUR_ECRAN)),
                     QApplication.primaryScreen())
        self.winId()
        self.windowHandle().setScreen(ecran)
        self.move(ecran.geometry().topLeft())
        if plein_ecran:
            self.setFixedSize(ecran.size())          # jamais plus haute que l'écran (boutons du bas visibles)
            QApplication.setOverrideCursor(Qt.CursorShape.BlankCursor)
            self.showFullScreen()
        else:
            self.setFixedSize(LARGEUR_ECRAN, HAUTEUR_ECRAN)
            self.show()

    def arreter(self):
        """Ferme la fenêtre."""
        self.close()

    def closeEvent(self, evenement):
        """T02 : la fenêtre attend la fermeture du lecteur (signal arrete) avant de fermer."""
        pont = self.services.pont_t02
        if pont.en_cours:
            evenement.ignore()
            if not self._fermeture_demandee:
                self._fermeture_demandee = True
                pont.arrete.connect(self.close)
                pont.arreter()
            return
        super().closeEvent(evenement)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    args = lire_arguments(argv, description=__doc__)
    options_lecteur = {"port": args.port, "gpio": args.gpio, "chip": args.chip, "delai_ms": args.delai_ms}
    if SIMULATION:                                                  # SIMULATION
        from interface.src.hardware.simulation import lancer        # SIMULATION
        return lancer(EcranTactile, options_lecteur)                # SIMULATION

    app = QApplication.instance() or QApplication(sys.argv)
    services = Services(options_lecteur=options_lecteur)
    ecran = EcranTactile(services)
    services.demarrer()
    ecran.demarrer()
    code = app.exec()
    services.arreter()
    return code


if __name__ == "__main__":
    sys.exit(main())
