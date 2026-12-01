#!/usr/bin/env python3
"""Guide matériel IR/DEL : une place éclairée, une voiture, des étapes explicites."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import sys
import threading
import time
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from communications.can_bus import ServiceCAN
from outils.essai_ir_del import ARRETS_DEFAUTS, CONCURRENTS, RECEPTION

ETEINT = (0, 0, 0, 0)
SURVEILLES = list(set(RECEPTION) | {0x080, 0x302})
AUTRES_EMETTEURS = CONCURRENTS | {0x080, 0x302}
PHASES_CYCLE = {"POSER", "PRESENCE", "RETIRER", "ABSENCE", "VERTE", "VISUEL"}


class GuideIRDEL:
    """Machine non bloquante ; aucune saisie clavier dans le fil CAN."""
    def __init__(self, can, *, places=range(1, 15), intensite=20, stabilite=3.,
                 delai_etape=180., horloge=time.monotonic, afficher=print, simulation=False):
        places = tuple(places)
        if (not places or len(set(places)) != len(places)
                or any(type(p) is not int or not 1 <= p <= 14 for p in places)):
            raise ValueError("Places distinctes entre 1 et 14 attendues")
        if type(intensite) is not int or not 1 <= intensite <= 100:
            raise ValueError("Intensité : 1 à 100 %")
        if any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0
               for v in (stabilite, delai_etape)):
            raise ValueError("Délais positifs et finis attendus")
        self.can, self.horloge, self.afficher = can, horloge, afficher
        self.simulation = simulation
        self.places, self.stabilite, self.delai_etape = places, stabilite, delai_etape
        valeur = max(1, round(255 * intensite / 100))
        self.bleu, self.rouge, self.vert = (0, 0, valeur, 1), (valeur, 0, 0, 0), (0, valeur, 0, 0)
        self.debut = horloge()
        self.phase, self.phase_depuis, self.generation = "SURVEILLANCE", self.debut, 0
        self.termine, self.erreur, self.arret_operateur = False, "", False
        self.file, self.debordement = queue.Queue(maxsize=256), threading.Event()
        self.heartbeats, self.presences = {}, None
        self.compteur, self.lecture, self.derniere_lecture = None, None, None
        self.vide_depuis = None
        self.confirmes = {p: None for p in range(1, 15)}
        self.souhaites = {p: ETEINT for p in range(1, 15)}
        self.attente, self.sequence = None, 0
        self.index, self.courant = 0, None
        self.candidat, self.stable_depuis = None, None
        self.indices_touches = set()
        self.resultats, self.observations = [], []
        self.reponses = self.changements = self.revision = 0
        self._dernier_compte = None
        self._instruction = "Initialisation : écoute CAN, puis extinction des 14 témoins."
        self._rappel = self.recevoir
        can.abonner(SURVEILLES, self._rappel)
        self.afficher(self._instruction)

    @property
    def place(self):
        return self.places[self.index] if self.index < len(self.places) else None

    def recevoir(self, ident, donnees):
        try:
            self.file.put_nowait((self.horloge(), ident, bytes(donnees)))
        except queue.Full:
            self.debordement.set()

    def fermer(self):
        self.can.desabonner(self._rappel)

    def _phase(self, phase, instruction):
        self.phase, self.phase_depuis = phase, self.horloge()
        self.generation += 1
        self.revision += 1
        self._dernier_compte = None
        self._instruction = instruction
        self.afficher("\n" + instruction)

    def _couleur(self, couleur):
        self.souhaites = {p: couleur if p == self.place else ETEINT for p in range(1, 15)}

    def _del_pretes(self):
        return self.attente is None and self.confirmes == self.souhaites

    def _trame(self, recu, ident, d):
        if ident in ARRETS_DEFAUTS:
            raise RuntimeError(f"Arrêt/défaut CAN 0x{ident:03X} : essai arrêté")
        if ident in AUTRES_EMETTEURS:
            raise RuntimeError(f"Autre émetteur détecté (0x{ident:03X}) : fermer sa démo/application")
        if ident in (0x042, 0x043):
            if len(d) != 2 or d[1] != 1:
                raise RuntimeError(f"Heartbeat non prêt ou invalide : 0x{ident:03X}")
            ancien = self.heartbeats.get(ident)
            if ancien is not None:
                if recu - ancien[0] >= 1.5:
                    raise RuntimeError("Heartbeat revenu après une coupure : recommencer explicitement")
                delta = (d[0] - ancien[1]) % 256
                if delta == 0:
                    return  # une répétition ne rafraîchit pas la preuve de vie
                if delta >= 128:
                    raise RuntimeError("Compteur heartbeat incohérent / redémarrage possible")
            self.heartbeats[ident] = (recu, d[0])
        elif ident == 0x301:
            if len(d) != 4 or d[1] & 0xC0 or d[3] != 1:
                raise RuntimeError("État IR Bas mal formé ou non fiable")
            if self.presences is None and (self.lecture is None or recu < self.lecture):
                return
            masque = d[0] | d[1] << 8
            etats = [bool(masque & (1 << i)) for i in range(14)]
            if self.presences is not None and (etats != self.presences or d[2] != self.compteur):
                raise RuntimeError("État IR contradictoire : événement perdu ou redémarrage")
            self.presences, self.compteur = etats, d[2]
            if self.lecture is not None and recu >= self.lecture:
                if recu - self.lecture >= 1.:
                    raise RuntimeError("Réponse IR trop tardive (1 s)")
                self.lecture = None
            self._suivre_vide(recu)
        elif ident == 0x300:
            if len(d) != 3 or d[0] >= 14 or d[1] not in (0, 1):
                raise RuntimeError("Changement IR mal formé")
            if self.presences is None:
                return
            indice, valeur, compteur = d
            if compteur == self.compteur and self.presences[indice] == bool(valeur):
                return
            if compteur != (self.compteur + 1) % 256:
                raise RuntimeError("Compteur IR discontinu : aucune validation possible")
            if self.presences[indice] == bool(valeur):
                raise RuntimeError("Événement IR annoncé sans changement d'état")
            self.compteur = compteur
            self.presences[indice] = bool(valeur)
            self.changements += 1
            self.revision += 1
            self.observations.append({"a_s": round(recu - self.debut, 3), "indice": indice,
                                      "present": bool(valeur), "compteur": compteur, "phase": self.phase})
            self._suivre_vide(recu)
            if self.phase in PHASES_CYCLE:
                self.indices_touches.add(indice)
                if len(self.indices_touches) > 1:
                    self._phase("AMBIGU", "Plusieurs détecteurs ont changé pendant cette place.\n"
                        "Aucune correspondance validée. Retire la voiture ; r = recommencer, p = passer.")
                elif self.phase == "POSER" and valeur:
                    self.candidat, self.stable_depuis = indice, recu
                    self.courant["indice_observe"] = indice
                    self.courant["compteur_presence"] = compteur
                    self._couleur(self.rouge)
                    ecart = "" if indice == self.place - 1 else (
                        f"\nÉCART : indice attendu {self.place - 1:02d}, observé {indice:02d}. "
                        "On relève le cycle sans modifier la table du projet.")
                    self._phase("PRESENCE", f"IR {indice:02d} : PRÉSENCE. Garde la voiture immobile "
                                f"{self.stabilite:g} s ; DEL rouge demandée." + ecart)
                elif self.phase == "PRESENCE" and not valeur:
                    self.stable_depuis = None
                    self._couleur(self.bleu)
                    self._phase("POSER", "Présence trop courte : repose la voiture sous la DEL bleue.")
                elif self.phase == "RETIRER" and not valeur:
                    self.stable_depuis = recu
                    self.courant["compteur_absence"] = compteur
                    self._phase("ABSENCE", f"IR {indice:02d} : ABSENCE. Laisse la place vide {self.stabilite:g} s.")
                elif self.phase == "ABSENCE" and valeur:
                    self.stable_depuis = None
                    self._phase("RETIRER", "Le véhicule est encore détecté. Retire-le complètement.")
                elif self.phase in ("VERTE", "VISUEL"):
                    self._phase("AMBIGU", "L'IR a changé pendant la confirmation finale.\n"
                                "Retire la voiture ; r = recommencer, p = passer.")
            elif self.phase == "VIDAGE":
                self.afficher("IR encore présents : " + self._indices_presents())
        elif ident in (0x341, 0x342) and self.attente is not None:
            seq, place, couleur, envoye = self.attente
            if len(d) != 3:
                raise RuntimeError("Réponse DEL mal formée")
            if d[:2] != bytes([seq, place]) or recu < envoye:
                return
            if ident != (0x341 if place <= 7 else 0x342) or d[2] != 1:
                raise RuntimeError(f"Consigne DEL {place:02d} refusée ou réponse du mauvais nœud")
            if recu - envoye >= .5:
                raise RuntimeError("Réponse DEL trop tardive (500 ms)")
            self.confirmes[place] = couleur
            self.attente = None
            self.reponses += 1

    def _suivre_vide(self, recu):
        if any(self.presences):
            self.vide_depuis = None
        elif self.vide_depuis is None:
            self.vide_depuis = recu

    def _indices_presents(self):
        return ", ".join(f"{i:02d}" for i, p in enumerate(self.presences or []) if p) or "aucun"

    def _envoyer_del(self, maintenant):
        if self.attente is not None or self.presences is None:
            return
        # Éteindre l'ancienne cible AVANT d'en allumer une autre, même hors ordre 1..14.
        changements = [p for p in range(1, 15) if self.confirmes[p] != self.souhaites[p]]
        changements.sort(key=lambda p: self.souhaites[p] != ETEINT)
        if not changements:
            return
        if self.sequence >= 254:
            raise RuntimeError("254 commandes DEL atteintes : aucun réemploi des séquences")
        place = changements[0]
        self.sequence += 1
        couleur = self.souhaites[place]
        self.attente = (self.sequence, place, couleur, maintenant)
        self.can.envoyer(0x340, bytes([self.sequence, place, *couleur]))

    def _compter(self, maintenant):
        reste = max(0, math.ceil(self.stabilite - (maintenant - self.stable_depuis)))
        if reste and reste != self._dernier_compte:
            self.afficher(f"  Maintenir cet état : encore {reste} s.")
            self._dernier_compte = reste

    def _progresser(self, maintenant):
        if self.phase == "SURVEILLANCE" and self.presences is not None and self._del_pretes():
            self._phase("VIDAGE", "14 témoins éteints : consignes confirmées.\n"
                        "Retire TOUTES les voitures des 14 places. Une seule sera utilisée.\n"
                        "IR encore présents : " + self._indices_presents())
        if self.phase in ("VIDAGE", "SUIVANTE"):
            if not self._del_pretes():
                return
            if self.index == len(self.places):
                self.termine = True
                self._phase("TERMINE", "Parcours terminé. Extinction des témoins confirmée par T07.")
                return
            if self.vide_depuis is None or maintenant - self.vide_depuis < self.stabilite:
                return
            p = self.place
            self.courant = {"place_can": p, "indice_attendu": p - 1, "indice_observe": None,
                            "repere_physique": "", "reperage_confirme": False,
                            "cycle_ir_confirme": False, "couleurs_confirmees": False,
                            "statut": "EN_COURS"}
            self.candidat, self.stable_depuis = None, None
            self.indices_touches.clear()
            self._couleur(self.bleu)
            self._phase("ALLUMAGE", f"PLACE {self.index + 1}/{len(self.places)} — cible DEL CAN {p:02d}.")
        elif self.phase == "ALLUMAGE" and self._del_pretes():
            self._phase("REPERAGE", "[1/4] REPÉRER : une seule DEL de place doit clignoter en BLEU.\n"
                        "o [repère libre] = je la vois ; n = DEL absente/incorrecte ; p = passer.\n"
                        "Exemple : o étage du haut, près du poteau. Ne pose pas encore la voiture.")
        elif self.phase == "PRESENCE":
            self._compter(maintenant)
            if maintenant - self.stable_depuis >= self.stabilite and self._del_pretes():
                self._phase("RETIRER", f"[3/4] RETIRER : présence stable confirmée sur IR {self.candidat:02d}.\n"
                            "La même DEL doit être ROUGE. Retire maintenant la voiture.")
        elif self.phase == "ABSENCE":
            self._compter(maintenant)
            if maintenant - self.stable_depuis >= self.stabilite:
                self.courant["cycle_ir_confirme"] = True
                self._couleur(self.vert)
                self._phase("VERTE", "Absence stable confirmée ; DEL verte demandée.")
        elif self.phase == "VERTE":
            if any(self.presences):
                self._phase("AMBIGU", "Présence réapparue avant validation. r = recommencer, p = passer.")
            elif self._del_pretes():
                self._phase("VISUEL", "[4/4] CONFIRMER : la MÊME DEL a fait BLEU → ROUGE → VERT,\n"
                            "et la voiture était bien sur la place qu'elle indique ?\n"
                            "o = oui ; n [remarque] = non ; r = recommencer ; q = quitter.")

    def actualiser(self):
        if self.termine:
            return
        try:
            if self.debordement.is_set():
                raise RuntimeError("File CAN saturée")
            for _ in range(256):
                try:
                    self._trame(*self.file.get_nowait())
                except queue.Empty:
                    break
            maintenant = self.horloge()
            if maintenant - self.debut < 1.:
                return
            for ident, nom in ((0x042, "Bas"), (0x043, "Borne")):
                h = self.heartbeats.get(ident)
                if h is None:
                    if maintenant - self.debut < 2.:
                        return
                    raise RuntimeError(f"Heartbeat {nom} absent")
                if maintenant - h[0] >= 1.5:
                    raise RuntimeError(f"Heartbeat {nom} perdu")
            if self.lecture is not None and maintenant - self.lecture >= 1.:
                raise RuntimeError("Réponse IR complète absente (1 s)")
            if self.attente is not None and maintenant - self.attente[3] >= .5:
                raise RuntimeError(f"Réponse DEL absente pour CAN {self.attente[1]:02d}")
            if maintenant - self.phase_depuis >= self.delai_etape:
                raise RuntimeError(f"Délai de l'étape {self.phase} dépassé ({self.delai_etape:g} s)")
            if self.lecture is None and (self.derniere_lecture is None
                                       or maintenant - self.derniere_lecture >= 2.):
                self.lecture = self.derniere_lecture = maintenant
                self.can.envoyer(0x302, bytes([1]))
            self._progresser(maintenant)
            if not self.termine:
                self._envoyer_del(maintenant)
        except Exception as erreur:
            self.interrompre(str(erreur))

    def saisir(self, texte, *, generation=None):
        if self.termine:
            return
        mots = texte.strip().split(maxsplit=1)
        touche = mots[0].lower() if mots else ""
        remarque = mots[1] if len(mots) == 2 else ""
        if touche == "q":
            self.interrompre("Arrêt demandé par l'opérateur", operateur=True)
            return
        if generation is not None and generation != self.generation:
            self.afficher("Saisie d'une ancienne étape ignorée. Réponds à l'instruction actuelle.")
            return
        if touche in ("i", "?"):
            self.afficher(self._instruction)
        elif touche in ("p", "n") and self.courant is not None:
            self._conclure("PASSE" if touche == "p" else "VISUEL_NON_CONFIRME", remarque)
        elif touche == "r" and self.courant is not None:
            self.courant = None
            self._couleur(ETEINT)
            self._phase("VIDAGE", "Reprise de cette place : retire la voiture et attends le bleu.")
        elif touche == "o" and self.phase == "REPERAGE":
            if any(self.presences):
                self.afficher("Retire d'abord toute voiture des places, puis réponds o.")
                return
            self.courant["reperage_confirme"] = True
            self.courant["repere_physique"] = remarque
            self.indices_touches.clear()
            self._phase("POSER", f"[2/4] POSER : place UNE voiture sur la place indiquée par la DEL bleue.\n"
                        f"Garde-la immobile. L'IR réellement observé sera relevé ; stabilité {self.stabilite:g} s.")
        elif touche == "o" and self.phase == "VISUEL":
            self.courant["couleurs_confirmees"] = True
            self._conclure("CONFORME" if self.candidat == self.place - 1 else "ECART_A_VALIDER", remarque)
        else:
            self.afficher("Suis l'étape affichée. i = relire ; p = passer ; r = recommencer ; q = quitter.")

    def _conclure(self, statut, remarque):
        self.courant.update(statut=statut, remarque=remarque,
                            termine_a_s=round(self.horloge() - self.debut, 3))
        self.resultats.append(dict(self.courant))
        # Deux témoins associés au même IR ne constituent pas deux places validées.
        comptes = Counter(r["indice_observe"] for r in self.resultats
                          if r["cycle_ir_confirme"] and r["couleurs_confirmees"])
        for r in self.resultats:
            if r["couleurs_confirmees"] and comptes[r["indice_observe"]] > 1:
                r["statut"] = "AMBIGU_IR_REUTILISE"
        self.afficher(f"Résultat DEL {self.place:02d} : {self.resultats[-1]['statut']}.")
        self._couleur(ETEINT)
        self.courant = None
        self.index += 1
        self._phase("SUIVANTE", "Passage à la place suivante : retire toute voiture restante.")

    def interrompre(self, raison, *, operateur=False):
        if self.termine:
            return
        self.termine, self.arret_operateur = True, operateur
        self.erreur = "" if operateur else raison
        self._phase("INTERROMPU", "ESSAI INTERROMPU : " + raison)
        # Aucun nouvel envoi : la dernière couleur peut rester affichée.

    def rapport(self):
        return {"version": 1, "mode": "SIMULATION" if self.simulation else "MATERIEL",
                "integration_principale": False,
                "places_demandees": list(self.places), "phase": self.phase,
                "erreur": self.erreur, "arret_operateur": self.arret_operateur,
                "stabilite_s": self.stabilite, "resultats": self.resultats,
                "en_cours": self.courant, "changements_ir": self.changements,
                "reponses_del": self.reponses, "observations_ir": self.observations,
                "limite": "Relevé de banc avec confirmation visuelle déclarée par l'opérateur. "
                          "Ne configure pas la table du projet et ne valide aucun mouvement."}

    def bilan(self):
        self.afficher("\nBILAN — correspondances observées")
        for r in self.resultats:
            indice = "--" if r["indice_observe"] is None else f"{r['indice_observe']:02d}"
            self.afficher(f"DEL CAN {r['place_can']:02d} : IR {indice} ; {r['statut']} ; "
                          f"repère : {r['repere_physique'] or 'non renseigné'}")
        faits = {r["place_can"] for r in self.resultats}
        restants = [p for p in self.places if p not in faits]
        self.afficher("Sans résultat final : " + (", ".join(map(str, restants)) or "aucune"))
        self.afficher(f"{sum(r['statut'] == 'CONFORME' for r in self.resultats)}/{len(self.places)} "
                      "correspondances attendues confirmées par cycle IR et déclaration visuelle.")
        if self.phase != "TERMINE":
            self.afficher("Les DEL peuvent garder leur dernière consigne ; le suivi est arrêté.")


class JournalGuide:
    """Un nouveau fichier par essai ; ne remplace jamais un résultat antérieur."""
    def __init__(self, chemin):
        self.chemin = Path(chemin).expanduser()
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        with self.chemin.open("x", encoding="utf-8") as fichier:
            fichier.write("{}\n")
        self.debut_utc = datetime.now(timezone.utc).isoformat()
        self.source = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()

    def sauver(self, guide):
        rapport = guide.rapport()
        rapport.update(debut_utc=self.debut_utc, source_sha256=self.source)
        temporaire = self.chemin.with_name(self.chemin.name + "." + uuid4().hex + ".tmp")
        try:
            with temporaire.open("x", encoding="utf-8") as fichier:
                json.dump(rapport, fichier, ensure_ascii=False, indent=2)
                fichier.write("\n")
                fichier.flush()
                os.fsync(fichier.fileno())
            os.replace(temporaire, self.chemin)
        finally:
            temporaire.unlink(missing_ok=True)


class EntreeConsole:
    """La saisie attend dans un fil dédié ; CAN et délais restent surveillés."""
    def __init__(self, guide, flux=sys.stdin):
        self.file = queue.Queue(maxsize=16)
        self.debordement = threading.Event()
        self.guide, self.flux = guide, flux

    def _lire(self):
        while True:
            ligne = self.flux.readline()
            try:
                self.file.put_nowait((self.guide.generation, ligne))
            except queue.Full:
                self.debordement.set()
            if not ligne:
                return

    def demarrer(self):
        threading.Thread(target=self._lire, daemon=True).start()

    def actualiser(self):
        if self.debordement.is_set():
            self.guide.interrompre("Trop de saisies en attente")
        for _ in range(16):
            try:
                generation, ligne = self.file.get_nowait()
            except queue.Empty:
                return
            if not ligne:
                self.guide.interrompre("Terminal fermé", operateur=True)
                return
            self.guide.saisir(ligne, generation=generation)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--places", default=",".join(map(str, range(1, 15))),
                        help="places CAN à parcourir, ex. 3,4,5 (défaut : 1 à 14)")
    parser.add_argument("--intensite", type=int, default=20, help="intensité 1 à 100 %%")
    parser.add_argument("--rapport", type=Path, help="nouveau fichier JSON, jamais écrasé")
    args = parser.parse_args(argv)
    try:
        places = [int(p.strip()) for p in args.places.split(",")]
        if (not places or len(set(places)) != len(places) or any(not 1 <= p <= 14 for p in places)
                or not 1 <= args.intensite <= 100):
            raise ValueError
    except ValueError:
        parser.error("Places distinctes 1 à 14 ; intensité 1 à 100 %")
    chemin = args.rapport or (Path.home() / "esa-essais" /
        f"ir-del-guide-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}.json")
    print("BANC MATÉRIEL GUIDÉ T06/T07 — ServiceCAN et firmware du projet.")
    print("Arrêter l'application Pi et les démos STM32 concurrentes avant cet essai.")
    print("Une voiture ; les 14 places initialement vides. Bas + Borne requis ; rampe non utilisée.")
    print("BLEU clignotant : cible ; ROUGE : présence ; VERT : cycle à confirmer.")
    print("Seuls 0x302 [01] et 0x340 sont émis. Aucun moteur, paiement ni état logique modifié.")
    print("o = confirmer ; n = non ; p = passer ; r = recommencer ; i = relire ; q / Ctrl+C = arrêter.")
    try:
        journal = JournalGuide(chemin)
    except Exception as erreur:
        print(f"Rapport impossible, essai non démarré : {erreur}", file=sys.stderr)
        return 1
    print(f"Rapport : {journal.chemin}", flush=True)
    bus = ServiceCAN()
    guide = GuideIRDEL(bus, places=places, intensite=args.intensite,
                      afficher=lambda t: print(t, flush=True))
    entree = EntreeConsole(guide)
    try:
        journal.sauver(guide)
        bus.demarrer()
        entree.demarrer()
        revision = guide.revision
        while not guide.termine:
            guide.actualiser()
            entree.actualiser()
            if guide.revision != revision:
                journal.sauver(guide)
                revision = guide.revision
            time.sleep(.01)
    except KeyboardInterrupt:
        guide.interrompre("Ctrl+C", operateur=True)
    except Exception as erreur:
        guide.interrompre(str(erreur))
    finally:
        guide.fermer()
        try:
            bus.arreter()
        finally:
            guide.bilan()
            try:
                journal.sauver(guide)
                print(f"Rapport enregistré : {journal.chemin}")
            except Exception as erreur:
                print(f"ÉCHEC d'enregistrement du rapport final : {erreur}", file=sys.stderr)
                return 1
    if guide.erreur:
        return 1
    if guide.arret_operateur or any(r["statut"] != "CONFORME" for r in guide.resultats):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
