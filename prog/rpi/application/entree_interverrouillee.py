"""Raccord T03/T13 ; aucun changement du pilote servo ou du module T03 livré.

L'état du servo est toujours ESTIMÉ. Aucun mouvement au lancement, à l'arrêt
T13, à la fermeture de l'application ou à la réinitialisation. Initialisation
fermée automatiquement dans la séquence d'initialisation confirmée sur le PC
(ou sur demande explicite de l'opérateur dans l'ancien profil de banc).
"""
from threading import RLock
import time

from modules.barriere import CommandeBarriere
from modules.entree import SequenceEntree, EtapeEntree
from modules.depot import EtapeDepot


class BarriereInterverrouillee:
    def __init__(self, *, reelle, autoriser, publier=lambda e: None, fabrique=None):
        self.reelle, self.autoriser, self.publier = reelle, autoriser, publier
        self.fabrique = fabrique or (lambda: CommandeBarriere(simulation=not reelle))
        self.commande, self.erreur, self.interrompue = None, '', False
        self._verrou = RLock()

    @property
    def derniere_raison(self):
        return self.erreur

    def _commander(self, ouvrir, *, intervention=False):
        with self._verrou:
            if self.interrompue and not intervention:
                return False
            if ouvrir:
                permis, raison = self.autoriser()
                if not permis:
                    self.erreur = raison
                    return False
            try:
                if self.commande is None:
                    self.commande = self.fabrique()
                resultat = self.commande.ouvrir() if ouvrir else self.commande.fermer()
                if not resultat:
                    raise RuntimeError(self.commande.derniere_raison)
                self.erreur, self.interrompue = '', False
                self.publier({'type': 'BARRIERE', 'commande': 'OUVRIR' if ouvrir else 'FERMER',
                              'reelle': self.reelle, 'position': 'ESTIMEE'})
                return True
            except Exception as e:
                self.erreur = str(e)
                self.interrompue = True
                self.publier({'type': 'BARRIERE_ERREUR', 'erreur': self.erreur})
                return False

    def ouvrir(self):
        return self._commander(True)

    def fermer(self):
        return self._commander(False)

    def fermer_sur_intervention(self):
        return self._commander(False, intervention=True)

    def mettre_a_jour(self):
        with self._verrou:
            if self.commande is not None and not self.interrompue:
                self.commande.mettre_a_jour()

    def est_ouverte(self):
        with self._verrou:
            return None if self.commande is None or self.interrompue else self.commande.est_ouverte()

    def liberer(self):
        with self._verrou:
            self.interrompue = True
            commande, self.commande = self.commande, None
            if commande is not None:
                try:
                    commande.liberer()
                except Exception as e:
                    self.erreur = str(e)
            self.publier({'type': 'BARRIERE_STOP', 'position': 'INCONNUE',
                          'erreur': self.erreur})


class EntreeInterverrouillee(SequenceEntree):
    def __init__(self, barriere, depot, *, autoriser, capteurs, rampe_reelle,
                 injecter, publier=lambda e: None, delai_total=120., moteurs_reels=False):
        super().__init__(barriere, depot)
        self.autoriser, self.capteurs = autoriser, capteurs
        self.rampe_reelle, self.injecter, self.publier = rampe_reelle, injecter, publier
        self._controle = RLock()
        self._billets = set()
        self.terminees = set()
        self.active, self.incident, self._fermeture = False, '', False
        self._passage_observe = False
        self._compteur_source = None
        self._debut = None
        # Adaptation et intégration : Sedrick Noiseux. Les mouvements réels
        # mesurés jusqu'à 43 s exigent un budget distinct du banc virtuel.
        self.delai_total, self.moteurs_reels = delai_total, moteurs_reels

    def preparer(self, transaction, place):
        with self._controle:
            if self.active and self.transaction_id != transaction:
                raise RuntimeError('Entrée déjà active')
            if not self.active:
                self._passage_observe = False
            self.active = True
            self.transaction_id, self.place = transaction, place
            self._debut = time.monotonic()
            self.publier({'type': 'DEPOT_PREPARE', 'numero': transaction, 'place': place})

    def traiter_trame(self, ident, data):
        d = bytes(data)
        if ident == 0x310 and len(d) == 3 and d[0] == 0 and d[1] in (0, 1):
            compteur = d[2]
        elif ident == 0x311 and len(d) == 3 and d[0] in (0, 1) and d[2] == 1:
            compteur = d[1]
        else:
            return
        with self._controle:
            if self._compteur_source is not None:
                delta = (compteur - self._compteur_source) % 256
                if delta > 127 or delta == 0 and ident == 0x310:
                    return
            self._compteur_source = compteur
            super().traiter_trame(ident, d)

    def conditions_confirmation(self):
        with self._controle:
            if self.incident or self.active:
                return False, self.incident or 'Une entrée est déjà confirmée'
            if self.barriere.est_ouverte() is not False:
                return False, 'Fermeture estimée de la barrière requise'
            if self.capteurs.presence_rampe() is not True:
                return False, 'Présence IR fraîche devant la barrière requise'
            return self.autoriser(False)

    def billet_confirme(self, transaction_id, place):
        with self._controle:
            if transaction_id in self._billets:
                return
            if not self.active or (transaction_id, place) != (self.transaction_id, self.place):
                return
            permis, raison = self.autoriser(True)
            if not permis or self.capteurs.presence_rampe() is not True:
                self.interrompre(raison or 'IR entrée non confirmé')
                return
            self._billets.add(transaction_id)  # intention avant I2C ; aucune répétition après erreur
            super().billet_confirme(transaction_id, place)
            if self.etape == EtapeEntree.REFUSEE:
                self.interrompre(self.derniere_raison)

    def _vehicule_sur_rampe(self):
        # Appelé par T03 uniquement après une vraie transition 0x310.
        if self._fermeture or self.incident or self._passage_observe:
            return
        # Sedrick Noiseux : la voiture peut franchir pendant l'ouverture.
        # Mémoriser le passage ; finir l'ouverture avant de fermer et de lancer T11.
        self._passage_observe = True
        self.publier({'type': 'ENTREE', 'etape': 'FRANCHISSEMENT_MEMORISE'})

    def _fermer_apres_passage(self):
        if not self._passage_observe or self._fermeture or self.incident:
            return
        if self.barriere.interrompue or self.barriere.erreur:
            self.interrompre(self.barriere.erreur or 'Barrière interrompue')
            return
        if self.barriere.est_ouverte() is not True:
            return
        # Une présence revenue entre-temps ne permet pas de fermer sur le véhicule.
        if self.capteurs.presence_rampe() is not False:
            return
        permis, raison = self.autoriser(True)
        if not permis:
            self.interrompre(raison)
            return
        if not self.barriere.fermer():
            self.interrompre(self.barriere.derniere_raison)
            return
        self._passage_observe = False
        self._fermeture = True
        self.publier({'type': 'ENTREE', 'etape': 'ATTENTE_FERMETURE_ESTIMEE'})

    def mettre_a_jour(self):
        with self._controle:
            if self.incident:
                return
            if self.active and self.capteurs.presence_rampe() is None:
                self.interrompre('IR entrée périmé ou indisponible')
                return
            super().mettre_a_jour()
            if self.active and self.etape == EtapeEntree.REFUSEE and not self.incident:
                self.interrompre(self.derniere_raison)       # refus après le billet (fourche ou barrière)
                return
            if self.active and self.etape == EtapeEntree.BARRIERE_OUVERTE:
                self._fermer_apres_passage()
            if self._fermeture and self.barriere.est_ouverte() is False:
                permis, raison = self.autoriser(True)
                if not permis:
                    self.interrompre(raison)
                    return
                if not self.depot.vehicule_sur_fourche():   # T11 démarré au billet : fourche déjà sortie
                    self.interrompre(self.depot.derniere_erreur)
                    return
                self._fermeture = False
                self.etape = EtapeEntree.DEPOT_LANCE
                self.publier({'type': 'ENTREE', 'etape': 'T11_REEL' if self.moteurs_reels else 'T11_SIMULE', 'place': self.place})
            if self.active and self.depot.transaction_id == self.transaction_id:
                if self.depot.etape == EtapeDepot.TERMINE:
                    self.terminees.add(self.transaction_id)
                    self.active = False
                    self.publier({'type': 'DEPOT_TERMINE', 'numero': self.transaction_id, 'place': self.place})
                elif self.depot.etape in (EtapeDepot.DEFAUT, EtapeDepot.INTERROMPU):
                    self.interrompre(self.depot.derniere_erreur)
            if self.active and time.monotonic() - self._debut > self.delai_total:
                self.interrompre('Délai entrée/dépôt dépassé ; intervention requise')

    def interrompre(self, raison):
        with self._controle:
            self.incident = self.derniere_raison = raison or 'Arrêt verrouillé'
            self.etape = EtapeEntree.REFUSEE
            self._fermeture = False
            self._passage_observe = False
            self.barriere.liberer()
            self.publier({'type': 'ENTREE_INTERROMPUE', 'raison': self.incident})

    def annuler(self):
        if self.active:
            self.interrompre('Entrée interrompue par l’interface')

    def arreter(self):
        self.barriere.liberer()

    def simuler_ir(self, present):
        if self.rampe_reelle:
            self.publier({'type': 'INJECTION_REFUSEE', 'raison': 'IR rampe réel'})
        else:
            self.injecter('entree' if present else 'avance')
