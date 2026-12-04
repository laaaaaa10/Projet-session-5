"""
services.py

T01 - Objets partagés de la borne, créés une seule fois pour tout le Pi :

  can          ServiceCAN unique (can0, ou bus virtuel avec simulation=True)
  modele       ModeleStationnement des 14 places
  ir           EtatsIR (T06) : présences physiques des 14 places et de la rampe (CAN 0x300-0x311)
  pont_t02     PontT02Qt : lecteur RFID et comptes (T02) ; T13 (MQTT) y est
               branché par application/integration_t13.py (ESA_T13_ACTIVER=1)
  reservation  GestionReservation (T03)
  billets      GestionBillets (T05, CAN)
  depot        GestionDepot (T11, CAN)
  entree       SequenceEntree (T03) : barrière, puis démarrage de T11
  radar        RadarPresence (T01)
  luminosite   GestionLuminosite (T01) : luminosité de l'écran (CAN 0x320)
  eclairage    GestionEclairage (T01, ESA-13) : CAN 0x320 -> éclairage 0x130

Ajouter un module CAN (T06, T12...) : le créer ici avec self.can, comme T05
et T11. Aucun module n'ouvre son propre bus.

 Created on: 26 nov. 2026
      Author: Javier Bolduc
 Adaptation et intégration : Sedrick Noiseux, 2026-12-02 (heartbeat CAN du Pi).
"""

from tempfile import TemporaryDirectory

from communications.can_bus import ServiceCAN
from interface.qt.pont_t02 import PontT02Qt
from interface.src.hardware import raccordements
from modules.billets import creer_gestion_billets
from modules.depot import creer_gestion_depot
from modules.eclairage import GestionEclairage
from modules.heartbeat import EmetteurHeartbeat
from modules.entree import creer_sequence_entree, demander_etat_ir_entree
from modules.etats_ir import creer_etats_ir
from modules.luminosite import RetroEclairage, creer_gestion_luminosite, demander_synchro
from modules.radar_presence import RadarPresence
from modules.reservation import GestionReservation
from modules.stationnement import NB_PLACES, ModeleStationnement, Presence
from stockage.comptes_csv import DOSSIER_ACTIF

CANAL_SIMULATION = "esa"


class Services:

    def __init__(self, simulation=False, options_lecteur=None, dossier_donnees=None, fabrique_lecteur=None):
        """simulation : bus CAN virtuel, STM32, radar, barrière et IR d'entrée simulés,
        lecteur RFID simulé ; sans dossier_donnees, copie temporaire des comptes."""
        self.simulation = simulation
        self.cartes = {}                 # session T03 -> carte acceptée (pour T04)
        self.erreur_can = ""             # raison si le bus n'a pas pu être ouvert
        self.hors_service = False        # T13
        self._simulateurs = []
        self._donnees_temp = None

        if dossier_donnees is None:
            if simulation:
                self._donnees_temp = TemporaryDirectory(prefix="esa-t01-")
                dossier_donnees = self._donnees_temp.name
            else:
                dossier_donnees = DOSSIER_ACTIF
        if simulation:
            self.can = ServiceCAN(interface="virtual", channel=CANAL_SIMULATION)
        else:
            self.can = ServiceCAN()

        # Sedrick Noiseux : émis par la boucle applicative existante, aucun 2e bus.
        self.heartbeat = EmetteurHeartbeat(self.can, etat=self._etat_heartbeat)
        self.modele = ModeleStationnement()
        if simulation:                   # T06 simulé : aucune voiture dans les places
            for numero in range(1, NB_PLACES + 1):
                self.modele.changer_presence(numero, Presence.ABSENT)
        # T06 (William) : présences physiques depuis le CAN ; en simulation, pas de heartbeat surveillé
        self.ir = creer_etats_ir(self.can, self.modele, simulation=simulation)

        self.reservation = GestionReservation(self.modele, self._creer_transaction,
                                              self._conditions_confirmation)
        self.billets = creer_gestion_billets(self.can)
        self.depot = creer_gestion_depot(self.can, self.modele, raccordements.facturation)
        self.entree = creer_sequence_entree(      # T03 : barrière (PCA9685) et IR d'entrée
            self.can, self.depot, simulation=simulation,
            verifier_securite=self._conditions_barriere)
        self.radar = RadarPresence(simulation=simulation)   # T01 : lu par le contrôleur
        self.retro_eclairage = RetroEclairage()   # T01 : réglable seulement si le pilote le permet
        self.luminosite = creer_gestion_luminosite(   # T01 : mesures 0x320 du STM32 Borne
            self.can, appliquer=self.retro_eclairage.appliquer)
        self.eclairage = GestionEclairage(self.can)
        self.pont_t02 = PontT02Qt(dossier_donnees, simulation=simulation,
            options_lecteur=options_lecteur, fabrique_lecteur=fabrique_lecteur, contexte_retrait={
                "can": self.can, "stationnement": self.modele, "depot": self.depot})

    def demarrer(self):
        """Ouvre le bus CAN puis le lecteur RFID. Sans bus, la borne reste utilisable
        (le billet affiche « impression impossible »)."""
        if self.simulation:
            from exemples.simulateur_ascenseur import SimulateurAscenseur
            from exemples.simulateur_stm32_borne import SimulateurStm32Borne
            self._simulateurs = [SimulateurStm32Borne(channel=CANAL_SIMULATION),
                                 SimulateurAscenseur(channel=CANAL_SIMULATION)]
        try:
            self.can.demarrer()
            for simulateur in self._simulateurs:
                simulateur.demarrer()
        except Exception as erreur:
            self.erreur_can = str(erreur)
        if not self.erreur_can:
            self.heartbeat.mettre_a_jour()
            demander_synchro(self.can)       # T01 : le STM32 Borne renvoie sa luminosité
            demander_etat_ir_entree(self.can)  # T03 : le STM32 Haut renvoie l'IR d'entrée
            self.ir.demander_lecture()       # T06 : états complets du BAS (0x301) et du HAUT (0x311)
        self.radar.demarrer()                # radar absent : signalé, la borne reste utilisable
        self.pont_t02.demarrer()

    @property
    def simulateur_borne(self):
        """STM32 Borne simulé (--simulation), pour changer la lumière ambiante."""
        return self._simulateurs[0] if self._simulateurs else None

    def mettre_a_jour(self):
        """Entrée (T03), délais de T11 et fondu de luminosité (T01) : à appeler périodiquement."""
        self.heartbeat.mettre_a_jour()
        self.ir.mettre_a_jour()              # T06 : heartbeats des STM32 et resynchronisations
        self.entree.mettre_a_jour()          # peut démarrer T11 : avant self.depot
        self.depot.mettre_a_jour()
        self.luminosite.mettre_a_jour()

    def _etat_heartbeat(self):
        # État applicatif du Pi ; aucun acquittement de défaut distant implicite.
        from modules.depot import EtapeDepot
        if self.depot.etape == EtapeDepot.DEFAUT:
            return 4
        if self.depot.etape == EtapeDepot.INTERROMPU:
            return 3
        return 2 if self.depot.occupe else 1

    def arreter(self):
        """Libère le matériel. Le pont T02 doit déjà être arrêté (signal arrete)."""
        self.radar.arreter()
        self.entree.arreter()
        self.depot.arreter()
        self.ir.arreter()
        self.can.arreter()
        for simulateur in self._simulateurs:
            simulateur.arreter()
        if self._donnees_temp is not None:
            self._donnees_temp.cleanup()

    def _conditions_confirmation(self):
        # T03 : borne en service, véhicule devant la barrière (IR d'entrée), puis conditions de T13
        if self.hors_service:
            return False, "système hors service"
        permis, raison = self.entree.conditions_confirmation()
        if not permis:
            return permis, raison
        return raccordements.conditions_confirmation()

    def _conditions_barriere(self):
        if self.hors_service:
            return False, "arrêt / hors service"
        return raccordements.conditions_barriere()

    def _creer_transaction(self, numero_place, id_session):
        # T03 donne la session ; T04 reçoit la carte acceptée pour cette session
        return raccordements.creer_transaction(numero_place, self.cartes.get(id_session))
