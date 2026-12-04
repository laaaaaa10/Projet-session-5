"""
etats_ir.py - T06 (RPi) : états physiques des détecteurs IR.

Document maître v0.5, T06 « Raspberry Pi — états physiques » :
  - recevoir les états des détecteurs et distinguer présent, absent et inconnu ou non fiable ;
  - les fournir à T03, T11 et T12 sans décider seul de l'état logique des réservations.

Ce module ne touche qu'à la PRÉSENCE PHYSIQUE (ModeleStationnement.changer_presence) et à
l'état de la rampe. Il ne change jamais l'état logique d'une place (libre, réservée...).

Protocole CAN v1.6, section 6 :
  0x300 IR_BAS_CHANGEMENT    BAS  -> RPi  [indice 0-13, état 0/1, compteur]
  0x301 IR_BAS_COMPLET       BAS  -> RPi  [places 0-7 (bit i), places 8-13 (bits 0-5), compteur, validité 0/1]
  0x310 IR_ENTREE_CHANGEMENT HAUT -> RPi  [0, état 0/1, compteur]
  0x311 IR_ENTREE_COMPLET    HAUT -> RPi  [état 0/1, compteur, validité 0/1]
  0x302 IR_LECTURE_CMD       RPi  -> STM32 [cible : 1 BAS, 2 HAUT, 0xFF tous]
  0x042 / 0x041 heartbeats du BAS / du HAUT (toutes les 500 ms)
Indice CAN = numéro de place - 1 (indice 0 = E1.1 ... indice 13 = E2.7).

Règles :
  - un état complet (0x301 / 0x311) valide fixe tous les états du groupe ; avec
    validité 0, le groupe devient INCONNU ;
  - un changement (0x300 / 0x310) est une transition ; un compteur répété est ignoré ;
    un compteur qui saute (événement perdu) ou recule (STM32 redémarré) est appliqué
    et une resynchronisation 0x302 est demandée (au plus une par seconde et par groupe) ;
  - sans heartbeat du BAS (ou du HAUT) pendant 1,5 s, le groupe devient INCONNU ; au
    retour du heartbeat, une lecture 0x302 est demandée ;
  - trame mal formée : ignorée et comptée (aucun état inventé).

Les abonnés (T03, T11, T12, interface) reçoivent un EvenementIR à chaque changement de
présence : transition=True seulement pour 0x300 / 0x310 (vrai passage d'un véhicule),
False pour une resynchronisation ou une perte de fiabilité. Comme dans entree.py, seule
une transition doit faire avancer une séquence.

ATTENTION : les rappels sont appelés dans le fil de réception CAN (voir can_bus.py).

Projet ESA - 243-557 - Automne 2026
Auteur : William MacDonald (T06)
"""
from dataclasses import dataclass
import logging
import threading
import time
from typing import Optional

from modules.stationnement import NB_PLACES, Presence

JOURNAL = logging.getLogger(__name__)

ID_HEARTBEAT_HAUT = 0x041
ID_HEARTBEAT_BAS = 0x042
ID_IR_BAS_CHANGEMENT = 0x300
ID_IR_BAS_COMPLET = 0x301
ID_IR_LECTURE_CMD = 0x302
ID_IR_ENTREE_CHANGEMENT = 0x310
ID_IR_ENTREE_COMPLET = 0x311
IDS_ECOUTES = (ID_HEARTBEAT_HAUT, ID_HEARTBEAT_BAS, ID_IR_BAS_CHANGEMENT, ID_IR_BAS_COMPLET,
               ID_IR_ENTREE_CHANGEMENT, ID_IR_ENTREE_COMPLET)

CIBLE_BAS, CIBLE_HAUT, CIBLE_TOUS = 0x01, 0x02, 0xFF
BAS, RAMPE = "bas", "rampe"                     # groupes de détecteurs
CIBLE_DU_GROUPE = {BAS: CIBLE_BAS, RAMPE: CIBLE_HAUT}

DELAI_HEARTBEAT_S = 1.5                         # 3 périodes de 500 ms, comme sur les STM32
DELAI_RESYNCHRO_S = 1.0                         # au plus une demande 0x302 par seconde et par groupe
MAX_ANOMALIES = 20


@dataclass(frozen=True)
class EvenementIR:
    """Changement de présence physique.

    groupe     : "bas" (places) ou "rampe" (détecteur commun entrée / sortie)
    numero     : 1-14 pour une place, None pour la rampe
    presence   : Presence.PRESENT, ABSENT ou INCONNU
    transition : True seulement pour un changement confirmé (0x300 / 0x310)
    """
    groupe: str
    numero: Optional[int]
    presence: Presence
    transition: bool


def _presence(etat):
    return Presence.PRESENT if etat else Presence.ABSENT


class EtatsIR:
    """États physiques des 14 places et de la rampe, tenus à jour depuis le CAN."""

    def __init__(self, can, modele, *, surveiller_heartbeat=True, horloge=time.monotonic):
        self.can, self.modele, self.horloge = can, modele, horloge
        self.surveiller_heartbeat = surveiller_heartbeat
        self._verrou = threading.RLock()
        # Départ : ce que le modèle contient déjà (INCONNU, ou ABSENT en simulation)
        self._places = {n: modele.presence(n) for n in range(1, NB_PLACES + 1)}
        self._rampe = Presence.INCONNU
        self._valide = {BAS: False, RAMPE: False}
        self._compteur = {BAS: None, RAMPE: None}
        maintenant = horloge()
        self._dernier_heartbeat = {BAS: None, RAMPE: None}
        self._debut = maintenant
        self._heartbeat_perdu = {BAS: False, RAMPE: False}
        self._derniere_demande = {BAS: None, RAMPE: None}
        self._resynchro_voulue = {BAS: False, RAMPE: False}
        self._abonnes = []
        self.trames = {ident: 0 for ident in IDS_ECOUTES}
        self.anomalies = []                     # derniers messages, pour le diagnostic
        self.nb_anomalies = 0
        self.erreur_envoi = ""
        can.abonner(list(IDS_ECOUTES), self.traiter_trame)

    # ------------------------------------------------------------ interface
    def presence(self, numero):
        """Présence physique d'une place (1-14)."""
        with self._verrou:
            return self._places[numero]

    def rampe(self):
        """Présence physique sur la rampe (détecteur commun entrée / sortie)."""
        with self._verrou:
            return self._rampe

    def etats(self):
        """Instantané : {'places': {1: Presence, ...}, 'rampe': Presence, 'valide': {...}}."""
        with self._verrou:
            return {"places": dict(self._places), "rampe": self._rampe,
                    "valide": dict(self._valide)}

    def abonner(self, rappel):
        """rappel(EvenementIR) à chaque changement de présence (fil CAN)."""
        with self._verrou:
            self._abonnes.append(rappel)

    def desabonner(self, rappel):
        with self._verrou:
            self._abonnes = [r for r in self._abonnes if r != rappel]

    def demander_lecture(self, cible=CIBLE_TOUS):
        """IR_LECTURE_CMD 0x302 : les STM32 répondent par 0x301 et/ou 0x311."""
        if cible not in (CIBLE_BAS, CIBLE_HAUT, CIBLE_TOUS):
            raise ValueError(f"cible IR invalide : {cible}")
        maintenant = self.horloge()
        with self._verrou:
            for groupe, c in CIBLE_DU_GROUPE.items():
                if cible in (c, CIBLE_TOUS):
                    self._derniere_demande[groupe] = maintenant
                    self._resynchro_voulue[groupe] = False
        try:
            self.can.envoyer(ID_IR_LECTURE_CMD, bytes([cible]))
            self.erreur_envoi = ""
            return True
        except Exception as erreur:            # bus absent : la borne reste utilisable
            self.erreur_envoi = str(erreur)
            return False

    def mettre_a_jour(self):
        """À appeler périodiquement (boucle de Services) : heartbeats et resynchronisations."""
        maintenant = self.horloge()
        evenements, demandes = [], []
        with self._verrou:
            if self.surveiller_heartbeat:
                for groupe in (BAS, RAMPE):
                    dernier = self._dernier_heartbeat[groupe]
                    reference = self._debut if dernier is None else dernier
                    if (maintenant - reference >= DELAI_HEARTBEAT_S
                            and not self._heartbeat_perdu[groupe]):
                        self._heartbeat_perdu[groupe] = True
                        self._noter(f"heartbeat du {'BAS' if groupe == BAS else 'HAUT'} absent : "
                                    f"{'places' if groupe == BAS else 'rampe'} inconnue(s)")
                        evenements += self._rendre_inconnu(groupe)
            for groupe in (BAS, RAMPE):
                derniere = self._derniere_demande[groupe]
                if (self._resynchro_voulue[groupe] and not self._heartbeat_perdu[groupe]
                        and (derniere is None or maintenant - derniere >= DELAI_RESYNCHRO_S)):
                    demandes.append(CIBLE_DU_GROUPE[groupe])
        self._publier(evenements)
        if len(demandes) == 2:
            self.demander_lecture(CIBLE_TOUS)
        for cible in demandes if len(demandes) == 1 else ():
            self.demander_lecture(cible)

    def diagnostic(self):
        with self._verrou:
            return {"trames": {f"0x{i:03X}": n for i, n in self.trames.items()},
                    "valide": dict(self._valide), "compteurs": dict(self._compteur),
                    "heartbeat_perdu": dict(self._heartbeat_perdu),
                    "anomalies": self.nb_anomalies, "dernieres_anomalies": list(self.anomalies),
                    "erreur_envoi": self.erreur_envoi}

    def arreter(self):
        desabonner = getattr(self.can, "desabonner", None)
        if desabonner is not None:
            desabonner(self.traiter_trame)

    # ------------------------------------------------------------- réception
    def traiter_trame(self, identifiant, donnees):
        """Rappel du ServiceCAN (fil de réception CAN)."""
        d = bytes(donnees)
        maintenant = self.horloge()
        with self._verrou:
            if identifiant in self.trames:
                self.trames[identifiant] += 1
            if identifiant == ID_HEARTBEAT_BAS:
                evenements = self._heartbeat(BAS, maintenant)
            elif identifiant == ID_HEARTBEAT_HAUT:
                evenements = self._heartbeat(RAMPE, maintenant)
            elif identifiant == ID_IR_BAS_COMPLET:
                evenements = self._bas_complet(d)
            elif identifiant == ID_IR_BAS_CHANGEMENT:
                evenements = self._bas_changement(d)
            elif identifiant == ID_IR_ENTREE_COMPLET:
                evenements = self._rampe_complet(d)
            elif identifiant == ID_IR_ENTREE_CHANGEMENT:
                evenements = self._rampe_changement(d)
            else:
                evenements = []
        self._publier(evenements)

    def _heartbeat(self, groupe, maintenant):
        self._dernier_heartbeat[groupe] = maintenant
        if self._heartbeat_perdu[groupe]:
            self._heartbeat_perdu[groupe] = False
            self._resynchro_voulue[groupe] = True      # demandée par mettre_a_jour
        return []

    def _bas_complet(self, d):
        if len(d) != 4 or d[1] & 0xC0 or d[3] not in (0, 1):
            self._noter(f"0x301 mal formée : [{d.hex(' ')}]")
            return []
        self._compteur[BAS] = d[2]
        self._resynchro_voulue[BAS] = False
        if d[3] == 0:
            self._noter("0x301 : STM32 BAS non fiable (validité 0)")
            return self._rendre_inconnu(BAS)
        self._valide[BAS] = True
        masque = d[0] | (d[1] << 8)
        evenements = []
        for numero in range(1, NB_PLACES + 1):
            evenements += self._changer_place(numero, _presence(masque >> (numero - 1) & 1), False)
        return evenements

    def _bas_changement(self, d):
        if len(d) != 3 or d[0] >= NB_PLACES or d[1] not in (0, 1):
            self._noter(f"0x300 mal formée : [{d.hex(' ')}]")
            return []
        if not self._accepter_compteur(BAS, d[2], "0x300"):
            self._doublon(BAS, self._places[d[0] + 1], _presence(d[1]), "0x300")
            return []
        return self._changer_place(d[0] + 1, _presence(d[1]), True)

    def _rampe_complet(self, d):
        if len(d) != 3 or d[0] not in (0, 1) or d[2] not in (0, 1):
            self._noter(f"0x311 mal formée : [{d.hex(' ')}]")
            return []
        self._compteur[RAMPE] = d[1]
        self._resynchro_voulue[RAMPE] = False
        if d[2] == 0:
            self._noter("0x311 : détecteur de la rampe non fiable (validité 0)")
            return self._rendre_inconnu(RAMPE)
        self._valide[RAMPE] = True
        return self._changer_rampe(_presence(d[0]), False)

    def _rampe_changement(self, d):
        if len(d) != 3 or d[0] != 0 or d[1] not in (0, 1):
            self._noter(f"0x310 mal formée : [{d.hex(' ')}]")
            return []
        if not self._accepter_compteur(RAMPE, d[2], "0x310"):
            self._doublon(RAMPE, self._rampe, _presence(d[1]), "0x310")
            return []
        return self._changer_rampe(_presence(d[1]), True)

    # ---------------------------------------------------------------- outils
    def _accepter_compteur(self, groupe, compteur, nom):
        """False pour un doublon ; demande une resynchronisation si un événement manque."""
        ancien = self._compteur[groupe]
        self._compteur[groupe] = compteur
        if ancien is None:
            self._resynchro_voulue[groupe] = True       # aucun état complet reçu encore
            return True
        ecart = (compteur - ancien) % 256
        if ecart == 0:
            return False                                # trame répétée : déjà traitée
        if ecart != 1:
            raison = "recule (STM32 redémarré ?)" if ecart > 127 else f"saute de {ecart}"
            self._noter(f"{nom} : compteur {ancien} -> {compteur}, {raison} : resynchronisation")
            self._resynchro_voulue[groupe] = True
        return True

    def _doublon(self, groupe, connu, recu, nom):
        """Compteur répété : trame déjà traitée, ignorée. Avec un autre état, c'est
        incohérent : on ne choisit pas, on redemande l'état complet."""
        if connu != recu:
            self._noter(f"{nom} : compteur répété avec un autre état : resynchronisation")
            self._resynchro_voulue[groupe] = True

    def _changer_place(self, numero, presence, transition):
        # Le modèle est partagé (T11 et T12 l'écrivent aussi) : on le réaligne même si
        # l'état connu de T06 n'a pas changé ; l'événement ne sort que pour un vrai changement.
        if self.modele.presence(numero) != presence:
            self.modele.changer_presence(numero, presence)
        if self._places[numero] == presence:
            return []
        self._places[numero] = presence
        return [EvenementIR(BAS, numero, presence, transition)]

    def _changer_rampe(self, presence, transition):
        if self._rampe == presence:
            return []
        self._rampe = presence
        return [EvenementIR(RAMPE, None, presence, transition)]

    def _rendre_inconnu(self, groupe):
        self._valide[groupe] = False
        if groupe == RAMPE:
            return self._changer_rampe(Presence.INCONNU, False)
        evenements = []
        for numero in range(1, NB_PLACES + 1):
            evenements += self._changer_place(numero, Presence.INCONNU, False)
        return evenements

    def _noter(self, message):
        self.nb_anomalies += 1
        self.anomalies.append(message)
        del self.anomalies[:-MAX_ANOMALIES]
        JOURNAL.warning("T06 : %s", message)

    def _publier(self, evenements):
        if not evenements:
            return
        with self._verrou:
            abonnes = list(self._abonnes)
        for evenement in evenements:
            for rappel in abonnes:
                try:
                    rappel(evenement)
                except Exception:               # un abonné défaillant ne bloque pas les autres
                    JOURNAL.exception("Erreur dans un abonné T06 (%s)", evenement)


def creer_etats_ir(can, modele, *, simulation=False):
    """Services (T01) : simulation = aucune surveillance des heartbeats (pas de STM32)."""
    return EtatsIR(can, modele, surveiller_heartbeat=not simulation)
