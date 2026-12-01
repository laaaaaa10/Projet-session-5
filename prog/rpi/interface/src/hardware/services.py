"""
services.py

T01 - Objets partagés de la borne, créés une seule fois pour tout le Pi :

  can          ServiceCAN unique (can0)
  modele       ModeleStationnement des 14 places
  pont_t02     PontT02Qt : lecteur RFID et comptes (T02) ; T13 (MQTT) y est
               branché par application/integration_t13.py (ESA_T13_ACTIVER=1)
  reservation  GestionReservation (T03)
  barriere     CommandeBarriere (T03, PCA9685 du Pi), None si absente
  billets      GestionBillets (T05, CAN)
  depot        GestionDepot (T11, CAN)
<<<<<<< HEAD
  luminosite   GestionLuminosite (CAN 0x320 -> éclairage 0x130)

Les conditions de confirmation et de barrière sont celles de
essais/essai_depot.py (T03, Edwin).
=======
  entree       SequenceEntree (T03) : barrière, puis démarrage de T11
>>>>>>> 4317ff93564a91b78651ac9111a9ba5d5a2a8aa6

Ajouter un module CAN (T06, T12...) : le créer ici avec self.can, comme T05
et T11. Aucun module n'ouvre son propre bus.

 Created on: 26 nov. 2026
      Author: Javier Bolduc
"""

from communications.can_bus import ServiceCAN
from interface.qt.pont_t02 import PontT02Qt
from interface.src.hardware import raccordements
from modules.barriere import CommandeBarriere
from modules.billets import creer_gestion_billets
from modules.depot import creer_gestion_depot
<<<<<<< HEAD
from modules.luminosite import GestionLuminosite
=======
from modules.entree import creer_sequence_entree, demander_etat_ir_entree
from modules.luminosite import RetroEclairage, creer_gestion_luminosite, demander_synchro
from modules.radar_presence import RadarPresence
>>>>>>> 4317ff93564a91b78651ac9111a9ba5d5a2a8aa6
from modules.reservation import GestionReservation
from modules.stationnement import ModeleStationnement
from stockage.comptes_csv import DOSSIER_ACTIF


class Services:

    def __init__(self, options_lecteur=None, can=None, dossier_donnees=DOSSIER_ACTIF, lecteur_simule=False,
                 fabrique_lecteur=None):
        self.cartes = {}                 # session T03 -> carte acceptée (pour T04)
        self.erreur_can = ""             # raison si le bus n'a pas pu être ouvert
        self.erreur_barriere = ""
        self.vehicule_devant_barriere = False    # IR d'entrée (T06)
        self.hors_service = False                # T13

        self.can = can if can is not None else ServiceCAN()
        self.modele = ModeleStationnement()
        self.pont_t02 = PontT02Qt(dossier_donnees, simulation=lecteur_simule,
                                  options_lecteur=options_lecteur, fabrique_lecteur=fabrique_lecteur)
        self.reservation = GestionReservation(self.modele, self._creer_transaction,
                                              self._conditions_confirmation)
<<<<<<< HEAD
        try:
            self.barriere = CommandeBarriere(verifier_securite=self._conditions_barriere)
        except Exception as erreur:
            self.barriere = None
            self.erreur_barriere = str(erreur)
        self.billets = creer_gestion_billets(self.can)
        self.depot = creer_gestion_depot(self.can, self.modele, self._facturation)
        self.luminosite = GestionLuminosite(self.can)
=======
        self.billets = creer_gestion_billets(self.can)
        self.depot = creer_gestion_depot(self.can, self.modele, raccordements.facturation)
        self.entree = creer_sequence_entree(      # T03 : barrière (PCA9685) et IR d'entrée
            self.can, self.depot, simulation=simulation,
            verifier_securite=raccordements.conditions_barriere)
        self.radar = RadarPresence(simulation=simulation)   # T01 : lu par le contrôleur
        self.retro_eclairage = RetroEclairage()   # T01 : réglable seulement si le pilote le permet
        self.luminosite = creer_gestion_luminosite(   # T01 : mesures 0x320 du STM32 Borne
            self.can, appliquer=self.retro_eclairage.appliquer)
        self.pont_t02 = PontT02Qt(dossier_donnees, simulation=simulation,
            options_lecteur=options_lecteur, contexte_retrait={
                "can": self.can, "stationnement": self.modele, "depot": self.depot})
>>>>>>> 4317ff93564a91b78651ac9111a9ba5d5a2a8aa6

    def demarrer(self):
        """Ferme la barrière, ouvre le bus CAN puis le lecteur RFID. Sans bus, la
        borne reste utilisable (le billet affiche « impression impossible »)."""
        if self.barriere is not None:
            self.barriere.fermer()
        try:
            self.can.demarrer()
        except Exception as erreur:
            self.erreur_can = str(erreur)
        if not self.erreur_can:
            demander_synchro(self.can)       # T01 : le STM32 Borne renvoie sa luminosité
            demander_etat_ir_entree(self.can)  # T03 : le STM32 Haut renvoie l'IR d'entrée
        self.radar.demarrer()                # radar absent : signalé, la borne reste utilisable
        self.pont_t02.demarrer()

    @property
    def simulateur_borne(self):
        """STM32 Borne simulé (--simulation), pour changer la lumière ambiante."""
        return self._simulateurs[0] if self._simulateurs else None

    def mettre_a_jour(self):
<<<<<<< HEAD
        """Délais de T11 et état estimé de la barrière : à appeler périodiquement."""
        self.depot.mettre_a_jour()
        if self.barriere is not None:
            self.barriere.mettre_a_jour()
=======
        """Entrée (T03), délais de T11 et fondu de luminosité (T01) : à appeler périodiquement."""
        self.entree.mettre_a_jour()          # peut démarrer T11 : avant self.depot
        self.depot.mettre_a_jour()
        self.luminosite.mettre_a_jour()
>>>>>>> 4317ff93564a91b78651ac9111a9ba5d5a2a8aa6

    def arreter(self):
        """Libère le matériel. Le pont T02 doit déjà être arrêté (signal arrete)."""
        self.radar.arreter()
        self.entree.arreter()
        self.depot.arreter()
        if self.barriere is not None:
            self.barriere.liberer()
        self.can.arreter()

<<<<<<< HEAD
    # T03 donne la session ; T04 reçoit la carte acceptée pour cette session
=======
    def _conditions_confirmation(self):
        # T03 : véhicule devant la barrière (IR d'entrée), puis conditions de T13
        permis, raison = self.entree.conditions_confirmation()
        if not permis:
            return permis, raison
        return raccordements.conditions_confirmation()

>>>>>>> 4317ff93564a91b78651ac9111a9ba5d5a2a8aa6
    def _creer_transaction(self, numero_place, id_session):
        return raccordements.creer_transaction(numero_place, self.cartes.get(id_session))

    def _conditions_confirmation(self):
        if self.hors_service:
            return False, "système hors service"
        if not self.vehicule_devant_barriere:
            return False, "aucun véhicule détecté devant la barrière"
        return True, ""

    def _conditions_barriere(self):
        return (False, "arrêt / hors service") if self.hors_service else (True, "")

    def _facturation(self, transaction_id, horodatage):
        raccordements.facturation(transaction_id, horodatage)
