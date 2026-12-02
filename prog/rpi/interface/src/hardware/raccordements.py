"""
raccordements.py

T01 - Points de branchement des tâches non livrées, appelés par les modules
déjà créés par T01 (même principe que application/integration_t04.py).

Chaque fonction appartient à la tâche indiquée. Elles ne prennent aucune
fausse décision : sans T04, aucune transaction n'est créée. Les fonctions
T04 appellent le module construit par application/integration_t04.py.

 Created on: 26 nov. 2026
      Author: Javier Bolduc
"""


def creer_transaction(numero_place, id_uart):
    """T04 : crée la transaction du dépôt (carte id_uart, place 1 à 14) et
    retourne son numéro à six chiffres. None = dépôt refusé (T04 absent ou
    place déjà associée à une transaction)."""
    from application.integration_t04 import module_actif
    t04 = module_actif()
    if t04 is None:
        return None
    return t04.creer_transaction(numero_place, id_uart)


def conditions_confirmation():
    """TODO(T13) : système en service. Retourne (permis, raison).
    Le véhicule devant la barrière (IR d'entrée) est déjà vérifié par T03 (modules/entree.py)."""
    return True, ""


def conditions_barriere():
    """TODO(T13) : ouverture de la barrière permise (aucun arrêt, en service).
    Retourne (permis, raison)."""
    return True, ""


def facturation(transaction_id, horodatage):
    """T04 : début de la facturation, appelé une seule fois par T11 à la
    confirmation IR du dépôt. Sans T04, l'erreur est notée par T11."""
    from application.integration_t04 import module_actif
    t04 = module_actif()
    if t04 is None:
        raise RuntimeError("facturation T04 non raccordée")
    t04.demarrer_facturation(transaction_id, horodatage)
