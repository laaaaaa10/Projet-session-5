"""
pages_facturation.py - T04 (RPi) : pages PyQt6 de tarification et de paiement.

  PageTarification : tarif courant (centimes par minute), modification par
                     l'exploitant et calcul d'un montant pour une durée donnée.
  PagePaiement     : montant figé, compte à rebours de la fenêtre de 60 s et
                     état du paiement d'un retrait (instantané SuiviRetrait).

Ces pages sont des QWidget autonomes, à enregistrer dans la fenêtre principale
de T01 : elles ne créent pas de QApplication, ne lisent aucune carte et ne
demandent aucun paiement. Elles affichent ce que T04 fournit et transmettent
les actions de l'usager par des signaux.

Projet ESA - 243-557 - Automne 2026
"""
import math
import time

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QSpinBox,
                             QVBoxLayout, QWidget)

from api.retrait import StatutRetrait
from modeles.comptes import afficher_montant
from modules.facturation import FacturationT04

PERIODE_COMPTE_A_REBOURS_MS = 200

STYLE_TITRE = "font-size: 26px; font-weight: bold;"
STYLE_MONTANT = "font-size: 56px; font-weight: bold;"
STYLE_TEXTE = "font-size: 20px;"
STYLE_BOUTON = "font-size: 22px; padding: 14px;"
STYLE_OK = "font-size: 20px; color: #1D7A3A;"
STYLE_ERREUR = "font-size: 20px; color: #B3261E;"


# =========================================================================== #
# Tarification                                                                #
# =========================================================================== #
class PageTarification(QWidget):
    """Affiche et modifie le tarif de T04 ; calcule le montant d'une durée connue."""

    tarif_modifie = pyqtSignal(int)          # nouveau tarif, centimes par minute

    def __init__(self, t04, parent=None):
        super().__init__(parent)
        self._t04 = t04

        self._titre = QLabel("Tarification")
        self._courant = QLabel("")
        self._regle = QLabel("Facturation par minute commencée, depuis la confirmation du dépôt.")
        self._tarif = QSpinBox()
        self._tarif.setRange(0, 10_000)
        self._tarif.setSuffix(" ¢ / minute")
        self._bouton_appliquer = QPushButton("Appliquer")
        self._duree = QSpinBox()
        self._duree.setRange(0, 7 * 24 * 60)
        self._duree.setSuffix(" min")
        self._exemple = QLabel("")
        self._etat = QLabel("")

        self._titre.setStyleSheet(STYLE_TITRE)
        for widget in (self._courant, self._regle, self._exemple, self._etat):
            widget.setStyleSheet(STYLE_TEXTE)
            widget.setWordWrap(True)
        self._bouton_appliquer.setStyleSheet(STYLE_BOUTON)

        etiquette_tarif = QLabel("Nouveau tarif :")
        etiquette_duree = QLabel("Durée de stationnement :")
        for widget in (etiquette_tarif, etiquette_duree, self._tarif, self._duree):
            widget.setStyleSheet(STYLE_TEXTE)
        for champ in (self._tarif, self._duree):
            champ.setMinimumHeight(48)          # écran tactile
        ligne_tarif = QHBoxLayout()
        ligne_tarif.addWidget(etiquette_tarif)
        ligne_tarif.addWidget(self._tarif, 1)
        ligne_tarif.addWidget(self._bouton_appliquer)
        ligne_duree = QHBoxLayout()
        ligne_duree.addWidget(etiquette_duree)
        ligne_duree.addWidget(self._duree, 1)
        ligne_duree.addWidget(self._exemple)

        disposition = QVBoxLayout(self)
        disposition.addWidget(self._titre)
        disposition.addWidget(self._courant)
        disposition.addWidget(self._regle)
        disposition.addLayout(ligne_tarif)
        disposition.addLayout(ligne_duree)
        disposition.addWidget(self._etat)
        disposition.addStretch()

        self._bouton_appliquer.clicked.connect(self._appliquer)
        self._duree.valueChanged.connect(self._calculer_exemple)
        self.rafraichir()

    def rafraichir(self):
        tarif = self._t04.tarif_centimes_par_minute
        self._courant.setText(f"Tarif actuel : {afficher_montant(tarif)} par minute "
                              f"({afficher_montant(tarif * 60)} par heure)")
        self._tarif.setValue(tarif)
        self._calculer_exemple()

    def _calculer_exemple(self):
        tarif = self._t04.tarif_centimes_par_minute
        montant = FacturationT04.calculer_montant(self._duree.value() * 60, tarif)
        self._exemple.setText(f"= {afficher_montant(montant)}")

    def _appliquer(self):
        try:
            self._t04.definir_tarif(self._tarif.value())
        except ValueError as erreur:
            self._etat.setStyleSheet(STYLE_ERREUR)
            self._etat.setText(str(erreur))
            return
        self._etat.setStyleSheet(STYLE_OK)
        self._etat.setText("Tarif enregistré. Il s'applique aux nouvelles transactions ; "
                           "chaque billet garde le tarif de sa création.")
        self.rafraichir()
        self.tarif_modifie.emit(self._t04.tarif_centimes_par_minute)


# =========================================================================== #
# Paiement d'un retrait                                                        #
# =========================================================================== #
_MESSAGES = {
    StatutRetrait.ATTENTE: ("Présentez votre carte", "Le montant entier est débité d'une seule carte.", STYLE_TEXTE),
    StatutRetrait.PAYE: ("Paiement accepté", "Votre véhicule va être préparé.", STYLE_OK),
    StatutRetrait.EXPIRE: ("Délai de paiement écoulé", "Aucun débit. Le montant sera recalculé "
                           "à la prochaine demande.", STYLE_ERREUR),
    StatutRetrait.ANNULE: ("Paiement annulé", "Aucun débit.", STYLE_TEXTE),
    StatutRetrait.INCERTAIN: ("Vérification requise", "Un préposé doit confirmer le paiement. "
                              "Ne présentez pas d'autre carte.", STYLE_ERREUR),
}


class PagePaiement(QWidget):
    """Montant figé, compte à rebours de 60 s et état, d'après un SuiviRetrait de T04."""

    annulation_demandee = pyqtSignal(str)    # id_retrait

    def __init__(self, horloge=time.monotonic, parent=None):
        """horloge : même horloge monotone que T04 (FacturationT04.horloge)."""
        super().__init__(parent)
        self._horloge = horloge
        self._suivi = None

        self._titre = QLabel("")
        self._montant = QLabel("")
        self._detail = QLabel("")
        self._reste = QLabel("")
        self._bouton_annuler = QPushButton("Annuler")

        self._titre.setStyleSheet(STYLE_TITRE)
        self._montant.setStyleSheet(STYLE_MONTANT)
        self._reste.setStyleSheet(STYLE_TEXTE)
        self._bouton_annuler.setStyleSheet(STYLE_BOUTON)
        for widget in (self._titre, self._montant, self._detail, self._reste):
            widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
            widget.setWordWrap(True)

        disposition = QVBoxLayout(self)
        disposition.addStretch()
        disposition.addWidget(self._titre)
        disposition.addWidget(self._montant)
        disposition.addWidget(self._detail)
        disposition.addWidget(self._reste)
        disposition.addStretch()
        disposition.addWidget(self._bouton_annuler)

        self._minuterie = QTimer(self)
        self._minuterie.setInterval(PERIODE_COMPTE_A_REBOURS_MS)
        self._minuterie.timeout.connect(self._rafraichir_reste)
        self._bouton_annuler.clicked.connect(self._annuler)

    @property
    def suivi(self):
        return self._suivi

    def afficher_suivi(self, suivi):
        """Instantané reçu de T04 (figer_montant, consulter_retrait ou annuler_retrait)."""
        self._suivi = suivi
        titre, detail, style = _MESSAGES[suivi.statut]
        self._titre.setText(titre)
        self._detail.setText(suivi.message or detail)
        self._detail.setStyleSheet(style)
        self._montant.setText(afficher_montant(suivi.fenetre.montant_centimes))
        en_attente = suivi.statut == StatutRetrait.ATTENTE
        self._bouton_annuler.setVisible(en_attente)
        if en_attente:
            self._minuterie.start()
        else:
            self._minuterie.stop()
        self._rafraichir_reste()

    def secondes_restantes(self) -> int:
        if self._suivi is None or self._suivi.statut != StatutRetrait.ATTENTE:
            return 0
        reste = self._suivi.fenetre.expire_a - self._horloge()
        return math.ceil(max(0.0, reste))        # 59,2 s affichées « 60 s », 0 à l'échéance

    def _rafraichir_reste(self):
        if self._suivi is None or self._suivi.statut != StatutRetrait.ATTENTE:
            self._reste.setText("")
            return
        self._reste.setText(f"Temps restant : {self.secondes_restantes()} s")

    def _annuler(self):
        if self._suivi is not None and self._suivi.statut == StatutRetrait.ATTENTE:
            self.annulation_demandee.emit(self._suivi.fenetre.id_retrait)
