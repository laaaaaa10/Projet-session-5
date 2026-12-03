"""Parcours complet de banc, T04 réel, T11/T12 réels, moteurs toujours virtuels."""
import json
from pathlib import Path
from queue import Empty

from application.integration_t12 import RaccordementRetrait, VueRetrait
from application.sortie_stationnement import LiberationPlace
from exemples.retrait_paiement_mqtt import RetraitBancMQTT, SupervisionBancPaiement
from modules.demande_retrait import EtapeDemandeRetrait as D


class SupervisionPeripheriques(SupervisionBancPaiement):
    def __init__(self, *args, profil, diagnostic, persistant=False, **kw):
        super().__init__(*args, **kw)
        self.profil, self.diagnostic = profil, diagnostic
        self.persistant = persistant

    def instantane(self):
        etat = super().instantane()
        for a in etat['anomalies']:
            if a['code'] == 'BANC_MATERIEL_SIMULE':
                a['message'] = ('INTÉGRATION SANS MOTEURS : T08/T09/T10 et leur sécurité simulés. ' +
                    ('Données conservées sur le Pi ; périphériques : ' if self.persistant else
                     'Données de test ; périphériques : ') + json.dumps(self.profil, ensure_ascii=False))
        etat.setdefault('diagnostic_service', {})['peripheriques'] = self.diagnostic()
        return etat


class RetraitPeripheriques(RetraitBancMQTT):
    def __init__(self, gestion, *, t04, dossier, simulateur, supervision, commandes,
                 entree, rampe_reelle, admission, reservations, publier=lambda e: None,
                 dossier_journal=None):
        RaccordementRetrait.__init__(self, gestion, t04=t04)
        self.simulateur, self.supervision, self.commandes = simulateur, supervision, commandes
        self.entree, self.rampe_reelle = entree, rampe_reelle
        self.admission, self.reservations, self.admission_active = admission, reservations, False
        self.publier, self._dernier, self._ferme = publier, None, False
        # Adaptation et intégration : Sedrick Noiseux — traces par exécution,
        # paiements et clôtures dans le dossier durable fourni par la borne.
        self.journal = (Path(dossier_journal or dossier) / 'compte_rendu.jsonl').open('x', encoding='utf-8')
        self.liberation = LiberationPlace(gestion.modele, t04, Path(dossier) / 'liberations.sqlite3')
        self.incident = ''
        self.noter('DEBUT', depot='PARCOURS_T03', moteurs='REELS' if simulateur is None else 'SIMULES')

    def demander(self, numero, id_demande):
        with self.admission:
            if self.entree.active or self.entree.incident or self.reservations.instantane_service():
                return VueRetrait(id_demande, numero, 'REFUSE', 'Entrée/dépôt en cours ou interrompu')
            vue = super().demander(numero, id_demande)
            self._admission()
            return vue

    def _admission(self):
        # Instantané mémoire uniquement : les pages Qt ne lisent jamais SQLite T12.
        with self.admission:
            self.admission_active = (self.gestion.occupe or self.gestion.demande.etape in
                (D.DEMANDE, D.ATTENTE, D.PAYE, D.INCERTAIN, D.INTERROMPU))

    def _injecter(self, action):
        if action in ('entree', 'avance', 'sortie') and self.rampe_reelle:
            self.noter('INJECTION_REFUSEE', action=action, raison='IR rampe réel : aucune injection admise')
            return
        if action == 'entree':
            if self.etat_service() != 'EN_SERVICE' or self.entree.active or self.gestion.occupe:
                self.noter('INJECTION_REFUSEE', action=action, raison='Attendre EN_SERVICE sans séquence')
                return
            self.simulateur.moteur.ir_sortie(True)
            self.noter('INJECTION', action=action, simulation=True)
        elif action == 'avance':
            if not self.entree.active or self.entree.barriere.est_ouverte() is not True:
                self.noter('INJECTION_REFUSEE', action=action, raison='Attendre billet confirmé et barrière ouverte estimée')
                return
            self.simulateur.moteur.ir_sortie(False)
            self.noter('INJECTION', action=action, simulation=True)
        elif action == 'intervention' and self.entree.barriere.est_ouverte() is not False:
            self.noter('INJECTION_REFUSEE', action=action, raison='Fermer explicitement la barrière puis attendre')
        else:
            super()._injecter(action)

    def actualiser(self):
        self._actualiser_partenaire()
        for _ in range(8):
            try:
                action = self.commandes.get_nowait()
            except Empty:
                break
            self._injecter(action)
        RaccordementRetrait.actualiser(self)
        self._admission()
        try:
            if self.liberation.actualiser(self.gestion):
                self.noter('PLACE_LIBEREE', place=self.gestion.place, numero=self.gestion.transaction_id)
        except Exception as e:
            self.incident = str(e)
            self.supervision.service.adaptateur._erreur = 'Libération du modèle : ' + self.incident
        vue = self.vue()
        signature = (vue, self.etat_service(), self.supervision.transport.etat)
        if signature != self._dernier:
            self._dernier = signature
            self.noter('ETAT', phase=None if vue is None else vue.phase,
                       message=None if vue is None else vue.message,
                       montant=None if vue is None else vue.montant_centimes,
                       service=self.etat_service(), mqtt=self.supervision.transport.etat[0],
                       clotures=self.clotures())

    def _actualiser_partenaire(self):
        self.simulateur.actualiser()

    def fermer(self):
        if self._ferme:
            return
        self._ferme = True
        try:
            RaccordementRetrait.fermer(self)
            self.noter('FIN', clotures=self.clotures(), incident=self.incident)
        finally:
            self.liberation.fermer()
            self.journal.close()
            self.t04.fermer()
