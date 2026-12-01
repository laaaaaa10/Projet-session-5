"""
gestion_veille.py

T01 - Veille et réveil de l'écran (interface T01 v1.1, §4.3).

  ACTIF  → VEILLE : après DELAI_VEILLE_S sans présence radar ni activité
                    tactile, et seulement si aucune transaction n'est active.
  VEILLE → ACTIF  : présence radar ou toucher de l'écran.

Logique pure, sans Qt ni matériel : le contrôleur fournit la présence, les
touchers et l'état « transaction active », puis affiche la page noire ou
l'accueil selon le résultat. L'horloge est remplaçable pour les tests.

Radar indisponible : le contrôleur donne « absent » ; la borne peut alors
s'endormir, mais un toucher la réveille toujours (aucun blocage).

Projet ESA - 243-557 - Automne 2026
"""
import time


class GestionVeille:

    def __init__(self, delai_s=30.0, horloge=time.monotonic):
        self.delai_s = delai_s
        self._horloge = horloge
        self._derniere_activite = horloge()
        self.en_veille = False
        self.present = False                 # présence radar (False si radar indisponible)
        self.transaction_active = False      # fournie par le contrôleur (dépôt, retrait, T11)

    def signaler_activite(self) -> bool:
        """Toucher de l'écran : réveille et repart le délai. True si on sort de la veille."""
        self._derniere_activite = self._horloge()
        return self._reveiller()

    def changer_presence(self, present: bool) -> bool:
        """Présence radar. Une arrivée réveille ; un départ ne fait que lancer le délai."""
        self.present = bool(present)
        if self.present:
            return self.signaler_activite()
        self._derniere_activite = self._horloge()
        return False

    def mettre_a_jour(self) -> bool:
        """À appeler périodiquement. True si l'état (veille / actif) a changé."""
        if self.present or self.transaction_active:
            self._derniere_activite = self._horloge()      # l'écran reste actif
            return self._reveiller()
        if not self.en_veille and self.temps_avant_veille() <= 0:
            self.en_veille = True
            return True
        return False

    def temps_avant_veille(self) -> float:
        """Secondes restantes avant la veille (0 si déjà écoulé)."""
        return max(0.0, self.delai_s - (self._horloge() - self._derniere_activite))

    def _reveiller(self):
        if self.en_veille:
            self.en_veille = False
            return True
        return False