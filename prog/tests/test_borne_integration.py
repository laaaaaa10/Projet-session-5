"""Essais du vrai C Borne + clients Pi ; Sedrick Noiseux, 2026-12-02.

La HAL est simulée. Ces résultats ne prouvent ni câblage, ni CAN physique,
ni sortie de papier. Le build ARM est une vérification distincte (Makefile).
"""
import ctypes as C
from datetime import datetime
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

PROG = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PROG / 'rpi'), str(PROG)]
from modules.billets import GestionBillets, EtatImpression, ERREURS
from modules.heartbeat import EmetteurHeartbeat


class Banc:
    def __init__(self, lib, debut=0):
        self.c = lib
        self.temps = debut
        self.c.banc_reset(C.c_uint32(debut))

    def rx(self, ident, data, *, ide=0, rtr=0):
        tampon = (C.c_uint8 * max(8, len(data)))(*data)
        self.c.banc_reception(ident, tampon, len(data), ide, rtr)

    def tour(self, temps=None):
        if temps is not None:
            self.temps = temps
        self.c.banc_tour(C.c_uint32(self.temps))

    def trames(self, ident=None):
        resultat = [(self.c.banc_id(i), bytes(self.c.banc_octet(i, j)
                    for j in range(self.c.banc_dlc(i)))) for i in range(self.c.banc_nb_tx())]
        return [d for i, d in resultat if i == ident] if ident is not None else resultat

    def vider(self):
        self.c.banc_effacer_trace()

    def paire(self, seq=7, transaction=123456, place=12):
        self.rx(0x360, bytes([seq, 1]) + transaction.to_bytes(4, 'little') + bytes([place, 0]))
        self.rx(0x361, bytes([seq, 26, 12, 2, 15, 0, 0]))

    def couleur(self, indice):
        # APA102 : 4 octets début, luminosité/B/G/R par DEL.
        return tuple(self.c.banc_spi_octet(4 + indice * 4 + n) for n in (3, 2, 1))


@unittest.skipUnless(shutil.which('gcc'), 'gcc requis pour compiler le vrai C Borne')
class FirmwareBorne(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory(prefix='esa-borne-')
        cls.addClassCleanup(cls.temp.cleanup)
        base = PROG / 'stm32_borne'
        sources = [PROG / 'tests/borne/faux_peripheriques.c']
        sources += [base / 'Core/Src' / f'{n}.c' for n in (
            'can_borne', 'noeud_borne', 'impression', 'luminosite', 'escpos', 'logo_esa', 't07_del')]
        sources += [base / 'Drivers/BSP/RgbLedChain/rgb_led_chain.c']
        so = Path(cls.temp.name) / 'borne.so'
        subprocess.run(['gcc', '-shared', '-fPIC', '-std=c11', '-Wall', '-Wextra', '-Werror',
            '-I' + str(PROG / 'tests/borne/fake_hal'), '-I' + str(base / 'Core/Inc'),
            '-I' + str(base / 'Drivers/BSP/RgbLedChain'),
            *map(str, sources), '-o', str(so)], check=True)
        cls.c = C.CDLL(str(so))
        cls.c.banc_reception.argtypes = [C.c_uint16, C.POINTER(C.c_uint8), C.c_uint8, C.c_int, C.c_int]
        cls.c.CanBorne_Envoyer.argtypes = [C.c_uint16, C.POINTER(C.c_uint8), C.c_uint8]
        cls.c.CanBorne_Envoyer.restype = C.c_bool
        for f in ('NoeudBorne_Verrouille', 'NoeudBorne_RpiEnLigne', 'Impression_EstOccupee'):
            getattr(cls.c, f).restype = C.c_bool

    def setUp(self):
        self.b = Banc(self.c)

    def test_heartbeat_500_ms_compteur_et_debordement(self):
        self.b.tour()
        self.assertEqual(self.b.trames(0x043), [b'\x00\x01'])
        self.b.tour(499)
        self.assertEqual(len(self.b.trames(0x043)), 1)
        for n in range(1, 257):
            self.b.tour(n * 500)
        self.assertEqual(self.b.trames(0x043)[-2:], [b'\xff\x01', b'\x00\x01'])
        self.assertEqual(self.b.trames(0x040), [])  # la Borne ne se fait jamais passer pour le Pi

    def test_temps_systeme_deborde_sans_casser_heartbeat(self):
        self.b = Banc(self.c, 0xFFFFFF00)
        self.b.tour()
        self.b.tour((0xFFFFFF00 + 500) % 2**32)
        self.assertEqual(self.b.trames(0x043), [b'\x00\x01', b'\x01\x01'])

    def test_places_8_14_et_niveau1_sur_vraie_image_spi(self):
        self.b.tour()
        for place in (8, 14):
            self.b.rx(0x340, bytes([place, place, 23, 45, 67, 0]))
            self.b.tour()
            self.assertEqual(self.b.trames(0x342)[-1], bytes([place, place, 1]))
            self.assertEqual(self.b.couleur(1 + 2 * (place - 8)), (23, 45, 67))
        self.b.rx(0x130, bytes([30, 1, 12, 34, 56]))
        self.b.tour()
        self.assertEqual(self.b.trames(0x351)[-1], bytes([30, 1, 1]))
        for indice in range(0, 15, 2):
            self.assertEqual(self.b.couleur(indice), (12, 34, 56))

    def test_commandes_autres_noeuds_ignorees(self):
        self.b.tour(); self.b.vider()
        self.b.rx(0x340, bytes([1, 7, 255, 0, 0, 0]))
        self.b.rx(0x130, bytes([2, 2, 255, 0, 0]))
        self.b.tour()
        self.assertEqual(self.b.trames(), [])

    def test_del_invalide_ne_change_pas_image(self):
        self.b.rx(0x340, bytes([1, 8, 1, 2, 3, 2]))
        self.b.rx(0x130, bytes([2, 1, 3]))
        self.b.tour()
        self.assertEqual(self.b.trames(0x342), [bytes([1, 8, 0])])
        self.assertEqual(self.b.trames(0x351), [bytes([2, 1, 0])])
        self.assertEqual(self.b.couleur(1), (0, 0, 0))

    def test_spi_occupe_reprend_image(self):
        self.c.banc_spi_occupe(1)
        self.b.rx(0x340, bytes([1, 8, 10, 20, 30, 0])); self.b.tour()
        self.assertEqual(self.c.banc_spi_envois(), 0)
        self.c.banc_spi_occupe(0); self.b.tour(1)
        self.assertEqual(self.b.couleur(1), (10, 20, 30))

    def test_formats_impression_reels_python_c_python(self):
        pi = GestionBillets(self.b.rx, horloge=lambda: self.b.temps / 1000)
        seq = pi.demander_impression(123456, 12, datetime(2026, 12, 2, 15, 0))
        self.b.tour()
        self.assertEqual(self.c.banc_impressions(), 1)
        self.assertGreater(self.c.banc_taille_billet(), 1700)
        self.assertEqual(self.b.trames(0x043)[-1][1], 2)
        for i, d in self.b.trames():
            pi.traiter_trame(i, d)
        self.assertEqual(pi.obtenir_etat(seq), EtatImpression.VALIDEE.value)
        self.b.vider(); self.c.banc_fin_uart(1); self.b.tour(1900)
        for i, d in self.b.trames():
            pi.traiter_trame(i, d)
        self.assertEqual(pi.obtenir_etat(seq), EtatImpression.ENVOYEE.value)
        self.assertEqual(self.b.trames(0x043)[-1][1], 1)

    def test_impression_repetition_sans_second_billet(self):
        self.b.paire(); self.b.tour(); self.c.banc_fin_uart(1); self.b.tour(1900)
        self.b.paire(); self.b.tour(2000)
        self.assertEqual(self.c.banc_impressions(), 1)
        self.assertEqual(self.b.trames(0x230)[-1], bytes([7, 2, 0]))

    def test_trame_impression_manquante_et_date_invalide(self):
        self.b.rx(0x360, bytes([1, 1, 1, 0, 0, 0, 1, 0])); self.b.tour()
        self.b.tour(1000)
        self.assertIn(bytes([1, 3, 6]), self.b.trames(0x230))
        self.b.rx(0x361, bytes([2, 26, 2, 30, 12, 0, 0])); self.b.tour()
        self.assertIn(bytes([2, 0, 5]), self.b.trames(0x230))
        self.assertEqual(self.c.banc_impressions(), 0)

    def test_delai_uart_abandonne_sans_faux_succes(self):
        self.b.paire(); self.b.tour(); self.b.tour(3500)
        self.assertEqual(self.c.banc_abandons(), 1)
        self.assertEqual(self.b.trames(0x230)[-1], bytes([7, 3, 9]))

    def test_erreur_uart_avant_delai_total_du_client_pi(self):
        trames = []
        pi = GestionBillets(lambda i, d: trames.append((i, d)), horloge=lambda: self.b.temps / 1000)
        seq = pi.demander_impression(42, 8, datetime(2026, 12, 2))
        self.b.rx(*trames[0]); self.b.tour()
        self.b.rx(*trames[1]); self.b.tour(999)  # complément presque une seconde plus tard
        self.b.tour(4499)
        pi.mettre_a_jour()
        for i, d in self.b.trames():
            pi.traiter_trame(i, d)
        self.assertEqual(pi.etat_brut(seq), EtatImpression.ERREUR)
        self.assertIn('délai UART dépassé', pi.obtenir_etat(seq))

    def test_arret_abandonne_uart_refuse_commandes_et_ne_reprend_pas(self):
        self.b.rx(0x040, b'\x01\x01'); self.b.paire(); self.b.tour()
        self.b.rx(0x004, bytes([1, 6, 0])); self.b.tour(100)
        self.assertTrue(self.c.NoeudBorne_Verrouille())
        self.assertEqual(self.c.banc_abandons(), 1)
        self.assertIn(bytes([7, 3, 10]), self.b.trames(0x230))
        self.b.paire(seq=8)
        self.b.rx(0x340, bytes([9, 8, 0, 255, 0, 0])); self.b.tour(200)
        self.assertEqual(self.b.trames(0x230)[-1], bytes([8, 0, 10]))
        self.assertEqual(self.b.trames(0x342)[-1], bytes([9, 8, 0]))
        self.b.rx(0x050, bytes([10, 1])); self.b.tour(300)
        self.assertEqual(self.b.trames(0x053)[-1], bytes([10, 1, 0]))
        self.assertFalse(self.c.NoeudBorne_Verrouille())
        self.b.paire(seq=7); self.b.tour(400)
        self.assertEqual(self.c.banc_impressions(), 1)  # historique conserve l'abandon
        self.assertEqual(self.b.trames(0x230)[-1], bytes([7, 3, 10]))

    def test_arret_prioritaire_annule_commandes_deja_en_file(self):
        self.b.paire()
        self.b.rx(0x004, bytes([1, 6, 0]))
        self.b.tour()
        self.assertTrue(self.c.NoeudBorne_Verrouille())
        self.assertEqual(self.c.banc_impressions(), 0)

    def test_perte_rpi_compteur_fige_et_rearmement_explicite(self):
        self.b.rx(0x040, b'\x03\x01'); self.b.tour()
        self.b.rx(0x040, b'\x03\x01'); self.b.tour(1000)
        self.b.tour(1499)
        self.assertFalse(self.c.NoeudBorne_Verrouille())
        self.b.tour(1500)
        self.assertTrue(self.c.NoeudBorne_Verrouille())
        self.assertIn(bytes([4, 7, 1]), self.b.trames(0x003))
        self.assertIn(bytes([7, 1, 2, 0]), self.b.trames(0x012))
        self.b.rx(0x050, bytes([7, 1])); self.b.tour()
        self.assertEqual(self.b.trames(0x053)[-1], bytes([7, 0, 2]))
        self.b.rx(0x040, b'\x04\x03'); self.b.tour(1600)
        self.assertTrue(self.c.NoeudBorne_Verrouille())
        self.b.rx(0x050, bytes([8, 1])); self.b.tour()
        self.assertEqual(self.b.trames(0x053)[-1], bytes([8, 1, 0]))
        self.assertFalse(self.c.NoeudBorne_Verrouille())

    def test_rearmement_invalide_et_synchro_ne_deverrouillent_pas(self):
        self.b.rx(0x004, bytes([1, 6, 0])); self.b.tour()
        self.b.rx(0x040, b'\x01\x01')
        self.b.rx(0x050, bytes([5, 2])); self.b.rx(0x080, b'\x03'); self.b.tour()
        self.assertEqual(self.b.trames(0x053)[-1], bytes([5, 0, 1]))
        self.assertTrue(self.c.NoeudBorne_Verrouille())
        self.assertEqual(self.b.trames(0x320)[-1], bytes([0, 8]))

    def test_heartbeat_invalide_ne_demarre_pas_surveillance(self):
        for data in (b'\x01', b'\x01\x05', b'\x01\x01\x00'):
            self.b.rx(0x040, data)
        self.b.tour(10000)
        self.assertFalse(self.c.NoeudBorne_RpiEnLigne())
        self.assertFalse(self.c.NoeudBorne_Verrouille())  # outils de banc sans Pi autorisés

    def test_rx_etendue_remote_dlc_invalide_rejetees(self):
        d = bytes([1, 8, 255, 0, 0, 0])
        self.b.rx(0x340, d, ide=4); self.b.rx(0x340, d, rtr=2)
        self.b.rx(0x340, d + b'\0\0\0'); self.b.tour()
        self.assertEqual(self.b.trames(0x342), [])
        self.assertEqual(self.c.banc_rx_invalides(), 3)

    def test_saturation_rx_declenche_arret(self):
        for i in range(80):
            self.b.rx(0x340, bytes([i, 8, 255, 0, 0, 0]))
        self.b.tour()
        self.assertGreater(self.c.banc_rx_perdues(), 0)
        self.assertTrue(self.c.NoeudBorne_Verrouille())
        self.assertIn(bytes([7, 2, 2, 0]), self.b.trames(0x012))

    def test_reponses_impression_reprises_apres_mailboxes_occupees(self):
        self.c.banc_libre(0); self.b.paire(); self.b.tour()
        self.c.banc_fin_uart(1); self.b.tour(100)
        self.assertEqual(self.b.trames(0x230), [])
        self.c.banc_libre(3); self.b.tour(200)
        self.assertEqual(self.b.trames(0x230), [bytes([7, 1, 0]), bytes([7, 2, 0])])

    def test_resultat_final_conserve_meme_si_file_logicielle_pleine(self):
        self.b.tour(); self.b.vider(); self.c.banc_libre(0)
        d = (C.c_uint8 * 8)(1)
        for _ in range(28):
            self.assertTrue(self.c.CanBorne_Envoyer(0x342, d, 3))
        pi = GestionBillets(self.b.rx, horloge=lambda: self.b.temps / 1000)
        seq = pi.demander_impression(42, 8, datetime(2026, 12, 2))
        self.b.tour(); self.c.banc_fin_uart(1); self.b.tour(100)
        self.c.banc_libre(3); self.b.tour(200)
        for i, data in self.b.trames():
            pi.traiter_trame(i, data)
        self.assertEqual(self.b.trames(0x230), [bytes([seq, 2, 0])])
        self.assertEqual(pi.obtenir_etat(seq), EtatImpression.ENVOYEE.value)

    def test_erreur_hal_tx_temporaire_ne_perd_pas_la_reponse(self):
        self.c.banc_erreur_tx(1); self.b.paire(); self.b.tour()
        self.c.banc_erreur_tx(0); self.b.tour(10)
        self.assertIn(bytes([7, 1, 0]), self.b.trames(0x230))

    def test_bus_off_verrouille_et_retour_bus_ne_rearme_pas(self):
        self.c.banc_bus_off(1); self.b.tour()
        self.assertTrue(self.c.NoeudBorne_Verrouille())
        self.c.banc_bus_off(0); self.b.tour(100)
        self.assertTrue(self.c.NoeudBorne_Verrouille())
        self.assertIn(bytes([7, 3, 2, 0]), self.b.trames(0x012))

    def test_debordement_fifo_materielle_declenche_verrou(self):
        self.c.banc_fifo_perdue(); self.b.tour()
        self.assertTrue(self.c.NoeudBorne_Verrouille())
        self.assertIn(bytes([7, 2, 2, 0]), self.b.trames(0x012))

    def test_absence_ack_prolongee_declenche_verrou(self):
        self.c.banc_libre(0); self.b.tour()
        self.b.tour(1499)
        self.assertFalse(self.c.NoeudBorne_Verrouille())
        self.b.tour(1500)
        self.assertTrue(self.c.NoeudBorne_Verrouille())
        self.c.banc_libre(3); self.b.tour(1600)
        self.assertIn(bytes([7, 3, 2, 0]), self.b.trames(0x012))

    def test_erreur_uart_interrompt_emission(self):
        self.b.paire(); self.b.tour(); self.c.banc_fin_uart(0); self.b.tour(100)
        self.assertEqual(self.c.banc_abandons(), 1)
        self.assertIn(bytes([7, 3, 8]), self.b.trames(0x230))

    def test_luminosite_little_endian_et_synchro(self):
        self.c.banc_adc(1234); self.b.tour()
        self.assertEqual(self.b.trames(0x320), [(1234).to_bytes(2, 'little')])
        self.b.vider(); self.b.rx(0x080, b'\x01'); self.b.tour(1)
        self.assertEqual(self.b.trames(0x320), [(1234).to_bytes(2, 'little')])

    def test_tx_tampon_huit_octets_et_rejet_parametres(self):
        court = (C.c_uint8 * 2)(17, 19)
        self.assertFalse(self.c.CanBorne_Envoyer(0x800, court, 2))
        self.assertFalse(self.c.CanBorne_Envoyer(0x230, None, 3))
        self.assertTrue(self.c.CanBorne_Envoyer(0x230, court, 2))
        self.c.CanBorne_Task()
        self.assertEqual([self.c.banc_octet(0, n) for n in range(8)], [17, 19, 0, 0, 0, 0, 0, 0])


class HeartbeatPi(unittest.TestCase):
    def setUp(self):
        self.temps = 0.0
        self.actif = True
        self.envoyees = []
        self.emetteur = EmetteurHeartbeat(self, horloge=lambda: self.temps)

    def envoyer(self, ident, data):
        self.envoyees.append((ident, data))

    def test_cadence_compteur_et_fermeture_bus(self):
        self.emetteur.mettre_a_jour()
        self.temps = .499; self.emetteur.mettre_a_jour()
        self.assertEqual(self.envoyees, [(0x040, b'\x00\x01')])
        self.temps = .5; self.emetteur.mettre_a_jour()
        self.assertEqual(self.envoyees[-1], (0x040, b'\x01\x01'))
        self.actif = False; self.temps = 2; self.emetteur.mettre_a_jour()
        self.assertEqual(len(self.envoyees), 2)

    def test_erreur_envoi_reprise_et_etat_invalide(self):
        self.emetteur.etat = lambda: 9
        self.emetteur.mettre_a_jour()
        self.assertTrue(self.emetteur.derniere_erreur)
        self.assertEqual(self.emetteur.compteur, 0)
        self.emetteur.etat = lambda: 3
        self.temps = .5; self.emetteur.mettre_a_jour()
        self.assertEqual(self.envoyees[-1], (0x040, b'\x00\x03'))
        self.assertFalse(self.emetteur.derniere_erreur)
        self.assertEqual(ERREURS[0x0A], 'arrêt verrouillé')


if __name__ == '__main__':
    unittest.main()
