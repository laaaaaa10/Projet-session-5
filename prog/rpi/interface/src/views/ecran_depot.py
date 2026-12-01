"""
ecran_depot.py

 Created on: 25 nov. 2026
      Author: Javier Bolduc
"""

from PyQt6.QtWidgets import QHBoxLayout, QWidget

from interface.src.views.composants import CarteInfo
from interface.src.views.ecran_base import EcranBase
from modules.stationnement import libelle_place


class EcranDepot(EcranBase):
    """Après le billet : entrée du véhicule (barrière ouverte), puis rangement (T11)."""

    def __init__(self):
        super().__init__()
        self.info_place = CarteInfo("Place")
        self.info_billet = CarteInfo("Billet")
        infos = QWidget()
        disposition = QHBoxLayout(infos)
        disposition.setContentsMargins(0, 0, 0, 0)
        disposition.setSpacing(16)
        disposition.addWidget(self.info_place)
        disposition.addWidget(self.info_billet)
        self.ajouter_contenu(infos)

    def afficher(self, place=None, transaction_id=None):
        """Billet confirmé : la barrière s'ouvre, l'usager avance."""
        self.embleme.afficher("avancer", "action")
        self.titre.setText("Avancez votre véhicule")
        self.texte.setText("La barrière est ouverte. Avancez lentement jusqu’à la plateforme.")
        self.info_place.valeur.setText(libelle_place(place) if place else "—")
        self.info_billet.valeur.setText(f"{transaction_id:06d}" if transaction_id is not None else "—")

    def afficher_etat(self, message):
        """Rangement en cours (T11)."""
        self.embleme.attendre()
        self.titre.setText("Rangement en cours")
        self.texte.setText(message)

    def afficher_erreur(self, titre, texte):
        self.embleme.afficher("alerte", "echec")
        self.titre.setText(titre)
        self.texte.setText(texte)
