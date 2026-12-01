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
  luminosite   GestionLuminosite (CAN 0x320 -> éclairage 0x130)

Les conditions de confirmation et de barrière sont celles de
essais/essai_depot.py (T03, Edwin).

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
from modules.luminosite import GestionLuminosite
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
        try:
            self.barriere = CommandeBarriere(verifier_securite=self._conditions_barriere)
        except Exception as erreur:
            self.barriere = None
            self.erreur_barriere = str(erreur)
        self.billets = creer_gestion_billets(self.can)
        self.depot = creer_gestion_depot(self.can, self.modele, self._facturation)
        self.luminosite = GestionLuminosite(self.can)

    def demarrer(self):
        """Ferme la barrière, ouvre le bus CAN puis le lecteur RFID. Sans bus, la
        borne reste utilisable (le billet affiche « impression impossible »)."""
        if self.barriere is not None:
            self.barriere.fermer()
        try:
            self.can.demarrer()
        except Exception as erreur:
            self.erreur_can = str(erreur)
        self.pont_t02.demarrer()

    def mettre_a_jour(self):
        """Délais de T11 et état estimé de la barrière : à appeler périodiquement."""
        self.depot.mettre_a_jour()
        if self.barriere is not None:
            self.barriere.mettre_a_jour()

    def arreter(self):
        """Libère le matériel. Le pont T02 doit déjà être arrêté (signal arrete)."""
        self.depot.arreter()
        if self.barriere is not None:
            self.barriere.liberer()
        self.can.arreter()

    # T03 donne la session ; T04 reçoit la carte acceptée pour cette session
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
