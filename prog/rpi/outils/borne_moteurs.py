"""Assemblage de la borne : moteurs CAN réels, rampe CAN ou opérateur.

Adaptation et intégration : Sedrick Noiseux, 2026-12-03.
Réutilise les propriétaires T02/T04/T11/T12/T13 et le stockage de la borne.
Aucun simulateur STM32 n'est démarré dans ce profil.
"""
from pathlib import Path

from PyQt6.QtWidgets import QFrame, QGridLayout, QLabel, QPushButton, QMessageBox
from PyQt6.QtCore import Qt

from application.can_moteurs import CanMoteurs, PortMoteurs
from application.entree_interverrouillee import BarriereInterverrouillee, EntreeInterverrouillee
from application.observations_peripheriques import ObservationsIR, TABLE_IR_VALIDEE
from application.raccordement_service_t13 import _ServiceNotifie
from application.retrait_moteurs import RetraitMoteurs, SupervisionMoteurs
from application.securite_moteurs import SecuriteMoteurs, DELAI_MOUVEMENT
from application.initialisation_moteurs_t13 import InitialisationMoteursT13
from application.service_peripheriques import AdaptateurPeripheriques, ArbitreEntree
from communications.can_bus import ServiceCAN
from commun.t13.transport import TransportMQTT
from modules.demande_retrait import GestionDemandeRetrait
from modules.depot import creer_gestion_depot
from modules.retrait import creer_gestion_retrait
from modules.stationnement import Presence
from outils.essai_peripheriques import BancPeripheriques


class BorneMoteurs(BancPeripheriques):
    moteurs_reels = True

    def __init__(self, dossier, *, port=None, **kw):
        super().__init__(dossier, port=port or PortMoteurs(ServiceCAN()), **kw)
        # Services garde l'assemblage des périphériques/lecteur injectés, mais
        # son démarrage matériel ne construit aucun simulateur ni bus virtuel.
        self.services.simulation = False
        self.pont.simulation = not self.rfid_reel
        self.services.heartbeat.etat = self._etat_heartbeat
        self.profil.update(moteurs_securite='CAN_REEL_POSITION_ESTIMEE',
                           IR_rampe='REEL' if self.rampe_reelle else 'CONFIRMATIONS_OPERATEUR')
        # Sedrick : la borne finale présente uniquement le parcours client.
        # Les sécurités CAN/IR et la commande d'arrêt T13 restent actives.
        if not self.interface_client:
            self.bouton_operateur.setText('Opérateur / moteurs')
            self.bouton_arret = QPushButton('ARRÊT', self.ecran)
            self.bouton_arret.setStyleSheet('background:#a52121;color:white;font-size:18px;font-weight:bold')
            self.bouton_arret.clicked.connect(lambda: self.injecter('arret'))
            self._positionner_operateur()

    def _creer_can(self, **_):
        self.can_mixte = CanMoteurs(self.port, rampe_reelle=self.rampe_reelle)
        self.can_mixte.arbitre_mecanique = ArbitreEntree()
        self.securite_moteurs = SecuriteMoteurs(self.can_mixte)
        return self.can_mixte

    def _creer_depot(self, can, modele, facturation):
        for p in range(1, 15):
            modele.changer_presence(p, Presence.INCONNU)
        self.capteurs = ObservationsIR(can, modele)
        depot = creer_gestion_depot(can, modele, facturation, delai_acceptation_s=.5,
            delai_mouvement_s=DELAI_MOUVEMENT, delai_ir_s=30, resultats_stricts=True,
            table_ir=lambda niveau, position: TABLE_IR_VALIDEE[(niveau - 1) * 7 + position])
        can.arbitre_mecanique.depot = depot
        return depot

    def _autoriser_entree(self, deja_confirmee=False):
        if not deja_confirmee and self.can_mixte.arbitre_mecanique.sequences_restantes < 14:
            return False, 'Budget de séquences CAN insuffisant : fermer et relancer la borne avant un nouveau dépôt'
        # Sedrick Noiseux : T13 est actualisé dans un autre fil. Ce témoin est
        # invalidé dès le défaut CAN. Ne pas appeler observer_service ici :
        # l'appelant peut détenir le verrou barrière, pris aussi depuis sécurité.
        if not self.securite_moteurs.pret:
            return False, 'Références moteurs ou surveillance CAN non confirmées'
        return super()._autoriser_entree(deja_confirmee)

    def _creer_entree(self, can, depot, **_):
        barriere = BarriereInterverrouillee(reelle=self.barriere_reelle,
            autoriser=lambda: self._autoriser_entree(True), publier=self.tracer,
            fabrique=self._fabrique_barriere)
        entree = EntreeInterverrouillee(barriere, depot, autoriser=self._autoriser_entree,
            capteurs=self.capteurs, rampe_reelle=self.rampe_reelle, injecter=self.injecter,
            publier=self.tracer, delai_total=600, moteurs_reels=True)
        can.abonner([0x310, 0x311], entree.traiter_trame)
        can.arbitre_mecanique.entree = entree
        self.securite_moteurs.entree = entree
        return entree

    def _creer_simulateur(self, **_):
        raise RuntimeError('Simulateur moteur interdit dans le profil réel')

    def _creer_supervision(self, comptes):
        transport = TransportMQTT(self.configuration, 'pi')
        self.supervision = SupervisionMoteurs(comptes, transport, periode=.5,
            profil=self.profil, diagnostic=self.diagnostic, persistant=self.persistant)
        transport.demarrer()
        return self.supervision

    def _creer_retrait(self, t04, *, dossier, can, stationnement, depot, t13):
        self.t04 = t04
        if self.journal_entrees is not None:
            self.incidents_reprise = self.journal_entrees.restaurer(stationnement, t04.lister_transactions())
        demande = GestionDemandeRetrait(t04, Path(dossier) / 'demandes.sqlite3')
        gestion = creer_gestion_retrait(can, stationnement, t04, demande=demande,
            securite=self.securite_moteurs, journal=Path(dossier) / 'mecanique.sqlite3',
            table_ir=TABLE_IR_VALIDEE, ordre_sortie='elevation_rotation',
            delai_mouvement=DELAI_MOUVEMENT, delai_ir=30, sortie_operateur=not self.rampe_reelle)
        self.retrait = RetraitMoteurs(gestion, t04=t04, dossier=dossier,
            securite=self.securite_moteurs, supervision=t13, commandes=self.commandes,
            entree=self.services.entree, rampe_reelle=self.rampe_reelle, publier=self.file.put,
            admission=self.admission, reservations=self.services.reservation, dossier_journal=self.dossier)
        t13.facturation, t13.modele = t04, stationnement
        adaptateur = AdaptateurPeripheriques(retrait=self.retrait, depot=depot,
            reservations=self.services.reservation, securite=self.securite_moteurs,
            simulation=False, entree=self.services.entree, capteurs=self.capteurs)
        if self.incidents_reprise:
            adaptateur._erreur = 'Redémarrage : ' + '; '.join(self.incidents_reprise)
        c = self.configuration
        # Identité historique conservée pour ouvrir le journal durable existant.
        # Le mode réel est déclaré dans le diagnostic, pas dans la clé du broker.
        self.service = _ServiceNotifie(adaptateur, Path(dossier) / 'service.sqlite3',
            cible=f'{c.hote}:{c.port}/{c.prefixe}/peripheriques-sans-moteurs',
            notifier_etat=self.ecran.evenements.etat_service)
        t13.service = self.service
        if self.rampe_reelle:
            t13.maintenance = InitialisationMoteursT13(self.service, self.securite_moteurs,
                                                     session=t13._session)
        self.retrait.etat_service = lambda: self.service.etat
        if self.journal_entrees is not None:
            t04.paiements.comptes.lister_comptes()
            self.journal_entrees.initialisation_terminee()
        return self.retrait

    def _etat_heartbeat(self):
        if self.securite_moteurs.origine or self.securite_moteurs.mouvement:
            return 2
        return 1 if self.securite_moteurs.pret else 3

    def _mettre_a_jour(self):
        if self._started:
            self.securite_moteurs.actualiser()
        super()._mettre_a_jour()
        if self._incident_peripherique and self.securite_moteurs.pret:
            self.securite_moteurs.arreter(self._incident_peripherique)

    def diagnostic(self):
        return {**super().diagnostic(), 'moteurs': self.securite_moteurs.diagnostic()}

    def injecter(self, action):
        if action.strip().lower() == 'arret':
            self.securite_moteurs.arreter('Arrêt demandé par l’opérateur', source='OPERATEUR')
        super().injecter(action)

    def _franchissement_simule(self, numero, place):
        self.afficher(f'Billet {numero:06d}, place {place} : préparation de la fourche, barrière fermée. '
                      + ('Attendre son ouverture puis avancer la voiture ; franchissement détecté par l’IR.'
                         if self.rampe_reelle else
                         'Attendre son ouverture, avancer la voiture puis confirmer le franchissement dans Opérateur.'))

    def demarrer(self, *, afficher_fenetre=True, plein_ecran=True):
        self.afficher('BORNE AVEC MOTEURS RÉELS — ' + ('IR de rampe réel.' if self.rampe_reelle else 'rampe confirmée par opérateur.'))
        self.afficher('Arrêter la boucle cansend heartbeat et toute autre application CAN avant cet écran.')
        if self.rampe_reelle:
            self.afficher('PC → Diagnostic → Initialiser les moteurs : fermeture automatique puis référencement. Ensuite : Réinitialiser puis Remettre en service.')
            self.afficher('L’IR détecte entrée, franchissement, arrivée et départ. Retirer la voiture après le retour mécanique.')
        else:
            self.afficher('Opérateur : fermer la barrière, confirmer rampe libre, puis référencer. PC : Réinitialiser puis Remettre en service.')
            self.afficher('Au retrait : confirmer voiture arrivée en sortie, puis voiture retirée après retour mécanique.')
        if afficher_fenetre:
            self.ecran.demarrer(plein_ecran=plein_ecran)
        self._started = True
        self.services.demarrer()

    def _lire_evenements(self):
        super()._lire_evenements()
        if getattr(self, 'statut_moteurs', None) is not None:
            s = self.securite_moteurs
            phase = self.retrait.gestion.etape.value if self.retrait is not None else 'Initialisation'
            message = self.retrait.message_operateur if self.retrait is not None else ''
            erreur = self.retrait.gestion.derniere_erreur if self.retrait is not None else ''
            consigne = {
                'ATTENTE_PRESENCE_SORTIE': 'Retour terminé. Confirmer « Voiture arrivée en sortie » lorsque la voiture est présente.',
                'ATTENTE_RETRAIT_MANUEL': 'Retour terminé. Retirer la voiture, puis confirmer « Voiture retirée ».',
                'RETOUR_NIVEAU_0': 'Retour mécanique en cours. Attendre sa fin avant de retirer la voiture.',
            }.get(phase, '')
            if self.rampe_reelle:
                consigne = {
                    'ATTENTE_PRESENCE_SORTIE': 'Attente de la détection IR du véhicule en sortie.',
                    'ATTENTE_RETRAIT_MANUEL': 'Retour terminé. Retirer la voiture : l’IR confirme son départ.',
                    'RETOUR_NIVEAU_0': 'Retour mécanique en cours. Attendre sa fin avant de retirer la voiture.',
                }.get(phase, '')
                presence = self.can_mixte.presence_rampe()
                consigne = 'IR rampe : ' + {None: 'INCONNU / NON FIABLE', True: 'OCCUPÉE', False: 'LIBRE'}[presence] + '. ' + consigne
            cause = s.diagnostic()['premier_arret']
            statut = ('Cause initiale de l’arrêt : ' + cause['raison'] if cause else
                      erreur or s.incident or 'Références CAN confirmées')
            texte = (f"{statut}\n"
                f"Dépôt : {self.services.depot.obtenir_etat()} — Retrait : {phase}\n{consigne}\n{message}")
            if texte != self.statut_moteurs.text():
                self.statut_moteurs.setText(texte)
                self._positionner_operateur()

    def panneau_operateur(self):
        if self.interface_client:
            return
        if self.operateur is None:
            self.operateur = QFrame(self.ecran)
            self.operateur.setStyleSheet('QFrame {background:#101b27;border:1px solid #526078;} '
                'QPushButton {font-size:15px;min-height:42px;padding:6px;} QLabel {font-size:14px;border:none;}')
            layout = QGridLayout(self.operateur)
            titre = QLabel('Moteurs réels • Rampe : ' + ('IR réel' if self.rampe_reelle else 'confirmations opérateur'))
            layout.addWidget(titre, 0, 0, 1, 2)
            retour = QPushButton('Retour à la borne')
            retour.clicked.connect(self.operateur.hide)
            layout.addWidget(retour, 0, 2)
            self.statut_moteurs = QLabel('Attente des cartes CAN')
            self.statut_moteurs.setWordWrap(True)
            layout.addWidget(self.statut_moteurs, 1, 0, 1, 3)
            actions = [('1. Fermer la barrière', 'fermer-barriere'), ('2. Rampe libre', 'rampe-libre'),
                       ('3. Référencer les moteurs', 'referencer'), ('Voiture devant barrière', 'entree'),
                       ('Franchissement effectué', 'avance'), ('Voiture arrivée en sortie', 'arrivee-sortie'),
                       ('Voiture retirée', 'sortie'), ('ARRÊT', 'arret'), ('Quitter', 'fin')]
            if self.rampe_reelle:
                actions = [('1. Fermer la barrière', 'fermer-barriere'), ('2. Référencer les moteurs', 'referencer'),
                           ('ARRÊT', 'arret'), ('Quitter', 'fin')]
            for i, (texte, action) in enumerate(actions):
                bouton = QPushButton(texte)
                bouton.clicked.connect(lambda _, a=action: self._action_operateur(a))
                layout.addWidget(bouton, 2 + i // 3, i % 3)
            layout.addWidget(QLabel('Après référencement : PC → Réinitialiser, puis Remettre en service.'), 5, 0, 1, 3)
        self._positionner_operateur()
        self.operateur.show()
        self.operateur.raise_()
        self.bouton_arret.raise_()

    def _action_operateur(self, action):
        if action == 'referencer':
            choix = QMessageBox.question(self.ecran, 'Référencement — mouvement réel',
                'Le plateau est aligné sur 0, la fourche est vide et le trajet est libre.\n'
                'Le STM32 doit aussi annoncer rotation 0. Après perte de position : réaligner puis reset du STM32 Haut.\n'
                'Vérifier les références ? Si elles sont perdues, le STM32 rétractera le bras et prendra son origine verticale.',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if choix != QMessageBox.StandardButton.Yes:
                return
        self.injecter(action)
        # Conserver les confirmations de sortie et leurs éventuels refus visibles
        # jusqu'au choix explicite « Retour à la borne ».
        if action in ('entree', 'avance', 'fin'):
            self.operateur.hide()

    def _positionner_operateur(self):
        super()._positionner_operateur()
        if hasattr(self, 'bouton_arret'):
            self.bouton_arret.setGeometry(max(0, self.ecran.width() - 130), 12, 118, 42)
            self.bouton_arret.raise_()
