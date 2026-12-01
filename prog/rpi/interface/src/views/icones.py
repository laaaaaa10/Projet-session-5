"""
icones.py

T01 - Pictogrammes au trait, dessinés en code sur une grille de 24 x 24
(aucun fichier image ni module QtSvg à installer sur le Pi).

  voiture, depot, retrait, avancer, carte, succes, echec, info, alerte

 Created on: 1 déc. 2026
      Author: Javier Bolduc
"""

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

from interface.src.views.styles import COULEURS


def _voiture(dx=0.0, dy=0.0):
    """Voiture de profil, vers la droite (x 2,5 à 21,5 ; y 7 à 18,1 avant décalage)."""
    def p(x, y):
        return QPointF(x + dx, y + dy)
    chemin = QPainterPath(p(4.4, 16))
    chemin.lineTo(p(2.5, 16))
    chemin.lineTo(p(2.5, 12.4))
    chemin.quadTo(p(2.5, 11), p(3.9, 10.8))
    chemin.lineTo(p(6.3, 10.5))
    chemin.lineTo(p(8.6, 7.4))
    chemin.quadTo(p(9, 7), p(9.6, 7))
    chemin.lineTo(p(14.2, 7))
    chemin.quadTo(p(14.8, 7), p(15.2, 7.4))
    chemin.lineTo(p(17.8, 10.4))
    chemin.lineTo(p(20.2, 10.9))
    chemin.quadTo(p(21.5, 11.2), p(21.5, 12.6))
    chemin.lineTo(p(21.5, 16))
    chemin.lineTo(p(19.6, 16))
    chemin.moveTo(p(15.4, 16))
    chemin.lineTo(p(8.6, 16))
    chemin.moveTo(p(6.3, 10.5))
    chemin.lineTo(p(17.8, 10.5))
    chemin.moveTo(p(11.9, 7))
    chemin.lineTo(p(11.9, 10.5))
    chemin.addEllipse(p(6.5, 16), 2.1, 2.1)
    chemin.addEllipse(p(17.5, 16), 2.1, 2.1)
    return chemin


def _ligne(*points):
    chemin = QPainterPath(QPointF(*points[0]))
    for point in points[1:]:
        chemin.lineTo(QPointF(*point))
    return chemin


def _point(x, y, rayon):
    chemin = QPainterPath()
    chemin.addEllipse(QPointF(x, y), rayon, rayon)
    return chemin


def _traits(nom):
    """Chemins au trait et chemins pleins (points) de l'icône."""
    if nom == "voiture":
        return [_voiture(0, 0.5)], []
    if nom == "depot":
        return [_voiture(0, 3), _ligne((12, 1.2), (12, 7.4)), _ligne((9.2, 4.6), (12, 7.4), (14.8, 4.6))], []
    if nom == "retrait":
        return [_voiture(0, 3), _ligne((12, 7.4), (12, 1.2)), _ligne((9.2, 4), (12, 1.2), (14.8, 4))], []
    if nom == "avancer":
        return [_voiture(0, -2.5), _ligne((4.5, 20.5), (19, 20.5)), _ligne((16.4, 17.9), (19, 20.5), (16.4, 23.1))], []
    if nom == "carte":
        carte = QPainterPath()
        carte.addRoundedRect(QRectF(2, 8, 12, 8.5), 1.6, 1.6)
        ondes = QPainterPath()
        for rayon in (3.2, 6.4):
            boite = QRectF(15 - rayon, 12.25 - rayon, 2 * rayon, 2 * rayon)
            ondes.arcMoveTo(boite, 50)
            ondes.arcTo(boite, 50, -100)
        return [carte, _ligne((2, 11), (14, 11)), _ligne((4.5, 14), (7.5, 14)), ondes], []
    if nom == "succes":
        return [_ligne((5, 12.5), (10, 17.5), (19, 7))], []
    if nom == "echec":
        return [_ligne((7, 7), (17, 17)), _ligne((17, 7), (7, 17))], []
    if nom == "info":
        return [_ligne((12, 5.5), (12, 13.5))], [_point(12, 18, 1.4)]
    if nom == "alerte":
        triangle = _ligne((12, 3.5), (21.5, 20), (2.5, 20))
        triangle.closeSubpath()
        return [triangle, _ligne((12, 9.5), (12, 14))], [_point(12, 17.2, 1.1)]
    raise ValueError(f"icône inconnue : {nom}")


def dessiner(peintre, nom, rect, couleur, epaisseur=2.0):
    """Dessine l'icône dans rect (carré), trait en unités de la grille de 24."""
    traits, pleins = _traits(nom)
    peintre.save()
    peintre.translate(rect.topLeft())
    peintre.scale(rect.width() / 24, rect.height() / 24)
    peintre.setPen(QPen(QColor(couleur), epaisseur, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    peintre.setBrush(Qt.BrushStyle.NoBrush)
    for chemin in traits:
        peintre.drawPath(chemin)
    peintre.setPen(Qt.PenStyle.NoPen)
    peintre.setBrush(QColor(couleur))
    for chemin in pleins:
        peintre.drawPath(chemin)
    peintre.restore()


class Icone(QWidget):
    """Icône seule ; prend la couleur désactivée quand le widget l'est."""

    def __init__(self, nom, taille=48, couleur="#FFFFFF", epaisseur=2.0):
        super().__init__()
        self._nom = nom
        self._couleur = couleur
        self._epaisseur = epaisseur
        self.setFixedSize(taille, taille)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, evenement):
        peintre = QPainter(self)
        peintre.setRenderHint(QPainter.RenderHint.Antialiasing)
        couleur = self._couleur if self.isEnabled() else COULEURS["disabled_text"]
        dessiner(peintre, self._nom, QRectF(self.rect()), couleur, self._epaisseur)
