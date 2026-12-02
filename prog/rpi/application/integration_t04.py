"""Unique point de branchement de T04 (transactions et facturation).

creer_module_t04() est appelée une fois par la borne (main.py) ou par le
travailleur Qt (interface/qt/pont_t02.py), avec l'objet T02 de paiement.
Aucune demande de paiement n'est créée ici : T04 ne demande un paiement que
lorsque T12 fige un montant.

module_actif() donne ce même objet aux points de branchement de T01
(interface/src/hardware/raccordements.py) pour T03 (création de la transaction)
et T11 (début de la facturation).
"""

from pathlib import Path
import threading

from api.paiements import InterfacePaiement, ModuleT04

_verrou = threading.Lock()
_actif = None


def _dossier_des_comptes(paiements):
    """Même dossier que comptes.csv de T02 (temporaire en simulation)."""
    try:
        dossier = paiements.comptes.depot.dossier
    except AttributeError:
        return None
    return dossier if isinstance(dossier, (str, Path)) else None


def creer_module_t04(paiements: InterfacePaiement, *, dossier=None) -> ModuleT04 | None:
    """Construit le T04 réel. Sa base SQLite est placée à côté de comptes.csv."""
    global _actif
    from modules.facturation import FacturationT04
    from stockage.comptes_csv import DOSSIER_ACTIF

    if dossier is None:
        dossier = _dossier_des_comptes(paiements) or DOSSIER_ACTIF
    t04 = FacturationT04(paiements=paiements, dossier=dossier)
    with _verrou:
        _actif = t04
    return t04


def module_actif():
    """Le T04 construit par la borne, ou None s'il n'existe pas encore."""
    with _verrou:
        return _actif
