"""
ecran_message.py

 Created on: 25 nov. 2026
      Author: Javier Bolduc
"""

import math

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QLabel

from interface.src.views.ecran_base import EcranBase

# statut -> (icône, ton de l'emblème)
STATUTS = {"pass": ("succes", "succes"), "fail": ("echec", "echec"), "info": ("info", "info")}


class EcranMessage(EcranBase):
    """Fin d'opération : résultat, puis retour automatique à l'accueil."""

    def __init__(self):
        super().__init__()
        self.compteur = QLabel()
        self.compteur.setObjectName("compteur")
        self.barre.addWidget(self.compteur)
        self.barre.addStretch(1)
        self.bouton_ok = self.ajouter_bouton("Terminer", "primaire")
        self._restant = 0
        self._minuterie = QTimer(self)
        self._minuterie.setInterval(1000)
        self._minuterie.timeout.connect(self._decompter)

    def afficher(self, titre, texte, statut="info", delai_s=0):
        """statut : "pass" (vert), "fail" (rouge) ou "info" (jaune)."""
        self.embleme.afficher(*STATUTS[statut])
        self.titre.setText(titre)
        self.texte.setText(texte)
        self._restant = math.ceil(delai_s)
        self._afficher_compteur()
        self._minuterie.start()

    def hideEvent(self, evenement):
        self._minuterie.stop()
        super().hideEvent(evenement)

    def _decompter(self):
        self._restant = max(0, self._restant - 1)
        self._afficher_compteur()

    def _afficher_compteur(self):
        self.compteur.setText(f"Retour à l’accueil dans {self._restant} s" if self._restant else "")
