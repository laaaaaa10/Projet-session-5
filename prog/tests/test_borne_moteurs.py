"""Écran et MQTT réels, firmware et I2C DOUBLES explicites. Pas un essai matériel.
Adaptation et intégration : Sedrick Noiseux.
"""
import os
import json
from pathlib import Path
from queue import SimpleQueue, Empty
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication
from application.can_moteurs import PortMoteurs
from outils.borne_moteurs import BorneMoteurs
from modules.barriere import CommandeBarriere
from modules.depot import EtapeDepot
from modules.facturation import EtatTransaction
from modules.stationnement import EtatPlace
from commun.t13.configuration import ConfigurationMQTT
from commun.t13.transport import TransportMQTT
from pc.client import ClientSupervision
from pc.demandes import JournalDemandes
from exemples.retrait_paiement_sans_moteurs import CARTE_PAIE
from banc_broker_t13 import BancBroker
import test_t12_peripheriques as periph
import test_moteurs_reels as contrats


class FirmwareDouble(contrats.Capture):
    """Même protocole que parking_high_can.c, déplacements accélérés pour le test."""
    def __init__(self):
        super().__init__()
        self.niveau = self.rotation = self.bras = self.ref = 0
        self.masque = self.compteur_ir = self.compteur_hb = 0
        self.presence_rampe = False
        self.compteur_rampe = 0
        self.validite_rampe = True
        self.repondre_rampe = True
        self.etat_borne = 1
        self.queue = SimpleQueue()
        self.fins = []
        self.prochain_hb = 0
        self.timer = QTimer(); self.timer.timeout.connect(self.actualiser); self.timer.start(10)
        self.bloquer_fin = False

    def envoyer(self, i, d):
        super().envoyer(i, d)
        self.queue.put((i, bytes(d)))

    def etat(self, ident, seq, resultat):
        valeur = {0x200: self.niveau, 0x210: self.rotation, 0x220: self.bras}[ident]
        self.recevoir(ident, [seq, resultat, valeur, 0] + ([self.ref] if ident == 0x200 else []))

    def place(self, present):
        indice = (self.niveau - 1) * 7 + self.rotation - 1
        self.masque = self.masque | (1 << indice) if present else self.masque & ~(1 << indice)
        self.compteur_ir = (self.compteur_ir + 1) % 256
        self.recevoir(0x300, [indice, int(present), self.compteur_ir])

    def rampe(self, present):
        if present != self.presence_rampe:
            self.presence_rampe = present
            self.compteur_rampe = (self.compteur_rampe + 1) % 256
            self.recevoir(0x310, [0, int(present), self.compteur_rampe])

    def actualiser(self):
        t = time.monotonic()
        if t >= self.prochain_hb:
            self.prochain_hb = t + .4
            self.compteur_hb = (self.compteur_hb + 1) % 256
            for i in (0x041, 0x042, 0x043):
                self.recevoir(i, [self.compteur_hb, self.etat_borne if i == 0x043 else 1])
        fins, self.fins = self.fins, []
        for fin, fonction in fins:
            if t >= fin: fonction()
            else: self.fins.append((fin, fonction))
        for _ in range(80):
            try: ident, d = self.queue.get_nowait()
            except Empty: break
            if ident == 0x004:
                self.ref = 0; self.etat_borne = 3; self.fins.clear()
            elif ident == 0x050:
                self.etat_borne = 1
                self.recevoir(0x051, [d[0], 1, 0]); self.recevoir(0x053, [d[0], 1, 0])
                def origine():
                    self.niveau = self.rotation = 0; self.bras = 1; self.ref = 2
                self.fins.append((t + .2, origine))
            elif ident in (0x100, 0x110, 0x120):
                seq, action, param = d
                if action == (3 if ident == 0x120 else 2):
                    self.etat(ident + 0x100, seq, 2)
                elif action == 0:
                    self.ref = 0; self.fins.clear()
                    self.etat(ident + 0x100, seq, 2)
                else:
                    self.etat(ident + 0x100, seq, 1)
                    def fin(i=ident, a=action, p=param, s=seq):
                        if i == 0x100:
                            if a == 1: self.niveau = p
                            elif self.niveau > 0 and self.rotation > 0: self.place(a == 4)
                        elif i == 0x110: self.rotation = p
                        elif i == 0x120: self.bras = 2 if a == 1 else 1
                        self.etat(i + 0x100, s, 2)
                    if not self.bloquer_fin:
                        self.fins.append((t + .12, fin))
            elif ident == 0x302:
                if d[0] in (1, 255):
                    self.recevoir(0x301, [self.masque & 255, self.masque >> 8, self.compteur_ir, 1])
                if d[0] in (2, 255) and self.repondre_rampe:
                    self.recevoir(0x311, [int(self.presence_rampe), self.compteur_rampe, int(self.validite_rampe)])
            elif ident == 0x080:
                self.recevoir(0x320, [0, 8])
            elif ident in (0x130, 0x340):
                reponse = 0x350 + d[1] if ident == 0x130 else (0x341 if d[1] <= 7 else 0x342)
                self.recevoir(reponse, [d[0], d[1], 1])
            elif ident == 0x361:
                self.recevoir(0x230, [d[0], 1, 0])
                self.fins.append((t + .05, lambda seq=d[0]: self.recevoir(0x230, [seq, 2, 0])))

    def arreter(self):
        self.timer.stop(); self.actif = False


class TestsBorneMoteurs(unittest.TestCase):
    setUpClass = classmethod(periph.TestsParcoursPeripheriques.setUpClass.__func__)
    attendre = periph.TestsParcoursPeripheriques.attendre
    avancer = periph.TestsParcoursPeripheriques.avancer
    reponse = periph.TestsParcoursPeripheriques.reponse
    commander = periph.TestsParcoursPeripheriques.commander
    phase = periph.TestsParcoursPeripheriques.phase
    nb_evenement = periph.TestsParcoursPeripheriques.nb_evenement
    fermer = periph.TestsParcoursPeripheriques.fermer
    solde = periph.TestsParcoursPeripheriques.solde
    confirmer_depot = periph.TestsParcoursPeripheriques.confirmer_depot
    ir_reels = False
    rampe_reelle = False

    def setUp(self):
        self.temp = TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.racine = Path(self.temp.name)
        self.broker = BancBroker(); self.broker.demarrer(); self.addCleanup(self.broker.fermer)
        self.config = ConfigurationMQTT('127.0.0.1', self.broker.port, 'esa/Equipe_1', False)
        self.transport = TransportMQTT(self.config, 'pc')
        self.journal = JournalDemandes(self.racine / 'pc.sqlite3', 'moteurs-test')
        self.client = ClientSupervision(self.transport, self.journal, repetition=.2)
        self.transport.demarrer(); self.addCleanup(self.client.fermer)
        self.physique = FirmwareDouble(); self.addCleanup(self.physique.arreter)
        self.capteurs_stm = self.physique
        self.b = BorneMoteurs(self.racine / 'pi', configuration=self.config,
            dossier_donnees=self.racine / 'donnees',
            port=PortMoteurs(self.physique, simulation=True), radar_reel=False, rampe_reelle=self.rampe_reelle,
            fabrique_barriere=lambda: CommandeBarriere(simulation=True), afficher=lambda _: None)
        self.addCleanup(self.fermer)
        with patch('exemples.simulateur_ascenseur.SimulateurAscenseur', side_effect=AssertionError('simulateur interdit')), \
             patch('exemples.simulateur_stm32_borne.SimulateurStm32Borne', side_effect=AssertionError('simulateur interdit')):
            self.b.demarrer(afficher_fenetre=False)
        self.b.ecran.resize(1024, 600); self.b.ecran.show()
        self.attendre(lambda: self.b.prets and self.client.frais and self.b.securite_moteurs._etats_frais())
        self.assertEqual(self.b.erreurs, [])

    def activer(self):
        self.attendre(lambda: self.b.service.etat == 'ARRET_VERROUILLE')
        self.b.injecter('fermer-barriere')
        self.attendre(lambda: self.b.services.entree.barriere.est_ouverte() is False)
        if not self.rampe_reelle:
            self.b.injecter('rampe-libre')
        self.attendre(lambda: self.b.can_mixte.presence_rampe() is False)
        self.b.injecter('referencer')
        self.attendre(lambda: self.b.securite_moteurs.pret)
        self.commander('REINITIALISER')
        self.commander('REMETTRE_EN_SERVICE')
        self.attendre(lambda: self.b.ecran.controleur.en_service)

    def redemarrer(self):
        ancien_masque = self.physique.masque
        self.fermer()
        self.physique = FirmwareDouble(); self.physique.masque = ancien_masque
        self.addCleanup(self.physique.arreter)
        self.b = BorneMoteurs(self.racine / 'pi-redemarre', configuration=self.config,
            dossier_donnees=self.racine / 'donnees',
            port=PortMoteurs(self.physique, simulation=True), radar_reel=False,
            fabrique_barriere=lambda: CommandeBarriere(simulation=True), afficher=lambda _: None)
        self.b.demarrer(afficher_fenetre=False); self.b.ecran.show()
        self.attendre(lambda: self.b.prets and self.b.securite_moteurs._etats_frais())

    def test_demarrage_et_intervention_locale_seulement(self):
        self.assertFalse(any(i == 0x050 or i in (0x100, 0x110, 0x120) and d[1] not in (0, 3 if i == 0x120 else 2)
                             for i, d in self.physique.envoyees))
        self.commander('REINITIALISER', phase='REFUSEE')
        self.activer()
        self.assertEqual(self.b.services._simulateurs, [])
        self.assertIsNone(self.b.simulateur)
        self.assertFalse(self.b.service.adaptateur.simulation)
        self.assertEqual(sum(i == 0x050 for i, _ in self.physique.envoyees), 1)
        self.b.panneau_operateur(); self.avancer(100)
        self.assertLessEqual(self.b.operateur.geometry().bottom(), 600)
        self.assertLessEqual(self.b.operateur.geometry().right(), 1024)
        self.assertTrue(self.b.bouton_arret.isVisible())
        self.b.bouton_arret.click()
        self.attendre(lambda: self.b.service.etat == 'ARRET_VERROUILLE')
        self.assertFalse(self.b.securite_moteurs.pret)
        self.assertEqual(self.b.securite_moteurs.diagnostic()['premier_arret']['source'], 'OPERATEUR')

    def test_cause_arret_externe_pendant_prise_visible_et_journalisee_apres_arret_t13(self):
        self.confirmer_depot()
        self.b.ecran.page_billet._bouton_confirmer.click()
        self.attendre(lambda: self.b.services.entree.barriere.est_ouverte() is True)
        self.physique.bloquer_fin = True
        self.b.injecter('avance')
        self.attendre(lambda: self.b.securite_moteurs.mouvement is not None
                      and self.b.securite_moteurs.mouvement['accepte'] is not None)
        self.physique.recevoir(0x003, [4, 7, 1])
        self.attendre(lambda: self.b.service.etat == 'ARRET_VERROUILLE')
        self.b.panneau_operateur()
        self.attendre(lambda: 'Cause initiale de l’arrêt : Arrêt CAN 0x003 [04 07 01]'
                      in self.b.statut_moteurs.text())
        self.assertFalse(self.b.securite_moteurs.pret)
        traces = [json.loads(l) for l in (self.b.dossier / 'peripheriques.jsonl').read_text().splitlines()]
        initial = [e for e in traces if e['type'] == 'ARRET_MOTEURS'
                   and e.get('premier') and e.get('ident') == 0x003]
        self.assertEqual(len(initial), 1)
        self.assertEqual(initial[0]['contexte']['mouvement']['id'], 0x200)
        self.assertTrue(any(e['type'] == 'CAN_MOTEURS_RECU' and e['ident'] == 0x003 for e in traces))
        self.assertTrue(any(e['type'] == 'SUIVI' and e.get('erreur_t11') for e in traces))
        self.assertEqual(self.nb_evenement('DEBUT_FACTURATION'), 0)

    def test_depot_paiement_retrait_moteurs_et_confirmations_operateur(self):
        self.confirmer_depot()
        debut = len(self.physique.envoyees)
        self.b.ecran.page_billet._bouton_confirmer.click()
        self.attendre(lambda: self.b.services.entree.barriere.est_ouverte() is True)
        # Nouvelle séquence de Javier : déployer AVANT d'ouvrir, puis attendre
        # le franchissement et la fermeture avant tout soulèvement.
        self.assertEqual(self.physique.bras, 2)
        self.assertTrue(self.b.services.depot.attend_vehicule)
        avant_voiture = [(i, d[1], d[2]) for i, d in self.physique.envoyees[debut:]
                         if i in (0x100, 0x110, 0x120) and d[1] != (3 if i == 0x120 else 2)]
        self.assertEqual(avant_voiture, [(0x120, 1, 0)])
        self.avancer(300)
        self.assertTrue(self.b.services.depot.attend_vehicule)
        self.assertEqual(self.nb_evenement('DEBUT_FACTURATION'), 0)
        self.b.injecter('avance')
        self.attendre(lambda: self.b.services.depot.etape == EtapeDepot.TERMINE, 12000)
        self.attendre(lambda: not self.b.services.entree.active)
        self.assertEqual(self.b.t04.etat_transaction(self.numero), EtatTransaction.STATIONNEMENT)
        self.assertEqual(self.b.services.modele.etat(10), EtatPlace.OCCUPEE)
        def mouvements(trames):
            return [(i, d[1], d[2]) for i, d in trames
                    if i in (0x100, 0x110, 0x120) and d[1] != (3 if i == 0x120 else 2)]
        self.assertEqual(mouvements(self.physique.envoyees[debut:]), [
            (0x120,1,0),(0x100,3,0),(0x120,2,0),(0x100,1,2),(0x110,1,3),
            (0x120,1,0),(0x100,4,0),(0x120,2,0),(0x110,1,0),(0x100,1,0)])
        solde_avant = self.solde()
        self.redemarrer()
        self.assertEqual(self.solde(), solde_avant)
        self.assertEqual(self.b.services.modele.etat(10), EtatPlace.OCCUPEE)
        self.assertEqual(self.b.t04.etat_transaction(self.numero), EtatTransaction.STATIONNEMENT)
        self.assertEqual(mouvements(self.physique.envoyees), [])
        self.activer()
        e = self.b.ecran; e.controleur.retour_accueil()
        self.attendre(lambda: self.b.retrait.gestion.verifier_disponibilite(10, avec_ir=False) == '')
        e.ecran_accueil.bouton_retrait.click()
        e.page_saisie_billet._champ.setText(str(self.numero)); e.page_saisie_billet._valider_manuel()
        self.attendre(lambda: e.ecran_courant() == 'recuperation')
        e.ecran_recuperation.bouton_confirmer.click()
        self.attendre(lambda: self.phase('ATTENTE_PAIEMENT'))
        debut = len(self.physique.envoyees)
        self.b.pont.simuler_badge(CARTE_PAIE)
        self.attendre(lambda: self.phase('ATTENTE_PRESENCE_SORTIE'), 12000)
        self.assertEqual(self.nb_evenement('CLOTURE'), 0)
        self.b.panneau_operateur()
        self.b._action_operateur('sortie')
        self.attendre(lambda: 'Attendre le retour' in self.b.retrait.message_operateur)
        self.assertTrue(self.b.operateur.isVisible())
        self.attendre(lambda: 'Attendre le retour' in self.b.statut_moteurs.text())
        self.assertLessEqual(self.b.operateur.geometry().bottom(), 600)
        self.assertTrue(self.b.bouton_arret.isVisible())
        self.assertEqual(self.nb_evenement('CLOTURE'), 0)
        self.b._action_operateur('arrivee-sortie')
        self.attendre(lambda: self.phase('ATTENTE_RETRAIT_MANUEL'))
        self.assertTrue(self.b.operateur.isVisible())
        self.b._action_operateur('sortie')
        self.attendre(lambda: self.phase('TERMINE'))
        self.assertTrue(self.b.operateur.isVisible())
        self.assertEqual(self.b.services.modele.etat(10), EtatPlace.LIBRE)
        self.assertEqual(self.nb_evenement('PAYE'), 1)
        self.assertEqual(self.nb_evenement('CLOTURE'), 1)
        self.assertEqual(mouvements(self.physique.envoyees[debut:]), [
            (0x100,1,2),(0x110,1,3),(0x120,1,0),(0x100,3,0),(0x120,2,0),
            (0x100,1,1),(0x110,1,0),(0x120,1,0),(0x100,4,0),(0x120,2,0),(0x100,1,0)])
        self.assertFalse(any(i in (0x310, 0x311) for i, _ in self.physique.envoyees))
        self.assertEqual(self.b.erreurs, [])

    def test_pas_ouverture_si_fin_deploiement_manquante(self):
        self.confirmer_depot()
        self.physique.bloquer_fin = True
        self.b.ecran.page_billet._bouton_confirmer.click()
        self.attendre(lambda: self.b.securite_moteurs.mouvement is not None)
        self.avancer(300)
        self.assertIs(self.b.services.entree.barriere.est_ouverte(), False)
        self.assertFalse(self.b.services.depot.attend_vehicule)
        self.b.injecter('avance')
        self.attendre(lambda: 'Attendre la barrière ouverte' in self.b.retrait.message_operateur)
        self.assertEqual(self.nb_evenement('DEBUT_FACTURATION'), 0)
        self.b.injecter('arret')
        self.attendre(lambda: self.b.service.etat == 'ARRET_VERROUILLE')

    def test_ouverture_refusee_des_que_la_securite_signale_un_defaut(self):
        self.activer()
        self.b.securite_moteurs.arreter('Défaut avant ouverture')
        # Le travailleur T13 n'a pas encore actualisé son état : le contrôle
        # direct protège déjà l'ouverture de la barrière.
        self.assertEqual(self.b.service.etat, 'EN_SERVICE')
        self.assertFalse(self.b.services.entree.barriere.ouvrir())
        self.assertIs(self.b.services.entree.barriere.est_ouverte(), False)
