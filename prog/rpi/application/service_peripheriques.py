"""Adaptation T13 pour le parcours T03 complet dans le profil sans moteurs.

La sécurité T08/T09/T10 reste explicitement simulée. L'ouverture attendue du
servo pendant une entrée autorisée n'est pas transformée en « barrière fermée ».
"""
from api.service_t13 import ConditionsService
from modules.adaptateur_service_t13 import AdaptateurServiceT13
from modules.arbitrage_mecanique import ArbitreMecanique
from modules.demande_retrait import EtapeDemandeRetrait as D
from modules.depot import EtapeDepot as E
from modules.reservations_service_t13 import ReservationsServiceT13
from modules.stationnement import numero_place


class ArbitreEntree(ArbitreMecanique):
    def __init__(self):
        super().__init__()
        self.depot, self.entree = None, None

    def prendre(self, proprietaire, *, deja_confirmee=False):
        # Un dépôt confirmé avant METTRE_HORS_SERVICE peut encore rejoindre
        # T11, sans rouvrir les admissions générales de T03 ou T12.
        if (proprietaire is self.depot and self.entree is not None
                and self.entree.active and not self.entree.incident):
            deja_confirmee = True
        return super().prendre(proprietaire, deja_confirmee=deja_confirmee)


class ReservationsEntree(ReservationsServiceT13):
    def __init__(self, reservation, *, entree, autoriser, admission):
        super().__init__(reservation)
        self.entree, self.autoriser, self.admission = entree, autoriser, admission

    def reserver_place(self, place, session_id):
        with self.admission:
            permis, raison = self.autoriser(False)
            if not permis:
                self.derniere_raison = raison
                return False
            return super().reserver_place(place, session_id)

    def confirmer_depot(self, session_id):
        # L'enregistrement et la visibilité T13 partagent le verrou de la vue.
        with self._verrou:
            numero = super().confirmer_depot(session_id)
            if numero is not None:
                self.entree().preparer(numero, numero_place(self.place_de(session_id)))
            return numero


class AdaptateurPeripheriques(AdaptateurServiceT13):
    def __init__(self, *args, entree, capteurs, **kw):
        self.entree, self.capteurs = entree, capteurs
        super().__init__(*args, **kw)

    def _transaction(self):
        d = self.gestion.demande
        if d.etape != D.INCERTAIN:
            d.mettre_a_jour()
        if d.etape == D.INCERTAIN:
            self._erreur = 'Paiement incertain : intervention requise'
        sessions = self.reservations.instantane_service()
        connues = self.entree.terminees | {self.entree.transaction_id}
        if any(t is not None and t not in connues for t in sessions):
            self._erreur = 'Dépôt confirmé non suivi par le raccord T03'
        if (self.entree.active or self.entree.incident or self.gestion.occupe
                or d.etape in (D.PAYE, D.INCERTAIN, D.INTERROMPU) or self.depot.occupe
                or self.depot.etape in (E.DEFAUT, E.INTERROMPU)):
            return 'CONFIRMEE'
        if d.etape in (D.DEMANDE, D.ATTENTE) or any(t is None for t in sessions):
            return 'NON_CONFIRMEE'
        return 'AUCUNE'

    def conditions(self):
        self._verifier_fil()
        transaction = self._transaction()
        o = self._observer()
        if o is None:
            return ConditionsService(transaction=transaction, rampe_occupee=True)
        barriere = self.entree.barriere
        ferme_estime = barriere.est_ouverte() is False
        incident = bool(self._erreur or self.entree.incident or barriere.erreur
                        or self.gestion.arbitre.bloque and not o.intervention_confirmee)
        # Une barrière non initialisée bloque la mise en service, sans commander
        # de fermeture et sans inventer une position au démarrage.
        pret = ferme_estime or self.entree.active
        return ConditionsService(transaction=transaction,
            rampe_occupee=self.capteurs.presence_rampe() is not False,
            defauts_leves=(o.defauts_leves and o.parcours_valide
                           and o.reference_verticale and o.reference_angulaire and not incident),
            intervention_confirmee=o.intervention_confirmee and ferme_estime,
            bras_retracte_sur=o.bras_retracte_sur and pret,
            reference_verticale=o.reference_verticale,
            reference_angulaire=o.reference_angulaire)

    def arreter(self):
        if self.entree.active:
            self.entree.interrompre('Arrêt T13 : aucune reprise automatique du dépôt')
        else:
            self.entree.barriere.liberer()
        super().arreter()

    def fermer(self):
        self.entree.barriere.liberer()
        super().fermer()

    def diagnostic(self):
        d = super().diagnostic()
        d['entree'] = {'active': self.entree.active, 'etape': self.entree.etape.value,
                       'incident': self.entree.incident,
                       'barriere_ouverte_estimee': self.entree.barriere.est_ouverte(),
                       'barriere_position_mesuree': False,
                       'ir_rampe': self.capteurs.presence_rampe()}
        return d
