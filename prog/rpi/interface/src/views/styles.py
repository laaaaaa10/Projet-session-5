"""
styles.py

T01 - Thème de l'écran tactile : couleurs de l'application du banc de test
(lit de clous), police Inter (fournie dans polices/, licence OFL) et
dimensions pensées pour le tactile 1024 x 600.

  vert  = action principale et résultat réussi
  bleu  = action secondaire / information
  rouge = erreur
  jaune = consigne à suivre
  cyan  = étape en cours

Les pages des autres tâches reçoivent le même thème par la feuille de style
de la fenêtre (sélecteurs par classe et propriété « role ») : leurs fichiers
ne sont pas modifiés.

 Created on: 1 déc. 2026
      Author: Javier Bolduc
"""

from pathlib import Path
from string import Template

from PyQt6.QtGui import QColor, QFont, QFontDatabase, QPalette

POLICE = "Inter"
MARGE_BAS = 53          # espace sous les boutons du bas : le même que sous les tuiles de l'accueil
DOSSIER_POLICES = Path(__file__).resolve().parent / "polices"

COULEURS = {
    "bg": "#0E1116",
    "surface": "#161B22",
    "surface2": "#1D232C",
    "border": "#2A313C",
    "border_strong": "#3D4756",
    "text": "#E8EAED",
    "muted": "#9AA4B2",
    "disabled_bg": "#1B212A",
    "disabled_text": "#697485",

    "btn_green": "#238636",
    "btn_green_press": "#1B6E2E",
    "btn_blue": "#1F6FEB",
    "btn_blue_press": "#1A5FCC",

    "green": "#22C55E",
    "green_text": "#4ADE80",
    "green_on": "#04210F",
    "green_bg": "#0F2418",

    "red": "#DC2626",
    "red_text": "#F87171",
    "red_bg": "#2B1517",

    "blue": "#3B82F6",
    "blue_text": "#93C5FD",
    "blue_bg": "#13213B",

    "amber": "#F5B301",
    "amber_text": "#FCD34D",
    "amber_bg": "#2A2210",

    "cyan": "#22D3EE",
    "cyan_bg": "#0F2830",
}

_QSS = Template("""
* {
    font-family: "$police", "DejaVu Sans", sans-serif;
    font-size: 20px;
    color: $text;
}
QMainWindow, QStackedWidget, QWidget#app, QWidget#page { background: $bg; }
QLabel { background: transparent; }

QFrame#entete { background: $surface; border: none; border-bottom: 1px solid $border; }
QLabel#marque {
    background: $btn_blue; color: #FFFFFF; border-radius: 10px;
    font-size: 24px; font-weight: 700;
    min-width: 40px; max-width: 40px; min-height: 40px; max-height: 40px;
}
QLabel#nomBorne { font-size: 19px; font-weight: 600; }
QLabel#heure    { font-size: 22px; font-weight: 600; }
QLabel#date     { font-size: 14px; font-weight: 500; color: $muted; }

QLabel#titre     { font-size: 36px; font-weight: 700; }
QLabel#sousTitre { font-size: 21px; color: $muted; }
QLabel#pastille {
    border-radius: 18px; padding: 8px 22px; font-size: 18px; font-weight: 600;
    background: $surface2; border: 1px solid $border_strong; color: $muted;
}
QLabel#pastille[ton="echec"]  { background: $red_bg;   border-color: $red;   color: $red_text; }
QLabel#pastille[ton="succes"] { background: $green_bg; border-color: $green; color: $green_text; }

QPushButton {
    background: $surface2; color: $text;
    border: 1px solid $border_strong; border-radius: 12px;
    padding: 14px 28px; font-size: 22px; font-weight: 600;
}
QPushButton:pressed  { background: #262E39; }
QPushButton:disabled { background: $disabled_bg; color: $disabled_text; border-color: $border; }
QPushButton:focus    { outline: none; }
QPushButton[role="primaire"] { background: $btn_green; color: #FFFFFF; border: 1px solid #2EA043; }
QPushButton[role="primaire"]:pressed  { background: $btn_green_press; }
QPushButton[role="primaire"]:disabled { background: $disabled_bg; color: $disabled_text; border: 1px solid $border; }
QPushButton[role="annuler"] { background: transparent; color: $muted; border: 1px solid $border_strong; }
QPushButton[role="annuler"]:pressed  { background: $surface2; color: $text; }
QPushButton[role="annuler"]:disabled { background: transparent; color: $disabled_text; border-color: $border; }

QPushButton#tuile { border: none; border-radius: 20px; padding: 0; }
QPushButton#tuile[role="depot"]           { background: $btn_green; }
QPushButton#tuile[role="depot"]:pressed   { background: $btn_green_press; }
QPushButton#tuile[role="retrait"]         { background: $btn_blue; }
QPushButton#tuile[role="retrait"]:pressed { background: $btn_blue_press; }
QPushButton#tuile:disabled { background: $disabled_bg; border: 1px solid $border; }
QLabel#tuileTitre { font-size: 30px; font-weight: 700; color: #FFFFFF; }
QLabel#tuileTexte { font-size: 19px; color: #F1F5F9; }
QLabel#tuileTitre:disabled, QLabel#tuileTexte:disabled { color: $disabled_text; }

QFrame#info { background: $surface; border: 1px solid $border; border-radius: 14px; }
QLabel#infoLibelle { font-size: 14px; font-weight: 600; color: $muted; }
QLabel#infoValeur  { font-size: 30px; font-weight: 700; }
QLabel#montant     { font-size: 40px; font-weight: 700; color: $amber_text; }

QLabel#compteur { font-size: 18px; color: $muted; }

PageReservation QPushButton { border: none; border-radius: 12px; font-weight: 600; }
PageSaisieBillet QPushButton { border-radius: 12px; }
PageSaisieBillet QLineEdit {
    background: $surface; border: 2px solid $border_strong; border-radius: 14px; padding: 4px 12px;
}
QLineEdit:focus { border-color: $blue; }
""")

STYLE_APP = _QSS.substitute(COULEURS, police=POLICE)


def charger_polices():
    """Enregistre Inter (Regular, Medium, SemiBold, Bold) ; sans les fichiers,
    Qt prend DejaVu Sans."""
    for fichier in sorted(DOSSIER_POLICES.glob("*.ttf")):
        QFontDatabase.addApplicationFont(str(fichier))


def police(taille_px, graisse=QFont.Weight.Normal):
    """Police des widgets dessinés à la main (étapes, emblèmes)."""
    resultat = QFont(POLICE)
    resultat.setPixelSize(taille_px)
    resultat.setWeight(graisse)
    return resultat


def palette_sombre():
    """Palette sombre (style Fusion) pour ce que la feuille de style ne couvre pas,
    dont les pages des autres tâches."""
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: COULEURS["bg"],
        QPalette.ColorRole.WindowText: COULEURS["text"],
        QPalette.ColorRole.Base: COULEURS["surface"],
        QPalette.ColorRole.AlternateBase: COULEURS["surface2"],
        QPalette.ColorRole.Text: COULEURS["text"],
        QPalette.ColorRole.Button: COULEURS["surface2"],
        QPalette.ColorRole.ButtonText: COULEURS["text"],
        QPalette.ColorRole.Highlight: COULEURS["blue"],
        QPalette.ColorRole.HighlightedText: "#FFFFFF",
        QPalette.ColorRole.PlaceholderText: COULEURS["muted"],
    }
    for role, couleur in roles.items():
        palette.setColor(role, QColor(couleur))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(COULEURS["disabled_text"]))
    return palette


def changer_propriete(widget, nom, valeur):
    """Change une propriété dynamique et réapplique la feuille de style."""
    widget.setProperty(nom, valeur)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
