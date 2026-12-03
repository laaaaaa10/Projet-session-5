"""STM32/IR de banc, sur python-can virtual uniquement, sans thread de progression.

Réutilise les conventions de BusRetraitSimule. Le travailleur T12 appelle
actualiser(); Services ouvre/ferme le port virtuel. Aucun accès à can0.
"""
from dataclasses import replace
import time

from api.securite_service_t13 import ResultatRearmementT13
from exemples.banc_retrait import BusRetraitSimule, SecuriteSimulee
from exemples.banc_service_t12 import SecuriteServiceSimulee


class _MoteurVirtuel(BusRetraitSimule):
    def __init__(self, emettre):
        super().__init__(time.monotonic)
        self._sortie = emettre

    def emettre(self, ident, donnees):
        self._sortie(ident, donnees)

    def envoyer(self, ident, donnees):
        # Services/T03 demandent aussi le seul contrôleur Haut au démarrage.
        if ident == 0x302 and bytes(donnees) in (b"\x01", b"\x02"):
            masque = sum(1 << (p - 1) for p, present in self.places.items() if present)
            if donnees[0] == 1:
                self.emettre(0x301, [masque & 255, masque >> 8, self.compteur_bas, 1])
            else:
                self.emettre(0x311, [int(self.rampe), self.compteur_sortie, 1])
        else:
            super().envoyer(ident, donnees)


class _SecuriteBanc(SecuriteServiceSimulee):
    def lancer_rearmement(self, identifiant):
        super().lancer_rearmement(identifiant)
        self._fin = self.horloge() + 0.3

    def resultat_rearmement(self, identifiant):
        if self.resultat is not None and self.horloge() >= self._fin:
            self.resultat = ResultatRearmementT13(self.resultat.id_commande, "TERMINE")
        return self.resultat


class SimulateurRetraitVirtuel:
    simulation = True

    def __init__(self, *, channel, duree_mouvement=0.6, publier=lambda e: None):
        self.channel, self.duree = channel, duree_mouvement
        self.publier = publier
        self.bus = None
        self.moteur = _MoteurVirtuel(self._emettre)
        self.securite = SecuriteSimulee(time.monotonic)
        self.service = _SecuriteBanc(self.securite, self.moteur, time.monotonic)
        self._fin = None
        self._heartbeat = float("-inf")
        self.heartbeats = True
        self.confirmer_mouvements = True

    def demarrer(self):
        import can
        self.bus = can.Bus(interface="virtual", channel=self.channel,
                           receive_own_messages=False)

    def arreter(self):
        if self.bus is not None:
            self.bus.shutdown()
            self.bus = None

    def _emettre(self, ident, donnees):
        import can
        if self.bus is None:
            raise RuntimeError("CAN virtuel du banc non ouvert")
        self.bus.send(can.Message(arbitration_id=ident, data=bytes(donnees),
                                  is_extended_id=False))

    def actualiser(self):
        if self.bus is None:
            raise RuntimeError("Simulateur CAN non démarré")
        for _ in range(32):
            m = self.bus.recv(timeout=0)
            if m is None:
                break
            if m.arbitration_id in (0x302, 0x004, 0x100, 0x110, 0x120):
                self.moteur.envoyer(m.arbitration_id, bytes(m.data))
                if m.arbitration_id == 0x004:
                    self.securite.valeurs = replace(self.securite.valeurs, intervention_confirmee=False)
                if m.arbitration_id in (0x100, 0x110, 0x120, 0x004):
                    self.publier({"type": "CAN_SIMULE", "ident": m.arbitration_id,
                                  "donnees": bytes(m.data).hex(" ")})
        maintenant = time.monotonic()
        if self.heartbeats and maintenant - self._heartbeat >= 0.2:
            self.moteur.surveillance()
            self._heartbeat = maintenant
        if self.moteur.courante is None:
            self._fin = None
            if self.moteur.accepter() and self.moteur.courante is not None:
                self._fin = maintenant + self.duree
        elif self._fin is not None and maintenant >= self._fin and self.confirmer_mouvements:
            self.moteur.terminer()
            self._fin = None

    def depart_manuel(self):
        self.moteur.ir_sortie(False)

    def intervention(self):
        self.service.intervention()
        self._fin = None
        self.heartbeats = self.confirmer_mouvements = True
        self.moteur.surveillance()
        self.moteur.synchroniser_ir()
