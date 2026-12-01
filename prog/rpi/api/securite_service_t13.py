"""Contrat T13 avec le propriétaire de la sécurité et du réarmement.

Aucune confirmation matérielle n'est construite ici. Le producteur doit fournir
des observations fraîches, issues des modules propriétaires, et un résultat
FINAL corrélé du réarmement. Une acceptation n'est jamais une fin.
"""
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ObservationServiceT13:
    observe_a: float
    rampe_occupee: bool | None = None
    defauts_leves: bool = False
    intervention_confirmee: bool = False
    bras_retracte_sur: bool = False
    reference_verticale: bool = False
    reference_angulaire: bool = False
    barriere_fermee: bool = False
    parcours_valide: bool = False


@dataclass(frozen=True)
class ResultatRearmementT13:
    id_commande: str
    etat: str  # ACCEPTE, EN_COURS, TERMINE, REFUSE, INTERROMPU, DEFAUT


class InterfaceSecuriteServiceT13(Protocol):
    simulation: bool

    def observer_service(self) -> ObservationServiceT13: ...
    def lancer_rearmement(self, id_commande: str) -> None: ...
    def resultat_rearmement(self, id_commande: str) -> ResultatRearmementT13 | None: ...
