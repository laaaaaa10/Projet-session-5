"""CAN réel de la borne ; rampe physique ou confirmations opérateur explicites.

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
                          *range(0x040, 0x044), 0x051, 0x053, *ETATS, 0x230,
                          0x300, 0x301, 0x310, 0x311))
# Sedrick Noiseux : conserver aussi les réponses T05 (UART fini, refus ou erreur).
FRAICHEUR_RAMPE = 1.5  # lecture 0x302 toutes les secondes par ObservationsIR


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

    def __init__(self, port, *, rampe_reelle=False):
        self.port, self.securite = port, None
        self._abonnements, self._verrou = [], RLock()
        self.rampe, self.compteur_rampe = None, 0
        self.rampe_reelle = rampe_reelle
        self._date_rampe = self._compteur_ir_rampe = None
        self._redemarrage_rampe = False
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
            if not self.rampe_reelle or not self._valider_rampe(ident, d):
                return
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

    def presence_rampe(self):
        with self._verrou:
            if self.rampe_reelle and (self._date_rampe is None or
                    self.port.horloge() - self._date_rampe >= FRAICHEUR_RAMPE):
                return None
            return self.rampe

    def _invalider_rampe(self, raison):
        with self._verrou:
            connue = self.rampe is not None
            self.rampe = self._date_rampe = None
        # Ne jamais tenir le verrou CAN pendant l'appel au verrou securite.
        if self.securite and (connue or self.securite.pret or self.securite.origine):
            self.securite.arreter(raison)

    def _valider_rampe(self, ident, d):
        """Sedrick Noiseux, 2026-12-07 : aucun passage inventé depuis un état complet.

        Le premier état fiable doit être 0x311. Les doublons ne constituent pas
        une nouvelle mesure ; un compteur revenu en arrière exige un redémarrage
        de l'application, sans rejouer la transaction interrompue.
        """
        complet = ident == 0x311
        if complet and len(d) == 3 and d[0] in (0, 1) and d[2] == 1:
            present, compteur = bool(d[0]), d[1]
        elif not complet and len(d) == 3 and d[0] == 0 and d[1] in (0, 1):
            present, compteur = bool(d[1]), d[2]
        else:
            self._invalider_rampe('IR rampe invalide : contrôler le capteur et le câblage')
            return False
        erreur = ''
        with self._verrou:
            if self._redemarrage_rampe:
                return False
            ancien = self._compteur_ir_rampe
            delta = None if ancien is None else (compteur - ancien) % 256
            if delta is not None and delta > 127:
                self._redemarrage_rampe = True
                erreur = 'Compteur IR rampe revenu en arrière : redémarrer la borne après contrôle'
            elif not complet and (self.rampe is None or self._date_rampe is None or
                    self.port.horloge() - self._date_rampe >= FRAICHEUR_RAMPE):
                erreur = 'État complet IR rampe frais requis avant un changement'
            elif delta == 0 and self.rampe is not None and self.rampe != present:
                erreur = 'IR rampe incohérent à compteur identique'
            elif not complet and delta == 0:
                return False
            elif delta is not None and (delta != 0 if complet else delta != 1):
                # Une demande complète resynchronise sans fabriquer le 0x310
                # manquant. L'arrêt reste verrouillé jusqu'à intervention locale.
                erreur = 'Changement IR rampe manquant : contrôler le parcours interrompu'
                if complet:
                    self._compteur_ir_rampe = compteur
            if not erreur:
                self.rampe, self._compteur_ir_rampe = present, compteur
                self._date_rampe = self.port.horloge()
        if erreur:
            self._invalider_rampe(erreur)
            return False
        return True

    def confirmer_rampe(self, present):
        if self.rampe_reelle:
            raise ValueError('Rampe réelle : seule la mesure CAN peut confirmer le véhicule')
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
            if self.rampe_reelle:
                self.port.envoyer(ident, d)
                return
            if d[0] in (1, 255):
                self.port.envoyer(ident, b'\x01')
            if d[0] in (2, 255):
                self._rappel_rampe()
            return
        if self.securite is not None:
            self.securite.avant_emission(ident, d)
        self.port.envoyer(ident, d)
