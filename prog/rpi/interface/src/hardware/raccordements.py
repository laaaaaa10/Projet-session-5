"""
raccordements.py

T01 - Points de branchement de T04, appelés par les modules déjà créés par
T01 (même principe que application/integration_t04.py).

Ils ne prennent aucune fausse décision : sans T04, aucune transaction n'est créée.

 Created on: 26 nov. 2026
      Author: Javier Bolduc
"""


def creer_transaction(numero_place, id_uart):
    """TODO(T04) : créer la transaction du dépôt (carte id_uart, place 1 à 14)
    et retourner son numéro (0 à 999 999). None = dépôt refusé."""
    return None


<<<<<<< HEAD
=======
def conditions_confirmation():
    """TODO(T13) : système en service. Retourne (permis, raison).
    Le véhicule devant la barrière (IR d'entrée) est déjà vérifié par T03 (modules/entree.py)."""
    return True, ""


def conditions_barriere():
    """TODO(T13) : ouverture de la barrière permise (aucun arrêt, en service).
    Retourne (permis, raison)."""
    return True, ""


>>>>>>> 4317ff93564a91b78651ac9111a9ba5d5a2a8aa6
def facturation(transaction_id, horodatage):
    """TODO(T04) : début de la facturation, appelé une seule fois par T11
    à la confirmation IR du dépôt."""
