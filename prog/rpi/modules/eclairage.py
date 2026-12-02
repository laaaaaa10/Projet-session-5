"""
eclairage.py

Éclairage des niveaux selon la lumière ambiante (ESA-13, TU-14). La
photorésistance est lue par le STM32 de la borne, qui envoie sa mesure sur le
CAN (LUMINOSITE_ETAT 0x320, voir modules/luminosite.py). Le Pi distingue
obscurité, éclairage ambiant et éclairage intense, puis commande l'éclairage
des niveaux 1 et 2 (T07, 0x130 = [séquence, niveau, R, V, B]) à chaque changement.

La luminosité de l'écran (même mesure 0x320) est dans modules/luminosite.py.
Seuils à ajuster avec les mesures de TU-14.

 Created on: 1 déc. 2026
      Author: Javier Bolduc
"""

import threading
from enum import Enum

from modules.luminosite import ID_LUMINOSITE_ETAT

ID_ECLAIRAGE_CMD = 0x130
NIVEAUX_ECLAIRES = (1, 2)

SEUIL_OBSCURITE = 1000      # ADC 12 bits, plus de lumière = valeur plus haute
SEUIL_INTENSE = 3000
HYSTERESIS = 100


class Luminosite(Enum):
    OBSCURITE = "obscurité"
    AMBIANTE = "ambiante"
    INTENSE = "intense"


ECLAIRAGE = {                # R, V, B des niveaux éclairés
    Luminosite.OBSCURITE: (255, 255, 255),
    Luminosite.AMBIANTE: (80, 80, 80),
    Luminosite.INTENSE: (0, 0, 0),
}


def decoder_mesure(donnees):
    """Mesure ADC de la trame 0x320, None si la trame est trop courte."""
    if len(donnees) < 2:
        return None
    return int.from_bytes(bytes(donnees[:2]), "little")


def classer(mesure, actuelle=None):
    """Classe une mesure. L'hystérésis évite d'alterner sans arrêt près d'un seuil."""
    bas, haut = SEUIL_OBSCURITE, SEUIL_INTENSE
    if actuelle is Luminosite.OBSCURITE:
        bas += HYSTERESIS
    elif actuelle is Luminosite.INTENSE:
        haut -= HYSTERESIS
    elif actuelle is Luminosite.AMBIANTE:
        bas -= HYSTERESIS
        haut += HYSTERESIS
    if mesure < bas:
        return Luminosite.OBSCURITE
    if mesure > haut:
        return Luminosite.INTENSE
    return Luminosite.AMBIANTE


class GestionEclairage:

    def __init__(self, service_can, rappel=None):
        self._can = service_can
        self.rappel = rappel             # rappel(texte) à chaque changement (fil de réception CAN)
        self.mesure = None
        self.luminosite = None
        self._sequence = 0
        self._verrou = threading.Lock()
        service_can.abonner([ID_LUMINOSITE_ETAT], self._recevoir)

    def _recevoir(self, identifiant, donnees):
        mesure = decoder_mesure(donnees)
        if mesure is None:
            return
        with self._verrou:
            self.mesure = mesure
            nouvelle = classer(mesure, self.luminosite)
            if nouvelle is self.luminosite:
                return
            self.luminosite = nouvelle
            rouge, vert, bleu = ECLAIRAGE[nouvelle]
            trames = []
            for niveau in NIVEAUX_ECLAIRES:
                self._sequence = (self._sequence + 1) % 256
                trames.append(bytes([self._sequence, niveau, rouge, vert, bleu]))
        if self.rappel is not None:
            self.rappel(nouvelle.value)
        for trame in trames:
            self._can.envoyer(ID_ECLAIRAGE_CMD, trame)
