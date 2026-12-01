"""Assemblage explicite T12/T13, à appeler dans le travailleur propriétaire.

Ne crée aucun partenaire, bus, lecteur, timer ni simulateur. La configuration
matérielle actuelle reste indisponible tant que ses partenaires manquent.
"""
from modules.adaptateur_service_t13 import AdaptateurServiceT13
from modules.service_t13 import GestionServiceT13


class _ServiceNotifie(GestionServiceT13):
    def __init__(self, *args, notifier_etat=None, **kwargs):
        self._notifier, self._dernier = notifier_etat, None
        super().__init__(*args, **kwargs)
        self._notifier_transition()

    def _notifier_transition(self):
        if self._notifier is not None and self.etat != self._dernier:
            self._notifier(self.etat == "EN_SERVICE", self.etat)
            self._dernier = self.etat

    def fermer(self):
        try:
            self.adaptateur.fermer()
        finally:
            super().fermer()

    def _vider(self):
        self._notifier_transition()
        return super()._vider()


def raccorder_service_t13(supervision, *, retrait, depot, reservations, securite,
                         journal, simulation, horloge, notifier_etat=None):
    if supervision is None:
        raise ValueError("Supervision T13 requise")
    if supervision.service is not None:
        raise ValueError("Gestion de service déjà raccordée")
    adaptateur = AdaptateurServiceT13(retrait=retrait, depot=depot,
        reservations=reservations, securite=securite, simulation=simulation,
        horloge=horloge)
    config = supervision.transport.config
    cible = f"{config.hote}:{config.port}/{config.prefixe}/simulation={simulation}"
    service = _ServiceNotifie(adaptateur, journal, cible=cible, horloge=horloge,
                             notifier_etat=notifier_etat)
    supervision.service = service
    retrait.etat_service = lambda: service.etat
    return service
