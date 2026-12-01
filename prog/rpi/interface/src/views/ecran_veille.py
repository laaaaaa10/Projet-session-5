"""
ecran_veille.py

T01 - Page noire de veille (interface T01 v1.1, §4.3) : ce n'est pas une
extinction du rétroéclairage, seulement une page noire plein écran.
Un toucher n'importe où réveille la borne (géré par le contrôleur).

Projet ESA - 243-557 - Automne 2026
"""

from PyQt6.QtGui import QColor, QPalette
from PyQt6.QtWidgets import QWidget


class EcranVeille(QWidget):
    """Page entièrement noire, sans bouton (un toucher ne déclenche rien d'autre)."""

    def __init__(self):
        super().__init__()
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor("black"))
        self.setPalette(palette)
        self.setAutoFillBackground(True)