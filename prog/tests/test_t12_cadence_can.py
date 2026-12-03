"""Régression de l'erreur CAN 105 observée sur Pi ; aucun matériel utilisé."""
import errno
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'rpi'))
from application.can_peripheriques import PortPeripheriques, SuiviT07
from application.observations_peripheriques import ObservationsIR, TemoinsPlaces
from modules.eclairage import GestionEclairage
from modules.stationnement import ModeleStationnement, Presence


class FileCANLimitee:
    """Dix places, vidage en 20 ms : contrairement au CAN virtuel illimité."""
    def __init__(self, horloge):
        self.horloge = horloge
        self.en_vol, self.envoyees, self.rappels = [], [], []
        self.essais = self.maximum = 0
        self.panne = False
        self.ack_immediat = False

    def demarrer(self):
        pass

    def arreter(self):
        pass

    def abonner(self, ids, rappel):
        self.rappels.append((ids, rappel))

    def recevoir(self, ident, d):
        for ids, rappel in self.rappels:
            if ids is None or ident in ids:
                rappel(ident, bytes(d))

    def envoyer(self, ident, d):
        self.essais += 1
        maintenant = self.horloge()
        self.en_vol = [t for t in self.en_vol if maintenant - t < 0.02]
        if self.panne or len(self.en_vol) >= 10:
            raise OSError(errno.ENOBUFS, 'No buffer space available')
        self.en_vol.append(maintenant)
        self.maximum = max(self.maximum, len(self.en_vol))
        self.envoyees.append((maintenant, ident, bytes(d)))
        if self.ack_immediat and ident in (0x130, 0x340):
            reponse = (0x341 if d[1] <= 7 else 0x342) if ident == 0x340 else 0x350 + d[1]
            self.recevoir(reponse, [d[0], d[1], 1])


class TestsCadenceCAN(unittest.TestCase):
    def setUp(self):
        self.temps = 100.0
        self.can = FileCANLimitee(lambda: self.temps)
        self.evenements = []
        self.port = PortPeripheriques(self.can, horloge=lambda: self.temps,
                                     publier=self.evenements.append)
        self.suivi = SuiviT07(self.port, horloge=lambda: self.temps,
                            publier=self.evenements.append)

    def charger_places(self):
        modele = ModeleStationnement()
        for n in range(1, 15):
            modele.changer_presence(n, Presence.ABSENT)
        TemoinsPlaces(self.port, modele, horloge=lambda: self.temps).actualiser()

    def test_demarrage_places_eclairage_ir_sans_saturer_file_dix(self):
        self.charger_places()
        GestionEclairage(self.port)
        self.can.recevoir(0x320, [0, 0])
        self.assertEqual(self.port.diagnostic()['t07_en_attente'], 16)
        self.assertEqual(self.can.envoyees, [])
        self.port.envoyer(0x080, b'\x01')
        self.port.envoyer(0x302, b'\x01')
        self.can.ack_immediat = True
        for _ in range(16):
            self.port.actualiser()
            # Même si la boucle est appelée plusieurs fois, aucune rafale.
            for _ in range(20):
                self.port.actualiser()
            self.temps += 0.11
        self.assertEqual(len(self.can.envoyees), 18)
        self.assertLessEqual(self.can.maximum, 3)
        self.assertEqual(self.port.diagnostic()['t07_en_attente'], 0)
        self.assertEqual(len(self.suivi.diagnostic()), 16)
        self.assertEqual(set(self.suivi.diagnostic().values()), {'ACCEPTEE'})
        dates = [t for t, i, _ in self.can.envoyees if i in (0x130, 0x340)]
        self.assertTrue(all(b - a >= 0.1 for a, b in zip(dates, dates[1:])))

    def test_derniere_couleur_par_cible_et_file_bornee(self):
        self.charger_places()
        for seq in range(100):
            self.port.envoyer(0x340, bytes([seq, 1, seq, 0, 0, 0]))
            self.port.envoyer(0x130, bytes([seq, 2, seq, 0, 0]))
        self.assertEqual(self.port.diagnostic()['t07_en_attente'], 15)
        self.port.actualiser()
        self.assertEqual(self.can.envoyees[0][2], bytes([99, 1, 99, 0, 0, 0]))

    def test_pas_de_rattrapage_en_rafale_apres_pause(self):
        self.charger_places()
        self.port.actualiser()
        self.temps += 60
        for _ in range(100):
            self.port.actualiser()
        self.assertEqual(len(self.can.envoyees), 2)

    def test_ack_ne_demarre_qu_a_emission_et_non_en_attente(self):
        self.charger_places()
        self.temps += 5
        self.suivi.actualiser()
        self.assertEqual(set(self.suivi.diagnostic().values()), {'EN_ATTENTE_EMISSION'})
        self.assertEqual(self.suivi.attentes, {})
        self.assertEqual(self.evenements, [])
        self.port.actualiser()
        self.temps += 0.9
        self.can.recevoir(0x341, [1, 1, 1])
        self.assertEqual(self.suivi.diagnostic()['0x341/1'], 'ACCEPTEE')
        self.assertEqual(self.suivi.diagnostic()['0x341/2'], 'EN_ATTENTE_EMISSION')

    def test_erreur_105_verrouille_sans_rejeu_ni_faux_timeout(self):
        self.charger_places()
        self.can.panne = True
        with self.assertRaises(OSError):
            self.port.actualiser()
        self.assertEqual(self.port.diagnostic()['t07_en_attente'], 0)
        self.assertIn('105', self.port.diagnostic()['erreur_envoi'])
        self.assertEqual(self.suivi.diagnostic()['0x341/1'], 'EMISSION_ECHOUEE')
        self.can.panne = False
        self.temps += 10
        for _ in range(3):
            with self.assertRaises(RuntimeError):
                self.port.actualiser()
        with self.assertRaises(RuntimeError):
            self.port.envoyer(0x302, b'\x01')
        self.can.recevoir(0x341, [1, 1, 1])  # tardif : ne rétablit pas le port
        self.suivi.actualiser()
        self.assertEqual(self.can.essais, 1)
        self.assertEqual(self.can.envoyees, [])
        self.assertEqual(self.suivi.diagnostic()['0x341/1'], 'EMISSION_ECHOUEE')
        self.assertFalse(any(e.get('etat') == 'SANS_REPONSE' for e in self.evenements))

    def test_impression_et_ir_immediats_sans_attendre_les_del(self):
        self.charger_places()
        commande = bytes([42, 1, 0x40, 0xE2, 1, 0, 10, 0])
        date = bytes([42, 26, 12, 2, 17, 42, 0])
        self.port.envoyer(0x360, commande)
        self.port.envoyer(0x361, date)
        self.port.envoyer(0x302, b'\x01')
        self.assertEqual([(i, d) for _, i, d in self.can.envoyees],
                         [(0x360, commande), (0x361, date), (0x302, b'\x01')])
        self.assertEqual(self.port.diagnostic()['t07_en_attente'], 14)

    def test_arret_annule_del_differes_sans_les_emettre(self):
        self.charger_places()
        self.port.arreter()
        with self.assertRaises(RuntimeError):
            self.port.actualiser()
        self.assertEqual(self.can.envoyees, [])
        self.assertEqual(self.port.diagnostic()['t07_en_attente'], 0)

    def test_perte_ir_reste_inconnue_meme_si_emissions_suspendues(self):
        modele = ModeleStationnement()
        ir = ObservationsIR(self.port, modele, horloge=lambda: self.temps)
        self.can.recevoir(0x301, [0, 0, 1, 1])
        self.can.recevoir(0x311, [0, 1, 1])
        self.temps += 4
        ir.actualiser(interroger=False)
        self.assertEqual(modele.presence(1), Presence.INCONNU)
        self.assertIsNone(ir.presence_rampe())
        self.assertEqual(self.can.envoyees, [])


if __name__ == '__main__':
    unittest.main()
