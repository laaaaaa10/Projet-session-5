"""
cadre_page.py

T01 - Place une page d'une autre tâche dans la mise en page de T01 (mêmes
marges que les écrans de T01), sans modifier cette page. Pour les pages qui
n'ont pas de bouton de retour (PageReservation, PageSaisieBillet), ajoute
« Annuler » en bas à gauche, à la même place que dans les autres pages.

 Created on: 26 nov. 2026
      Author: Javier Bolduc
"""

from PyQt6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from interface.src.views.styles import MARGE_BAS


class CadrePage(QWidget):
    """largeur : page centrée dans une colonne de cette largeur, « Annuler » à sa
    gauche (gagne la hauteur d'une rangée de boutons, ex. le pavé de PageSaisieBillet)."""

    def __init__(self, page, annuler=False, centrer=False, largeur=None):
        super().__init__()
        self.setObjectName("page")
        self.page = page
        self.bouton_annuler = None
        page.setParent(self)             # marges d'enfant (celles d'une fenêtre sont plus grandes)

        colonne = QVBoxLayout()
        colonne.setSpacing(0)
        if centrer:                      # page sans ressort : contenu centré, pas étiré
            colonne.addStretch(1)
            colonne.addWidget(page)
            colonne.addStretch(1)
        else:
            colonne.addWidget(page, 1)
        disposition = QVBoxLayout(self)
        disposition.setSpacing(0)
        marges = page.layout().contentsMargins()
        sous_page = annuler and largeur is None
        # boutons de la page (ou « Annuler ») à MARGE_BAS du bas de l'écran
        disposition.setContentsMargins(22, 0, 22, MARGE_BAS if sous_page else MARGE_BAS - marges.bottom())
        if not annuler:
            disposition.addLayout(colonne)
            return

        self.bouton_annuler = QPushButton("Annuler")
        self.bouton_annuler.setProperty("role", "annuler")
        if sous_page:
            self.bouton_annuler.setMinimumWidth(300)
            disposition.addLayout(colonne)
            bas = QHBoxLayout()
            bas.setContentsMargins(marges.left(), 0, marges.right(), 0)
            bas.addWidget(self.bouton_annuler)
            bas.addStretch(1)
            disposition.addLayout(bas)
            return

        page.setMaximumWidth(largeur)
        cote = QVBoxLayout()
        cote.setContentsMargins(marges.left(), 0, 12, marges.bottom())
        cote.addStretch(1)
        cote.addWidget(self.bouton_annuler)
        rangee = QHBoxLayout()
        rangee.setSpacing(0)
        rangee.addLayout(cote, 1)
        rangee.addLayout(colonne, 0)
        rangee.addStretch(1)
        disposition.addLayout(rangee)
