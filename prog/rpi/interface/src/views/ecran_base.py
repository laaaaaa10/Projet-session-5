"""
ecran_base.py

T01 - Mise en page commune aux écrans de T01 : un emblème, un titre et un
texte centrés, puis une barre d'actions en bas (annuler à gauche, action
principale à droite, comme les pages des autres tâches).

 Created on: 25 nov. 2026
      Author: Javier Bolduc
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from interface.src.views.composants import Embleme
from interface.src.views.styles import MARGE_BAS


class EcranBase(QWidget):

    def __init__(self, embleme=True):
        super().__init__()
        self.setObjectName("page")
        self.embleme = Embleme() if embleme else None
        self.titre = QLabel()
        self.titre.setObjectName("titre")
        self.texte = QLabel()
        self.texte.setObjectName("sousTitre")
        for etiquette in (self.titre, self.texte):
            etiquette.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.texte.setWordWrap(True)                # titre sur une ligne : hauteur minimale juste

        self.centre = QVBoxLayout()
        self.centre.setSpacing(0)
        if self.embleme is not None:
            self.centre.addWidget(self.embleme, 0, Qt.AlignmentFlag.AlignHCenter)
            self.centre.addSpacing(22)
        self.centre.addWidget(self.titre)
        self.centre.addSpacing(8)
        self.centre.addWidget(self.texte)

        self.barre = QHBoxLayout()
        self.barre.setSpacing(16)

        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(32, 16, 32, MARGE_BAS)
        disposition.setSpacing(0)
        disposition.addStretch(1)
        disposition.addLayout(self.centre)
        disposition.addStretch(1)
        disposition.addLayout(self.barre)

    def ajouter_contenu(self, widget, alignement=Qt.AlignmentFlag.AlignHCenter, espace=28):
        """Ajoute un widget sous le texte."""
        self.centre.addSpacing(espace)
        self.centre.addWidget(widget, 0, alignement)

    def ajouter_bouton(self, texte, role=""):
        """role : "primaire" (vert, à droite), "annuler" (contour, à gauche) ou "" (gris)."""
        bouton = QPushButton(texte)
        bouton.setProperty("role", role)
        bouton.setMinimumWidth(300)
        self.barre.addWidget(bouton)
        return bouton
