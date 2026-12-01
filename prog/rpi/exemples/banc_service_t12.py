"""Vrais T02/T03/T11/T12/T13, transport MQTT et partenaires matériels simulés."""
from collections import deque
from copy import deepcopy
from dataclasses import replace

from api.securite_service_t13 import ObservationServiceT13, ResultatRearmementT13
from application.acces_comptes import AccesComptes
from application.integration_t12 import RaccordementRetrait, LecteurGardeRetrait
from application.raccordement_service_t13 import raccorder_service_t13
from commun.t13.configuration import ConfigurationMQTT
from commun.t13.protocole import encoder
from commun.t13.transport import MessageMQTT
from exemples.banc_retrait import BancRetrait, CARTE
from modules.lecteur_nfc_rfid import EvenementRFID
from modules.reservation import GestionReservation
from modules.reservations_service_t13 import ReservationsServiceT13
from modules.supervision import SupervisionT13
from pc.client import ClientSupervision
from pc.demandes import JournalDemandes


class TransportServiceSimule:
    """Aucune socket ni connexion broker. Même interface que TransportMQTT."""
    def __init__(self):
        self.config = ConfigurationMQTT("banc.invalid", 1883, "esa/Equipe_1", False)
        self.etat = (True, 1, "")
        self.file, self.publications = deque(), []
        self.pair = None

    def publier(self, nom, contenu, *, retenir=False):
        if not self.etat[0]:
            return False
        self.publications.append((nom, deepcopy(contenu), retenir))
        if self.pair is not None and self.pair.etat[0]:
            self.pair.file.append(MessageMQTT(self.config.topic(nom), encoder(contenu), retenir))
        return True

    def recevoir(self, maximum=8):
        return [self.file.popleft() for _ in range(min(maximum, len(self.file)))]

    def fermer(self):
        self.etat = (False, self.etat[1], "Fermé")


class SecuriteServiceSimulee:
    simulation = True

    def __init__(self, securite, can, horloge):
        self.securite, self.can, self.horloge = securite, can, horloge
        self.retard = 0.
        self.observation_absente = False
        self.demandes = []
        self.resultat = None

    def observer_service(self):
        if self.observation_absente:
            raise RuntimeError("Sécurité du banc indisponible")
        c = self.securite.conditions()
        return ObservationServiceT13(
            observe_a=self.horloge() - self.retard, rampe_occupee=self.can.rampe,
            defauts_leves=c.defauts_leves, intervention_confirmee=c.intervention_confirmee,
            bras_retracte_sur=c.bras_retracte_sur,
            reference_verticale=c.reference_verticale, reference_angulaire=c.reference_angulaire,
            barriere_fermee=c.barriere_fermee, parcours_valide=c.parcours_valide)

    def lancer_rearmement(self, identifiant):
        self.demandes.append(identifiant)
        self.resultat = ResultatRearmementT13(identifiant, "ACCEPTE")

    def resultat_rearmement(self, identifiant):
        return self.resultat

    def intervention(self):
        # Injection MANUELLE de banc, pas une conséquence de REINITIALISER.
        self.can.arrete = False
        self.can.courante = None
        self.can.attentes.clear()
        self.can.niveau = self.can.angle = 0
        self.can.bras = 1
        self.securite.valeurs = replace(self.securite.valeurs, intervention_confirmee=True,
            barriere_fermee=True, defauts_leves=True, bras_retracte_sur=True,
            reference_verticale=True, reference_angulaire=True)


class BancServiceT12(BancRetrait):
    def __init__(self, racine):
        super().__init__(racine)
        self.retrait = RaccordementRetrait(self.t12, t04=self.t04)
        self.reservations = ReservationsServiceT13(GestionReservation(self.modele,
            lambda place, session: 654321, horloge=self.horloge))
        self.securite_service = SecuriteServiceSimulee(self.securite, self.can, self.horloge)
        self.pi, self.pc = TransportServiceSimule(), TransportServiceSimule()
        self.pi.pair, self.pc.pair = self.pc, self.pi
        self.supervision = SupervisionT13(AccesComptes(self.comptes), self.pi, horloge=self.horloge)
        self.notifications = []
        self.service = raccorder_service_t13(self.supervision, retrait=self.retrait,
            depot=self.t11, reservations=self.reservations, securite=self.securite_service,
            journal=self.racine / "service.sqlite3", simulation=True, horloge=self.horloge,
            notifier_etat=lambda permis, etat: self.notifications.append((permis, etat)))
        self.journal_pc = JournalDemandes(self.racine / "pc.sqlite3", "banc-service-t12")
        self.client = ClientSupervision(self.pc, self.journal_pc, horloge=self.horloge)
        self.tour(0)

    def tour(self, secondes=.05, *, surveillance=True):
        restant = secondes
        while True:
            pas = min(.25, restant)
            self.horloge.temps += pas
            if surveillance:
                self.can.surveillance()
            self.client.actualiser()
            self.t04.actualiser()  # seul consommateur des résultats T02
            self.supervision.actualiser()
            self.retrait.actualiser()  # seul appel de progression T12
            self.t11.mettre_a_jour()    # rôle de Services.mettre_a_jour dans T01
            self.client.actualiser()
            restant -= pas
            if restant <= 1e-9:
                break

    def commander(self, action):
        identifiant = self.client.demander(action)
        self.tour(0)
        return identifiant

    def demander_et_confirmer(self, identifiant="retrait-service"):
        assert self.retrait.demander(123456, identifiant).phase == "DEMANDE"
        assert self.retrait.confirmer(identifiant).phase == "VERIFICATION_IR"
        self.tour(0)
        assert self.retrait.vue().phase == "ATTENTE_PAIEMENT"
        return identifiant

    def payer(self):
        class Lecteur:
            def lire(self):
                return [EvenementRFID("ACCEPTE", "Carte simulée", CARTE)]
        self.borne.actualiser(LecteurGardeRetrait(Lecteur(), self.retrait), t04=self.t04)
        self.tour(0)
        self.tour(0)

    def resultat(self, identifiant):
        return next(l["reponse"] for l in self.journal_pc.historique()
                    if l["demande"]["id_commande"] == identifiant)

    def fermer(self):
        try:
            self.retrait.fermer()
        finally:
            self.supervision.fermer()
            self.client.fermer()
