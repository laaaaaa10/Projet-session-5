"""Banc seulement : vrai T04 et préparation financière T12, aucun GestionRetrait.

Le dépôt initial est injecté. PAYE reste en attente : aucune mécanique, sortie
ou clôture n'est fabriquée. Ce raccord n'est jamais chargé par l'application.
"""
from datetime import datetime
import json
from pathlib import Path
import time

from application.integration_t12 import VueRetrait
from modules.demande_retrait import EtapeDemandeRetrait as E, GestionDemandeRetrait
from modules.lecteur_nfc_rfid import numero_badge
from modules.stationnement import EtatPlace, Presence
from stockage.comptes_csv import DOSSIER_ACTIF

CARTE_PAIE = "11008827F9"
CARTE_INSUFFISANTE = "1100823734"


class RetraitPaiementSansMoteurs:
    """API du pont Qt ; seule la préparation financière T12 est instanciée."""
    def __init__(self, t04, dossier, *, stationnement=None, publier=lambda evenement: None,
                 preparer=True, mode_rfid="SIMULE"):
        self.t04, self.publier = t04, publier
        self.dossier = Path(dossier)
        actif = DOSSIER_ACTIF.resolve()
        destination = self.dossier.resolve()
        if destination == actif or actif in destination.parents:
            raise ValueError("Les données actives sont interdites dans ce banc")
        if (Path(t04.chemin_base).resolve().parent != destination
                or Path(t04.paiements.comptes.depot.dossier).resolve() != destination):
            raise ValueError("T02, T04 et le banc doivent partager leur dossier de test")
        if mode_rfid not in ("REEL", "SIMULE"):
            raise ValueError("Mode RFID du banc invalide")
        self.demande = GestionDemandeRetrait(t04, self.dossier / "demandes_banc.sqlite3")
        self.demande.autoriser_nouvelles(True)  # autorisation DU BANC, pas un état T13 réel
        self.numero = None
        self._derniere_vue = None
        self._ferme = False
        self._journal = (self.dossier / "compte_rendu.jsonl").open("x", encoding="utf-8")
        comptes = t04.paiements.comptes
        if preparer:
            # Comptes propres à ce banc. Les données actives ne sont jamais utilisées.
            for ident in (CARTE_PAIE, CARTE_INSUFFISANTE):
                if comptes.consulter_compte(ident) is None:
                    raise ValueError("Les comptes modèles Jason/Lucia sont requis pour ce scénario")
            pauvre = comptes.consulter_compte(CARTE_INSUFFISANTE).solde_centimes
            if pauvre > 100:
                comptes.payer("banc-initialisation-lucia", CARTE_INSUFFISANTE, pauvre - 100)
            self.numero = t04.creer_transaction(10, CARTE_PAIE)
            # Injection explicite d'un dépôt, environ 2 $ au tarif par défaut.
            t04.demarrer_facturation(self.numero, datetime.fromtimestamp(t04.maintenant() - 1141))
            if stationnement is not None:
                stationnement.changer_etat(10, EtatPlace.OCCUPEE)
                stationnement.changer_presence(10, Presence.PRESENT)
        self.soldes_initial = self._soldes()
        self._noter("DEBUT", numero=self.numero, soldes=self.soldes_initial,
                    depot_initial="SIMULE", mecanique="ABSENTE", cloture="NON_EXERCEE",
                    mode_rfid_demande=mode_rfid)

    def _soldes(self):
        return {numero_badge(c.id_uart): c.solde_centimes
                for c in self.t04.paiements.comptes.lister_comptes().values()}

    def _noter(self, type_, **details):
        evenement = {"type": type_, "a_monotone": time.monotonic(), **details}
        self._journal.write(json.dumps(evenement, ensure_ascii=False) + "\n")
        self._journal.flush()
        self.publier(evenement)

    def vue(self, id_demande=None):
        ligne = self.demande.instantane(id_demande)
        if ligne is None:
            return None
        fenetre = json.loads(ligne["fenetre"]) if ligne["fenetre"] else None
        return VueRetrait(ligne["id"], ligne["numero"], ligne["etape"], ligne["message"],
                          None if fenetre is None else fenetre[0],
                          None if fenetre is None else fenetre[2])

    def demander(self, numero, id_demande):
        if not self.demande.demander_retrait(numero, id_demande=id_demande):
            return VueRetrait(id_demande, numero, "REFUSE", self.demande.derniere_erreur)
        return self.vue(id_demande)

    def confirmer(self, id_demande):
        self.demande.confirmer_retrait_et_figer_montant(id_demande)
        return self.vue(id_demande)

    def annuler(self, id_demande):
        self.demande.annuler(id_demande)
        return self.vue(id_demande)

    def lire(self, lecteur):
        for evenement in lecteur.lire():
            if evenement.type != "ACCEPTE":
                yield evenement
            elif self.demande.etape == E.ATTENTE:
                if self.t04.avant_presentation() is True:
                    try:
                        yield evenement
                    finally:
                        self.t04.apres_presentation()
            elif self.demande.etape not in (E.PAYE, E.INCERTAIN, E.INTERROMPU):
                yield evenement

    def actualiser(self):
        self.demande.mettre_a_jour()
        vue = self.vue()
        if vue is not None and vue != self._derniere_vue:
            self._derniere_vue = vue
            self._noter("RETRAIT", id=vue.id_demande, numero=vue.numero, phase=vue.phase,
                        montant=vue.montant_centimes, expire_a=vue.expire_a,
                        message=vue.message, soldes=self._soldes())

    def fermer(self):
        if self._ferme:
            return
        self._ferme = True
        try:
            phase_avant = self.demande.etape
            self.demande.arreter()
            evenements = self.t04.lire_evenements()
            self._noter("FIN", phase_avant_fermeture=None if phase_avant is None else phase_avant.value,
                        soldes_initial=self.soldes_initial, soldes_final=self._soldes(),
                        clotures=sum(e["type"] == "CLOTURE" for e in evenements),
                        transactions=self.t04.lister_transactions(), evenements_t04=evenements)
        finally:
            try:
                self.demande.fermer()
            finally:
                self.t04.fermer()
                self._journal.close()
