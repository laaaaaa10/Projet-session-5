#!/usr/bin/env python3
"""Banc matériel T06 -> T07 : présence IR -> DEL, sans activer T12."""
import argparse
from pathlib import Path
import queue
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from communications.can_bus import ServiceCAN

# Répartition du firmware d'essai de William : Bas 1-7, Borne 8-14.
ARRETS_DEFAUTS = {0x001, 0x002, 0x003, 0x004, 0x010, 0x011, 0x012, 0x013}
RECEPTION = list(ARRETS_DEFAUTS) + [0x040, 0x042, 0x043, 0x100, 0x110, 0x120, 0x130,
             0x300, 0x301, 0x340, 0x341, 0x342, 0x7F0, 0x7F1]
CONCURRENTS = {0x040, 0x100, 0x110, 0x120, 0x130, 0x340, 0x7F0, 0x7F1}


class EssaiIRDEL:
    """Un seul propriétaire de la progression et une seule commande DEL en attente."""
    def __init__(self, can, *, intensite=20, horloge=time.monotonic, afficher=print):
        if not 1 <= intensite <= 100:
            raise ValueError("Intensité attendue : 1 à 100 %")
        self.can, self.horloge, self.afficher = can, horloge, afficher
        self.couleur = max(1, round(255 * intensite / 100))
        self.file = queue.Queue(maxsize=256)
        self.debordement = threading.Event()
        self.debut = horloge()
        self.heartbeats = {}
        self.presences = None
        self.compteur = None
        self.confirmes = [None] * 14
        self.attente = None
        self.sequence = 0
        self.lecture = None
        self.derniere_lecture = None
        self.reponses = self.changements = 0
        self.presences_observees = set()
        self.cycles_observes = set()
        self.pret = False
        self.rappel = self.recevoir
        can.abonner(RECEPTION, self.rappel)

    def recevoir(self, ident, data):
        try:
            self.file.put_nowait((self.horloge(), ident, bytes(data)))
        except queue.Full:
            self.debordement.set()

    def fermer(self):
        self.can.desabonner(self.rappel)

    def _trame(self, recu, ident, data):
        if ident in ARRETS_DEFAUTS:
            raise RuntimeError(f"Arrêt ou défaut CAN observé : 0x{ident:03X}")
        if ident in CONCURRENTS:
            raise RuntimeError(
                f"Autre commande/heartbeat RPi observé : 0x{ident:03X}. "
                "Fermer l'application ou la démo concurrente avant de recommencer."
            )
        if ident in (0x042, 0x043):
            if len(data) != 2:
                raise RuntimeError("Heartbeat mal formé")
            self.heartbeats[ident] = recu
        elif ident == 0x301:
            if len(data) != 4 or data[1] & 0xC0 or data[3] != 1:
                raise RuntimeError("T06 Bas : état complet invalide ou non fiable")
            # Exiger une réponse reçue après notre première demande.
            if self.presences is None and (self.lecture is None or recu < self.lecture):
                return
            masque = data[0] | (data[1] << 8)
            etats = [bool(masque & (1 << i)) for i in range(14)]
            if self.presences is not None and (
                    etats != self.presences or data[2] != self.compteur):
                raise RuntimeError("État IR incohérent : changement perdu ou redémarrage possible")
            self.presences, self.compteur = etats, data[2]
            if self.lecture is not None and recu >= self.lecture:
                if recu - self.lecture > 1:
                    raise RuntimeError("Réponse IR reçue après le délai de 1 s")
                self.lecture = None
        elif ident == 0x300:
            if len(data) != 3 or data[0] >= 14 or data[1] not in (0, 1):
                raise RuntimeError("Changement IR mal formé")
            if self.presences is None:
                return
            indice, valeur, compteur = data
            present = bool(valeur)
            if compteur == self.compteur and self.presences[indice] == present:
                return  # doublon identique : aucune commande répétée
            if compteur != (self.compteur + 1) % 256:
                raise RuntimeError("Compteur IR discontinu : essai interrompu")
            self.compteur = compteur
            self.presences[indice] = present
            self.changements += 1
            if present:
                self.presences_observees.add(indice)
            elif indice in self.presences_observees:
                self.cycles_observes.add(indice)
            self.afficher(
                f"IR indice {indice:02d} -> place CAN {indice + 1:02d} : "
                f"{'PRÉSENCE / rouge' if present else 'ABSENCE / vert'}"
            )
        elif ident in (0x341, 0x342) and self.attente is not None:
            seq, indice, present, envoye = self.attente
            if len(data) != 3:
                raise RuntimeError("Réponse DEL mal formée")
            if data[:2] != bytes([seq, indice + 1]) or recu < envoye:
                return
            attendu = 0x341 if indice < 7 else 0x342
            if ident != attendu or data[2] != 1:
                raise RuntimeError(f"Commande DEL refusée ou réponse inattendue : 0x{ident:03X}")
            if recu - envoye > 0.5:
                raise RuntimeError("Réponse DEL reçue après le délai de 500 ms")
            self.confirmes[indice] = present
            self.attente = None
            self.reponses += 1
            self.afficher(
                f"  T07 confirme place CAN {indice + 1:02d} "
                f"{'rouge' if present else 'verte'} (0x{ident:03X})"
            )

    def actualiser(self):
        if self.debordement.is_set():
            raise RuntimeError("File CAN saturée")
        while True:
            try:
                self._trame(*self.file.get_nowait())
            except queue.Empty:
                break
        maintenant = self.horloge()
        # Écouter avant toute émission pour détecter une application concurrente.
        if maintenant - self.debut < 1:
            return
        for ident, nom in ((0x042, "Bas"), (0x043, "Borne")):
            dernier = self.heartbeats.get(ident)
            if dernier is None:
                if maintenant - self.debut < 2:
                    return
                raise RuntimeError(f"Heartbeat {nom} absent")
            if maintenant - dernier > 1.5:
                raise RuntimeError(f"Heartbeat {nom} perdu")
        if self.lecture is not None and maintenant - self.lecture > 1:
            raise RuntimeError("Aucun état IR complet valide dans le délai de 1 s")
        if self.attente is not None and maintenant - self.attente[3] > 0.5:
            raise RuntimeError(f"Réponse DEL manquante pour la place CAN {self.attente[1] + 1}")
        if self.lecture is None and (
                self.derniere_lecture is None or maintenant - self.derniere_lecture >= 2):
            self.lecture = self.derniere_lecture = maintenant
            self.can.envoyer(0x302, bytes([1]))
        if self.presences is None or self.attente is not None:
            return
        for indice, present in enumerate(self.presences):
            if self.confirmes[indice] == present:
                continue
            if self.sequence >= 254:
                raise RuntimeError("254 commandes DEL atteintes : fin du banc sans réemploi des séquences")
            self.sequence += 1
            self.attente = (self.sequence, indice, present, maintenant)
            rouge, vert = (self.couleur, 0) if present else (0, self.couleur)
            self.can.envoyer(0x340, bytes([self.sequence, indice + 1, rouge, vert, 0, 0]))
            return
        if not self.pret:
            self.pret = True
            self.afficher(
                "\n14 consignes DEL confirmées par T07. Vérification visuelle encore requise.\n"
                "Pose puis retire UNE voiture, place par place. Attends 3 s à chaque état.\n"
                "La DEL sous cette place doit passer rouge puis verte, sans changer de place."
            )

    def bilan(self):
        def numeros(indices):
            return ", ".join(str(i + 1) for i in sorted(indices)) or "aucune"
        self.afficher(f"\nBILAN : {self.changements} changement(s) IR ; "
                      f"{self.reponses} réponse(s) DEL corrélée(s).")
        self.afficher("Présence puis absence observées, places CAN : " + numeros(self.cycles_observes))
        self.afficher("Cycle restant à observer : " + numeros(set(range(14)) - self.cycles_observes))
        self.afficher(
            "Ces compteurs ne prouvent pas la correspondance physique : confirmer visuellement les DEL.\n"
            "Les DEL conservent leur dernière consigne ; le suivi IR est maintenant arrêté."
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duree", type=int, default=300, help="durée maximale en secondes (défaut : 300)")
    parser.add_argument("--intensite", type=int, default=20, help="intensité des témoins, 1 à 100 %%")
    args = parser.parse_args(argv)
    if not 1 <= args.duree <= 1800 or not 1 <= args.intensite <= 100:
        parser.error("Durée : 1 à 1800 s ; intensité : 1 à 100 %")
    print("BANC MATÉRIEL : ServiceCAN du projet -> firmware T06/T07 des STM32.")
    print("Rouge = présence IR, vert = absence IR, uniquement pour cet essai.")
    print("Émissions : lecture Bas 0x302 [01] et témoins 0x340.")
    print("Aucun mouvement, heartbeat RPi, paiement, commande de rampe ou état logique modifié.")
    print("Prérequis : arrêter l'application Pi et toute démo STM32 concurrente. Ctrl+C pour terminer.", flush=True)
    bus = ServiceCAN()
    essai = EssaiIRDEL(bus, intensite=args.intensite, afficher=lambda s: print(s, flush=True))
    resultat = 0
    try:
        bus.demarrer()
        fin = time.monotonic() + args.duree
        while time.monotonic() < fin:
            essai.actualiser()
            time.sleep(0.01)
    except KeyboardInterrupt:
        print("\nEssai arrêté par l'opérateur.")
    except Exception as erreur:
        print(f"\nESSAI INTERROMPU : {erreur}", file=sys.stderr)
        resultat = 1
    finally:
        essai.fermer()
        bus.arreter()
        essai.bilan()
    return resultat


if __name__ == "__main__":
    raise SystemExit(main())
