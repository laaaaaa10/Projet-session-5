"""
voile_luminosite.py

T01 - Luminosité « logicielle » de l'écran : voile noir semi-transparent posé
par-dessus toutes les pages. 100 % = voile invisible ; 20 % = écran très assombri.

Utilisé quand le rétroéclairage du Magedok (HDMI) ne peut pas être commandé
sous Linux (interface T01 v1.1, §6 et §10.3). Le voile laisse passer les
touchers vers les pages (transparent pour la souris et le tactile).

Projet ESA - 243-557 - Automne 2026
"""

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QWidget


class VoileLuminosite(QWidget):

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.pourcentage = 100
        self.hide()                                  # 100 % : rien à dessiner

    def definir(self, pourcentage):
        """Luminosité perçue 0-100 % (les valeurs hors plage sont bornées)."""
        pourcentage = max(0, min(100, int(pourcentage)))
        if pourcentage == self.pourcentage:
            return
        self.pourcentage = pourcentage
        self.setVisible(pourcentage < 100)
        self.raise_()
        self.update()

    def paintEvent(self, evenement):
        opacite = round((100 - self.pourcentage) / 100 * 255)
        peintre = QPainter(self)
        peintre.fillRect(self.rect(), QColor(0, 0, 0, opacite))
