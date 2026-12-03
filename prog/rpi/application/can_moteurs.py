"""CAN réel de la borne ; confirmations de rampe explicitement opérateur.

Adaptation et intégration : Sedrick Noiseux, 2026-12-03.
Commandes existantes de Javier (parking_high_can.c), aucun simulateur moteur.
Les événements 310/311 opérateur sont locaux, jamais émis sur le bus physique.
"""
from threading import RLock
import logging

from application.can_peripheriques import PortPeripheriques, verifier_emission

MOTEURS = {0x100: (0, 1, 2, 3, 4), 0x110: (0, 1, 2), 0x120: (0, 1, 2, 3)}
ETATS = {0x200: 5, 0x210: 4, 0x220: 4}
LECTURES = {0x100: 2, 0x110: 2, 0x120: 3}
JOURNAL = logging.getLogger(__name__)
TRACES_MOTEURS = frozenset((*range(0x001, 0x005), *range(0x010, 0x014),
                          *range(0x040, 0x044), 0x051, 0x053, *ETATS, 0x300, 0x301))


def verifier_commande(ident, d):
    if ident in MOTEURS:
        if len(d) != 3 or d[1] not in MOTEURS[ident]:
            raise ValueError('Commande moteur invalide')
        action, cible = d[1:]
        valide = (cible in range(3) if ident == 0x100 and action == 1 else
                  cible in range(8) if ident == 0x110 and action == 1 else
                  cible == 255 if ident == 0x110 else cible == 0)
        if not valide:
            raise ValueError('Paramètre moteur invalide')
    elif ident == 0x040:
        if len(d) != 2 or d[1] not in range(5):
            raise ValueError('Heartbeat Pi invalide')
    elif ident == 0x004:
        if d != bytes([1, 6, 0]):
            raise ValueError('Arrêt Pi invalide')
    elif ident == 0x050:
        if len(d) != 2 or d[1] != 1:
            raise ValueError('Référencement invalide')
    else:
        verifier_emission(ident, d)


class PortMoteurs(PortPeripheriques):
    """Conserve la cadence T07, mais émet les ordres moteurs sans file/rejeu."""
    def abonner(self, ids, rappel):
        self.service.abonner(ids, rappel)

    def envoyer(self, ident, data):
        d = bytes(data)
        verifier_commande(ident, d)
        if ident not in (*MOTEURS, 0x040, 0x004, 0x050):
            return super().envoyer(ident, d)
        with self._verrou:
            # L'arrêt reste tentable même après un autre échec d'émission.
            if ident != 0x004:
                self._verifier_disponible()
            self._emettre(ident, d)


class CanMoteurs:
    simulation = False

    def __init__(self, port):
        self.port, self.securite = port, None
        self._abonnements, self._verrou = [], RLock()
        self.rampe, self.compteur_rampe = None, 0
        self._compteur_bas, self._places_bas = None, {}
        self.port.abonner(None, self._recevoir)

    @property
    def actif(self):
        return self.port.service.actif and (self.securite is None or self.securite.boucle_vivante())

    def demarrer(self):
        # Le port unique est déjà ouvert, avant la construction de l'écran.
        if not self.port.service.actif:
            raise RuntimeError('CAN physique absent')

    def arreter(self):
        # L'assemblage ferme le port après le travailleur et les modules.
        self.envoyer(0x004, bytes([1, 6, 0]))

    def abonner(self, ids, rappel):
        with self._verrou:
            self._abonnements.append((None if ids is None else frozenset(ids), rappel))

    def desabonner(self, rappel):
        with self._verrou:
            self._abonnements = [(ids, cb) for ids, cb in self._abonnements if cb != rappel]

    def _distribuer(self, ident, d):
        with self._verrou:
            abonnements = list(self._abonnements)
        for ids, cb in abonnements:
            if ids is None or ident in ids:
                cb(ident, bytes(d))

    def _recevoir(self, ident, data):
        d = bytes(data)
        # Sedrick Noiseux : dater la réception, avant validation et propagation.
        # Les anciennes traces CAN_PERIPHERIQUE ne contenaient que les émissions.
        if ident in TRACES_MOTEURS:
            try:
                self.port.publier({'a_monotone': self.port.horloge(),
                    'type': 'CAN_MOTEURS_RECU', 'direction': 'RX',
                    'ident': ident, 'donnees': d.hex(' ')})
            except Exception:
                JOURNAL.exception('Journalisation CAN impossible (0x%03X)', ident)
        if ident in (0x310, 0x311):
            return  # la rampe de CE profil appartient exclusivement à l'opérateur
        if ident == 0x320 and (len(d) != 2 or int.from_bytes(d, 'little') > 4095):
            return
        if ident in (0x300, 0x301) and not self._valider_places(ident, d):
            return
        # L'observateur de sécurité voit les arrêts avant toute progression T11.
        if self.securite is not None:
            self.securite.recevoir(ident, d)
        self._distribuer(ident, d)

    def _valider_places(self, ident, d):
        if ident == 0x300 and len(d) == 3 and d[0] < 14 and d[1] in (0, 1):
            compteur, valeurs = d[2], {d[0]: bool(d[1])}
        elif ident == 0x301 and len(d) == 4 and d[3] == 1 and not d[1] & 0xC0:
            compteur = d[2]
            masque = int.from_bytes(d[:2], 'little')
            valeurs = {i: bool(masque >> i & 1) for i in range(14)}
        else:
            if self.securite:
                self.securite.arreter('IR places invalide : contrôle matériel requis')
            return False
        with self._verrou:
            delta = None if self._compteur_bas is None else (compteur - self._compteur_bas) % 256
            if delta is not None and (delta > 127 or delta == 0 and ident == 0x300):
                return False
            incoherent = delta == 0 and any(i in self._places_bas and self._places_bas[i] != p for i, p in valeurs.items())
            if not incoherent:
                self._compteur_bas = compteur
                self._places_bas.update(valeurs)
        if incoherent and self.securite:
            self.securite.arreter('IR places incohérent à compteur identique')
        return not incoherent

    def confirmer_rampe(self, present):
        if type(present) is not bool:
            raise ValueError('Confirmation opérateur booléenne requise')
        with self._verrou:
            if self.rampe is present:
                return
            self.rampe = present
            self.compteur_rampe = (self.compteur_rampe + 1) % 256
            d = bytes([0, int(present), self.compteur_rampe])
        self.port.publier({'type': 'CONFIRMATION_RAMPE_OPERATEUR', 'presence': present})
        self._distribuer(0x310, d)

    def _rappel_rampe(self):
        with self._verrou:
            d = None if self.rampe is None else bytes([int(self.rampe), self.compteur_rampe, 1])
        if d is not None:
            # Adaptation locale pour les API T03/T06/T12 existantes. Ce rappel
            # conserve une déclaration humaine ; ce n'est PAS une mesure IR.
            self._distribuer(0x311, d)

    def envoyer(self, ident, data):
        d = bytes(data)
        verifier_commande(ident, d)
        if ident == 0x302:
            if d[0] in (1, 255):
                self.port.envoyer(ident, b'\x01')
            if d[0] in (2, 255):
                self._rappel_rampe()
            return
        if self.securite is not None:
            self.securite.avant_emission(ident, d)
        self.port.envoyer(ident, d)
