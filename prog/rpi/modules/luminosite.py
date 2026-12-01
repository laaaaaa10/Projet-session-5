"""
<<<<<<< HEAD
luminosite.py

Luminosité (ESA-13, TU-14). La photorésistance est lue par le STM32 de la
borne, qui envoie sa mesure sur le CAN (0x320). Le Pi distingue obscurité,
éclairage ambiant et éclairage intense, puis commande l'éclairage des
niveaux 1 et 2 (T07, 0x130 = [séquence, niveau, R, V, B]) à chaque changement.

À confirmer avec le protocole CAN v1.6 (pas dans le dépôt) : format de 0x320
(ici mesure ADC 12 bits en DB0-DB1, little-endian). Seuils à ajuster avec
les mesures de TU-14.

 Created on: 1 déc. 2026
      Author: Javier Bolduc
"""

import threading
from enum import Enum

ID_LUMINOSITE_ETAT = 0x320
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
=======
luminosite.py - T01 (RPi) : luminosité de l'écran selon la lumière ambiante.

Le STM32 Borne mesure la lumière (ADC 12 bits) et l'envoie par CAN
(protocole v1.6) :
  LUMINOSITE_ETAT 0x320 : DLC 2, DB0 = bits 7-0, DB1 = bits 15-8 (0-4095)
  SYNCHRO_CMD     0x080 : DLC 1, 0x01 = capteurs → le STM32 renvoie sa mesure

GestionLuminosite (interface T01 v1.1, §6) :
  - traiter_luminosite(adc)       ADC 0-4095 → luminosité CIBLE 20-100 %
  - mettre_a_jour()               toutes les 100 ms : la consigne rejoint la cible
                                  par petits pas (fondu de quelques secondes)
  - obtenir_luminosite_ecran()    consigne actuelle
  - hystérésis : une petite variation de lumière ne change pas la cible
  - est_disponible() : False si aucune mesure depuis DELAI_PERTE_S (le STM32
    envoie au moins toutes les 60 s) ; la consigne garde sa dernière valeur
  - appliquer(pourcentage) est appelé à chaque nouvelle consigne : rétroéclairage
    de l'écran si le pilote le permet (RetroEclairage), sinon simple affichage.

Le SENS (plus de lumière = valeur ADC plus grande ou plus petite) dépend du
capteur et doit être validé sur banc : paramètre « inverse ».

Projet ESA - 243-557 - Automne 2026
"""
import glob
import os
import threading
import time

ID_SYNCHRO_CMD = 0x080
ID_LUMINOSITE_ETAT = 0x320
SYNCHRO_CAPTEURS = 0x01
ADC_MAX = 4095

LUMINOSITE_MIN = 20      # % : l'écran reste lisible dans le noir
LUMINOSITE_MAX = 100     # % : plein soleil
PAS_FONDU = 2            # % par mise à jour (100 ms) : 20 → 100 % en 4 s
HYSTERESIS = 3           # % : écart minimal avant de changer la cible
DELAI_PERTE_S = 150      # 2,5 périodes de synchronisation (60 s)
>>>>>>> 4317ff93564a91b78651ac9111a9ba5d5a2a8aa6


class GestionLuminosite:

<<<<<<< HEAD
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
=======
    def __init__(self, appliquer=None, inverse=False, luminosite_min=LUMINOSITE_MIN,
                 luminosite_max=LUMINOSITE_MAX, pas_fondu=PAS_FONDU, hysteresis=HYSTERESIS,
                 delai_perte_s=DELAI_PERTE_S, horloge=time.monotonic):
        """
        appliquer(pourcentage) : appelé à chaque nouvelle consigne (optionnel).
        inverse : True si le capteur donne une valeur PLUS FAIBLE quand il fait clair.
        """
        self._appliquer = appliquer
        self.inverse = inverse
        self.luminosite_min = luminosite_min
        self.luminosite_max = luminosite_max
        self.pas_fondu = pas_fondu
        self.hysteresis = hysteresis
        self.delai_perte_s = delai_perte_s
        self._horloge = horloge
        self._verrou = threading.Lock()      # trames CAN (autre fil) + interface
        self._consigne = luminosite_max      # au démarrage : écran au maximum
        self._cible = None                   # luminosité visée par la dernière mesure
        self.derniere_mesure = None          # dernier ADC valide reçu
        self._t_derniere_mesure = None
        self.mesures_invalides = 0

    # ============================================================= interface T01
    def traiter_luminosite(self, adc: int) -> None:
        """Nouvelle mesure ADC 0-4095 (reçue par CAN ou simulée)."""
        if type(adc) is not int or not 0 <= adc <= ADC_MAX:
            with self._verrou:
                self.mesures_invalides += 1          # jamais prise comme une vraie valeur
            return
        with self._verrou:
            self.derniere_mesure = adc
            self._t_derniere_mesure = self._horloge()
            cible = self.convertir(adc)
            if self._cible is None:                  # première mesure : appliquée directement
                self._cible = self._consigne = cible
            else:
                petit_ecart = abs(cible - self._cible) < self.hysteresis
                extreme = cible in (self.luminosite_min, self.luminosite_max)
                if not petit_ecart or extreme:
                    self._cible = cible              # petite variation : cible inchangée
                return
        self._signaler(cible)

    def mettre_a_jour(self) -> None:
        """À appeler toutes les 100 ms : rapproche la consigne de la cible (fondu)."""
        with self._verrou:
            if self._cible is None or self._consigne == self._cible:
                return
            ecart = self._cible - self._consigne
            self._consigne += max(-self.pas_fondu, min(self.pas_fondu, ecart))
            consigne = self._consigne
        self._signaler(consigne)

    def obtenir_luminosite_ecran(self) -> int:
        with self._verrou:
            return self._consigne

    def obtenir_cible(self):
        """Luminosité visée (None avant la première mesure)."""
        with self._verrou:
            return self._cible

    def convertir(self, adc: int) -> int:
        """ADC 0-4095 → consigne min-max % (droite, sens selon « inverse »)."""
        fraction = adc / ADC_MAX
        if self.inverse:
            fraction = 1 - fraction
        return round(self.luminosite_min + fraction * (self.luminosite_max - self.luminosite_min))

    def est_disponible(self) -> bool:
        """True si une mesure est arrivée depuis moins de delai_perte_s."""
        with self._verrou:
            return (self._t_derniere_mesure is not None
                    and self._horloge() - self._t_derniere_mesure <= self.delai_perte_s)

    # ===================================================================== CAN
    def traiter_trame(self, identifiant: int, donnees: bytes) -> None:
        """Rappel du ServiceCAN : décode LUMINOSITE_ETAT (DB0 | DB1 << 8)."""
        if identifiant != ID_LUMINOSITE_ETAT or len(donnees) != 2:
            return
        self.traiter_luminosite(donnees[0] | donnees[1] << 8)

    @staticmethod
    def trame_synchro() -> bytes:
        """SYNCHRO_CMD « capteurs » : le STM32 renvoie sa mesure courante."""
        return bytes([SYNCHRO_CAPTEURS])

    # ================================================================== interne
    def _signaler(self, pourcentage):
        if self._appliquer is None:
            return
        try:
            self._appliquer(pourcentage)
        except Exception:
            pass                                     # l'écran ne doit pas arrêter la mesure


class RetroEclairage:
    """Commande du rétroéclairage par /sys/class/backlight, si le pilote de
    l'écran en fournit un (à vérifier sur la borne : interface T01 v1.1, §10.3).
    Sans pilote ou sans droit d'écriture : disponible = False, rien n'est fait."""

    def __init__(self, dossier=None):
        if dossier is None:
            candidats = sorted(glob.glob("/sys/class/backlight/*"))
            dossier = candidats[0] if candidats else None
        self.dossier = dossier
        self.maximum = None
        self.erreur = ""
        if dossier is None:
            self.erreur = "aucun rétroéclairage réglable (/sys/class/backlight vide)"
            return
        try:
            with open(os.path.join(dossier, "max_brightness")) as fichier:
                self.maximum = int(fichier.read())
        except (OSError, ValueError) as erreur:
            self.erreur = f"max_brightness illisible : {erreur}"

    @property
    def disponible(self) -> bool:
        return self.maximum is not None and not self.erreur

    def appliquer(self, pourcentage: int) -> None:
        if not self.disponible:
            return
        valeur = round(pourcentage / 100 * self.maximum)
        try:
            with open(os.path.join(self.dossier, "brightness"), "w") as fichier:
                fichier.write(str(valeur))
        except OSError as erreur:                    # souvent : droits root nécessaires
            self.erreur = f"écriture impossible : {erreur}"


def creer_gestion_luminosite(service_can, **options) -> GestionLuminosite:
    """Crée la gestion et l'abonne à LUMINOSITE_ETAT sur le service CAN commun.
    Après service_can.demarrer(), appeler demander_synchro(service_can, ...)."""
    luminosite = GestionLuminosite(**options)
    service_can.abonner([ID_LUMINOSITE_ETAT], luminosite.traiter_trame)
    return luminosite


def demander_synchro(service_can) -> bool:
    """Envoie SYNCHRO_CMD (capteurs). False si le bus n'est pas disponible."""
    try:
        service_can.envoyer(ID_SYNCHRO_CMD, GestionLuminosite.trame_synchro())
        return True
    except Exception:
        return False
>>>>>>> 4317ff93564a91b78651ac9111a9ba5d5a2a8aa6
