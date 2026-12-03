"""Assemblage de banc : vrai T04/T12/T13 ; mécanique et sécurité simulées.

Aucun deuxième consommateur des résultats T02. Toute progression et toute
injection de l'opérateur restent dans le travailleur Qt propriétaire.
"""
from datetime import datetime
import json
from pathlib import Path
from queue import Empty
import time

from application.integration_t12 import RaccordementRetrait
from commun.t13.transport import TransportMQTT
from exemples.retrait_paiement_sans_moteurs import CARTE_PAIE, CARTE_INSUFFISANTE
from modules.stationnement import EtatPlace, Presence
from modules.supervision import SupervisionT13


class SupervisionBancPaiement(SupervisionT13):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.facturation = self.modele = None

    def instantane(self):
        etat = super().instantane()
        # Corrige le diagnostic du raccord de base pour CET assemblage uniquement.
        etat["anomalies"] = [a for a in etat["anomalies"]
                             if a["code"] not in ("MODULES_NON_RACCORDES", "SIMULATION_SERVICE")]
        etat["anomalies"].append({"code": "BANC_MATERIEL_SIMULE", "message":
            "BANC : T04 réel sur données de test ; CAN, moteurs, IR et sécurité simulés. "
            "Dépôt désactivé. Aucun matériel mécanique validé."})
        if self.facturation is not None:
            etat["disponibilite"]["T04"] = True
            # Exposer seulement les champs nécessaires à la supervision du banc.
            etat["transactions"] = [{k: t[k] for k in ("numero", "place", "etat")}
                                     for t in self.facturation.lister_transactions()]
        if self.modele is not None:
            etat["places"] = [{"id": f"E{(p-1)//7+1}.{(p-1)%7+1}",
                                "logique": self.modele.etat(p).value,
                                "presence": {Presence.PRESENT: True, Presence.ABSENT: False}.get(self.modele.presence(p))}
                               for p in range(1, 15)]
            # Sedrick Noiseux : une ancienne clôture n'est pas une anomalie
            # lorsque la place accueille depuis une nouvelle transaction.
            transactions = self.facturation.lister_transactions() if self.facturation is not None else []
            actives = {t['place'] for t in transactions if t['etat'] not in ('CLOTUREE', 'ANNULEE')}
            if any(t["etat"] == "CLOTUREE" and t['place'] not in actives
                   and self.modele.etat(t["place"]) == EtatPlace.OCCUPEE for t in transactions):
                etat["anomalies"].append({"code": "MODELE_PLACE_NON_LIBERE", "message":
                    "T04 clôturé ; raccord de libération du modèle de places encore absent."})
        return etat


class RetraitBancMQTT(RaccordementRetrait):
    def __init__(self, gestion, *, t04, dossier, simulateur, supervision, commandes,
                 publier=lambda e: None):
        super().__init__(gestion, t04=t04)
        self.simulateur, self.supervision, self.commandes = simulateur, supervision, commandes
        self.publier = publier
        self._dernier = None
        self._ferme = False
        self.journal = (Path(dossier) / "compte_rendu.jsonl").open("x", encoding="utf-8")
        comptes = t04.paiements.comptes
        for carte in (CARTE_PAIE, CARTE_INSUFFISANTE):
            if comptes.consulter_compte(carte) is None:
                raise ValueError("Comptes modèles du banc absents")
        solde = comptes.consulter_compte(CARTE_INSUFFISANTE).solde_centimes
        if solde > 100:
            comptes.payer("banc-initialisation-lucia", CARTE_INSUFFISANTE, solde - 100)
        self.numero = t04.creer_transaction(10, CARTE_PAIE)
        if self.numero is None:
            raise ValueError("Dépôt initial du banc refusé par T04")
        t04.demarrer_facturation(self.numero, datetime.fromtimestamp(t04.maintenant() - 1141))
        gestion.modele.changer_etat(10, EtatPlace.OCCUPEE)
        gestion.modele.changer_presence(10, Presence.PRESENT)
        self.noter("DEBUT", numero=self.numero, depot="SIMULE", materiel="SIMULE", t04="REEL")

    def noter(self, type_, **details):
        e = {"type": type_, "a_monotone": time.monotonic(), **details}
        self.journal.write(json.dumps(e, ensure_ascii=False) + "\n")
        self.journal.flush()
        self.publier(e)

    def clotures(self):
        return sum(e["type"] == "CLOTURE" for e in self.t04.lire_evenements())

    def _injecter(self, action):
        etat = self.etat_service()
        if action == "sortie":
            if self.gestion.etape.value != "ATTENTE_RETRAIT_MANUEL":
                self.noter("INJECTION_REFUSEE", action=action, raison="Attendre le retrait manuel")
                return
            self.simulateur.depart_manuel()
        elif action == "couper":
            self.supervision.transport.fermer()  # ce client Pi seulement ; broker inchangé
        elif action == "reconnecter":
            if not self.supervision.transport.etat[0]:
                ancien = self.supervision.transport
                ancien.fermer()
                self.supervision.transport = TransportMQTT(ancien.config, "pi")
                self.supervision.transport.demarrer()
        elif action == "intervention":
            if etat != "ARRET_VERROUILLE":
                self.noter("INJECTION_REFUSEE", action=action, raison="Arrêt verrouillé requis")
                return
            self.simulateur.intervention()
        elif action == "perte-heartbeats":
            self.simulateur.heartbeats = False
        elif action == "perte-fin-can":
            self.simulateur.confirmer_mouvements = False
        elif action == "fin":
            self.noter("FERMER")  # le GUI ferme ensuite le travailleur normalement
        else:
            self.noter("INJECTION_REFUSEE", action=action, raison="Commande de banc inconnue")
            return
        self.noter("INJECTION", action=action, simulation=True)

    def actualiser(self):
        self.simulateur.actualiser()
        for _ in range(8):
            try:
                action = self.commandes.get_nowait()
            except Empty:
                break
            self._injecter(action)
        super().actualiser()
        vue = self.vue()
        signature = (vue, self.etat_service(), self.supervision.transport.etat)
        if signature != self._dernier:
            self._dernier = signature
            self.noter("ETAT", phase=None if vue is None else vue.phase,
                       montant=None if vue is None else vue.montant_centimes,
                       service=self.etat_service(), mqtt=self.supervision.transport.etat[0],
                       clotures=self.clotures(), place_logique=self.gestion.modele.etat(10).value)

    def fermer(self):
        if self._ferme:
            return
        self._ferme = True
        vue = self.vue()
        try:
            super().fermer()
            self.noter("FIN", phase_avant_fermeture=None if vue is None else vue.phase,
                       clotures=self.clotures(), place_logique=self.gestion.modele.etat(10).value)
        finally:
            self.t04.fermer()
            self.journal.close()
