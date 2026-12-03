"""Observations IR et témoins logiques : APIs publiques T06/T07/modèle partagé."""
from threading import RLock
import time

from modules.stationnement import EtatPlace, Presence

TABLE_IR_VALIDEE = {p: p - 1 for p in range(1, 15)}  # essai guidé 14/14 du 2026-12-01
COULEURS = {
    EtatPlace.LIBRE: (0, 80, 0, 0),
    EtatPlace.RESERVEE: (0, 0, 80, 0),
    EtatPlace.OCCUPEE: (80, 0, 0, 0),
    EtatPlace.MAINTENANCE: (80, 35, 0, 0),
    EtatPlace.DEFAUT: (80, 80, 0, 1),
}


class ObservationsIR:
    def __init__(self, can, modele, *, horloge=time.monotonic, fraicheur=3.0):
        self.can, self.modele, self.horloge, self.fraicheur = can, modele, horloge, fraicheur
        self._verrou = RLock()
        self._compteurs, self._dates = {}, {}
        self.rampe = None
        self._poll = float('-inf')
        can.abonner([0x300, 0x301, 0x310, 0x311], self.recevoir)

    def recevoir(self, ident, data):
        d = bytes(data)
        groupe = 'bas' if ident in (0x300, 0x301) else 'rampe'
        with self._verrou:
            if ident == 0x300 and len(d) == 3 and d[0] < 14 and d[1] in (0, 1):
                compteur, valeurs = d[2], {d[0] + 1: bool(d[1])}
            elif ident == 0x301 and len(d) == 4 and d[3] == 1 and not d[1] & 0xC0:
                masque = int.from_bytes(d[:2], 'little')
                compteur, valeurs = d[2], {p: bool(masque & (1 << (p - 1))) for p in range(1, 15)}
            elif ident == 0x310 and len(d) == 3 and d[0] == 0 and d[1] in (0, 1):
                compteur, valeurs = d[2], {'rampe': bool(d[1])}
            elif ident == 0x311 and len(d) == 3 and d[0] in (0, 1) and d[2] == 1:
                compteur, valeurs = d[1], {'rampe': bool(d[0])}
            else:
                self._invalider(groupe)
                return
            ancien = self._compteurs.get(groupe)
            delta = None if ancien is None else (compteur - ancien) % 256
            if delta is not None and delta > 127:
                return
            complet = ident in (0x301, 0x311)
            if delta == 0 and not complet:
                return
            for place, present in valeurs.items():
                avant = self.rampe if place == 'rampe' else self.modele.presence(place)
                attendu = present if place == 'rampe' else (Presence.PRESENT if present else Presence.ABSENT)
                if delta == 0 and avant not in (None, Presence.INCONNU) and avant != attendu:
                    self._invalider(groupe)
                    return
            self._compteurs[groupe] = compteur
            for place, present in valeurs.items():
                if place == 'rampe':
                    self.rampe = present
                else:
                    self.modele.changer_presence(place, Presence.PRESENT if present else Presence.ABSENT)
                self._dates[place] = self.horloge()

    def _invalider(self, groupe):
        if groupe == 'rampe':
            self.rampe = None
            self._dates.pop('rampe', None)
        else:
            for p in range(1, 15):
                self.modele.changer_presence(p, Presence.INCONNU)
                self._dates.pop(p, None)

    def presence_rampe(self):
        with self._verrou:
            date = self._dates.get('rampe')
            return self.rampe if date is not None and self.horloge() - date < self.fraicheur else None

    def actualiser(self, *, interroger=True):
        with self._verrou:
            for p, date in list(self._dates.items()):
                if self.horloge() - date >= self.fraicheur:
                    if p == 'rampe':
                        self.rampe = None
                    else:
                        self.modele.changer_presence(p, Presence.INCONNU)
                    del self._dates[p]
        if interroger and self.horloge() - self._poll >= 1:
            self._poll = self.horloge()
            self.can.envoyer(0x302, b'\xff')


class TemoinsPlaces:
    def __init__(self, port, modele, *, horloge=time.monotonic):
        self.port, self.modele, self.horloge = port, modele, horloge
        self._dernier, self._sequence = {}, 0

    def actualiser(self):
        # Le vert décrit LIBRE + absence mesurée. Une présence sans transaction
        # n'invente pas une occupation logique : jaune jusqu'à réconciliation.
        for place, (etat, presence) in self.modele.copie().items():
            couleur = COULEURS[etat]
            if (etat not in (EtatPlace.MAINTENANCE, EtatPlace.DEFAUT)
                    and (presence == Presence.INCONNU
                         or etat == EtatPlace.LIBRE and presence == Presence.PRESENT)):
                couleur = COULEURS[EtatPlace.DEFAUT]
            ancien = self._dernier.get(place)
            if ancien is not None and ancien[0] == couleur and self.horloge() - ancien[1] < 10:
                continue
            self._sequence = (self._sequence % 254) + 1
            self.port.envoyer(0x340, bytes([self._sequence, place, *couleur]))
            self._dernier[place] = (couleur, self.horloge())
