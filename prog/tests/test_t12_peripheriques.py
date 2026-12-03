"""Profil complet sur Qt/Mosquitto réels, CAN virtuel et faux I2C explicites."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from uuid import uuid4

PROG = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PROG / 'rpi'), str(PROG)]
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from application.can_peripheriques import PortPeripheriques, CanBancMixte, SuiviT07
from application.observations_peripheriques import TemoinsPlaces, ObservationsIR
from application.sortie_stationnement import LiberationPlace
from api.mecanique_retrait import SortieCloturee
from modules.stationnement import ModeleStationnement, EtatPlace, Presence
from modules.retrait import EtapeRetrait
from communications.can_bus import ServiceCAN
from commun.t13.configuration import ConfigurationMQTT
from commun.t13.transport import TransportMQTT
from exemples.simulateur_stm32_borne import SimulateurStm32Borne
from exemples.retrait_paiement_sans_moteurs import CARTE_PAIE
from modules.barriere import CommandeBarriere
from modules.depot import EtapeDepot
from modules.facturation import EtatTransaction
from outils.essai_peripheriques import BancPeripheriques
from pc.client import ClientSupervision
from pc.demandes import JournalDemandes
from banc_broker_t13 import BancBroker
import test_t12_paiement_mqtt as tests_mqtt


class Capture:
    def __init__(self):
        self.envoyees, self.abonnements = [], []
    def envoyer(self, ident, d):
        self.envoyees.append((ident, bytes(d)))
    def abonner(self, ids, rappel):
        self.abonnements.append((ids, rappel))
    def demarrer(self):
        pass
    def arreter(self):
        pass
    def emettre(self, ident, d):
        for ids, rappel in self.abonnements:
            if ids is None or ident in ids:
                rappel(ident, bytes(d))


class TestsContratsPeripheriques(unittest.TestCase):
    def test_liste_physique_fermee_moteurs_heartbeat_arret_rearmement_refuses(self):
        c = Capture(); p = PortPeripheriques(c)
        for ident in (0x001, 0x004, 0x010, 0x040, 0x100, 0x110, 0x120, 0x200, 0x7F1):
            with self.subTest(ident=ident), self.assertRaises(ValueError):
                p.envoyer(ident, b'\x01\x01\x00')
        for ident, data in ((0x302, b'\x03'), (0x080, b'\x03'), (0x340, b'\x01\x00\0\0\0\0')):
            with self.assertRaises(ValueError):
                p.envoyer(ident, data)
        self.assertEqual(c.envoyees, [])

    def test_sources_ir_reelles_ne_recoivent_pas_la_simulation_et_reciproquement(self):
        c = Capture(); p = PortPeripheriques(c)
        can = CanBancMixte(p, channel='unused', places_reelles=True, rampe_reelle=False)
        recues = []
        can.abonner(None, lambda i, d: recues.append(i))
        for ident in (0x301, 0x311, 0x200, 0x320):
            can._recevoir_virtuel(ident, b'\0')
        self.assertEqual(recues, [0x311, 0x200])
        recues.clear()
        for ident in (0x301, 0x311, 0x200, 0x320, 0x001):
            c.emettre(ident, b'\0\0' if ident == 0x320 else b'\0')
        self.assertEqual(recues, [0x301, 0x320, 0x001])
        virtuel = Capture(); can.virtuel = virtuel
        can.envoyer(0x302, b'\xff')
        can.envoyer(0x100, b'\1\1\1')
        self.assertEqual(c.envoyees, [(0x302, b'\1')])
        self.assertEqual(virtuel.envoyees, [(0x302, b'\2'), (0x100, b'\1\1\1')])

    def test_del_logique_ack_corrige_et_expiration(self):
        c = Capture(); temps = [100.0]
        p = PortPeripheriques(c, horloge=lambda: temps[0])
        suivi = SuiviT07(p, horloge=lambda: temps[0])
        m = ModeleStationnement()
        for n in range(1, 15):
            m.changer_presence(n, Presence.ABSENT)
        m.changer_etat(2, EtatPlace.RESERVEE)
        m.changer_etat(3, EtatPlace.OCCUPEE)
        m.changer_etat(4, EtatPlace.MAINTENANCE)
        m.changer_presence(5, Presence.PRESENT)
        t = TemoinsPlaces(p, m, horloge=lambda: temps[0]); t.actualiser()
        self.assertEqual(c.envoyees, [])  # mise en attente, pas encore émission
        p.actualiser()
        c.emettre(0x342, [1,1,1]); c.emettre(0x341, [99,1,1])
        self.assertEqual(suivi.diagnostic()['0x341/1'], 'ATTENTE')
        c.emettre(0x341, [1,1,1])
        self.assertEqual(suivi.diagnostic()['0x341/1'], 'ACCEPTEE')
        for _ in range(13):
            temps[0] += 0.11
            p.actualiser()
        couleurs = {d[1]: tuple(d[2:]) for i, d in c.envoyees}
        self.assertEqual(couleurs[1], (0,80,0,0))
        self.assertEqual(couleurs[2], (0,0,80,0))
        self.assertEqual(couleurs[3], (80,0,0,0))  # absence pendant retrait ne libère pas
        self.assertEqual(couleurs[4], (80,35,0,0))
        self.assertEqual(couleurs[5], (80,80,0,1))
        temps[0] += 2; suivi.actualiser()
        self.assertEqual(suivi.diagnostic()['0x341/2'], 'SANS_REPONSE')
        t.actualiser(); p.actualiser(); self.assertEqual(len(c.envoyees),14)

    def test_ir_invalide_perime_et_ancien_reste_inconnu(self):
        c = Capture(); m = ModeleStationnement(); temps=[100.0]
        ir = ObservationsIR(c,m,horloge=lambda:temps[0])
        c.emettre(0x301,[0,0,10,1]); c.emettre(0x311,[0,10,1])
        self.assertEqual(m.presence(1),Presence.ABSENT)
        self.assertIs(ir.presence_rampe(),False)
        c.emettre(0x310,[0,1,9])
        self.assertIs(ir.presence_rampe(),False)
        temps[0]+=4; ir.actualiser()
        self.assertIs(ir.presence_rampe(),None)
        self.assertEqual(m.presence(1),Presence.INCONNU)
        c.emettre(0x301,[0,0,11,0])
        self.assertEqual(m.presence(1),Presence.INCONNU)

    def test_liberation_unique_apres_recu_et_jamais_sur_place_reutilisee(self):
        from types import SimpleNamespace
        m=ModeleStationnement(); m.changer_etat(10,EtatPlace.OCCUPEE); m.changer_presence(10,Presence.ABSENT)
        g=SimpleNamespace(etape=EtapeRetrait.ATTENTE_MANUEL,id_demande='r-unique',transaction_id=123456,
            place=10,place_liberee=True,arrivee_sortie=True,depart_confirme=True)
        recu=SortieCloturee('r-unique',123456,10)
        fact=SimpleNamespace(consulter_sortie=lambda r:recu)
        with TemporaryDirectory() as dossier:
            l=LiberationPlace(m,fact,Path(dossier)/'l.sqlite3')
            self.assertFalse(l.actualiser(g)); self.assertEqual(m.etat(10),EtatPlace.OCCUPEE)
            g.etape=EtapeRetrait.TERMINE
            self.assertTrue(l.actualiser(g)); self.assertEqual(m.etat(10),EtatPlace.LIBRE)
            m.changer_etat(10,EtatPlace.RESERVEE)
            self.assertFalse(l.actualiser(g)); self.assertEqual(m.etat(10),EtatPlace.RESERVEE)
            l.fermer()


class _CaptureCAN(ServiceCAN):
    def __init__(self, channel):
        super().__init__(interface='virtual',channel=channel); self.envoyees=[]
    def envoyer(self,i,d):
        self.envoyees.append((i,bytes(d))); super().envoyer(i,d)


class CapteursDEL:
    """Partenaires matériels remplacés par un second CAN virtuel séparé."""
    def __init__(self, canal):
        self.can=ServiceCAN(interface='virtual', channel=canal)
        self.masque=0; self.presence=False; self.bas=0; self.haut=0
        self.muet_bas=self.muet_haut=False
        self.can.abonner([0x302,0x340,0x130],self.recevoir)
        self.can.demarrer()
    def recevoir(self,i,d):
        if i==0x302:
            if d[0] in (1,255) and not self.muet_bas:
                self.can.envoyer(0x301,bytes([self.masque&255,self.masque>>8,self.bas,1]))
            if d[0] in (2,255) and not self.muet_haut:
                self.can.envoyer(0x311,bytes([int(self.presence),self.haut,1]))
        elif i==0x340:
            self.can.envoyer(0x341 if d[1]<=7 else 0x342,bytes([d[0],d[1],1]))
        elif i==0x130:
            self.can.envoyer(0x350+d[1],bytes([d[0],d[1],1]))
    def place(self,n,present):
        self.masque=(self.masque | (1<<(n-1))) if present else (self.masque & ~(1<<(n-1)))
        self.bas=(self.bas+1)%256
        self.can.envoyer(0x300,bytes([n-1,int(present),self.bas]))
    def rampe(self,present):
        self.presence=present; self.haut=(self.haut+1)%256
        self.can.envoyer(0x310,bytes([0,int(present),self.haut]))


class FauxRadar:
    def __init__(self): self.erreur=False
    def read_byte_data(self,a,r):
        if self.erreur: raise OSError(121,'Remote I/O error')
        return 0
    def close(self): pass


class TestsParcoursPeripheriques(unittest.TestCase):
    ir_reels = False
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
    attendre=tests_mqtt.TestsPaiementMQTT.attendre
    avancer=tests_mqtt.TestsPaiementMQTT.avancer
    reponse=tests_mqtt.TestsPaiementMQTT.reponse
    commander=tests_mqtt.TestsPaiementMQTT.commander
    phase=tests_mqtt.TestsPaiementMQTT.phase
    nb_evenement=tests_mqtt.TestsPaiementMQTT.nb_evenement
    solde=tests_mqtt.TestsPaiementMQTT.solde
    fermer=tests_mqtt.TestsPaiementMQTT.fermer

    def setUp(self):
        self.temp=TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.racine=Path(self.temp.name)
        self.broker=BancBroker(); self.broker.demarrer(); self.addCleanup(self.broker.fermer)
        self.config=ConfigurationMQTT('127.0.0.1',self.broker.port,'esa/Equipe_1',False)
        self.transport=TransportMQTT(self.config,'pc')
        self.journal=JournalDemandes(self.racine/'pc.sqlite3','peripheriques')
        self.client=ClientSupervision(self.transport,self.journal,repetition=0.2)
        self.transport.demarrer(); self.addCleanup(self.client.fermer)
        canal='peripheriques-'+uuid4().hex
        self.physique=_CaptureCAN(canal)
        self.stm=SimulateurStm32Borne(channel=canal,duree_impression_s=0.05)
        self.stm.demarrer(); self.addCleanup(self.stm.arreter)
        self.capteurs_stm = CapteursDEL(canal)
        self.addCleanup(self.capteurs_stm.can.arreter)
        self.radar=FauxRadar()
        self.mouvements=[]
        self.panne_servo = False
        class Servo(CommandeBarriere):
            def _commander(s,largeur,etat):
                self.mouvements.append((largeur,time.monotonic()))
                if self.panne_servo:
                    raise OSError(121,'Remote I/O error')
                super(Servo,s)._commander(largeur,etat)
        self.b=BancPeripheriques(self.racine/'pi',configuration=self.config,
            port=PortPeripheriques(self.physique,simulation=True),places_reelles=self.ir_reels,
            rampe_reelle=self.ir_reels,barriere_reelle=True,radar_reel=True,
            options_radar={'ouvrir_bus':lambda _:self.radar},
            fabrique_barriere=lambda:Servo(simulation=True),duree_mouvement=0.03,
            afficher=lambda t:None)
        self.addCleanup(self.fermer)
        self.b.demarrer(afficher_fenetre=False)
        self.b.ecran.show()  # les pages partenaires exigent isVisible pour le RFID/scanner
        self.attendre(lambda:self.b.prets and self.client.frais)
        self.assertEqual(self.b.erreurs,[])

    def activer(self):
        self.b.injecter('fermer-barriere')
        self.attendre(lambda:self.b.services.entree.barriere.est_ouverte() is False)
        self.commander('REMETTRE_EN_SERVICE')
        self.attendre(lambda:self.b.ecran.controleur.en_service)

    def confirmer_depot(self, place='E2.3'):
        self.activer()
        (self.capteurs_stm.rampe(True) if self.ir_reels else self.b.injecter('entree'))
        self.attendre(lambda:self.b.capteurs.presence_rampe() is True)
        e=self.b.ecran
        e.ecran_accueil.bouton_depot.click()
        self.b.pont.simuler_badge(CARTE_PAIE)
        self.attendre(lambda:e.page_carte._bouton_continuer.isEnabled())
        e.page_carte._bouton_continuer.click()
        e.page_reservation._choisir(place)
        self.assertEqual(e.ecran_courant(),'confirmation')
        e.page_confirmation._confirmer()
        self.attendre(lambda:e.ecran_courant()=='billet')
        self.numero=e.controleur.session.transaction_id
        self.attendre(lambda:e.page_billet._bouton_confirmer.isEnabled())

    def ranger(self):
        e=self.b.ecran
        e.page_billet._bouton_confirmer.click()
        self.attendre(lambda:self.b.services.entree.barriere.est_ouverte() is True)
        self.b.injecter('avance')
        self.attendre(lambda:len(self.mouvements)>=3)
        self.avancer(150)
        self.assertEqual(self.b.services.depot.etape,EtapeDepot.ATTENTE_VEHICULE)  # fourche sortie, rien soulevé
        self.attendre(lambda:self.b.services.depot.etape==EtapeDepot.TERMINE)
        self.attendre(lambda:not self.b.services.entree.active)
        self.assertEqual(self.b.t04.etat_transaction(self.numero),EtatTransaction.STATIONNEMENT)
        self.assertEqual(self.b.services.modele.etat(10),EtatPlace.OCCUPEE)
        e.controleur.retour_accueil()

    def paiement(self):
        # Le heartbeat final du moteur simulé est distinct de la fin T11.
        self.attendre(lambda: self.b.retrait.gestion.verifier_disponibilite(10, avec_ir=False) == '')
        e=self.b.ecran
        e.ecran_accueil.bouton_retrait.click()
        e.page_saisie_billet._champ.setText(str(self.numero)); e.page_saisie_billet._valider_manuel()
        self.attendre(lambda:e.ecran_courant()=='recuperation')
        e.ecran_recuperation.bouton_confirmer.click()
        self.attendre(lambda:self.phase('ATTENTE_PAIEMENT'))
        self.b.pont.simuler_badge(CARTE_PAIE)
        self.attendre(lambda:self.phase('ATTENTE_RETRAIT_MANUEL'))

    def test_parcours_complet_depuis_depot_jusqua_cloture_et_leds(self):
        self.confirmer_depot()
        self.assertEqual(len(self.mouvements),1)  # fermé, aucun ordre avant billet reçu
        self.attendre(lambda: any(i==0x340 and d[1:]==bytes([10,0,0,80,0])
                                 for i,d in self.physique.envoyees))
        self.ranger()
        self.attendre(lambda: any(i==0x340 and d[1:]==bytes([10,80,0,0,0])
                                 for i,d in self.physique.envoyees))
        e=self.b.services.entree
        nombre=len(self.mouvements)
        e.billet_confirme(self.numero,10)
        self.avancer(100)
        self.assertEqual(len(self.mouvements),nombre)
        self.paiement()
        avant=self.solde()
        self.b.injecter('sortie')
        self.attendre(lambda:self.phase('TERMINE'))
        self.assertEqual(self.b.services.modele.etat(10),EtatPlace.LIBRE)
        self.b.pont.simuler_badge(CARTE_PAIE); self.b.injecter('sortie'); self.avancer(200)
        self.assertEqual(self.nb_evenement('CLOTURE'),1)
        self.assertEqual(self.nb_evenement('PAYE'),1)
        self.assertEqual(self.solde(),avant)
        self.assertTrue(all(i in (0x080,0x130,0x340,0x360,0x361) for i,d in self.physique.envoyees))
        self.attendre(lambda: [d[2:] for i,d in self.physique.envoyees
                               if i==0x340 and d[1]==10][-1:] == [bytes([0,80,0,0])])
        couleurs=[d[2:] for i,d in self.physique.envoyees if i==0x340 and d[1]==10]
        for c in (bytes([0,0,80,0]),bytes([80,0,0,0]),bytes([0,80,0,0])):
            self.assertIn(c,couleurs)
        self.assertEqual(self.b.erreurs,[])

    def test_mise_hors_service_differee_pendant_billet_permet_fin_depot(self):
        self.confirmer_depot()
        ident=self.commander('METTRE_HORS_SERVICE',phase='ACCEPTEE')
        self.ranger()
        self.attendre(lambda:self.b.service.etat=='HORS_SERVICE')
        self.attendre(lambda:self.reponse(ident)['phase']=='TERMINEE')
        self.assertEqual(self.nb_evenement('DEBUT_FACTURATION'),1)

    def test_arret_immediat_billet_confirme_n_ouvre_plus_et_pas_de_cloture(self):
        self.confirmer_depot()
        self.commander('ARRET_IMMEDIAT')
        nombre=len(self.mouvements)
        self.b.ecran.page_billet._bouton_confirmer.click()
        self.b.injecter('avance'); self.avancer(250)
        self.assertEqual(len(self.mouvements),nombre)
        self.assertEqual(self.b.service.etat,'ARRET_VERROUILLE')
        self.assertEqual(self.nb_evenement('DEBUT_FACTURATION'),0)
        self.assertEqual(self.nb_evenement('CLOTURE'),0)

    def test_demarrage_ne_bouge_pas_barriere_et_radar_erreur_visible(self):
        self.assertEqual(self.mouvements,[])
        self.commander('REMETTRE_EN_SERVICE',phase='REFUSEE')
        self.assertEqual(self.b.service.etat,'HORS_SERVICE')
        self.radar.erreur=True
        self.attendre(lambda:not self.b.services.radar.est_disponible())
        self.assertIn('121',self.b.diagnostic()['radar_erreur'])
        self.assertEqual(self.mouvements,[])


    def test_erreur_105_can_verrouille_avant_depot_sans_rejeu_ni_servo(self):
        envoyer = self.physique.envoyer
        def file_pleine(ident, data):
            raise OSError(105, 'No buffer space available')
        self.physique.envoyer = file_pleine
        self.b.port.envoyer(0x340, bytes([201, 1, 0, 80, 0, 0]))
        self.attendre(lambda: self.b.service.etat == 'ARRET_VERROUILLE')
        self.assertIn('105', self.b.port.diagnostic()['erreur_envoi'])
        self.assertEqual(self.mouvements, [])
        self.assertEqual(self.b.services.depot.etape, EtapeDepot.INACTIF)
        self.assertEqual(self.nb_evenement('DEBUT_FACTURATION'), 0)
        emissions = len(self.physique.envoyees)
        self.physique.envoyer = envoyer
        self.avancer(1200)  # le retour du transport ne relance rien
        self.assertEqual(len(self.physique.envoyees), emissions)
        self.assertEqual(self.b.service.etat, 'ARRET_VERROUILLE')
        self.assertEqual(self.mouvements, [])

    def test_panne_servo_verrouille_sans_relance_ni_depart_t11(self):
        self.confirmer_depot()
        self.panne_servo=True
        self.b.ecran.page_billet._bouton_confirmer.click()
        self.attendre(lambda:self.b.service.etat=='ARRET_VERROUILLE')
        nombre=len(self.mouvements)
        self.panne_servo=False
        self.b.services.entree.billet_confirme(self.numero,10)
        self.avancer(250)
        self.assertEqual(len(self.mouvements),nombre)
        self.assertEqual(self.b.services.depot.etape,EtapeDepot.INTERROMPU)   # fourche sortie au billet, rien soulevé
        self.assertEqual(self.nb_evenement('DEBUT_FACTURATION'),0)

    def test_arret_pendant_ouverture_ne_referme_pas_et_bloque_t11(self):
        self.confirmer_depot()
        self.b.ecran.page_billet._bouton_confirmer.click()
        self.commander('ARRET_IMMEDIAT')
        nombre=len(self.mouvements)
        self.b.injecter('avance'); self.avancer(800)
        self.assertEqual(len(self.mouvements),nombre)
        self.assertIsNone(self.b.services.entree.barriere.est_ouverte())
        self.assertEqual(self.b.services.depot.etape,EtapeDepot.INTERROMPU)   # fourche sortie au billet, rien soulevé
        self.assertEqual(self.nb_evenement('DEBUT_FACTURATION'),0)

    def test_reinitialiser_reste_hors_service_sans_nouveau_mouvement(self):
        self.activer()
        self.commander('ARRET_IMMEDIAT')
        self.commander('REINITIALISER',phase='REFUSEE')
        self.b.injecter('fermer-barriere')
        self.attendre(lambda:self.b.services.entree.barriere.est_ouverte() is False)
        self.b.injecter('intervention')
        self.attendre(lambda:any(e.get('action')=='intervention' for e in self.b.evenements))
        nombre=len(self.mouvements)
        self.commander('REINITIALISER')
        self.assertEqual(self.b.service.etat,'HORS_SERVICE')
        self.avancer(250)
        self.assertEqual(len(self.mouvements),nombre)

    def test_coupure_mqtt_differe_puis_reconnexion_sans_rejeu(self):
        self.confirmer_depot(); self.ranger(); self.paiement()
        ident=self.commander('METTRE_HORS_SERVICE',phase='ACCEPTEE')
        self.b.injecter('couper')
        self.attendre(lambda:not self.b.supervision.transport.etat[0])
        self.b.injecter('sortie')
        self.attendre(lambda:self.b.service.etat=='HORS_SERVICE')
        self.assertEqual(self.nb_evenement('CLOTURE'),1)
        self.assertEqual(self.b.services.modele.etat(10),EtatPlace.LIBRE)
        mouvements=len(self.mouvements)
        self.b.injecter('reconnecter')
        self.attendre(lambda:self.client.frais and self.reponse(ident)['phase']=='TERMINEE',12000)
        self.transport.publier('commande',self.journal.demande(ident))
        self.avancer(300)
        self.assertEqual(len(self.mouvements),mouvements)
        self.assertEqual(self.nb_evenement('PAYE'),1)
        self.assertEqual(self.nb_evenement('CLOTURE'),1)

    def test_luminosite_et_reponses_t07_proviennent_du_port_peripherique(self):
        self.attendre(lambda:self.b.services.luminosite.derniere_mesure==2048)
        self.stm.changer_luminosite(100)
        self.attendre(lambda:self.b.services.luminosite.derniere_mesure==100)
        self.attendre(lambda: any(i==0x130 and d[1:]==bytes([1,255,255,255])
                                 for i,d in self.physique.envoyees))
        self.attendre(lambda:self.b.suivi_t07.diagnostic().get('0x351/1')=='ACCEPTEE')
        self.b.can_mixte._recevoir_physique(0x320,b'\xff\xff')
        self.assertEqual(self.b.services.luminosite.derniere_mesure,100)
        self.assertEqual(self.b.services.eclairage.mesure,100)


class TestsIRSelectionnesReels(unittest.TestCase):
    """Même sélection que le Pi ; ses sources sont doubles sur un bus séparé ici."""
    ir_reels = True
    setUpClass = classmethod(TestsParcoursPeripheriques.setUpClass.__func__)
    setUp = TestsParcoursPeripheriques.setUp
    attendre = TestsParcoursPeripheriques.attendre
    avancer = TestsParcoursPeripheriques.avancer
    reponse = TestsParcoursPeripheriques.reponse
    commander = TestsParcoursPeripheriques.commander
    phase = TestsParcoursPeripheriques.phase
    nb_evenement = TestsParcoursPeripheriques.nb_evenement
    solde = TestsParcoursPeripheriques.solde
    fermer = TestsParcoursPeripheriques.fermer
    activer = TestsParcoursPeripheriques.activer
    confirmer_depot = TestsParcoursPeripheriques.confirmer_depot

    def ranger_manuellement(self):
        self.confirmer_depot()
        self.b.ecran.page_billet._bouton_confirmer.click()
        self.attendre(lambda:self.b.services.entree.barriere.est_ouverte() is True)
        self.capteurs_stm.rampe(False)
        self.attendre(lambda:self.b.services.depot.sequence_terminee)
        self.assertFalse(self.b.services.depot.depot_confirme)
        self.assertEqual(self.nb_evenement('DEBUT_FACTURATION'),0)
        self.capteurs_stm.place(10,True)
        self.attendre(lambda:self.b.services.depot.etape==EtapeDepot.TERMINE)
        self.attendre(lambda:not self.b.services.entree.active)
        self.b.ecran.controleur.retour_accueil()
        self.avancer(250)  # dernier heartbeat du simulateur : moteur revenu disponible

    def ouvrir_retrait(self):
        e=self.b.ecran
        e.ecran_accueil.bouton_retrait.click()
        e.page_saisie_billet._champ.setText(str(self.numero)); e.page_saisie_billet._valider_manuel()
        self.attendre(lambda:e.ecran_courant()=='recuperation')
        e.ecran_recuperation.bouton_confirmer.click()

    def test_ir_sur_bus_separe_aucun_passage_virtuel_ne_valide_depot_ou_sortie(self):
        self.ranger_manuellement()
        self.ouvrir_retrait()
        self.attendre(lambda:self.phase('ATTENTE_PAIEMENT'))
        self.b.pont.simuler_badge(CARTE_PAIE)
        self.attendre(lambda:self.phase('ATTENTE_ABSENCE_PLACE'))
        self.assertEqual(self.b.services.modele.presence(10),Presence.PRESENT)
        self.capteurs_stm.place(10,False)
        self.attendre(lambda:self.phase('ATTENTE_PRESENCE_SORTIE'))
        self.assertEqual(self.nb_evenement('CLOTURE'),0)
        self.b.injecter('sortie'); self.avancer(150)
        self.assertEqual(self.nb_evenement('CLOTURE'),0)
        self.capteurs_stm.rampe(True)
        self.attendre(lambda:self.phase('ATTENTE_RETRAIT_MANUEL'))
        self.capteurs_stm.rampe(False)
        self.attendre(lambda:self.phase('TERMINE'))
        self.assertEqual(self.nb_evenement('CLOTURE'),1)
        self.assertEqual(self.b.services.modele.etat(10),EtatPlace.LIBRE)
        self.assertEqual(self.b.erreurs,[])

    def test_etat_rampe_manquant_refuse_paiement_sans_reprise_tardive(self):
        self.ranger_manuellement()
        self.capteurs_stm.muet_haut=True
        self.ouvrir_retrait()
        self.attendre(lambda:self.b.service.etat=='ARRET_VERROUILLE')
        self.assertEqual(self.nb_evenement('GEL'),0)
        self.assertEqual(self.nb_evenement('PAYE'),0)
        self.capteurs_stm.muet_haut=False
        self.avancer(1200)
        self.assertEqual(self.b.service.etat,'ARRET_VERROUILLE')
        self.assertEqual(self.nb_evenement('GEL'),0)


if __name__=='__main__': unittest.main()
