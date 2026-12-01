"""
simulation.py

T01 - TEMPORAIRE : simule ce qui est branché sur les STM32 (pas encore de
CAN) pour tester l'écran : bus CAN virtuel, STM32 de la borne (imprimante,
photorésistance), ascenseur (T11, T12), IR des places et d'entrée (T06),
ainsi que T04 (transactions et paiement), pas encore écrit.
Le lecteur RFID réel est utilisé s'il s'ouvre ; les boutons présentent aussi
des cartes (lecteur simulé de T02). Barrière réelle si le HAT Pi-CAN-PWM est
là, sinon simulée (mode d'Edwin).
Les boutons sont dans une fenêtre à part pour les développeurs : l'écran des
usagers reste celui de la version finale.
Activée par SIMULATION = True dans config.py.

À retirer quand le CAN sera branché : supprimer ce fichier et les lignes
« # SIMULATION » de config.py et de ecran_tactile.py.

 Created on: 1 déc. 2026
      Author: Javier Bolduc
"""

import logging
import math
import sys
import threading
import time

from PyQt6.QtCore import QObject, QPoint, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QGridLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from communications.can_bus import ServiceCAN
from exemples.lecteur_simule import LecteurSimule
from interface.src.hardware.evenements import ETAT_EN_COURS, ETAT_TERMINE
from interface.src.hardware.services import Services
from interface.src.views.styles import COULEURS, STYLE_APP
from modeles.comptes import DemandePaiement, StatutOperation
from modules.barriere import CommandeBarriere
from modules.lecteur_nfc_rfid import LecteurRFID
from modules.luminosite import ID_LUMINOSITE_ETAT
from modules.reservation import TARIF_CENTIMES_PAR_MINUTE
from modules.stationnement import NB_PLACES, EtatPlace, Presence

JOURNAL = logging.getLogger(__name__)

CANAL = "esa"
CARTE_INCONNUE = "1100880F2D"            # README_COMPTES.md (T02)
ETAPES_T12 = ("Le bras va chercher votre véhicule…", "Descente vers la sortie…")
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


class SimulateurPhotoresistance:
    """STM32 de la borne simulé : envoie la mesure de la photorésistance (0x320) chaque seconde."""

    def __init__(self):
        self.mesure = MESURES_LUMIERE[1][1]
        self._bus = None
        self._arret = threading.Event()
        self._fil = None

    def demarrer(self):
        import can
        self._can = can
        self._bus = can.Bus(interface="virtual", channel=CANAL)
        self._fil = threading.Thread(target=self._boucle, daemon=True)
        self._fil.start()

    def changer(self, mesure):
        self.mesure = mesure
        self._envoyer()

    def arreter(self):
        self._arret.set()
        if self._fil is not None:
            self._fil.join()
            self._bus.shutdown()

    def _envoyer(self):
        if self._bus is not None:
            self._bus.send(self._can.Message(arbitration_id=ID_LUMINOSITE_ETAT, is_extended_id=False,
                                             data=self.mesure.to_bytes(2, "little")))

    def _boucle(self):
        while not self._arret.is_set():
            self._envoyer()
            self._arret.wait(1.0)


class ServicesSimules(Services):
    """Bus CAN virtuel, STM32 simulés, T04 et T06 simulés ; comptes réels."""

    def __init__(self, options_lecteur=None):
        self.lecteur = LecteurEssai(options_lecteur or {})
        super().__init__(options_lecteur=options_lecteur, can=ServiceCAN(interface="virtual", channel=CANAL),
                         lecteur_simule=True, fabrique_lecteur=lambda: self.lecteur)
        self.transactions = {}           # numéro -> (place, carte, heure)
        self._prochain_numero = 1
        self.photoresistance = SimulateurPhotoresistance()
        self.barriere_simulee = self.barriere is None
        if self.barriere_simulee:
            self.barriere = CommandeBarriere(simulation=True, verifier_securite=self._conditions_barriere)
        self._simulateurs = []
        for numero in range(1, NB_PLACES + 1):
            self.modele.changer_presence(numero, Presence.ABSENT)

    def demarrer(self):
        super().demarrer()
        if self.erreur_can:
            return
        from exemples.simulateur_ascenseur import SimulateurAscenseur
        from exemples.simulateur_stm32_borne import SimulateurStm32Borne
        self._simulateurs = [SimulateurStm32Borne(channel=CANAL), SimulateurAscenseur(channel=CANAL),
                             self.photoresistance]
        for simulateur in self._simulateurs:
            simulateur.demarrer()

    def arreter(self):
        super().arreter()
        for simulateur in self._simulateurs:
            simulateur.arreter()

    def _creer_transaction(self, numero_place, id_session):
        numero = self._prochain_numero
        self._prochain_numero += 1
        self.transactions[numero] = (numero_place, self.cartes.get(id_session), time.monotonic())
        return numero


class Simulation(QObject):
    """IR d'entrée T06, retrait T04 et récupération T12, sans intervention."""

    def __init__(self, ecran):
        super().__init__(ecran)
        self.ecran = ecran
        self.services = ecran.services
        self.evenements = ecran.evenements
        self._paiements = 0
        self._etapes = []
        self._place_t12 = None
        self._minuterie_t12 = QTimer(self)
        self._minuterie_t12.setInterval(1500)
        self._minuterie_t12.timeout.connect(self._etape_t12)

        ecran.ecran_accueil.bouton_depot.clicked.connect(lambda: self.evenements.vehicule_entree(True))
        self.evenements.billet_confirme.connect(self._vehicule_sur_rampe)
        self.evenements.retrait_demande.connect(self._retrait_t04)
        self.services.pont_t02.resultat_paiement.connect(self._recuperation_t12)

    def _vehicule_sur_rampe(self, transaction_id, place):
        # véhicule devant la barrière à « Déposer », sur la rampe 3 s après l'ouverture
        QTimer.singleShot(3000, lambda: self.evenements.vehicule_entree(False))

    def _retrait_t04(self, numero):
        transaction = self.services.transactions.get(numero)
        if transaction is None:
            self.evenements.resultat_retrait(False)
            return
        minutes = max(1, math.ceil((time.monotonic() - transaction[2]) / 60))
        self._paiements += 1
        self.evenements.resultat_retrait(True)
        self.services.pont_t02.demander_paiement(
            DemandePaiement(f"sim-{numero}-{self._paiements}", minutes * TARIF_CENTIMES_PAR_MINUTE))

    def _recuperation_t12(self, resultat):
        if not resultat.id_transaction.startswith("sim-") or resultat.statut != StatutOperation.PAIE:
            return
        transaction = self.services.transactions.pop(int(resultat.id_transaction.split("-")[1]), None)
        if transaction is None:
            return
        self._place_t12 = transaction[0]
        self._etapes = list(ETAPES_T12)
        self._minuterie_t12.start()

    def _etape_t12(self):
        if self._etapes:
            self.evenements.etat_operation(ETAT_EN_COURS, self._etapes.pop(0))
            return
        self._minuterie_t12.stop()
        self.services.modele.changer_etat(self._place_t12, EtatPlace.LIBRE)
        self.services.modele.changer_presence(self._place_t12, Presence.ABSENT)
        self.evenements.etat_operation(ETAT_TERMINE)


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
            bouton.clicked.connect(lambda _, m=mesure: self.services.photoresistance.changer(m))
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
