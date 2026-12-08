"""Rampe CAN de William raccordée aux moteurs : essais hôte, pas matériels.
Intégration et tests : Sedrick Noiseux, 2026-12-07.
"""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from application.can_moteurs import CanMoteurs, PortMoteurs
from application.securite_moteurs import SecuriteMoteurs
from application.service_peripheriques import ArbitreEntree
import test_moteurs_reels as contrats


class TestsRampeMoteurs(unittest.TestCase):
    observations = contrats.TestsMoteursReels.observations

    def setUp(self):
        self.t, self.compteur = 10., 0
        self.c, self.recues = contrats.Capture(), []
        self.can = CanMoteurs(PortMoteurs(self.c, horloge=lambda: self.t), rampe_reelle=True)
        self.can.arbitre_mecanique = ArbitreEntree()
        self.s = SecuriteMoteurs(self.can, horloge=lambda: self.t)
        self.s.entree = SimpleNamespace(incident='', barriere=SimpleNamespace(est_ouverte=lambda: False))
        self.can.abonner([0x310, 0x311], lambda i, d: self.recues.append((i, d)))

    def libre(self, compteur=0):
        self.c.recevoir(0x311, [0, compteur, 1])

    def referencer(self):
        self.libre(); self.observations(ref=0); self.s.referencer()
        seq = self.s.origine['seq']
        self.c.recevoir(0x051, [seq, 1, 0]); self.c.recevoir(0x053, [seq, 1, 0])
        self.t += .1; self.observations(); self.s.actualiser()
        self.assertTrue(self.s.pret, self.s.incident)

    def test_lecture_physique_pas_de_rappel_humain_et_injection_refusee(self):
        for cible in (1, 2, 255):
            self.can.envoyer(0x302, bytes([cible]))
        self.assertEqual(self.c.envoyees, [(0x302, bytes([c])) for c in (1, 2, 255)])
        self.assertEqual(self.recues, [])
        with self.assertRaises(ValueError): self.can.confirmer_rampe(False)

    def test_initialisation_exige_un_complet_et_255_vers_zero_est_un_changement(self):
        self.c.recevoir(0x310, [0, 1, 255])
        self.assertIsNone(self.can.presence_rampe())
        self.libre(255)
        self.assertEqual([i for i, _ in self.recues], [0x311])
        self.c.recevoir(0x310, [0, 1, 0])
        self.assertIs(self.can.presence_rampe(), True)
        self.assertEqual(self.recues[-1], (0x310, b'\x00\x01\x00'))

    def test_doublon_evenement_ne_rafraichit_pas_et_complet_rafraichit(self):
        self.libre(); self.c.recevoir(0x310, [0, 1, 1])
        self.t += 1.4
        self.c.recevoir(0x310, [0, 1, 1])
        self.assertEqual(len(self.recues), 2)
        self.t += .2
        self.assertIsNone(self.can.presence_rampe())
        self.c.recevoir(0x311, [1, 1, 1])
        self.assertIs(self.can.presence_rampe(), True)

    def test_capteur_invalide_arrete_sans_reprise_au_retour(self):
        self.referencer()
        self.c.recevoir(0x311, [0, 0, 0])
        self.assertIsNone(self.can.presence_rampe())
        self.assertFalse(self.s.pret)
        self.assertEqual(self.c.envoyees[-1][0], 0x004)
        self.libre(); self.observations(); self.s.actualiser()
        self.assertFalse(self.s.pret)
        self.assertIn('IR rampe invalide', self.s.incident)
        self.assertEqual(sum(i == 0x050 for i, _ in self.c.envoyees), 1)

    def test_silence_ir_arrete_meme_si_moteurs_et_heartbeats_repondent(self):
        self.referencer()
        for _ in range(4):
            self.t += .4; self.observations(); self.s.actualiser()
        self.assertFalse(self.s.pret)
        self.assertIn('IR rampe', self.s.incident)
        with self.assertRaises(RuntimeError): self.can.envoyer(0x120, b'\x01\x01\x00')

    def test_mouvement_refuse_entre_deux_passages_du_surveilleur_si_ir_perime(self):
        self.referencer()
        for _ in range(4):
            self.t += .4; self.observations()
        with self.assertRaises(RuntimeError): self.can.envoyer(0x120, b'\x01\x01\x00')
        self.assertIn('IR rampe', self.s.incident)
        self.assertFalse(self.s.pret)
        self.assertFalse(any(i == 0x120 and d[1] == 1 for i, d in self.c.envoyees))

    def test_reference_refuse_absence_inconnue_et_presence_pendant_home_arrete(self):
        self.observations()
        with self.assertRaises(RuntimeError): self.s.referencer()
        self.libre(); self.s.referencer()
        self.c.recevoir(0x310, [0, 1, 1]); self.s.actualiser()
        self.assertIsNone(self.s.origine)
        self.assertIn('Rampe occupée', self.s.incident)

    def test_evenement_perdu_ou_etat_complet_change_ne_fabrique_pas_un_passage(self):
        for ident, d in ((0x310, [0, 1, 3]), (0x311, [1, 1, 1])):
            with self.subTest(ident=ident):
                self.setUp(); self.referencer(); avant = len(self.recues)
                self.c.recevoir(ident, d)
                self.assertFalse(self.s.pret)
                self.assertEqual(len(self.recues), avant)

    def test_compteur_revenu_en_arriere_exige_redemarrage_application(self):
        self.libre(10); self.s.pret = True
        self.libre(0); self.libre(0)
        self.assertIsNone(self.can.presence_rampe())
        self.assertFalse(self.s.pret)
        self.assertIn('revenu en arrière', self.s.incident)

    def test_trames_malformees_et_incoherentes_ne_valident_pas(self):
        for ident, d in ((0x310, [1, 1, 1]), (0x310, [0, 2, 1]), (0x311, [0, 0]),
                         (0x311, [0, 0, 2]), (0x311, [1, 0, 1])):
            with self.subTest(d=d):
                self.setUp(); self.referencer(); self.c.recevoir(ident, d)
                self.assertIsNone(self.can.presence_rampe())
                self.assertFalse(self.s.pret)


class TestsFirmwareRampe(unittest.TestCase):
    @unittest.skipUnless(shutil.which('gcc'), 'gcc requis')
    def test_algorithmes_de_william_compiles_depuis_le_firmware_haut(self):
        prog = Path(__file__).resolve().parents[1]
        haut, banc = prog / 'stm32_haut', prog / 'tests/t06'
        cas = [('rampe', ['-DT06R_PRESENCE_SI_PORTEUSE=0'], 't06_rampe.c'),
               ('rampe', ['-DT06R_PRESENCE_SI_PORTEUSE=1'], 't06_rampe.c'),
               ('feu', [], 't06_feu.c'),
               ('pcb04_sorties', [f'-I{banc / "fake_pcb04"}'], 't06_pcb04.c')]
        with TemporaryDirectory() as tmp:
            for nom, options, source in cas:
                with self.subTest(nom=nom, options=options):
                    exe = Path(tmp) / nom
                    cmd = ['gcc', '-std=c11', '-Wall', '-Wextra', '-Werror', *options,
                           f'-I{haut / "Core/Inc"}', str(banc / f'test_t06_{nom}.c'),
                           str(haut / 'Core/Src' / source), '-o', str(exe)]
                    compilation = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
                    self.assertEqual(compilation.returncode, 0, compilation.stderr)
                    test = subprocess.run([str(exe)], capture_output=True, text=True, timeout=10)
                    self.assertEqual(test.returncode, 0, test.stdout + test.stderr)
