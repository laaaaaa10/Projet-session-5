"""
test_t06_etats_ir.py - T06 (RPi) : états physiques IR (modules/etats_ir.py).

  - états complets 0x301 / 0x311 (validité 1 et 0) et changements 0x300 / 0x310 ;
  - présent / absent / inconnu dans le ModeleStationnement partagé (T03, T11, T12) ;
  - compteurs : doublon ignoré, événement perdu ou STM32 redémarré -> resynchronisation 0x302 ;
  - heartbeats 0x042 / 0x041 : perte -> inconnu, retour -> lecture 0x302 ;
  - trames mal formées ignorées ; transitions distinguées des resynchronisations ;
  - vrai ServiceCAN sur bus virtuel, et Services(simulation=True).

Usage : python3 -m unittest prog/tests/test_t06_etats_ir.py -v

Projet ESA - 243-557 - Automne 2026
Auteur : William MacDonald (T06)
"""
import os
from pathlib import Path
import sys
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

RPI = Path(__file__).resolve().parents[1] / "rpi"
sys.path.insert(0, str(RPI))

from modules.etats_ir import (BAS, RAMPE, EtatsIR, EvenementIR, creer_etats_ir)  # noqa: E402
from modules.stationnement import EtatPlace, ModeleStationnement, Presence  # noqa: E402

P, A, I = Presence.PRESENT, Presence.ABSENT, Presence.INCONNU


class Horloge:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class CanFactice:
    def __init__(self):
        self.abonnements, self.envois, self.panne = [], [], False

    def abonner(self, ids, rappel):
        self.abonnements.append((tuple(ids), rappel))

    def desabonner(self, rappel):
        self.abonnements = [(i, r) for i, r in self.abonnements if r != rappel]

    def envoyer(self, ident, donnees):
        if self.panne:
            raise RuntimeError("bus CAN non démarré")
        self.envois.append((ident, bytes(donnees)))


def masque(*places_presentes):
    m = 0
    for numero in places_presentes:
        m |= 1 << (numero - 1)
    return bytes([m & 0xFF, m >> 8])


class Base(unittest.TestCase):
    def setUp(self):
        self.h, self.can, self.modele = Horloge(), CanFactice(), ModeleStationnement()
        self.ir = EtatsIR(self.can, self.modele, horloge=self.h)
        self.evts = []
        self.ir.abonner(self.evts.append)

    def trame(self, ident, *octets):
        self.ir.traiter_trame(ident, bytes(octets))

    def complet_bas(self, presentes=(), compteur=0, valide=1):
        self.ir.traiter_trame(0x301, masque(*presentes) + bytes([compteur, valide]))

    def heartbeats(self, secondes, bas=True, haut=True):
        """Heartbeats toutes les 0,5 s pendant `secondes`, avec mettre_a_jour."""
        for _ in range(int(secondes / 0.5)):
            self.h.t += 0.5
            if bas:
                self.trame(0x042, 0, 1)
            if haut:
                self.trame(0x041, 0, 1)
            self.ir.mettre_a_jour()


class TestEtatsComplets(Base):
    def test_abonnement_et_depart_inconnu(self):
        ids, rappel = self.can.abonnements[0]
        self.assertEqual(set(ids), {0x041, 0x042, 0x300, 0x301, 0x310, 0x311})
        self.assertEqual(self.ir.presence(1), I)
        self.assertEqual(self.ir.rampe(), I)
        self.assertEqual(self.can.envois, [])                  # rien n'est émis à la création

    def test_complet_bas_fixe_les_14_places(self):
        self.complet_bas(presentes=(1, 8, 14), compteur=5)
        for numero in range(1, 15):
            attendu = P if numero in (1, 8, 14) else A
            self.assertEqual(self.ir.presence(numero), attendu, numero)
            self.assertEqual(self.modele.presence(numero), attendu, numero)
        self.assertTrue(self.ir.etats()["valide"][BAS])
        self.assertEqual(len(self.evts), 14)
        self.assertFalse(any(e.transition for e in self.evts))   # resynchronisation, pas un passage

    def test_indices_vers_places(self):
        """Bit i de 0x301 = indice CAN i = place i+1 (E1.1 ... E2.7)."""
        self.ir.traiter_trame(0x301, bytes([0b00000010, 0b00100000, 0, 1]))
        self.assertEqual([n for n in range(1, 15) if self.ir.presence(n) == P], [2, 14])

    def test_complet_non_fiable_rend_inconnu(self):
        self.complet_bas(presentes=(3,))
        self.evts.clear()
        self.complet_bas(presentes=(3,), compteur=0, valide=0)
        self.assertTrue(all(self.modele.presence(n) == I for n in range(1, 15)))
        self.assertFalse(self.ir.etats()["valide"][BAS])
        self.assertEqual(len(self.evts), 14)
        self.assertTrue(all(e.presence == I and not e.transition for e in self.evts))

    def test_complet_ne_change_jamais_l_etat_logique(self):
        self.modele.changer_etat(4, EtatPlace.RESERVEE)
        self.complet_bas(presentes=(4,))
        self.assertEqual(self.modele.etat(4), EtatPlace.RESERVEE)

    def test_complet_mal_forme_ignore(self):
        self.complet_bas(presentes=(2,))
        for d in (b"\x00\x40\x00\x01", b"\x00\x00\x00", b"\x00\x00\x00\x02"):
            self.ir.traiter_trame(0x301, d)
        self.assertEqual(self.ir.presence(2), P)
        self.assertEqual(self.ir.diagnostic()["anomalies"], 3)

    def test_rampe_complet_et_non_fiable(self):
        self.trame(0x311, 1, 7, 1)
        self.assertEqual(self.ir.rampe(), P)
        self.assertEqual(self.evts, [EvenementIR(RAMPE, None, P, False)])
        self.trame(0x311, 1, 7, 0)
        self.assertEqual(self.ir.rampe(), I)
        self.trame(0x311, 2, 7, 1)                              # état 2 : mal formée
        self.assertEqual(self.ir.rampe(), I)

    def test_modele_realigne_si_un_autre_module_l_a_change(self):
        self.complet_bas(presentes=(5,))
        self.modele.changer_presence(5, Presence.INCONNU)       # p. ex. T12 après une erreur
        self.evts.clear()
        self.complet_bas(presentes=(5,), compteur=0)
        self.assertEqual(self.modele.presence(5), P)
        self.assertEqual(self.evts, [])                         # pas de changement pour T06


class TestChangements(Base):
    """Compteurs et transitions ; heartbeats non surveillés ici (voir TestHeartbeats)."""
    def setUp(self):
        super().setUp()
        self.ir.surveiller_heartbeat = False
        self.complet_bas(compteur=10)
        self.trame(0x311, 0, 20, 1)
        self.evts.clear()

    def test_transition_place(self):
        self.trame(0x300, 6, 1, 11)                             # indice 6 = place 7 (E1.7)
        self.assertEqual(self.modele.presence(7), P)
        self.assertEqual(self.evts, [EvenementIR(BAS, 7, P, True)])
        self.trame(0x300, 6, 0, 12)
        self.assertEqual(self.modele.presence(7), A)
        self.assertEqual(self.can.envois, [])

    def test_doublon_ignore(self):
        self.trame(0x300, 0, 1, 11)
        self.trame(0x300, 0, 1, 11)
        self.assertEqual(len(self.evts), 1)
        self.ir.mettre_a_jour()
        self.assertEqual(self.can.envois, [])

    def test_compteur_repete_avec_autre_etat(self):
        self.trame(0x300, 0, 1, 11)
        self.trame(0x300, 0, 0, 11)                             # incohérent : ignoré
        self.assertEqual(self.modele.presence(1), P)
        self.ir.mettre_a_jour()
        self.assertEqual(self.can.envois, [(0x302, b"\x01")])  # on redemande l'état complet
        self.trame(0x310, 0, 1, 21)
        self.trame(0x310, 0, 0, 21)
        self.assertEqual(self.ir.rampe(), P)

    def test_evenement_perdu_demande_resynchro(self):
        self.trame(0x300, 2, 1, 13)                             # 11 et 12 perdus
        self.assertEqual(self.modele.presence(3), P)            # appliqué quand même
        self.ir.mettre_a_jour()
        self.assertEqual(self.can.envois, [(0x302, b"\x01")])
        self.assertIn("saute de 3", self.ir.diagnostic()["dernieres_anomalies"][-1])

    def test_stm32_redemarre_compteur_recule(self):
        self.trame(0x300, 2, 1, 1)
        self.assertEqual(self.modele.presence(3), P)
        self.ir.mettre_a_jour()
        self.assertEqual(self.can.envois, [(0x302, b"\x01")])
        self.assertIn("recule", self.ir.diagnostic()["dernieres_anomalies"][-1])

    def test_compteur_255_vers_0_normal(self):
        self.complet_bas(compteur=255)
        self.trame(0x300, 0, 1, 0)
        self.ir.mettre_a_jour()
        self.assertEqual(self.can.envois, [])
        self.assertEqual(self.modele.presence(1), P)

    def test_resynchro_limitee_a_une_par_seconde(self):
        self.trame(0x300, 0, 1, 15)
        self.ir.mettre_a_jour()
        self.trame(0x300, 0, 0, 20)
        self.h.t += 0.5
        self.ir.mettre_a_jour()
        self.assertEqual(len(self.can.envois), 1)
        self.h.t += 0.5
        self.ir.mettre_a_jour()
        self.assertEqual(len(self.can.envois), 2)
        self.complet_bas(compteur=20)                           # réponse reçue : plus de demande
        self.h.t += 5
        self.ir.mettre_a_jour()
        self.assertEqual(len(self.can.envois), 2)

    def test_changement_mal_forme_ignore(self):
        for d in (b"\x0e\x01\x0b", b"\x00\x02\x0b", b"\x00\x01"):
            self.ir.traiter_trame(0x300, d)
        self.ir.traiter_trame(0x310, b"\x01\x01\x15")           # indice de rampe 1 : invalide
        self.assertEqual(self.evts, [])
        self.assertEqual(self.ir.diagnostic()["anomalies"], 4)

    def test_rampe_presence_puis_absence(self):
        self.trame(0x310, 0, 1, 21)
        self.trame(0x310, 0, 0, 22)
        self.assertEqual(self.evts, [EvenementIR(RAMPE, None, P, True),
                                     EvenementIR(RAMPE, None, A, True)])
        for n in range(1, 15):
            self.assertEqual(self.modele.presence(n), A)        # la rampe n'est pas une place

    def test_resynchro_rampe_cible_haut_et_tous(self):
        self.trame(0x310, 0, 1, 30)
        self.ir.mettre_a_jour()
        self.assertEqual(self.can.envois, [(0x302, b"\x02")])
        self.h.t += 2
        self.trame(0x310, 0, 0, 40)
        self.trame(0x300, 0, 1, 40)
        self.ir.mettre_a_jour()
        self.assertEqual(self.can.envois[-1], (0x302, b"\xff"))   # les deux groupes : une seule demande

    def test_changement_sans_complet_demande_lecture(self):
        ir = EtatsIR(CanFactice(), ModeleStationnement(), horloge=self.h)
        ir.traiter_trame(0x300, bytes([3, 1, 50]))
        self.assertEqual(ir.presence(4), P)
        self.assertEqual(ir.presence(5), I)                     # les autres restent inconnues
        ir.mettre_a_jour()
        self.assertEqual(ir.can.envois, [(0x302, b"\x01")])


class TestHeartbeats(Base):
    def test_perte_du_bas_rend_les_places_inconnues(self):
        self.heartbeats(1.0)
        self.complet_bas(presentes=(2,))
        self.trame(0x311, 1, 0, 1)
        self.evts.clear()
        self.heartbeats(1.0, bas=False)                         # 1 s sans heartbeat du BAS : rien
        self.assertEqual(self.modele.presence(2), P)
        self.heartbeats(1.0, bas=False)                         # 2 s : perdu
        self.assertTrue(all(self.modele.presence(n) == I for n in range(1, 15)))
        self.assertEqual(self.ir.rampe(), P)                    # le HAUT est toujours là
        self.assertTrue(all(not e.transition for e in self.evts))
        self.assertEqual(self.can.envois, [])

    def test_retour_du_bas_demande_lecture(self):
        self.heartbeats(1.0)
        self.complet_bas(presentes=(2,))
        self.heartbeats(2.0, bas=False)
        self.heartbeats(0.5)
        self.assertEqual(self.can.envois, [(0x302, b"\x01")])
        self.complet_bas(presentes=(2,))
        self.assertEqual(self.modele.presence(2), P)

    def test_perte_du_haut_rend_la_rampe_inconnue(self):
        self.heartbeats(1.0)
        self.trame(0x311, 0, 0, 1)
        self.complet_bas()
        self.heartbeats(2.0, haut=False)
        self.assertEqual(self.ir.rampe(), I)
        self.assertEqual(self.modele.presence(1), A)

    def test_aucun_heartbeat_au_demarrage(self):
        self.h.t += 2
        self.ir.mettre_a_jour()
        self.assertTrue(self.ir.diagnostic()["heartbeat_perdu"][BAS])
        self.trame(0x042, 0, 1)
        self.ir.mettre_a_jour()
        self.assertEqual(self.can.envois, [(0x302, b"\x01")])  # le BAS arrive : on le lit

    def test_simulation_sans_surveillance(self):
        modele = ModeleStationnement()
        for n in range(1, 15):
            modele.changer_presence(n, A)
        ir = creer_etats_ir(CanFactice(), modele, simulation=True)
        self.assertEqual(ir.presence(1), A)                     # part de ce que le modèle contient
        ir.horloge = lambda: 1e9
        ir.mettre_a_jour()
        self.assertEqual(modele.presence(1), A)


class TestDivers(Base):
    def test_demander_lecture(self):
        self.assertTrue(self.ir.demander_lecture())
        self.assertTrue(self.ir.demander_lecture(0x02))
        self.assertEqual(self.can.envois, [(0x302, b"\xff"), (0x302, b"\x02")])
        with self.assertRaises(ValueError):
            self.ir.demander_lecture(3)

    def test_bus_absent(self):
        self.can.panne = True
        self.assertFalse(self.ir.demander_lecture())
        self.assertIn("non démarré", self.ir.diagnostic()["erreur_envoi"])

    def test_abonne_defaillant_n_empeche_pas_les_autres(self):
        recus = []
        self.ir.desabonner(self.evts.append)
        self.ir.abonner(lambda e: 1 / 0)
        self.ir.abonner(recus.append)
        with self.assertLogs("modules.etats_ir", level="ERROR"):
            self.trame(0x311, 1, 0, 1)
        self.assertEqual(len(recus), 1)

    def test_arreter_desabonne(self):
        self.ir.arreter()
        self.assertEqual(self.can.abonnements, [])


class TestServiceCANVirtuel(unittest.TestCase):
    """Vrai ServiceCAN (python-can, bus virtuel) : trames émises par un « STM32 » simulé."""
    def test_trames_reelles(self):
        import can
        from communications.can_bus import ServiceCAN
        canal = f"t06-{os.getpid()}"
        service = ServiceCAN(interface="virtual", channel=canal)
        stm32 = can.Bus(interface="virtual", channel=canal)
        try:
            service.demarrer()
            modele = ModeleStationnement()
            ir = EtatsIR(service, modele)
            ir.demander_lecture()
            demande = stm32.recv(1.0)
            self.assertEqual((demande.arbitration_id, bytes(demande.data)), (0x302, b"\xff"))
            for ident, d in ((0x042, b"\x00\x01"), (0x301, masque(9) + b"\x03\x01"),
                             (0x300, b"\x00\x01\x04"), (0x311, b"\x01\x02\x01")):
                stm32.send(can.Message(arbitration_id=ident, data=d, is_extended_id=False))
            fin = time.monotonic() + 2
            while time.monotonic() < fin and not (modele.presence(1) == P and ir.rampe() == P):
                time.sleep(0.01)
            self.assertEqual(modele.presence(9), P)
            self.assertEqual(modele.presence(1), P)
            self.assertEqual(modele.presence(2), A)
            self.assertEqual(ir.rampe(), P)
        finally:
            stm32.shutdown()
            service.arreter()


class TestServices(unittest.TestCase):
    """Services (T01) en simulation : T06 branché, places libres et sélectionnables."""
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_t06_dans_services(self):
        from interface.src.hardware.services import Services
        services = Services(simulation=True)
        try:
            self.assertIsInstance(services.ir, EtatsIR)
            self.assertEqual(services.ir.presence(1), A)
            services.mettre_a_jour()
            self.assertEqual(services.modele.presence(1), A)
            services.ir.traiter_trame(0x300, bytes([0, 1, 1]))   # un véhicule arrive en E1.1
            self.assertEqual(services.modele.presence(1), P)
        finally:
            services.ir.arreter()
            if services._donnees_temp is not None:
                services._donnees_temp.cleanup()


if __name__ == "__main__":
    unittest.main()
