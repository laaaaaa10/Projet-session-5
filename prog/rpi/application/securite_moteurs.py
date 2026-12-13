"""Supervision du firmware Haut de Javier, sans confirmation mécanique fictive.

Adaptation et intégration : Sedrick Noiseux, 2026-12-03.
050 provoque Home dans ce firmware : réservé à une action LOCALE explicite.
Le réarmement T13 ne fait ensuite qu'acquitter cette intervention terminée.
"""
from threading import RLock
from copy import deepcopy
import logging
import time

from api.mecanique_retrait import ConditionsRetrait
from api.securite_service_t13 import ObservationServiceT13, ResultatRearmementT13
from application.can_moteurs import ETATS, LECTURES

DELAI_MOUVEMENT = 90.0  # maximum observé 42,55 s ; marge, sans attente infinie
DELAI_ORIGINE = 180.0
JOURNAL = logging.getLogger(__name__)


class SecuriteMoteurs:
    simulation = False

    def __init__(self, can, *, horloge=time.monotonic):
        self.can, self.horloge = can, horloge
        self._verrou = RLock()
        self.entree = None
        self.hb, self.etats, self.lectures = {}, {}, {}
        self.mouvement = self.origine = None
        self.pret = self.intervention = False
        self.incident = 'Référencement local requis'
        self._premier_arret = None
        self.numero_arret = 0
        self._prochaine_lecture, self._axe = 0., 0
        self._boucle = horloge()
        self._rearmement = None
        self._autre_pi = float('-inf')
        can.securite = self

    def boucle_vivante(self):
        return self.horloge() - self._boucle < 1.5

    def battement_travailleur(self):
        self._boucle = self.horloge()

    def _hb_frais(self, *, disponibles=True):
        t = self.horloge()
        return all(i in self.hb and t - self.hb[i][0] < 1.5
                   and self.hb[i][2] in ((1, 2) if disponibles else (0, 1, 2, 3))
                   for i in (0x041, 0x042, 0x043))

    def _etats_frais(self):
        return all(i in self.etats and self.horloge() - self.etats[i][0] < 1.5 for i in ETATS)

    def _bloquer(self, raison, *, emettre=True, source='SURVEILLANCE', ident=None, donnees=None):
        # Sedrick Noiseux : conserver le premier déclencheur. Les arrêts T11,
        # T12 et T13 qui suivent ne doivent pas l'effacer ni accuser l'opérateur.
        t = self.horloge()
        self.numero_arret += 1  # invalide aussi une initialisation PC en fermeture de barrière
        premier = self._premier_arret is None
        evenement = {'a_monotone': t, 'type': 'ARRET_MOTEURS', 'raison': raison,
                     'source': source, 'premier': premier, 'emettre_arret': emettre}
        if ident is not None:
            evenement.update(ident=ident, donnees=bytes(donnees).hex(' '))
        if premier:
            evenement['contexte'] = {
                'pret': self.pret, 'origine_en_cours': self.origine is not None,
                'mouvement': None if self.mouvement is None else dict(self.mouvement),
                'age_travailleur_s': round(t - self._boucle, 3),
                'heartbeats': {f'{i:03X}': {'age_s': round(t - v[0], 3),
                    'compteur': v[1], 'etat': v[2]} for i, v in self.hb.items()},
                'etats': {f'{i:03X}': {'age_s': round(t - v[0], 3),
                    'donnees': v[1].hex(' ')} for i, v in self.etats.items()}}
            self._premier_arret = deepcopy(evenement)
        self.pret = self.intervention = False
        self.origine = self.mouvement = None
        self.incident = self._premier_arret['raison']
        if emettre:
            try:
                self.can.port.envoyer(0x004, bytes([1, 6, 0]))
            except Exception as e:
                self.incident += ' ; émission de l’arrêt CAN non confirmée'
                evenement['erreur_emission'] = str(e)
        # La publication suit l'émission d'arrêt et son échec ne doit
        # jamais empêcher le verrouillage ni le traitement des réponses CAN.
        try:
            self.can.port.publier(evenement)
        except Exception:
            JOURNAL.exception('Journalisation de l’arrêt moteur impossible')

    def arreter(self, raison='Arrêt de l’application', *, source='APPLICATION'):
        with self._verrou:
            self._bloquer(raison, source=source)

    def avant_emission(self, ident, d):
        with self._verrou:
            t = self.horloge()
            if ident == 0x004 or ident in LECTURES and d[1] == 0:
                self._bloquer('Commande d’arrêt émise par l’application : nouveau référencement requis',
                              emettre=False, source='CAN_EMIS', ident=ident, donnees=d)
            elif ident == 0x050:
                if self.origine is None or d[0] != self.origine['seq']:
                    raise RuntimeError('050 réservé au référencement opérateur')
            elif ident in LECTURES:
                if d[1] == LECTURES[ident]:
                    self.lectures[(ident + 0x100, d[0])] = t
                    return
                if not self.pret or self.origine or not self._hb_frais() or not self._etats_frais():
                    raise RuntimeError('Mécanique non référencée ou surveillance perdue')
                if self.can.rampe_reelle and self.can.presence_rampe() is None:
                    self._bloquer('IR rampe absent, invalide ou périmé')
                    raise RuntimeError(self.incident)
                if self.entree is None or self.entree.barriere.est_ouverte() is not False or self.entree.incident:
                    raise RuntimeError('Barrière fermée et entrée sans incident requises')
                if self.mouvement is not None:
                    raise RuntimeError('Un mouvement est déjà en cours')
                bras = self.etats[0x220][1][2]
                niveau = self.etats[0x200][1][2]
                if (ident == 0x110 or ident == 0x100 and d[1] == 1) and bras != 1:
                    raise RuntimeError('Bras rétracté requis avant déplacement')
                if ident == 0x100 and d[1] == 4 and niveau == 0:
                    raise RuntimeError('Abaissement interdit au niveau 0')
                attendu = (d[2] if ident == 0x110 or ident == 0x100 and d[1] == 1 else
                           (2 if d[1] == 1 else 1) if ident == 0x120 else niveau)
                self.mouvement = {'id': ident + 0x100, 'seq': d[0], 'attendu': attendu,
                                  'envoye': t, 'accepte': None}

    def recevoir(self, ident, d):
        with self._verrou:
            def bloquer(raison, **kw):
                self._bloquer(raison, source='CAN_RECU', ident=ident, donnees=d, **kw)

            t = self.horloge()
            if ident == 0x040:
                # SocketCAN ne renvoie pas nos propres émissions à ce socket.
                self._autre_pi = t
                bloquer('Autre heartbeat Pi détecté : arrêter la boucle cansend / autre application')
            elif ident in (0x001, 0x002, 0x003, 0x004):
                bloquer(f'Arrêt CAN 0x{ident:03X} [{d.hex(" ")}]', emettre=False)
            elif ident in (0x010, 0x011, 0x012, 0x013):
                if len(d) != 4 or d[2] >= 2:
                    bloquer(f'Défaut CAN 0x{ident:03X} [{d.hex(" ")}]')
            elif ident in (0x041, 0x042, 0x043):
                ancien = self.hb.get(ident)
                if len(d) != 2 or d[1] not in range(5):
                    self.hb.pop(ident, None)
                elif ancien is None or 0 < (d[0] - ancien[1]) % 256 < 128:
                    if ancien and t - ancien[0] >= 1.5 and (self.pret or self.origine):
                        bloquer(f'Heartbeat revenu après coupure 0x{ident:03X}')
                    self.hb[ident] = (t, d[0], d[1])
            elif ident in (0x051, 0x053) and self.origine:
                o = self.origine
                if len(d) == 3 and d[0] == o['seq']:
                    if t > o['debut'] + 1 or d[1:] != bytes([1, 0]):
                        bloquer(f'Référencement refusé/tardif 0x{ident:03X} : {d.hex(" ")}')
                    else:
                        o['acks'].add(ident)
            elif ident in ETATS:
                if len(d) != ETATS[ident] or d[1] not in range(5):
                    if self.pret or self.origine:
                        bloquer('Réponse moteur mal formée')
                    return
                if d[1] in (0, 3, 4) or d[3] != 0:
                    bloquer(f'Moteur refusé/interrompu 0x{ident:03X} : {d.hex(" ")}')
                    return
                cle = (ident, d[0])
                lecture = self.lectures.pop(cle, None) if d[1] == 2 else None
                m = self.mouvement
                commande = m is not None and (ident, d[0]) == (m['id'], m['seq'])
                if commande:
                    limite = m['envoye'] + .5 if m['accepte'] is None else m['accepte'] + DELAI_MOUVEMENT
                    if t > limite:
                        bloquer('Réponse moteur après échéance')
                        return
                    if d[1] == 1 and m['accepte'] is None:
                        m['accepte'] = t
                    elif d[1] == 2:
                        if m['accepte'] is None or d[2] != m['attendu'] or (ident == 0x200 and d[4] != 2):
                            bloquer('Fin moteur sans acceptation ou position incompatible')
                            return
                        self.mouvement = None
                elif d[1] == 1 and self.pret:
                    bloquer('Commande moteur extérieure à cette application')
                    return
                if d[1] == 2 and (commande or lecture is not None and t - lecture <= .5):
                    valide = (d[2] in (0, 1, 2) and d[4] in (0, 2) if ident == 0x200 else
                              d[2] in range(8) if ident == 0x210 else d[2] in (0, 1, 2, 3))
                    if not valide:
                        bloquer('Position moteur inconnue ; vérifier puis référencer')
                        return
                    self.etats[ident] = (t, d)
                    if self.pret and ident == 0x200 and d[4] != 2:
                        bloquer('Référence verticale perdue')

    def referencer(self):
        """Appelé après confirmation locale rotation 0, fourche vide, trajet libre."""
        with self._verrou:
            if self.origine or self.mouvement:
                raise RuntimeError('Mouvement/référencement déjà en cours')
            if self.horloge() - self._autre_pi < 1.5:
                raise RuntimeError('Un autre émetteur de heartbeat Pi est encore actif')
            if not self._hb_frais(disponibles=False) or not self._etats_frais():
                raise RuntimeError('Attendre les trois cartes et leurs états CAN')
            if self.etats[0x210][1][2] != 0:
                raise RuntimeError('Rotation différente de 0 : réaligner et réinitialiser le STM32 Haut')
            if self.entree is None or self.entree.barriere.est_ouverte() is not False or self.can.presence_rampe() is not False:
                raise RuntimeError('Barrière fermée et IR rampe frais indiquant libre requis' if self.can.rampe_reelle
                                   else 'Fermer la barrière et confirmer la rampe libre')
            seq = self.can.arbitre_mecanique.sequence()
            self.origine = {'seq': seq, 'debut': self.horloge(), 'acks': set()}
            self.pret = self.intervention = False
            self._premier_arret = None  # nouvel essai local explicite, jamais au retour d'un heartbeat
            self.incident = 'Vérification des références ; Home si nécessaire'
            try:
                self.can.envoyer(0x050, bytes([seq, 1]))
            except Exception:
                self._bloquer('Échec de la commande de référencement')
                raise

    def actualiser(self):
        with self._verrou:
            t = self.horloge()
            if self.can.rampe_reelle and (self.pret or self.origine):
                presence = self.can.presence_rampe()
                if presence is None:
                    self._bloquer('IR rampe absent, invalide ou périmé')
                elif self.origine and presence:
                    self._bloquer('Rampe occupée pendant le référencement')
            if (self.pret or self.origine) and (not self._hb_frais(disponibles=self.origine is None)
                                               or not self.boucle_vivante()):
                self._bloquer('Surveillance perdue (cartes ou travailleur application)')
            if self.pret and not self._etats_frais():
                self._bloquer('Lectures des états moteurs périmées')
            if self.mouvement and (self.entree.barriere.est_ouverte() is not False or self.entree.incident):
                self._bloquer('Barrière ou entrée non sûre pendant un mouvement')
            m = self.mouvement
            if m and t >= (m['envoye'] + .5 if m['accepte'] is None else m['accepte'] + DELAI_MOUVEMENT):
                self._bloquer('Acceptation ou fin de mouvement manquante')
            o = self.origine
            if o:
                if t > o['debut'] + DELAI_ORIGINE or (t > o['debut'] + 1 and o['acks'] != {0x051, 0x053}):
                    self._bloquer('Référencement sans confirmation ; aucun nouvel essai automatique')
                elif (o['acks'] == {0x051, 0x053} and self._hb_frais() and self._etats_frais()
                      and all(self.etats[i][0] > o['debut'] for i in ETATS)
                      and self.etats[0x200][1][2:] == bytes([0, 0, 2])
                      and self.etats[0x210][1][2] == 0 and self.etats[0x220][1][2] == 1):
                    self.origine = None
                    self.pret = self.intervention = True
                    self.incident = ''
            if t >= self._prochaine_lecture:
                ident, action, param = ((0x100, 2, 0), (0x110, 2, 255), (0x120, 3, 0))[self._axe]
                self._axe = (self._axe + 1) % 3
                self._prochaine_lecture = t + .2
                # Séquence 0 réservée aux lectures ; T11/T12 utilisent 1..254.
                try:
                    self.can.envoyer(ident, bytes([0, action, param]))
                except Exception as e:
                    self._bloquer('Lecture CAN impossible : ' + str(e))
                self.lectures = {k: v for k, v in self.lectures.items() if t - v <= 1.5}

    def observer_service(self):
        # Lire l'arbitre avant notre verrou : l'émission prend les verrous dans
        # cet ordre. Réserver assez de séquences pour finir un retrait complet.
        arbitre = self.can.arbitre_mecanique
        budget = arbitre.sequences_restantes >= 14 or arbitre.proprietaire is not None
        with self._verrou:
            valide = self.pret and self._hb_frais() and self._etats_frais() and self.boucle_vivante()
            bras = self.etats.get(0x220, (0, bytes(4)))[1][2]
            return ObservationServiceT13(self.horloge(), rampe_occupee=self.can.presence_rampe(),
                defauts_leves=valide, intervention_confirmee=valide and self.intervention,
                bras_retracte_sur=valide and bras == 1 and self.mouvement is None,
                reference_verticale=valide, reference_angulaire=valide,
                barriere_fermee=self.entree is not None and self.entree.barriere.est_ouverte() is False,
                parcours_valide=valide and budget)

    def conditions(self):
        o = self.observer_service()
        return ConditionsRetrait(**{n: getattr(o, n) for n in ConditionsRetrait.__dataclass_fields__})

    def lancer_rearmement(self, id_commande):
        # Pas de 050 ici : Javier peut y lancer un Home, contrairement au simple reset T13.
        o = self.observer_service()
        if not (o.defauts_leves and o.intervention_confirmee and o.bras_retracte_sur
                and o.barriere_fermee and o.rampe_occupee is False):
            raise RuntimeError('Effectuer le référencement local avant Réinitialiser')
        self._rearmement = id_commande

    def resultat_rearmement(self, id_commande):
        if id_commande != self._rearmement:
            return None
        o = self.observer_service()
        return ResultatRearmementT13(id_commande, 'TERMINE' if o.defauts_leves and o.intervention_confirmee else 'DEFAUT')

    def diagnostic(self):
        with self._verrou:
            return {'pret': self.pret, 'incident': self.incident, 'origine_en_cours': self.origine is not None,
                    'premier_arret': deepcopy(self._premier_arret),
                    'etats': {f'{i:03X}': {'valeur': d[2], 'age_s': round(self.horloge() - t, 2)}
                              for i, (t, d) in self.etats.items()},
                    'rampe': 'IR_CAN_REEL' if self.can.rampe_reelle else 'CONFIRMATION_OPERATEUR',
                    'presence_rampe': self.can.presence_rampe(), 'rotation': 'COMPTAGE_PAS_ORIGINE_MANUELLE',
                    'bras': 'POSITION_ESTIMEE_PAR_DUREE', 'delai_mouvement_s': DELAI_MOUVEMENT}
