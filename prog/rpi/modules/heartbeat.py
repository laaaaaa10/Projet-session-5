"""Heartbeat CAN du Pi ; adaptation et intégration : Sedrick Noiseux, 2026-12-02.

Une instance dans Services, avec le bus déjà partagé et sa boucle périodique.
Ce signal prouve que cette boucle progresse ; il ne valide pas la mécanique.
"""
import time


class EmetteurHeartbeat:
    def __init__(self, can, *, horloge=time.monotonic, etat=lambda: 1):
        self.can, self.horloge, self.etat = can, horloge, etat
        self.compteur = 0
        self._dernier_essai = float("-inf")
        self.derniere_erreur = ""

    def mettre_a_jour(self):
        maintenant = self.horloge()
        if not getattr(self.can, "actif", False) or maintenant - self._dernier_essai < 0.5:
            return
        self._dernier_essai = maintenant
        try:
            etat = self.etat()
            if type(etat) is not int or not 0 <= etat <= 4:
                raise ValueError("État heartbeat hors 0..4")
            self.can.envoyer(0x040, bytes([self.compteur, etat]))
        except Exception as erreur:
            self.derniere_erreur = str(erreur)
            return
        self.compteur = (self.compteur + 1) % 256
        self.derniere_erreur = ""
