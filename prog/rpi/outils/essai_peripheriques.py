#!/usr/bin/env python3
"""Écran ESA complet : périphériques réels, moteurs T08/T09/T10 simulés.

Données de test neuves. Aucun heartbeat RPi, commande moteur ou réarmement
n'est envoyé sur can0. La barrière T03 est le seul mouvement physique autorisé.
"""
import argparse
from contextlib import ExitStack
from dataclasses import replace
import json
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import signal
import sys
from threading import Thread, RLock
import time
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[2])]

from PyQt6.QtCore import QEvent, QObject, Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication, QPushButton, QWidget, QGridLayout, QLabel, QFrame
from application.can_peripheriques import CanBancMixte, PortPeripheriques, SuiviT07
from application.entree_interverrouillee import BarriereInterverrouillee, EntreeInterverrouillee
from application.observations_peripheriques import ObservationsIR, TemoinsPlaces, TABLE_IR_VALIDEE
from application.persistance_borne import JournalEntrees
from application.raccordement_service_t13 import _ServiceNotifie
from application.service_peripheriques import AdaptateurPeripheriques, ArbitreEntree, ReservationsEntree
from communications.can_bus import ServiceCAN
from commun.t13.configuration import ConfigurationMQTT
from commun.t13.transport import TransportMQTT
from exemples.impression_t04_banc import BilletsT04Banc
from exemples.radar_veille_banc import RadarBancReel
from exemples.retrait_peripheriques import RetraitPeripheriques, SupervisionPeripheriques
from exemples.simulateur_retrait_virtuel import SimulateurRetraitVirtuel
from modules.demande_retrait import GestionDemandeRetrait, EtapeDemandeRetrait as D
from modules.depot import creer_gestion_depot
from modules.facturation import EtatTransaction
from modules.lecteur_nfc_rfid import lire_arguments
from modules.reservation import GestionReservation
from modules.retrait import creer_gestion_retrait
from modules.stationnement import Presence
from outils.essai_integration_paiement import BancEcran, nouveau_dossier


class _FiltreTouches(QObject):
    def __init__(self, banc):
        super().__init__(banc.ecran)
        self.banc = banc

    def eventFilter(self, objet, evenement):
        if objet is self.banc.ecran and evenement.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.banc._positionner_operateur()
        if evenement.type() == QEvent.Type.KeyPress:
            interdit = (Qt.Key.Key_F2, Qt.Key.Key_F3, Qt.Key.Key_F4)
            if self.banc.rampe_reelle:
                interdit += (Qt.Key.Key_F5,)
            if evenement.key() in interdit:
                self.banc.tracer({'type': 'INJECTION_REFUSEE', 'raison': 'Source matérielle sélectionnée'})
                return True
        return False


class _SecuriteRetrait:
    simulation = True
    def __init__(self, simulateur, entree):
        self.simulateur, self.entree = simulateur, entree
    def conditions(self):
        conditions = self.simulateur.securite.conditions()
        return replace(conditions,
                       barriere_fermee=self.entree.barriere.est_ouverte() is False,
                       defauts_leves=conditions.defauts_leves and not bool(
                           self.entree.incident or self.entree.barriere.erreur))


class BancPeripheriques(BancEcran):
    def __init__(self, dossier, *, configuration, port=None, places_reelles=True,
                 rampe_reelle=False, barriere_reelle=True, radar_reel=True,
                 options_radar=None, fabrique_barriere=None, duree_mouvement=0.6,
                 dossier_donnees=None, interface_client=False, **options):
        # Adaptation et intégration : Sedrick Noiseux — version durable, 2026-12-03.
        self.persistant = dossier_donnees is not None
        self.interface_client = interface_client
        self.journal_entrees = JournalEntrees(dossier_donnees) if self.persistant else None
        self.incidents_reprise = []
        self.configuration = configuration
        self.admission = RLock()
        self.places_reelles, self.rampe_reelle = places_reelles, rampe_reelle
        self.barriere_reelle, self.radar_reel = barriere_reelle, radar_reel
        self.commandes, self.actions_gui, self.traces = SimpleQueue(), SimpleQueue(), SimpleQueue()
        self.simulateur = self.supervision = self.service = None
        self._started = False
        self._duree, self._fabrique_barriere = duree_mouvement, fabrique_barriere
        self._extensions = ExitStack()
        self._journal = None
        self._signature = None
        self._incident_peripherique = ''
        self.port = port or PortPeripheriques(ServiceCAN())
        self.port.publier = self.tracer
        self.profil = {'imprimante': 'SIMULEE' if self.port.simulation else 'REELLE',
                       'luminosite_DEL': 'SIMULEES' if self.port.simulation else 'REELLES',
                       'IR_places': 'REELS' if places_reelles else 'SIMULES',
                       'IR_rampe': 'REEL' if rampe_reelle else 'SIMULE',
                       'barriere': 'REELLE_ESTIMEE' if barriere_reelle else 'SIMULEE',
                       'radar': 'REEL' if radar_reel else 'DESACTIVE_TACTILE',
                       'moteurs_securite': 'SIMULES'}
        try:
            self.port.demarrer()
            self.suivi_t07 = SuiviT07(self.port, publier=self.tracer)
            for chemin, fabrique in (
                ('interface.src.hardware.services.ServiceCAN', self._creer_can),
                ('interface.src.hardware.services.GestionReservation', self._creer_reservation),
                ('interface.src.hardware.services.creer_gestion_billets', self._creer_billets),
                ('interface.src.hardware.services.creer_gestion_depot', self._creer_depot),
                ('interface.src.hardware.services.creer_sequence_entree', self._creer_entree)):
                self._extensions.enter_context(patch(chemin, fabrique))
            super().__init__(dossier, dossier_donnees=dossier_donnees, **options)
            self.patches.enter_context(patch('application.integration_t13.creer_module_t13', self._creer_supervision))
            self.patches.enter_context(patch('exemples.simulateur_ascenseur.SimulateurAscenseur', self._creer_simulateur))
            if radar_reel:
                self.services.radar = RadarBancReel(**(options_radar or {}))
            else:
                self.services.radar.simuler_presence(False)
            self.temoins = TemoinsPlaces(self.port, self.services.modele)
            self._journal = (self.dossier / 'peripheriques.jsonl').open('x', encoding='utf-8')
            self._maj_services = self.services.mettre_a_jour
            self.services.mettre_a_jour = self._mettre_a_jour
            self.filtre = _FiltreTouches(self)
            QApplication.instance().installEventFilter(self.filtre)
            self.ecran.evenements.etat_service(False, 'HORS_SERVICE')
            self.operateur = None
            if not self.interface_client:
                self.raccourci_operateur = QShortcut(QKeySequence('F12'), self.ecran, activated=self.panneau_operateur)
                self.bouton_operateur = QPushButton('Opérateur / simulation', self.ecran)
                self.bouton_operateur.setStyleSheet('font-size: 14px; padding: 4px;')
                self.bouton_operateur.clicked.connect(self.panneau_operateur)
                self._positionner_operateur()
        except BaseException:
            if hasattr(self, 'patches'):
                self.patches.close()
            self._extensions.close()
            self.port.arreter()
            if self.journal_entrees is not None:
                self.journal_entrees.fermer()
            raise

    def tracer(self, evenement):
        if self.journal_entrees is not None:
            self.journal_entrees.noter(evenement)
        self.traces.put(evenement)

    def _creer_can(self, *, interface, channel):
        if interface != 'virtual':
            raise ValueError('Ce profil exige des moteurs virtuels')
        self.can_mixte = CanBancMixte(self.port, channel=channel,
            places_reelles=self.places_reelles, rampe_reelle=self.rampe_reelle)
        self.can_mixte.arbitre_mecanique = ArbitreEntree()
        return self.can_mixte

    def _creer_reservation(self, *a, **kw):
        return ReservationsEntree(GestionReservation(*a, **kw),
                                   entree=lambda: self.services.entree, autoriser=self._autoriser_entree, admission=self.admission)

    def _creer_depot(self, can, modele, facturation):
        if self.places_reelles:
            for n in range(1, 15):
                modele.changer_presence(n, Presence.INCONNU)
        self.capteurs = ObservationsIR(can, modele)
        depot = creer_gestion_depot(can, modele, facturation, delai_ir_s=30,
            table_ir=lambda niveau, position: TABLE_IR_VALIDEE[(niveau - 1) * 7 + position])
        can.arbitre_mecanique.depot = depot
        return depot

    def _creer_entree(self, can, depot, **_):
        barriere = BarriereInterverrouillee(reelle=self.barriere_reelle,
            autoriser=lambda: self._autoriser_entree(True), publier=self.tracer,
            fabrique=self._fabrique_barriere)
        entree = EntreeInterverrouillee(barriere, depot, autoriser=self._autoriser_entree,
            capteurs=self.capteurs, rampe_reelle=self.rampe_reelle,
            injecter=self.injecter, publier=self.tracer)
        can.abonner([0x310, 0x311], entree.traiter_trame)
        can.arbitre_mecanique.entree = entree
        return entree

    def _autoriser_entree(self, deja_confirmee=False):
        if self.service is None or self.retrait is None:
            return False, 'Service en préparation'
        permis = ('EN_SERVICE', 'MISE_HORS_SERVICE') if deja_confirmee else ('EN_SERVICE',)
        if self.service.etat not in permis:
            return False, 'Borne hors service ou arrêt verrouillé'
        g = self.retrait.gestion
        if self.retrait.admission_active:
            return False, 'Retrait en cours ou incertain'
        entree = self.services.entree
        if entree.incident or g.arbitre.bloque:
            return False, entree.incident or 'Mécanique verrouillée'
        if not deja_confirmee and (entree.active or self.services.depot.occupe):
            return False, 'Dépôt déjà en cours'
        return True, ''

    def _creer_billets(self, can):
        return BilletsT04Banc(can, self._donnees_billet, self._impression_autorisee, publier=self.tracer)

    def _donnees_billet(self, numero):
        if self.t04 is None or numero != self.services.entree.transaction_id:
            return None
        return self.t04.donnees_billet(numero)

    def _impression_autorisee(self):
        return (not self._ferme and self.service is not None
                and self.service.etat in ('EN_SERVICE', 'MISE_HORS_SERVICE')
                and self.services.entree.active and not self.services.entree.incident)

    def _creer_simulateur(self, *, channel):
        self.simulateur = SimulateurRetraitVirtuel(channel=channel,
            duree_mouvement=self._duree, publier=self.tracer)
        self.simulateur.moteur.places = {p: False for p in range(1, 15)}
        return self.simulateur

    def _creer_supervision(self, comptes):
        transport = TransportMQTT(self.configuration, 'pi')
        self.supervision = SupervisionPeripheriques(comptes, transport, periode=0.5,
            profil=self.profil, diagnostic=self.diagnostic, persistant=self.persistant)
        transport.demarrer()
        return self.supervision

    def _creer_retrait(self, t04, *, dossier, can, stationnement, depot, t13):
        self.t04 = t04
        if self.journal_entrees is not None:
            self.incidents_reprise = self.journal_entrees.restaurer(stationnement, t04.lister_transactions())
            # Les présences de simulation restent explicitement fictives. Les IR
            # physiques, eux, devront produire des observations fraîches.
            self.simulateur.moteur.places = {
                p: stationnement.etat(p).value != 'libre' for p in range(1, 15)}
        if self.simulateur is None or self.simulateur.bus is None:
            raise RuntimeError('Simulateur mécanique absent')
        demande = GestionDemandeRetrait(t04, Path(dossier) / 'demandes.sqlite3')
        gestion = creer_gestion_retrait(can, stationnement, t04, demande=demande,
            securite=_SecuriteRetrait(self.simulateur, self.services.entree),
            journal=Path(dossier) / 'mecanique.sqlite3', table_ir=TABLE_IR_VALIDEE,
            ordre_sortie='elevation_rotation', delai_ir=30)
        self.retrait = RetraitPeripheriques(gestion, t04=t04, dossier=dossier,
            simulateur=self.simulateur, supervision=t13, commandes=self.commandes,
            entree=self.services.entree, rampe_reelle=self.rampe_reelle, publier=self.file.put,
            admission=self.admission, reservations=self.services.reservation,
            dossier_journal=self.dossier)
        t13.facturation, t13.modele = t04, stationnement
        adaptateur = AdaptateurPeripheriques(retrait=self.retrait, depot=depot,
            reservations=self.services.reservation, securite=self.simulateur.service,
            simulation=True, entree=self.services.entree, capteurs=self.capteurs)
        if self.incidents_reprise:
            adaptateur._erreur = 'Redémarrage : ' + '; '.join(self.incidents_reprise)
        c = self.configuration
        self.service = _ServiceNotifie(adaptateur, Path(dossier) / 'service.sqlite3',
            cible=f'{c.hote}:{c.port}/{c.prefixe}/peripheriques-sans-moteurs',
            notifier_etat=self.ecran.evenements.etat_service)
        t13.service = self.service
        self.retrait.etat_service = lambda: self.service.etat
        if self.journal_entrees is not None:
            t04.paiements.comptes.lister_comptes()
            self.journal_entrees.initialisation_terminee()
        return self.retrait

    def _franchissement_simule(self, numero, place):
        # Aucun départ automatique : vrai IR, ou injection MANUELLE déclarée.
        self.afficher(f'Billet {numero:06d}, place {place}. Attendre ouverture de la barrière puis avancer le véhicule.')
        if not self.rampe_reelle:
            self.afficher('IR RAMPE SIMULÉ : après ouverture, saisir avance + Entrée.')

    def _vue(self, vue):
        pass

    def injecter(self, action):
        action = action.strip().lower()
        (self.actions_gui if action == 'fermer-barriere' else self.commandes).put(action)

    def _mettre_a_jour(self):
        if not self._started:
            return
        try:
            # Les observations périment encore après un incident, sans nouvelles
            # émissions. Un port en défaut reste verrouillé jusqu'à l'arrêt du banc.
            self.capteurs.actualiser(interroger=not self._incident_peripherique)
            if not self._incident_peripherique:
                self.temoins.actualiser()
                self.port.actualiser()
        except Exception as e:
            if not self._incident_peripherique:
                self._incident_peripherique = str(e)
                self.services.entree.interrompre('Communication périphérique : ' + str(e))
        self.suivi_t07.actualiser()
        self._maj_services()

    def diagnostic(self):
        radar = self.services.radar
        return {'profil': self.profil, 'CAN_peripheriques': self.port.diagnostic(),
            'radar_disponible': radar.est_disponible() if self.radar_reel else False,
            'radar_erreur': radar.derniere_erreur if self.radar_reel else 'Désactivé explicitement',
            'IR_rampe': self.capteurs.presence_rampe(),
            'ADC': self.services.luminosite.derniere_mesure,
            'luminosite_disponible': self.services.luminosite.est_disponible(),
            'T07': self.suivi_t07.diagnostic(), 'donnees_persistantes': self.persistant,
            'reprise': self.incidents_reprise}

    def _lire_evenements(self):
        if not hasattr(self, 'services'):
            return
        while True:
            try:
                self.actions_gui.get_nowait()
            except Empty:
                break
            entree = self.services.entree
            if (self.service is None or self.service.etat not in ('HORS_SERVICE', 'ARRET_VERROUILLE')
                    or entree.active or self.services.depot.occupe or self.retrait.gestion.occupe):
                self.tracer({'type': 'REFUS', 'raison': 'Initialisation barrière : HORS_SERVICE, sans séquence'})
            elif not entree.barriere.fermer_sur_intervention():
                self.tracer({'type': 'REFUS', 'raison': entree.barriere.derniere_raison})
        while True:
            try:
                e = self.file.get_nowait()
            except Empty:
                break
            self.evenements.append(e)
            self.tracer(e)
            if e['type'] == 'FERMER':
                self.ecran.close()
            if e.get('phase') == 'ATTENTE_ABSENCE_PLACE' and self.places_reelles and not getattr(self, 'moteurs_reels', False):
                self.afficher(f'ÉTAPE : retirer manuellement la voiture de la place {self.retrait.gestion.place} (30 s).')
            if e.get('phase') == 'ATTENTE_PRESENCE_SORTIE' and self.rampe_reelle:
                self.afficher('ÉTAPE : placer la voiture devant l’IR de rampe, puis la retirer après sa détection.')
            if e.get('phase') == 'ATTENTE_RETRAIT_MANUEL' and not self.rampe_reelle and not getattr(self, 'moteurs_reels', False):
                self.afficher('IR RAMPE SIMULÉ : saisir sortie + Entrée pour confirmer le départ simulé.')
        if self._started:
            depot = self.services.depot
            radar = self.services.radar
            signature = (depot.etape, depot.depot_confirme, depot.derniere_erreur, radar.est_disponible(),
                         radar.derniere_erreur, self.ecran.controleur.veille.en_veille)
            if signature != self._signature:
                self._signature = signature
                self.tracer({'type': 'SUIVI', 'T11': depot.etape.value,
                             'depot_confirme': depot.depot_confirme, 'place': depot.place,
                             'erreur_t11': depot.derniere_erreur,
                             'radar_disponible': radar.est_disponible(), 'radar_erreur': radar.derniere_erreur,
                             'veille': self.ecran.controleur.veille.en_veille})
                if depot.etape.value == 'dépôt' and self.places_reelles and not getattr(self, 'moteurs_reels', False):
                    self.afficher(f'ÉTAPE : placer manuellement la voiture dans la place {depot.place} (30 s).')
        while True:
            try:
                e = self.traces.get_nowait()
            except Empty:
                break
            ligne = json.dumps({'a_monotone': time.monotonic(), **e}, ensure_ascii=False)
            if self._journal is not None:
                self._journal.write(ligne + '\n')
                self._journal.flush()
            if e['type'] != 'CAN_MOTEURS_RECU' and (e['type'] != 'CAN_PERIPHERIQUE' or e.get('ident') not in (0x302, 0x340)):
                self.afficher(ligne)

    def demarrer(self, *, afficher_fenetre=True, plein_ecran=True):
        self.afficher('BORNE SANS MOTEURS : données conservées sur le Pi.' if self.persistant else
                      'BANC INTÉGRÉ : écran T01 et vrais T02/T03/T04/T05/T11/T12/T13, données de test.')
        self.afficher('MOTEURS T08/T09/T10 ET SÉCURITÉ MÉCANIQUE SIMULÉS. Aucune commande moteur sur can0.')
        self.afficher('PÉRIPHÉRIQUES : ' + json.dumps(self.profil, ensure_ascii=False))
        self.afficher('T07 : au plus une consigne DEL/éclairage toutes les 100 ms ; aucun rejeu après erreur CAN.')
        self.afficher('Barrière : seule action mécanique réelle ; positions estimées, sans capteur de fin de course.'
                      if self.barriere_reelle else 'Barrière explicitement simulée.')
        self.afficher('1. Terminal : fermer-barriere. Vérifier visuellement la fermeture. PC : Remettre en service.')
        if not self.rampe_reelle:
            self.afficher('2. Terminal : entree (présence IR SIMULÉE). Écran : Déposer, badge, place, confirmer, billet reçu.')
            self.afficher('3. Barrière ouverte : avance. Suivre les étapes affichées ; IR places réels à manipuler manuellement.')
        else:
            self.afficher('2. Présenter le véhicule à l’IR, puis écran : Déposer, badge, place, confirmer, billet reçu.')
        self.afficher('4. Récupérer : scanner le billet, confirmer, payer. Suivre les indications de déplacement manuel.')
        self.afficher('Commandes : fermer-barriere | entree | avance | sortie | couper | reconnecter | intervention | fin')
        self.afficher(f'Comptes et transactions : {self.dossier_donnees} ; traces : {self.dossier}')
        if afficher_fenetre:
            self.ecran.demarrer(plein_ecran=plein_ecran)
            if not self.rfid_reel:
                self._creer_panneau()
        self._started = True
        self.services.demarrer()

    def panneau_operateur(self):
        if self.interface_client:
            return
        if self.operateur is None:
            # Sedrick Noiseux : panneau dans la fenêtre principale, accessible au
            # tactile même en plein écran (ne passe plus derrière l'application).
            self.operateur = QFrame(self.ecran)
            self.operateur.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
            self.operateur.setStyleSheet('QFrame { background-color: #101b27; border: 1px solid #526078; } '
                'QPushButton { font-size: 15px; min-height: 42px; padding: 6px; } '
                'QLabel { font-size: 15px; border: none; }')
            disposition = QGridLayout(self.operateur)
            disposition.addWidget(QLabel('Moteurs et IR de rampe simulés'), 0, 0, 1, 2)
            masquer = QPushButton('Retour à la borne')
            masquer.clicked.connect(self.operateur.hide)
            disposition.addWidget(masquer, 0, 2)
            actions = [('Fermer la barrière', 'fermer-barriere')]
            if not self.rampe_reelle:
                actions += [('SIMULER entrée', 'entree'), ('SIMULER franchissement', 'avance'),
                            ('SIMULER départ', 'sortie')]
            actions += [('Intervention simulée', 'intervention'), ('Quitter', 'fin')]
            for index, (texte, action) in enumerate(actions):
                bouton = QPushButton(texte)
                bouton.clicked.connect(lambda _, a=action: self._action_operateur(a))
                disposition.addWidget(bouton, 1 + index // 3, index % 3)
        self._positionner_operateur()
        self.operateur.show()
        self.operateur.raise_()

    def _action_operateur(self, action):
        self.injecter(action)
        self.operateur.hide()

    def _positionner_operateur(self):
        if hasattr(self, 'bouton_operateur'):
            self.bouton_operateur.setGeometry(max(0, (self.ecran.width() - 200) // 2), 12, 200, 42)
            self.bouton_operateur.raise_()
        if getattr(self, 'operateur', None) is not None:
            largeur = min(850, self.ecran.width() - 24)
            hauteur = self.operateur.sizeHint().height()
            self.operateur.setGeometry((self.ecran.width() - largeur) // 2,
                max(70, (self.ecran.height() - hauteur) // 2), largeur, hauteur)

    def nettoyer(self):
        try:
            super().nettoyer()
        finally:
            QApplication.instance().removeEventFilter(self.filtre)
            if self.operateur is not None:
                self.operateur.close()
            self.port.arreter()
            self._extensions.close()
            if self._journal is not None:
                self._journal.close()
                self._journal = None
            if self.journal_entrees is not None:
                self.journal_entrees.fermer()
                self.journal_entrees = None


def main(argv=None, *, moteurs_reels=False):
    parser = argparse.ArgumentParser(description='Borne avec moteurs CAN réels ; rampe opérateur ou --rampe reelle.' if moteurs_reels else __doc__)
    parser.add_argument('--rampe', choices=('simulee', 'reelle'), default='simulee')
    parser.add_argument('--radar', choices=('reel', 'desactive'), default='reel')
    parser.add_argument('--rfid-simule', action='store_true')
    parser.add_argument('--places-simulees', action='store_true')
    parser.add_argument('--barriere-simulee', action='store_true')
    parser.add_argument('--fenetre', action='store_true')
    parser.add_argument('--operateur', action='store_true', help='ouvrir le panneau de banc (aussi F12)')
    parser.add_argument('--interface-client', action='store_true',
                        help='écran final sans menu opérateur ni bouton d’arrêt superposé')
    parser.add_argument('--dossier', type=Path)
    parser.add_argument('--persistant', action='store_true', help='conserver les données entre démarrages')
    parser.add_argument('--donnees', type=Path, help='stockage durable (avec --persistant)')
    args, autres = parser.parse_known_args(argv)
    if args.interface_client and (not moteurs_reels or args.rampe != 'reelle' or not args.persistant):
        parser.error('--interface-client exige moteurs réels, --rampe reelle et --persistant')
    if args.interface_client and args.operateur:
        parser.error('Le panneau Opérateur est absent de l’interface client')
    if moteurs_reels and (args.places_simulees or args.barriere_simulee or args.rfid_simule):
        parser.error('Profil moteurs : places, barrière et RFID réels requis')
    if args.donnees and not args.persistant:
        parser.error('--donnees exige --persistant')
    donnees = (args.donnees or Path(os.environ.get('XDG_DATA_HOME', str(Path.home() / '.local/share')))
               / 'esa/borne-sans-moteurs') if args.persistant else None
    lecteur = vars(lire_arguments(autres))
    try:
        configuration = ConfigurationMQTT.depuis_environnement()
        dossier = nouveau_dossier(args.dossier)
    except (ValueError, OSError) as e:
        parser.error(str(e))
    app = QApplication.instance() or QApplication([sys.argv[0]])
    classe = BancPeripheriques
    if moteurs_reels:
        from outils.borne_moteurs import BorneMoteurs
        classe = BorneMoteurs
    banc = classe(dossier, configuration=configuration, dossier_donnees=donnees,
        rfid_reel=not args.rfid_simule, options_lecteur=lecteur,
        interface_client=args.interface_client,
        places_reelles=not args.places_simulees, rampe_reelle=args.rampe == 'reelle',
        barriere_reelle=not args.barriere_simulee, radar_reel=args.radar == 'reel',
        afficher=lambda t: print(t, flush=True))
    def terminal():
        for ligne in sys.stdin:
            banc.injecter(ligne)
    if not args.interface_client:
        Thread(target=terminal, daemon=True, name='injections-peripheriques').start()
    precedents = {s: signal.signal(s, lambda *_: banc.ecran.close())
                  for s in (signal.SIGINT, signal.SIGTERM)}
    try:
        banc.demarrer(plein_ecran=not args.fenetre)
        if args.operateur:
            banc.panneau_operateur()
        code = app.exec()
    finally:
        for s, precedent in precedents.items():
            signal.signal(s, precedent)
        banc.nettoyer()
    return 1 if banc.erreurs else code


if __name__ == '__main__':
    raise SystemExit(main())
