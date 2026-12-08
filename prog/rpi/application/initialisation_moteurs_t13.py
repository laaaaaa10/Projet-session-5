"""Initialisation confirmée sur PC, sans contrôle opérateur sur l'écran client.

Intégration : Sedrick Noiseux, 2026-12-08. Une demande = fermeture automatique
de la barrière puis référencement CAN. Aucun mouvement au démarrage du logiciel.
Le journal T13 est écrit avant l'action et déduplique les retransmissions MQTT.
"""
import json
import time
from uuid import uuid4

from commun.t13.protocole import reponse, valider_commande
from application.securite_moteurs import DELAI_ORIGINE


class InitialisationMoteursT13:
    def __init__(self, service, securite, *, session, horloge=time.monotonic):
        self.service, self.securite = service, securite
        self.session, self.horloge = session, horloge
        self.barriere = securite.entree.barriere
        self.demande = None
        self.etape = 'INACTIVE'
        self.message = 'Initialiser depuis le PC : fermeture automatique puis référencement.'
        self._autorisations = {}
        self._echeance = self._arret = None

    @property
    def en_cours(self):
        return self.demande is not None

    def _obstacle(self, *, depart=False):
        if self.service.etat != 'ARRET_VERROUILLE':
            return 'Références déjà établies ou arrêt verrouillé requis avant initialisation.'
        if self.service._attente or self.service.adaptateur.conditions().transaction != 'AUCUNE':
            return 'Transaction en cours ou interrompue : la résoudre avant initialisation.'
        return self._obstacle_can(depart=depart)

    def _obstacle_can(self, *, depart=False):
        s = self.securite
        with s._verrou:
            if depart and (s.origine or s.mouvement):
                return 'Un mouvement est déjà en cours.'
            if not s._hb_frais(disponibles=False) or not s._etats_frais() or not s.boucle_vivante():
                return 'Attendre les trois cartes et leurs états CAN frais.'
            if s.horloge() - s._autre_pi < 1.5:
                return 'Un autre émetteur CAN du Pi est actif.'
            if s.can.presence_rampe() is not False:
                return 'IR de rampe frais, valide et libre requis.'
            if depart and s.etats[0x210][1][2] != 0:
                return 'Rotation différente de 0 : réaligner avant de référencer.'
        return ''

    def instantane(self):
        t = self.horloge()
        self._autorisations = {jeton: valeur for jeton, valeur in self._autorisations.items()
                              if t - valeur[0] < 10 and valeur[1] == self.securite.numero_arret}
        if not self._autorisations or t - max(v[0] for v in self._autorisations.values()) >= 5:
            self._autorisations[uuid4().hex] = (t, self.securite.numero_arret)
        raison = 'Initialisation en cours.' if self.en_cours else self._obstacle(depart=True)
        return {'disponible': True, 'en_cours': self.en_cours, 'autorisee': not raison,
                'session': self.session, 'autorisation': next(reversed(self._autorisations)),
                'etape': self.etape, 'message': self.message, 'obstacle': raison,
                'moteurs_prets': self.securite.pret,
                'barriere_fermee_estimee': self.barriere.est_ouverte() is False}

    def _memoriser(self, demande, phase, code, message):
        # Réutilise le journal déjà durable de T13. Au redémarrage, une intention
        # ACCEPTÉE devient REFUSÉE/REDEMARRAGE_INTERROMPU ; elle n'est jamais rejouée.
        with self.service.db:
            self.service._memoriser(demande, phase, code, message=message)
        return self.service._vider()

    def traiter(self, demande):
        valider_commande(demande)
        if demande['commande'] != 'INITIALISER_MOTEURS':
            raise ValueError('Commande hors initialisation moteurs')
        ancienne = self.service.db.execute('SELECT demande, resultat FROM commandes WHERE id=?',
                                         (demande['id_commande'],)).fetchone()
        if ancienne:
            if json.loads(ancienne[0]) != demande:
                return [reponse(demande, 'REFUSEE', 'CONFLIT_COMMANDE')]
            resultat = json.loads(ancienne[1])
            resultat['donnees']['deja_traitee'] = True
            return [resultat]
        p = demande['parametres']
        autorisation = self._autorisations.pop(p['autorisation'], None)
        if (p['session'] != self.session or autorisation is None
                or self.horloge() - autorisation[0] >= 10
                or autorisation[1] != self.securite.numero_arret):
            return self._memoriser(demande, 'REFUSEE', 'AUTORISATION_EXPIREE',
                                   'Revenir au PC et confirmer une nouvelle demande à jour.')
        arret_avant = self.securite.numero_arret
        raison = 'Initialisation en cours.' if self.en_cours else self._obstacle(depart=True)
        if raison:
            return self._memoriser(demande, 'REFUSEE', 'INITIALISATION_REFUSEE', raison)
        resultats = self._memoriser(demande, 'ACCEPTEE', 'INITIALISATION_EN_COURS',
                                    'Fermeture automatique de la barrière, puis référencement.')
        self.demande = demande
        self.etape, self.message = 'FERMETURE_BARRIERE', 'Fermeture automatique de la barrière.'
        self._echeance = self.horloge() + 5
        try:
            # Même verrou que la réception des arrêts CAN : l'ordre de fermeture
            # ne peut pas passer après un arrêt reçu entre validation et écriture.
            with self.securite._verrou:
                self._arret = arret_avant
                raison = self._obstacle_can(depart=True)
                if self.securite.numero_arret != self._arret:
                    raison = 'Arrêt reçu avant fermeture : nouvelle confirmation requise.'
                if raison:
                    raise RuntimeError(raison)
                if not self.barriere.fermer_sur_intervention():
                    raise RuntimeError(self.barriere.derniere_raison)
        except Exception as e:
            resultats += self.interrompre(str(e))
        return resultats

    def interrompre(self, raison):
        if not self.en_cours:
            return []
        self.securite.arreter(raison, source='INITIALISATION_PC')
        self.barriere.liberer()
        return self._terminer('REFUSEE', 'INITIALISATION_INTERROMPUE', raison)

    def _terminer(self, phase, code, message):
        demande, self.demande = self.demande, None
        self.etape, self.message = phase, message
        return self._memoriser(demande, phase, code, message)

    def actualiser(self):
        if not self.en_cours:
            return []
        try:
            raison = self._obstacle()
            with self.securite._verrou:
                raison = raison or self._obstacle_can()
                if self.securite.numero_arret != self._arret:
                    raison = self.securite.incident or 'Arrêt reçu pendant l’initialisation.'
                if raison or self.horloge() >= self._echeance:
                    return self.interrompre(raison or 'Initialisation sans confirmation dans le délai prévu.')
                if self.etape == 'FERMETURE_BARRIERE':
                    if self.barriere.interrompue or self.barriere.erreur:
                        return self.interrompre(self.barriere.erreur or 'Barrière interrompue.')
                    if self.barriere.est_ouverte() is False:
                        self.securite.referencer()
                        self.etape, self.message = 'REFERENCEMENT', 'Référencement des moteurs en cours.'
                        self._echeance = self.horloge() + DELAI_ORIGINE
                elif self.securite.origine is None:
                    if not self.securite.pret:
                        return self.interrompre(self.securite.incident or 'Référencement interrompu.')
                    return self._terminer('TERMINEE', 'MOTEURS_INITIALISES',
                        'Barrière fermée (position estimée), moteurs référencés. Réinitialiser puis remettre en service.')
        except Exception as e:
            return self.interrompre(str(e))
        return []
