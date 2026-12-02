"""Raccord T04/T05/T12 : vrais modules, Mosquitto réel ; imprimante simulée ici.

Deux canaux CAN virtuels séparés représentent le port imprimante et le port
mécanique. Aucun matériel ; aucun faux résultat du simulateur mécanique ne doit
valider l'impression physique. Les tests matériels restent à faire sur le Pi.
"""
from datetime import datetime
import os
from pathlib import Path
import struct
import sys
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

PROG = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PROG / "rpi"), str(PROG)]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from communications.can_bus import ServiceCAN
from exemples.impression_t04_banc import BilletsT04Banc, CanImpressionSeule
from exemples.simulateur_stm32_borne import SimulateurStm32Borne
from modules.billets import EtatImpression
from modules.facturation import EtatTransaction
from outils.essai_paiement_imprimante import BancPaiementImprimante
import test_t12_paiement_mqtt as parcours


class PortCapture:
    def __init__(self):
        self.envoyees = []
    def envoyer(self, ident, data):
        self.envoyees.append((ident, bytes(data)))
    def abonner(self, identifiants, rappel):
        self.ids, self.rappel = identifiants, rappel


class TestsContratImprimante(unittest.TestCase):
    def setUp(self):
        self.capture = PortCapture()
        self.port = CanImpressionSeule(self.capture, simulation=True)
        self.donnees = {"transaction_id": 123456, "place": 10,
                        "cree_a": datetime(2026, 12, 2, 12, 34, 56),
                        "tarif_centimes_par_minute": 10}
        self.billets = BilletsT04Banc(self.port, lambda n: self.donnees, lambda: True)

    def test_aucune_commande_moteur_ir_arret_heartbeat_ou_led(self):
        for ident in (0x100, 0x110, 0x120, 0x004, 0x040, 0x302, 0x340, 0x350):
            with self.assertRaises(ValueError):
                self.port.envoyer(ident, b"\x01\x01\x00")
        with self.assertRaises(ValueError):
            self.port.abonner(None, lambda *a: None)
        self.assertEqual(self.capture.envoyees, [])

    def test_donnees_et_date_t04_pour_premier_billet_et_reimpression(self):
        for _ in range(2):
            self.billets.demander_impression(123456, 10, datetime(2027, 1, 1))
        self.assertEqual([i for i, _ in self.capture.envoyees], [0x360, 0x361] * 2)
        self.assertEqual(self.capture.envoyees[0][1][2:6], struct.pack("<I", 123456))
        for index in (1, 3):
            self.assertEqual(self.capture.envoyees[index][1][1:], bytes([26, 12, 2, 12, 34, 56]))
        self.assertNotEqual(self.capture.envoyees[0][1][0], self.capture.envoyees[2][1][0])

    def test_prix_et_identite_incompatibles_refuses_sans_emission(self):
        with self.assertRaises(ValueError):
            self.billets.demander_impression(654321, 10, datetime.now())
        with self.assertRaises(ValueError):
            self.billets.demander_impression(123456, 1, datetime.now())
        self.donnees["tarif_centimes_par_minute"] = 20
        with self.assertRaisesRegex(ValueError, "Tarif"):
            self.billets.demander_impression(123456, 10, datetime.now())
        self.assertEqual(self.capture.envoyees, [])

    def test_autorisation_et_port_invalide_sans_repli(self):
        b = BilletsT04Banc(self.port, lambda n: self.donnees, lambda: False)
        with self.assertRaisesRegex(ValueError, "hors service"):
            b.demander_impression(123456, 10, datetime.now())
        for ident, data in ((0x360, b"\0" * 7), (0x360, b"\0" * 8),
                            (0x361, bytes([1, 26, 2, 30, 1, 2, 3]))):
            with self.assertRaises(ValueError):
                self.port.envoyer(ident, data)
        self.assertEqual(self.capture.envoyees, [])


class _ServiceCapture(ServiceCAN):
    def __init__(self, channel):
        super().__init__(interface="virtual", channel=channel)
        self.envoyees = []
    def envoyer(self, ident, donnees):
        self.envoyees.append((ident, bytes(donnees)))
        super().envoyer(ident, donnees)


class TestsParcoursImprimante(parcours.TestsPaiementMQTT):
    """Conserve aussi les 8 scénarios T12/MQTT avec ce nouvel assemblage."""
    def setUp(self):
        canal = "imprimante-test-" + uuid4().hex
        self.can_imprimante = _ServiceCapture(canal)
        self.port_impression = CanImpressionSeule(self.can_imprimante, simulation=True)
        self.stm_imprimante = SimulateurStm32Borne(channel=canal, duree_impression_s=0.2)
        self.stm_imprimante.demarrer()
        self.addCleanup(self.stm_imprimante.arreter)
        def fabrique(dossier, **kw):
            return BancPaiementImprimante(dossier, port_impression=self.port_impression, **kw)
        self.modification = patch.object(parcours, "BancEcranMQTT", fabrique)
        self.modification.start()
        self.addCleanup(self.modification.stop)
        super().setUp()

    def imprimer(self):
        self.activer()
        self.b.injecter("imprimer")
        self.attendre(lambda: len(self.can_imprimante.envoyees) == 2)
        self.attendre(lambda: self.b.ecran.page_billet._bouton_confirmer.isEnabled())

    def test_page_billet_t04_puis_retrait_sans_commande_mecanique_sur_port_imprimante(self):
        self.imprimer()
        b = self.b
        self.assertEqual(b.ecran.ecran_courant(), "billet")
        self.assertEqual(b.ecran.page_billet._numero.text(), f"{b.numero:06d}")
        data = self.can_imprimante.envoyees[0][1]
        self.assertEqual((struct.unpack("<I", data[2:6])[0], data[6]), (b.numero, 10))
        self.assertIsNone(b.ecran.controleur.session.operation)
        b.ecran.page_billet._bouton_confirmer.click()
        self.assertEqual(b.ecran.ecran_courant(), "accueil")
        self.assertFalse(b.services.depot.occupe)
        self.ouvrir_paiement()
        self.payer()
        self.attendre(lambda: self.phase("ATTENTE_RETRAIT_MANUEL"))
        b.injecter("sortie")
        self.attendre(lambda: self.phase("TERMINE"))
        self.assertEqual(self.nb_evenement("CLOTURE"), 1)
        self.assertEqual([i for i, d in self.can_imprimante.envoyees], [0x360, 0x361])
        self.assertEqual(len(self.commandes_mecaniques()), 14)
        self.assertEqual(b.erreurs, [])

    def test_repetition_terminal_et_reconnexion_ne_reimpriment_pas(self):
        self.imprimer()
        self.b.injecter("imprimer")
        self.avancer(150)
        self.assertEqual(len(self.can_imprimante.envoyees), 2)
        self.b.injecter("couper")
        self.attendre(lambda: not self.b.supervision.transport.etat[0])
        self.b.injecter("reconnecter")
        self.attendre(lambda: self.client.frais and self.b.supervision.transport.etat[0])
        self.avancer(150)
        self.assertEqual(len(self.can_imprimante.envoyees), 2)
        self.b.ecran.page_billet._bouton_reimprimer.click()
        self.attendre(lambda: len(self.can_imprimante.envoyees) == 4)
        self.attendre(lambda: self.b.ecran.page_billet._bouton_confirmer.isEnabled())
        self.assertEqual(self.can_imprimante.envoyees[0][1][2:], self.can_imprimante.envoyees[2][1][2:])
        self.assertEqual(self.nb_evenement("CREATION"), 1)
        self.assertEqual(self.nb_evenement("PAYE"), 0)

    def test_reponse_du_mauvais_bus_ne_valide_pas_imprimante(self):
        self.stm_imprimante.arreter()
        self.activer()
        self.b.injecter("imprimer")
        self.attendre(lambda: len(self.can_imprimante.envoyees) == 2)
        seq = self.b.ecran.page_billet._sequence
        # Le vieux simulateur Borne existe encore sur le canal mécanique ; même
        # sa réponse portant le bon numéro de séquence ne doit pas être retenue.
        self.b.services.simulateur_borne._repondre(seq, 2)
        self.avancer(300)
        self.assertEqual(self.b.billets_impression.etat_brut(seq), EtatImpression.EN_ATTENTE)
        self.attendre(lambda: self.b.billets_impression.etat_brut(seq) == EtatImpression.SANS_REPONSE)
        self.attendre(lambda: self.b.ecran.page_billet._bouton_confirmer.isEnabled())
        self.assertIn("Notez votre numéro", self.b.ecran.page_billet._etat.text())
        self.assertEqual(self.b.ecran.page_billet._numero.text(), f"{self.b.numero:06d}")
        self.b.ecran.page_billet._bouton_confirmer.click()
        self.assertEqual(self.b.ecran.ecran_courant(), "accueil")
        self.assertFalse(self.b.services.depot.occupe)
        self.assertEqual(self.nb_evenement("PAYE"), 0)
        self.assertEqual(self.b.t04.etat_transaction(self.b.numero), EtatTransaction.STATIONNEMENT)

    def test_imprimer_hors_service_refuse_et_port_physique_inaccessible_aux_moteurs(self):
        self.b.injecter("imprimer")
        self.avancer(150)
        self.assertEqual(self.can_imprimante.envoyees, [])
        for ident in (0x100, 0x110, 0x120, 0x004, 0x040, 0x302):
            with self.assertRaises(ValueError):
                self.port_impression.envoyer(ident, b"\x01\x00\x00")
        self.assertEqual(self.can_imprimante.envoyees, [])
        self.assertTrue(self.b.services.simulation)  # malgré SIMULATION=False dans main
        self.assertIs(self.b.services.billets, self.b.billets_impression)


if __name__ == "__main__":
    unittest.main()
