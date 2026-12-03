"""
entree.py - T03 (RPi) : séquence d'entrée d'un véhicule à la borne.

Relie la confirmation du billet (T05) au rangement (T11) :

  1. billet confirmé       -> T11 démarre : la fourche se déploie, barrière fermée
                           -> fourche prête : la barrière s'ouvre (CommandeBarriere)
  2. véhicule poussé sur la fourche : le détecteur IR commun passe à « absent »
                           -> la barrière se ferme
                           -> T11 soulève et continue le rangement (niveau, position)

Détecteur IR commun devant la barrière (protocole CAN v1.6, §6, STM32 Haut) :
  IR_ENTREE_CHANGEMENT 0x310 : [indice = 0, état 0/1, compteur]   -> transition
  IR_ENTREE_COMPLET    0x311 : [état 0/1, compteur, validité 0/1] -> resynchronisation
Seule une transition 0x310 peut faire avancer la séquence : une
resynchronisation 0x311 met l'état à jour sans créer de transition.

Les trames arrivent dans le fil de réception du ServiceCAN : elles sont
seulement mises en file. Toute action (barrière, T11) se fait dans
mettre_a_jour(), appelée périodiquement par le fil de l'écran.

Projet ESA - 243-557 - Automne 2026
"""
from collections import deque
from enum import Enum
from threading import Lock

from modules.barriere import CommandeBarriere
from modules.stationnement import PLACES_PAR_ETAGE

ID_IR_LECTURE_CMD = 0x302
ID_IR_ENTREE_CHANGEMENT = 0x310
ID_IR_ENTREE_COMPLET = 0x311
IDS_ECOUTES = (ID_IR_ENTREE_CHANGEMENT, ID_IR_ENTREE_COMPLET)
CIBLE_HAUT = 0x02                       # IR_LECTURE_CMD : STM32 Haut seulement


class EtapeEntree(str, Enum):
    INACTIVE = "aucune entrée en cours"
    PREPARATION = "fourche en cours de déploiement, barrière fermée"
    BARRIERE_OUVERTE = "barrière ouverte, en attente du véhicule sur la rampe"
    DEPOT_LANCE = "véhicule sur la rampe, rangement confié à T11"
    REFUSEE = "entrée refusée"


def niveau_position(place):
    """Place 1-14 -> (niveau 1-2, position 1-7), comme dans essai_depot.py."""
    return 1 + (place - 1) // PLACES_PAR_ETAGE, 1 + (place - 1) % PLACES_PAR_ETAGE


class SequenceEntree:
    """Barrière d'entrée + démarrage de T11, pilotés par le détecteur IR commun."""

    def __init__(self, barriere, depot):
        """
        barriere : CommandeBarriere, ou None si le PCA9685 est absent (entrée refusée).
        depot    : GestionDepot (T11) : demarrer(transaction, niveau, position),
                   attend_vehicule, vehicule_sur_fourche(), annuler().
        """
        self.barriere = barriere
        self.depot = depot
        self.vehicule_devant = None     # None inconnu, True présent, False absent
        self.etape = EtapeEntree.INACTIVE
        self.transaction_id = None
        self.place = None
        self.derniere_raison = ""
        self._compteur = None           # dernier compteur 0x310 traité
        self._file = deque()            # (présent ou None, transition) depuis le fil CAN
        self._verrou = Lock()

    # ------------------------------------------------- fil CAN (rien de bloquant)
    def traiter_trame(self, identifiant, donnees):
        """Abonnement ServiceCAN : décode 0x310 / 0x311 et met l'état en file."""
        d = bytes(donnees)
        if identifiant == ID_IR_ENTREE_CHANGEMENT:
            if len(d) != 3 or d[0] != 0 or d[1] not in (0, 1):
                return                                  # trame mal formée : ignorée
            with self._verrou:
                if d[2] == self._compteur:
                    return                              # même événement répété
                self._compteur = d[2]
                self._file.append((d[1] == 1, True))
        elif identifiant == ID_IR_ENTREE_COMPLET:
            if len(d) != 3 or d[0] not in (0, 1) or d[2] not in (0, 1):
                return
            etat = (d[0] == 1) if d[2] == 1 else None   # validité 0 : état inconnu
            with self._verrou:
                self._file.append((etat, False))

    def simuler_ir(self, present):
        """Simulation et tests : même chemin qu'une transition 0x310."""
        with self._verrou:
            self._file.append((bool(present), True))

    # ------------------------------------------------------- fil de l'écran
    def mettre_a_jour(self):
        """À appeler périodiquement (100 ms) : applique les états IR reçus."""
        with self._verrou:
            evenements = list(self._file)
            self._file.clear()
        for present, transition in evenements:
            self.vehicule_devant = present
            if (transition and present is False
                    and self.etape == EtapeEntree.BARRIERE_OUVERTE):
                self._vehicule_sur_rampe()
        if self.etape == EtapeEntree.PREPARATION:
            if self.depot.attend_vehicule:
                self._ouvrir()
            elif not self.depot.occupe:
                self._refuser(getattr(self.depot, "derniere_erreur", "") or "fourche non déployée")
        elif self.etape == EtapeEntree.BARRIERE_OUVERTE and not self.depot.attend_vehicule:
            self.barriere.fermer()
            self._refuser(getattr(self.depot, "derniere_erreur", "") or "rangement interrompu")
        if self.barriere is not None:
            self.barriere.mettre_a_jour()

    def conditions_confirmation(self):
        """Condition T03 de confirmation du dépôt : véhicule devant la barrière.
        Retourne (permis, raison)."""
        if self.etape in (EtapeEntree.PREPARATION, EtapeEntree.BARRIERE_OUVERTE):
            return False, "une entrée est déjà en cours"
        if self.vehicule_devant is None:
            return False, "détecteur IR d'entrée indisponible"
        if not self.vehicule_devant:
            return False, "aucun véhicule détecté devant la barrière"
        return True, ""

    def billet_confirme(self, transaction_id, place):
        """Signal billet_confirme de l'écran (après T05) : T11 déploie la fourche,
        la barrière s'ouvre ensuite (mettre_a_jour)."""
        if self.etape in (EtapeEntree.PREPARATION, EtapeEntree.BARRIERE_OUVERTE):
            return                                      # une seule entrée à la fois
        self.transaction_id, self.place = transaction_id, place
        niveau, position = niveau_position(place)
        if self.barriere is None:
            self._refuser("barrière indisponible")
        elif not self.depot.demarrer(transaction_id, niveau, position):
            self._refuser(getattr(self.depot, "derniere_erreur", "") or "rangement refusé par T11")
        else:
            self.etape = EtapeEntree.PREPARATION
            self.derniere_raison = ""
            print(f"[T03] billet {transaction_id:06d} confirmé : déploiement de la fourche")

    def annuler(self):
        """Abandon de l'entrée en cours : la barrière se referme, T11 rentre la fourche."""
        if self.etape in (EtapeEntree.PREPARATION, EtapeEntree.BARRIERE_OUVERTE):
            if self.etape == EtapeEntree.BARRIERE_OUVERTE:
                self.barriere.fermer()
            self.depot.annuler()
            self.etape = EtapeEntree.INACTIVE
            print("[T03] entrée abandonnée : barrière fermée, fourche rentrée")

    def arreter(self):
        """Fin du programme : barrière fermée puis servo libéré."""
        if self.barriere is not None:
            self.barriere.fermer()
            self.barriere.liberer()

    # ------------------------------------------------------------- interne
    def _ouvrir(self):
        if self.barriere.ouvrir():
            self.etape = EtapeEntree.BARRIERE_OUVERTE
            print("[T03] fourche prête : barrière ouverte")
        else:
            self.depot.annuler()
            self._refuser(self.barriere.derniere_raison or "ouverture de la barrière refusée")

    def _vehicule_sur_rampe(self):
        self.barriere.fermer()
        niveau, position = niveau_position(self.place)
        print("[T03] véhicule sur la fourche : barrière fermée")
        if self.depot.vehicule_sur_fourche():
            self.etape = EtapeEntree.DEPOT_LANCE
            print(f"[T11] dépôt {self.transaction_id:06d} : niveau {niveau}, position {position}")
        else:
            raison = getattr(self.depot, "derniere_erreur", "") or "rangement refusé par T11"
            self._refuser(raison)

    def _refuser(self, raison):
        self.etape = EtapeEntree.REFUSEE
        self.derniere_raison = raison
        print(f"[T03] entrée refusée : {raison}")


def creer_sequence_entree(service_can, depot, simulation=False, verifier_securite=None):
    """Crée la barrière et la séquence d'entrée, abonnée au bus CAN commun.
    Sans PCA9685, la borne démarre quand même : l'entrée est alors refusée."""
    try:
        barriere = CommandeBarriere(simulation=simulation, verifier_securite=verifier_securite)
        barriere.fermer()                               # position sûre au démarrage
    except Exception as erreur:                         # PCA9685 absent, smbus2 manquant...
        print(f"[T03] barrière indisponible : {erreur}")
        barriere = None
    entree = SequenceEntree(barriere, depot)
    service_can.abonner(IDS_ECOUTES, entree.traiter_trame)
    if simulation:
        entree.simuler_ir(True)                         # simulation : voiture déjà devant
    return entree


def demander_etat_ir_entree(service_can):
    """IR_LECTURE_CMD : le STM32 Haut renvoie 0x311 (état actuel du détecteur)."""
    service_can.envoyer(ID_IR_LECTURE_CMD, bytes([CIBLE_HAUT]))
