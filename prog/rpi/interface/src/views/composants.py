"""
composants.py

T01 - Éléments communs de l'écran tactile :

  EnTete       bandeau du haut : marque, nom de la borne, heure et date
  Progression  étapes de l'opération en cours (fait, en cours, à venir)
  Embleme      grand pictogramme rond, ou roue d'attente animée
  Tuile        grand bouton de l'accueil (icône, titre, texte)
  CarteInfo    petite carte libellé / valeur (place, billet, montant)

 Created on: 1 déc. 2026
      Author: Javier Bolduc
"""

from PyQt6.QtCore import QDateTime, QLocale, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from interface.src.views.icones import dessiner
from interface.src.views.styles import COULEURS, police

FRANCAIS = QLocale(QLocale.Language.French)

# ton -> (couleur du disque, couleur du pictogramme)
TONS = {
    "action": (COULEURS["btn_blue"], "#FFFFFF"),
    "succes": (COULEURS["green"], COULEURS["green_on"]),
    "echec": (COULEURS["red"], "#FFFFFF"),
    "info": (COULEURS["amber"], "#231A00"),
}


class EnTete(QFrame):

    def __init__(self):
        super().__init__()
        self.setObjectName("entete")
        self.setFixedHeight(64)
        marque = QLabel("P")
        marque.setObjectName("marque")
        marque.setAlignment(Qt.AlignmentFlag.AlignCenter)
        nom = QLabel("Stationnement ESA")
        nom.setObjectName("nomBorne")
        self.heure = QLabel()
        self.heure.setObjectName("heure")
        self.date = QLabel()
        self.date.setObjectName("date")
        for etiquette in (self.heure, self.date):
            etiquette.setAlignment(Qt.AlignmentFlag.AlignRight)

        horloge = QVBoxLayout()
        horloge.setSpacing(0)
        horloge.addStretch(1)
        horloge.addWidget(self.heure)
        horloge.addWidget(self.date)
        horloge.addStretch(1)
        disposition = QHBoxLayout(self)
        disposition.setContentsMargins(24, 0, 24, 0)
        disposition.setSpacing(12)
        disposition.addWidget(marque)
        disposition.addWidget(nom)
        disposition.addStretch(1)
        disposition.addLayout(horloge)

        self._minuterie = QTimer(self)
        self._minuterie.setInterval(1000)
        self._minuterie.timeout.connect(self._actualiser)
        self._minuterie.start()
        self._actualiser()

    def _actualiser(self):
        maintenant = QDateTime.currentDateTime()
        self.heure.setText(maintenant.toString("HH:mm"))
        date = FRANCAIS.toString(maintenant.date(), "dddd d MMMM")
        self.date.setText(date[:1].upper() + date[1:])


class Progression(QWidget):
    """Barre d'étapes sous l'en-tête ; cachée sans opération en cours."""

    MARGE = 32
    ECART = 12

    def __init__(self):
        super().__init__()
        self.setFixedHeight(40)
        self.etapes = ()
        self.courante = 0
        self.hide()

    def afficher(self, etapes, courante=0):
        self.etapes = tuple(etapes)
        self.courante = courante
        self.setVisible(bool(self.etapes))
        self.update()

    def avancer(self):
        if self.courante < len(self.etapes) - 1:
            self.courante += 1
            self.update()

    def paintEvent(self, evenement):
        if not self.etapes:
            return
        peintre = QPainter(self)
        peintre.setRenderHint(QPainter.RenderHint.Antialiasing)
        nombre = len(self.etapes)
        largeur = (self.width() - 2 * self.MARGE - (nombre - 1) * self.ECART) / nombre
        for i, nom in enumerate(self.etapes):
            x = self.MARGE + i * (largeur + self.ECART)
            if i < self.courante:
                barre, texte, nom = COULEURS["green"], COULEURS["muted"], "✓  " + nom
                peintre.setFont(police(16, QFont.Weight.Medium))
            elif i == self.courante:
                barre, texte = COULEURS["cyan"], COULEURS["text"]
                peintre.setFont(police(16, QFont.Weight.DemiBold))
            else:
                barre, texte = COULEURS["border_strong"], COULEURS["disabled_text"]
                peintre.setFont(police(16, QFont.Weight.Medium))
            peintre.setPen(QColor(texte))
            peintre.drawText(QRectF(x, 8, largeur, 22), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, nom)
            peintre.setPen(Qt.PenStyle.NoPen)
            peintre.setBrush(QColor(barre))
            peintre.drawRoundedRect(QRectF(x, 33, largeur, 5), 2.5, 2.5)


class Embleme(QWidget):
    """Disque coloré avec pictogramme (afficher) ou roue d'attente (attendre)."""

    def __init__(self, taille=112):
        super().__init__()
        self.setFixedSize(taille, taille)
        self._icone = None
        self._ton = "action"
        self._angle = 0
        self._minuterie = QTimer(self)
        self._minuterie.setInterval(16)
        self._minuterie.timeout.connect(self._tourner)

    def afficher(self, icone, ton="action"):
        self._icone, self._ton = icone, ton
        self._minuterie.stop()
        self.update()

    def attendre(self):
        self._icone = None
        if self.isVisible():
            self._minuterie.start()
        self.update()

    def showEvent(self, evenement):
        if self._icone is None:
            self._minuterie.start()
        super().showEvent(evenement)

    def hideEvent(self, evenement):
        self._minuterie.stop()
        super().hideEvent(evenement)

    def _tourner(self):
        self._angle = (self._angle + 6) % 360
        self.update()

    def paintEvent(self, evenement):
        peintre = QPainter(self)
        peintre.setRenderHint(QPainter.RenderHint.Antialiasing)
        cote = self.width()
        if self._icone is None:
            epaisseur = cote * 0.07
            zone = QRectF(epaisseur, epaisseur, cote - 2 * epaisseur, cote - 2 * epaisseur).adjusted(8, 8, -8, -8)
            peintre.setPen(QPen(QColor(COULEURS["border"]), epaisseur))
            peintre.drawEllipse(zone)
            peintre.setPen(QPen(QColor(COULEURS["cyan"]), epaisseur, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            peintre.drawArc(zone, -self._angle * 16, 100 * 16)
            return
        disque, trait = TONS[self._ton]
        halo = QColor(disque)
        halo.setAlpha(45)
        peintre.setPen(Qt.PenStyle.NoPen)
        peintre.setBrush(halo)
        peintre.drawEllipse(QRectF(0, 0, cote, cote))
        peintre.setBrush(QColor(disque))
        peintre.drawEllipse(QRectF(10, 10, cote - 20, cote - 20))
        taille = cote * 0.5
        dessiner(peintre, self._icone, QRectF((cote - taille) / 2, (cote - taille) / 2, taille, taille), trait, 1.9)


class _IconeRonde(QWidget):
    """Icône blanche sur un disque translucide, pour les tuiles."""

    def __init__(self, nom, taille=96):
        super().__init__()
        self._nom = nom
        self.setFixedSize(taille, taille)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, evenement):
        peintre = QPainter(self)
        peintre.setRenderHint(QPainter.RenderHint.Antialiasing)
        actif = self.isEnabled()
        fond = QColor(255, 255, 255, 38) if actif else QColor(COULEURS["surface2"])
        peintre.setPen(Qt.PenStyle.NoPen)
        peintre.setBrush(fond)
        peintre.drawEllipse(QRectF(self.rect()))
        cote = self.width() * 0.62
        marge = (self.width() - cote) / 2
        dessiner(peintre, self._nom, QRectF(marge, marge, cote, cote),
                 "#FFFFFF" if actif else COULEURS["disabled_text"], 1.8)


class Tuile(QPushButton):
    """Grand bouton de l'accueil ; role : "depot" (vert) ou "retrait" (bleu)."""

    def __init__(self, role, icone, titre, texte):
        super().__init__()
        self.setObjectName("tuile")
        self.setProperty("role", role)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.titre = QLabel(titre)
        self.titre.setObjectName("tuileTitre")
        self.texte = QLabel(texte)
        self.texte.setObjectName("tuileTexte")
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(24, 24, 24, 24)
        disposition.setSpacing(0)
        disposition.addStretch(1)
        disposition.addWidget(_IconeRonde(icone), 0, Qt.AlignmentFlag.AlignHCenter)
        disposition.addSpacing(20)
        for etiquette in (self.titre, self.texte):
            etiquette.setAlignment(Qt.AlignmentFlag.AlignCenter)
            etiquette.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            disposition.addWidget(etiquette)
        disposition.insertSpacing(disposition.count() - 1, 6)
        disposition.addStretch(1)


class CarteInfo(QFrame):
    """Libellé en petites capitales au-dessus d'une valeur."""

    def __init__(self, libelle, nom_valeur="infoValeur"):
        super().__init__()
        self.setObjectName("info")
        self.setMinimumWidth(220)
        self.libelle = QLabel(libelle.upper())
        self.libelle.setObjectName("infoLibelle")
        self.valeur = QLabel("—")
        self.valeur.setObjectName(nom_valeur)
        disposition = QVBoxLayout(self)
        disposition.setContentsMargins(28, 14, 28, 16)
        disposition.setSpacing(2)
        for etiquette in (self.libelle, self.valeur):
            etiquette.setAlignment(Qt.AlignmentFlag.AlignCenter)
            disposition.addWidget(etiquette)

