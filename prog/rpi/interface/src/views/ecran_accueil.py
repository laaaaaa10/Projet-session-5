"""
ecran_accueil.py

 Created on: 25 nov. 2026
      Author: Javier Bolduc
"""

from PyQt6.QtWidgets import QHBoxLayout, QLabel, QWidget

from interface.src.views.composants import Tuile
from interface.src.views.ecran_base import EcranBase

QUESTION = "Que souhaitez-vous faire ?"


class EcranAccueil(EcranBase):
    """Écran d'attente : deux grandes tuiles, Déposer et Récupérer."""

    def __init__(self):
        super().__init__(embleme=False)
        self.layout().setContentsMargins(32, 16, 32, 24)      # tuiles centrées, bas à MARGE_BAS
        self.pastille = QLabel()
        self.pastille.setObjectName("pastille")
        self.pastille.setProperty("ton", "echec")
        self.pastille.hide()
        self.ajouter_contenu(self.pastille, espace=12)

        self.bouton_depot = Tuile("depot", "depot", "Déposer un véhicule", "Avec votre carte")
        self.bouton_retrait = Tuile("retrait", "retrait", "Récupérer un véhicule", "Avec votre numéro de billet")
        tuiles = QWidget()
        tuiles.setFixedHeight(316)
        disposition = QHBoxLayout(tuiles)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.setSpacing(24)
        disposition.addWidget(self.bouton_depot)
        disposition.addWidget(self.bouton_retrait)
        self.centre.addSpacing(32)
        self.centre.addWidget(tuiles)

    def afficher(self):
        """Borne en service."""
        self._etat("Bienvenue", QUESTION, actif=True)

    def afficher_presence(self, present):
        """Change le message selon le radar."""
        self.texte.setText("Bonjour ! " + QUESTION if present else "Approchez-vous de la borne pour commencer.")

    def afficher_demarrage(self):
        """Démarrage du lecteur de cartes : les tuiles attendent."""
        self._etat("Bienvenue", "Démarrage de la borne, veuillez patienter…", actif=False)

    def afficher_hors_service(self):
        """Borne indisponible : tuiles désactivées, aucun détail technique."""
        self._etat("Hors service", "", actif=False, alerte="La borne est temporairement hors service.")

    def _etat(self, titre, texte, actif, alerte=""):
        self.titre.setText(titre)
        self.texte.setText(texte)
        self.texte.setVisible(bool(texte))
        self.pastille.setText(alerte)
        self.pastille.setVisible(bool(alerte))
        self.bouton_depot.setEnabled(actif)
        self.bouton_retrait.setEnabled(actif)
