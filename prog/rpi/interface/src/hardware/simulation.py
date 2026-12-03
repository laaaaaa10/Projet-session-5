"""
simulation.py

T01 - TEMPORAIRE : simule ce qui est branché sur les STM32 (pas encore de
CAN) pour tester l'écran : Services(simulation=True) (bus CAN virtuel, STM32
de la borne, ascenseur T11, radar, IR d'entrée et des places), plus les
numéros de transaction de T04, pas encore écrit. Le retrait passe par T12,
qui refuse tant que T04 n'est pas raccordé.
Le lecteur RFID réel est utilisé s'il s'ouvre ; les boutons présentent aussi
des cartes (lecteur simulé de T02). Barrière réelle si le HAT Pi-CAN-PWM est
là, sinon simulée (mode d'Edwin). Touches d'Edwin : F2 radar, F3 / F4
lumière, F5 véhicule devant la barrière.
Les boutons sont dans une fenêtre à part pour les développeurs : l'écran des
usagers reste celui de la version finale.
Activée par SIMULATION = True dans config.py.

À retirer quand le CAN sera branché : supprimer ce fichier et les lignes
« # SIMULATION » de config.py et de ecran_tactile.py.

 Created on: 1 déc. 2026
      Author: Javier Bolduc
"""

import logging
import sys

from PyQt6.QtCore import QObject, QPoint, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QGridLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from exemples.lecteur_simule import LecteurSimule
from modules.entree import EtapeEntree
from interface.src.hardware.services import Services
from interface.src.views.styles import COULEURS, STYLE_APP
from modules.barriere import CommandeBarriere
from modules.lecteur_nfc_rfid import LecteurRFID
from stockage.comptes_csv import DOSSIER_ACTIF

JOURNAL = logging.getLogger(__name__)

CARTE_INCONNUE = "1100880F2D"            # README_COMPTES.md (T02)
MESURES_LUMIERE = (("Sombre", 500), ("Ambiante", 2000), ("Lampe", 3800))   # ADC 12 bits


class LecteurEssai:
    """Lecteur RFID réel s'il s'ouvre, plus les cartes des boutons (LecteurSimule de T02)."""

    def __init__(self, options):
        self.options = options
        self.reel = None
        self.simule = LecteurSimule()

    def ouvrir(self):
        self.simule.ouvrir()
        try:
            self.reel = LecteurRFID(**self.options).ouvrir()
        except Exception as erreur:
            JOURNAL.warning("Lecteur RFID réel absent (%s) : cartes simulées seulement", erreur)
            self.reel = None
        return self

    def simuler(self, id_uart):
        self.simule.simuler(id_uart)

    def lire(self):
        evenements = self.simule.lire()
        if self.reel is not None:
            evenements += self.reel.lire()
        return evenements

    def fermer(self):
        self.simule.fermer()
        if self.reel is not None:
            self.reel.fermer()


class ServicesSimules(Services):
    """Services(simulation=True) avec les comptes réels, le lecteur d'essai,
    la barrière réelle si elle répond et les numéros de transaction de T04."""

    def __init__(self, options_lecteur=None):
        self.lecteur = LecteurEssai(options_lecteur or {})
        super().__init__(simulation=True, options_lecteur=options_lecteur, dossier_donnees=DOSSIER_ACTIF,
                         fabrique_lecteur=lambda: self.lecteur)
        self._prochain_numero = 1
        self.barriere_simulee = True
        try:
            barriere = CommandeBarriere(verifier_securite=self._conditions_barriere)
            barriere.fermer()
            self.entree.barriere = barriere
            self.barriere_simulee = False
        except Exception as erreur:
            JOURNAL.warning("Barrière réelle absente (%s) : barrière simulée", erreur)

    def _creer_transaction(self, numero_place, id_session):
        numero = self._prochain_numero
        self._prochain_numero += 1
        return numero


class Simulation(QObject):
    """IR d'entrée (T03) sans intervention : véhicule devant la barrière à
    « Déposer », sur la rampe 3 s après l'ouverture."""

    def __init__(self, ecran):
        super().__init__(ecran)
        self.services = ecran.services
        ecran.ecran_accueil.bouton_depot.clicked.connect(lambda: self.services.entree.simuler_ir(True))
        ecran.evenements.billet_confirme.connect(self._vehicule_sur_rampe)

    def _vehicule_sur_rampe(self, transaction_id, place, essais=60):
        if self.services.entree.etape == EtapeEntree.BARRIERE_OUVERTE:        # fourche sortie, barrière ouverte
            QTimer.singleShot(3000, lambda: self.services.entree.simuler_ir(False))
        elif essais > 0:
            QTimer.singleShot(250, lambda: self._vehicule_sur_rampe(transaction_id, place, essais - 1))


STYLE_PANNEAU = f"""
QLabel {{ font-size: 16px; }}
QLabel#muted {{ color: {COULEURS['muted']}; }}
QPushButton {{ padding: 8px 14px; font-size: 18px; }}
QPushButton#negative {{ background: transparent; color: {COULEURS['red_text']}; border: 1px solid {COULEURS['red']}; }}
QPushButton#negative:checked {{ background: {COULEURS['red']}; color: #FFFFFF; }}
"""


class PanneauSimulation(QWidget):
    """Fenêtre des développeurs, hors de l'écran des usagers : cartes RFID,
    photorésistance et arrêt d'urgence."""

    def __init__(self, ecran):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)    # Alt+F4 sur la borne quitte tout
        self.setWindowTitle("Simulation - borne ESA")
        self.setObjectName("page")
        self.setStyleSheet(STYLE_APP + STYLE_PANNEAU)
        self.services = ecran.services
        self.evenements = ecran.evenements
        self.pont = ecran.services.pont_t02

        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(16, 12, 16, 16)
        disposition.setSpacing(8)
        self.etat = QLabel("Démarrage du lecteur…")
        self.etat.setObjectName("muted")
        disposition.addWidget(self.etat)

        disposition.addWidget(QLabel("Présenter une carte RFID"))
        self.cartes = QGridLayout()
        disposition.addLayout(self.cartes)

        disposition.addWidget(QLabel("Photorésistance"))
        lumiere = QGridLayout()
        for colonne, (texte, mesure) in enumerate(MESURES_LUMIERE):
            bouton = QPushButton(texte)
            bouton.clicked.connect(lambda _, m=mesure: self._lumiere(m))
            lumiere.addWidget(bouton, 0, colonne)
        disposition.addLayout(lumiere)

        self.arret = QPushButton("Arrêt d'urgence")
        self.arret.setObjectName("negative")
        self.arret.setCheckable(True)
        self.arret.toggled.connect(self._arret_urgence)
        disposition.addSpacing(8)
        disposition.addWidget(self.arret)

        self.pont.pret.connect(self._lecteur_pret)

    def _lecteur_pret(self, comptes):
        if self.cartes.count():
            return
        rfid = "réel + boutons" if self.services.lecteur.reel is not None else "absent, boutons seulement"
        barriere = "simulée" if self.services.barriere_simulee else "réelle"
        self.etat.setText(f"Lecteur RFID : {rfid}\nBarrière : {barriere}")
        cartes = [(compte.nom, compte.id_uart) for compte in comptes] + [("Carte inconnue", CARTE_INCONNUE)]
        for i, (nom, id_uart) in enumerate(cartes):
            bouton = QPushButton(nom)
            bouton.clicked.connect(lambda _, carte=id_uart: self._presenter(carte))
            self.cartes.addWidget(bouton, i // 3, i % 3)

    def _presenter(self, id_uart):
        try:
            self.pont.simuler_badge(id_uart)
        except RuntimeError:
            pass                                    # pont arrêté (fermeture)

    def _lumiere(self, mesure):
        simulateur = self.services.simulateur_borne
        if simulateur is not None:
            simulateur.changer_luminosite(mesure)

    def _arret_urgence(self, actif):
        self.evenements.etat_service(not actif, "arrêt d'urgence (simulé)")


def lancer(classe_ecran, options_lecteur):
    app = QApplication.instance() or QApplication(sys.argv)
    services = ServicesSimules(options_lecteur)
    ecran = classe_ecran(services)
    services.demarrer()
    ecran.simulation = Simulation(ecran)
    ecran.demarrer()
    QApplication.restoreOverrideCursor()           # curseur visible pour les essais
    ecran.panneau = PanneauSimulation(ecran)
    autre = next((e for e in QApplication.screens() if e is not ecran.screen()), None)
    if autre is not None:                          # écran principal (sans effet sous Wayland)
        ecran.panneau.move(autre.availableGeometry().topLeft() + QPoint(40, 40))
    ecran.panneau.show()
    code = app.exec()
    services.arreter()
    return code
