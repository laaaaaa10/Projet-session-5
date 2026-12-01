"""Raccord T13 -> API publiques T03/T11/T12 ; aucune simulation implicite.

T12/T04/journaux restent dans leur fil propriétaire. actualiser() ne fait PAS
progresser T11/T12 : leurs boucles existantes restent propriétaires du temps.
Les méthodes de sécurité sont fournies explicitement ; aucune ouverture CAN,
aucun GPIO, aucun consommateur supplémentaire des résultats de paiement.
"""
import math
from threading import get_ident
import time

from api.securite_service_t13 import ObservationServiceT13, ResultatRearmementT13
from api.service_t13 import ConditionsService
from modules.demande_retrait import EtapeDemandeRetrait as D
from modules.depot import EtapeDepot as E
from modules.retrait import EtapeRetrait as M


class AdaptateurServiceT13:
    def __init__(self, *, retrait, depot, reservations, securite, simulation,
                 horloge=time.monotonic, fraicheur=1.5):
        if type(simulation) is not bool or fraicheur <= 0 or not math.isfinite(fraicheur):
            raise ValueError("Mode explicite et fraîcheur positive attendus")
        if retrait.gestion is None:
            raise ValueError("GestionRetrait construite et propriétaire T04 requis")
        if not simulation and (getattr(securite, "simulation", None) is not False
                               or getattr(retrait.gestion.can, "simulation", False)):
            raise ValueError("Un partenaire simulé/inconnu ne peut pas certifier le matériel")
        self.retrait, self.depot, self.reservations = retrait, depot, reservations
        self.securite, self.simulation = securite, simulation
        self.horloge, self.fraicheur = horloge, fraicheur
        self._fil = get_ident()
        self._rearmement = None
        self._echec_rearmement = False
        self._erreur = ""
        self._erreur_observation = ""
        self.autoriser_nouvelles(False)

    @property
    def gestion(self):
        return self.retrait.gestion

    def _verifier_fil(self):
        if get_ident() != self._fil:
            raise RuntimeError("Adaptateur T13 appelé hors du fil propriétaire T12/T04")

    def _observer(self):
        self._erreur_observation = ""
        try:
            o = self.securite.observer_service()
            if (not isinstance(o, ObservationServiceT13)
                    or type(o.observe_a) not in (int, float)
                    or not math.isfinite(o.observe_a)
                    or not 0 <= self.horloge() - o.observe_a < self.fraicheur):
                raise ValueError("Observations de sécurité absentes, périmées ou invalides")
            return o
        except Exception as erreur:
            self._erreur_observation = str(erreur)
            return None

    def _transaction(self):
        g, d = self.gestion, self.gestion.demande
        # Lecture du statut T04 par son client T12 ; aucune file T02 consommée.
        if d.etape != D.INCERTAIN:
            d.mettre_a_jour()
        if d.etape == D.INCERTAIN:
            self._erreur = "Paiement incertain : intervention requise"
        sessions = self.reservations.instantane_service()
        creees = [t for t in sessions if t is not None]
        # T03 ne fournit pas l'annulation T04 après création, ni la preuve
        # « billet reçu ». Refuser cette zone d'intégration non couverte.
        if creees and not (self.depot.occupe and
                           all(t == self.depot.transaction_id for t in creees)):
            self._erreur = "Dépôt T03 créé : passage billet/barrière/T11 non raccordé"
        if (g.occupe or d.etape in (D.PAYE, D.INCERTAIN, D.INTERROMPU)
                or self.depot.occupe or creees
                or self.depot.etape in (E.DEFAUT, E.INTERROMPU)):
            return "CONFIRMEE"
        if d.etape in (D.DEMANDE, D.ATTENTE) or sessions:
            return "NON_CONFIRMEE"
        return "AUCUNE"

    def conditions(self):
        self._verifier_fil()
        try:
            transaction = self._transaction()
        except Exception as erreur:
            self._erreur = "État des transactions indisponible : " + str(erreur)
            transaction = "CONFIRMEE"  # jamais une preuve qu'il n'y a rien à terminer
        o = self._observer()
        if o is None:
            return ConditionsService(transaction=transaction, rampe_occupee=True)
        # Une intervention explicite peut autoriser le réarmement du verrou,
        # sans résoudre ni rejouer une transaction financière interrompue.
        verrou_sur = not self.gestion.arbitre.bloque or o.intervention_confirmee is True
        return ConditionsService(
            transaction=transaction, rampe_occupee=o.rampe_occupee is not False,
            defauts_leves=(o.defauts_leves is True and o.barriere_fermee is True
                          and o.parcours_valide is True and verrou_sur
                          and o.reference_verticale is True and o.reference_angulaire is True
                          and type(o.rampe_occupee) is bool and not self._erreur),
            intervention_confirmee=o.intervention_confirmee is True,
            bras_retracte_sur=o.bras_retracte_sur is True,
            reference_verticale=o.reference_verticale is True,
            reference_angulaire=o.reference_angulaire is True)

    def autoriser_nouvelles(self, autoriser):
        self._verifier_fil()
        # Fermer T03 d'abord ; en ouverture T12 doit être prêt avant T03.
        if not autoriser:
            self.reservations.autoriser_nouvelles(False)
        self.gestion.autoriser_nouvelles(autoriser)
        if autoriser:
            self.reservations.autoriser_nouvelles(True)

    def annuler_non_confirmee(self):
        self._verifier_fil()
        try:
            self.reservations.annuler_non_confirmees()
            d = self.gestion.demande
            if d.etape in (D.DEMANDE, D.ATTENTE):
                self.retrait.annuler(d.id_demande)
        except Exception as erreur:
            self._erreur = "Annulation non confirmée : " + str(erreur)
        # Une réponse T04 peut constater un débit déjà terminé. Le gestionnaire
        # T13 relit conditions() après l'annulation pour choisir le bon état.

    def arreter(self):
        self._verifier_fil()
        self._rearmement = None
        self.autoriser_nouvelles(False)
        erreurs = []
        # Après un réarmement sans réponse, T12 reste déjà INTERROMPU et
        # n'émettrait pas de nouvel arrêt. Réaffirmer alors ARRET_RPI : le
        # contrôleur a pu se réarmer malgré la perte de sa réponse finale.
        if self.gestion.etape in (M.INTERROMPU, M.DEFAUT):
            try:
                self.gestion.can.envoyer(0x004, bytes([1, 6, 0]))
            except Exception as erreur:
                erreurs.append(str(erreur))
        # T12 émet l'arrêt prioritaire 0x004 existant. Même s'il échoue,
        # l'arrêt public de T11 et l'annulation des réservations sont tentés.
        for action in (self.gestion.arreter, self.depot.arreter,
                       self.reservations.annuler_non_confirmees):
            try:
                action()
            except Exception as erreur:
                erreurs.append(str(erreur))
                if action == self.gestion.arreter:
                    try:
                        self.gestion.can.envoyer(0x004, bytes([1, 6, 0]))
                    except Exception as e:
                        erreurs.append(str(e))
        if erreurs:
            self._erreur = "Arrêt incomplet : " + " ; ".join(erreurs)

    def actualiser(self):
        self._verifier_fil()
        # La progression est assurée UNE fois par les propriétaires T01/T12.
        # conditions() rafraîchit seulement les observations et le suivi T04.

    def lancer_rearmement(self, identifiant):
        self._verifier_fil()
        self._rearmement, self._echec_rearmement = identifiant, False
        try:
            self.securite.lancer_rearmement(identifiant)
        except Exception as erreur:
            self._erreur = "Réarmement indisponible : " + str(erreur)
            self._echec_rearmement = True

    def resultat_rearmement(self, identifiant):
        self._verifier_fil()
        if identifiant != self._rearmement:
            return None
        if self._echec_rearmement:
            return False
        try:
            r = self.securite.resultat_rearmement(identifiant)
            if r is None:
                return None
            if not isinstance(r, ResultatRearmementT13):
                raise ValueError("Résultat final de réarmement non typé")
            if r.id_commande != identifiant:
                return None  # réponse ancienne ou étrangère, le délai T13 reste actif
            if r.etat in ("ACCEPTE", "EN_COURS"):
                return None
            if r.etat != "TERMINE":
                return False
            c = self.conditions()
            if c.obstacles(intervention=True) or c.rampe_occupee:
                return False
            if self.depot.etape in (E.DEFAUT, E.INTERROMPU):
                if not self.depot.acquitter_defaut():
                    return False
            if not self.gestion.acquitter_intervention():
                return False
            self.autoriser_nouvelles(False)
            self._rearmement = None
            self._erreur = ""
            return True
        except Exception as erreur:
            self._erreur = "Réarmement non confirmé : " + str(erreur)
            return False

    def fermer(self):
        """Ferme les admissions même si les journaux T12 sont déjà fermés."""
        self._verifier_fil()
        self.autoriser_nouvelles(False)
        if self.gestion.occupe or self.depot.occupe:
            self.gestion.arbitre.verrouiller("Fermeture du service T13")
            try:
                self.gestion.can.envoyer(0x004, bytes([1, 6, 0]))
            finally:
                self.depot.arreter()

    def diagnostic(self):
        self._verifier_fil()
        return {"simulation": self.simulation, "sequence": self.gestion.obtenir_etat(),
                "depot": self.depot.obtenir_etat(), "erreur": self._erreur,
                "observation": self._erreur_observation,
                "arrivee_sortie": self.gestion.arrivee_sortie,
                "depart_confirme": self.gestion.depart_confirme}
