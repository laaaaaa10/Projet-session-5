"""Port de banc explicitement mixte : un can0 périphériques, mécanique virtuelle.

Aucun ordre moteur, arrêt/réarmement ou heartbeat RPi n'est émis sur can0.
Les réponses mécaniques physiques ne peuvent pas valider le simulateur.
Les IR sélectionnés réels n'acceptent jamais les réponses du simulateur.
"""
from datetime import datetime
from threading import RLock
import time

from communications.can_bus import ServiceCAN

IR_BAS = frozenset((0x300, 0x301))
IR_RAMPE = frozenset((0x310, 0x311))
PERIPHERIQUES = frozenset((0x230, 0x320, 0x341, 0x342, 0x351, 0x352))
ARRETS = frozenset((0x001, 0x002, 0x003))


def verifier_emission(ident, d):
    valide = False
    if ident == 0x080:
        valide = d == b"\x01"
    elif ident == 0x302:
        valide = d in (b"\x01", b"\x02", b"\xff")
    elif ident == 0x340:
        valide = len(d) == 6 and 1 <= d[1] <= 14 and d[5] in (0, 1)
    elif ident == 0x130:
        valide = len(d) == 5 and d[1] in (1, 2)
    elif ident == 0x360:
        valide = (len(d) == 8 and d[1] == 1 and int.from_bytes(d[2:6], 'little') <= 999999
                  and 1 <= d[6] <= 14 and d[7] == 0)
    elif ident == 0x361 and len(d) == 7 and d[1] <= 99:
        datetime(2000 + d[1], *d[2:])
        valide = True
    if not valide:
        raise ValueError(f"Émission physique interdite : 0x{ident:03X} [{d.hex(' ')}]")


class PortPeripheriques:
    def __init__(self, service, *, simulation=False, publier=lambda e: None):
        self.service, self.simulation, self.publier = service, simulation, publier
        self.suivi = None

    def demarrer(self):
        self.service.demarrer()

    def arreter(self):
        self.service.arreter()

    def abonner(self, ids, rappel):
        admis = PERIPHERIQUES | IR_BAS | IR_RAMPE | ARRETS | {0x041, 0x042, 0x043}
        if ids is None or not set(ids) <= admis:
            raise ValueError("Abonnement physique hors périphériques")
        self.service.abonner(ids, rappel)

    def envoyer(self, ident, data):
        d = bytes(data)
        verifier_emission(ident, d)
        # Inscrire l'attente AVANT l'émission : un ACK peut arriver immédiatement.
        if self.suivi is not None and ident in (0x130, 0x340):
            self.suivi.commander(ident, d)
        self.service.envoyer(ident, d)
        self.publier({"type": "CAN_PERIPHERIQUE", "ident": ident, "donnees": d.hex(' ')})


class CanBancMixte:
    simulation = True  # ne constitue jamais un transport mécanique réel

    def __init__(self, port, *, channel, places_reelles=True, rampe_reelle=False):
        self.port = port
        self.places_reelles, self.rampe_reelle = places_reelles, rampe_reelle
        self.virtuel = ServiceCAN(interface="virtual", channel=channel)
        self._abonnements, self._verrou = [], RLock()
        self.virtuel.abonner(None, self._recevoir_virtuel)
        self.port.abonner(list(PERIPHERIQUES | IR_BAS | IR_RAMPE | ARRETS), self._recevoir_physique)

    def demarrer(self):
        self.virtuel.demarrer()  # can0 a été ouvert par l'assemblage avant les gardes du banc

    def arreter(self):
        self.virtuel.arreter()

    def abonner(self, ids, rappel):
        with self._verrou:
            self._abonnements.append((None if ids is None else frozenset(ids), rappel))

    def desabonner(self, rappel):
        with self._verrou:
            self._abonnements = [(ids, cb) for ids, cb in self._abonnements if cb != rappel]

    def _distribuer(self, ident, data):
        with self._verrou:
            abonnements = list(self._abonnements)
        for ids, rappel in abonnements:
            if ids is None or ident in ids:
                rappel(ident, bytes(data))

    def _est_physique(self, ident):
        return (ident in PERIPHERIQUES or ident in ARRETS
                or self.places_reelles and ident in IR_BAS
                or self.rampe_reelle and ident in IR_RAMPE)

    def _recevoir_physique(self, ident, data):
        if ident == 0x320 and (len(data) != 2 or int.from_bytes(data, 'little') > 4095):
            self.port.publier({'type': 'TRAME_REFUSEE', 'ident': ident, 'raison': 'ADC 12 bits/DLC invalide'})
            return
        if self._est_physique(ident):
            self._distribuer(ident, data)

    def _recevoir_virtuel(self, ident, data):
        if not self._est_physique(ident):
            self._distribuer(ident, data)

    def envoyer(self, ident, data):
        d = bytes(data)
        if ident in (0x100, 0x110, 0x120, 0x004):
            self.virtuel.envoyer(ident, d)
        elif ident == 0x302:
            verifier_emission(ident, d)
            for cible, reel in ((1, self.places_reelles), (2, self.rampe_reelle)):
                if d[0] in (cible, 255):
                    (self.port if reel else self.virtuel).envoyer(ident, bytes([cible]))
        else:
            self.port.envoyer(ident, d)  # liste fermée, même en cas d'erreur d'un appelant


class SuiviT07:
    """ACK = consigne acceptée par le firmware, pas preuve visuelle de la DEL."""
    def __init__(self, port, *, horloge=time.monotonic, publier=lambda e: None):
        self.horloge, self.publier = horloge, publier
        self._verrou = RLock()
        self.attentes, self.etats = {}, {}
        port.suivi = self
        port.abonner([0x341, 0x342, 0x351, 0x352], self.recevoir)

    def commander(self, ident, d):
        reponse = (0x341 if d[1] <= 7 else 0x342) if ident == 0x340 else 0x350 + d[1]
        cle = (reponse, d[1])
        with self._verrou:
            self.attentes[cle] = (d[0], self.horloge() + 1.0)
            self.etats[cle] = "ATTENTE"

    def recevoir(self, ident, data):
        d = bytes(data)
        if len(d) != 3 or d[2] not in (0, 1):
            return
        cle = (ident, d[1])
        with self._verrou:
            attente = self.attentes.get(cle)
            if attente is None or d[0] != attente[0] or self.horloge() >= attente[1]:
                return
            del self.attentes[cle]
            etat = self.etats[cle] = "ACCEPTEE" if d[2] == 1 else "REFUSEE"
        self.publier({"type": "T07_REPONSE", "ident": ident, "cible": d[1], "etat": etat})

    def actualiser(self):
        with self._verrou:
            for cle, (_, fin) in list(self.attentes.items()):
                if self.horloge() >= fin:
                    del self.attentes[cle]
                    self.etats[cle] = "SANS_REPONSE"
                    self.publier({"type": "T07_REPONSE", "ident": cle[0],
                                  "cible": cle[1], "etat": "SANS_REPONSE"})

    def diagnostic(self):
        with self._verrou:
            return {f"0x{i:03X}/{c}": e for (i, c), e in self.etats.items()}
