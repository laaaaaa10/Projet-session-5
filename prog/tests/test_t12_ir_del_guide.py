"""Guide IR/DEL : CAN, IR, DEL et horloge simulés. Aucun matériel."""
from collections import Counter
from pathlib import Path
import json
import io
from contextlib import redirect_stdout
from unittest.mock import patch
import queue
import sys
from tempfile import TemporaryDirectory
import threading
import unittest

PROG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROG / "rpi"))
from outils.essai_ir_del_guide import GuideIRDEL, JournalGuide, EntreeConsole, ETEINT
import outils.essai_ir_del_guide as programme


class Horloge:
    def __init__(self):
        self.temps = 0.
    def __call__(self):
        return self.temps


class CANSimule:
    def __init__(self, horloge):
        self.horloge = horloge
        self.abonnes, self.envoyees = [], []
        self.presences = [False] * 14
        self.couleurs = {p: ETEINT for p in range(1, 15)}
        self.compteur, self.hb = 0, 0
        self.ack, self.ir, self.hb_actifs = True, True, True
        self.dernier_hb = -.5

    def demarrer(self):
        self.demarre = True
    def arreter(self):
        self.demarre = False
    def abonner(self, ids, rappel):
        self.abonnes.append((set(ids), rappel))
    def desabonner(self, rappel):
        self.abonnes = [(ids, r) for ids, r in self.abonnes if r != rappel]
    def emettre(self, ident, data):
        for ids, rappel in self.abonnes:
            if ident in ids:
                rappel(ident, bytes(data))
    def heartbeat(self):
        if self.hb_actifs and self.horloge() - self.dernier_hb >= .49:
            self.dernier_hb = self.horloge()
            self.hb = (self.hb + 1) % 256
            self.emettre(0x042, [self.hb, 1])
            self.emettre(0x043, [self.hb, 1])
    def complet(self):
        masque = sum(int(v) << i for i, v in enumerate(self.presences))
        self.emettre(0x301, [masque & 255, masque >> 8, self.compteur, 1])
    def envoyer(self, ident, data):
        d = bytes(data)
        self.envoyees.append((ident, d))
        if ident == 0x302:
            if d != bytes([1]):
                raise AssertionError("Lecture des places Bas seulement")
            if self.ir:
                self.complet()
        elif ident == 0x340:
            if len(d) != 6:
                raise AssertionError("DLC incorrect")
            self.couleurs[d[1]] = tuple(d[2:])
            if any(d[2:5]) and sum(any(c[:3]) for c in self.couleurs.values()) > 1:
                raise AssertionError("Deux cibles DEL allumées simultanément")
            if self.ack:
                self.emettre(0x341 if d[1] <= 7 else 0x342, [d[0], d[1], 1])
        else:
            raise AssertionError(f"Émission interdite : 0x{ident:03X}")

    def presence(self, indice, present):
        self.presences[indice] = present
        self.compteur = (self.compteur + 1) % 256
        self.emettre(0x300, [indice, int(present), self.compteur])


class Banc:
    def __init__(self, **options):
        self.horloge = Horloge()
        self.can = CANSimule(self.horloge)
        self.texte = []
        self.guide = GuideIRDEL(self.can, horloge=self.horloge, afficher=self.texte.append,
                                simulation=True, **options)

    def tour(self, pas=.05):
        self.horloge.temps += pas
        self.can.heartbeat()
        self.guide.actualiser()

    def avancer(self, secondes):
        for _ in range(round(secondes / .05)):
            self.tour()

    def jusqua(self, phase, maximum=300):
        for _ in range(maximum):
            if self.guide.phase == phase:
                return
            if self.guide.termine:
                raise AssertionError(self.guide.erreur or self.guide.phase)
            self.tour()
        raise AssertionError(f"Phase {phase} absente ; état {self.guide.phase}")

    def action(self, indice, present):
        self.can.presence(indice, present)
        self.tour()

    def cycle(self, indice, repere="emplacement observé"):
        self.jusqua("REPERAGE")
        self.guide.saisir("o " + repere)
        self.action(indice, True)
        self.jusqua("RETIRER")
        self.action(indice, False)
        self.jusqua("VISUEL")
        self.guide.saisir("o")


class TestsGuideIRDEL(unittest.TestCase):
    def test_parcours_14_places_une_seule_del_et_deux_confirmations_visuelles(self):
        b = Banc()
        for indice in range(14):
            b.cycle(indice, f"repère physique {indice + 1}")
        b.jusqua("TERMINE")
        self.assertEqual(len(b.guide.resultats), 14)
        self.assertTrue(all(r["statut"] == "CONFORME" for r in b.guide.resultats))
        self.assertEqual({i for i, _ in b.can.envoyees}, {0x302, 0x340})
        self.assertEqual(sum(i == 0x340 for i, _ in b.can.envoyees), 70)
        sequences = [d[0] for i, d in b.can.envoyees if i == 0x340]
        self.assertEqual(len(sequences), len(set(sequences)))
        self.assertTrue(all(c == ETEINT for c in b.can.couleurs.values()))
        self.assertEqual(b.guide.rapport()["mode"], "SIMULATION")
        self.assertTrue(all(r["reperage_confirme"] and r["cycle_ir_confirme"]
                            and r["couleurs_confirmees"] for r in b.guide.resultats))

    def test_ordre_descendant_eteint_ancienne_cible_avant_nouvelle(self):
        b = Banc(places=[14, 1])
        b.cycle(13); b.cycle(0); b.jusqua("TERMINE")
        self.assertEqual([r["place_can"] for r in b.guide.resultats], [14, 1])

    def test_ecart_de_mapping_releve_sans_corriger_la_table(self):
        b = Banc(places=[3])
        b.cycle(9); b.jusqua("TERMINE")
        r = b.guide.resultats[0]
        self.assertEqual((r["place_can"], r["indice_attendu"], r["indice_observe"]), (3, 2, 9))
        self.assertEqual(r["statut"], "ECART_A_VALIDER")
        self.assertTrue(any("ÉCART" in s for s in b.texte))

    def test_meme_ir_pour_deux_del_rend_les_deux_resultats_ambigus(self):
        b = Banc(places=[1, 2])
        b.cycle(0); b.cycle(0); b.jusqua("TERMINE")
        self.assertTrue(all(r["statut"] == "AMBIGU_IR_REUTILISE" for r in b.guide.resultats))

    def test_deux_detecteurs_pendant_un_cycle_exigent_reprise_explicite(self):
        b = Banc(places=[1])
        b.jusqua("REPERAGE"); b.guide.saisir("o")
        b.action(0, True); b.action(1, True)
        self.assertEqual(b.guide.phase, "AMBIGU")
        b.guide.saisir("o")
        self.assertEqual(b.guide.resultats, [])
        b.action(0, False); b.action(1, False)
        b.guide.saisir("r")
        b.cycle(0); b.jusqua("TERMINE")
        self.assertEqual(b.guide.resultats[0]["statut"], "CONFORME")

    def test_voitures_initialement_presentes_bloquent_la_selection(self):
        b = Banc()
        b.can.presences[4] = True
        b.avancer(8)
        self.assertEqual(b.guide.phase, "VIDAGE")
        self.assertTrue(all(c == ETEINT for c in b.can.couleurs.values()))
        b.action(4, False)
        b.jusqua("REPERAGE")

    def test_pose_avant_reperage_ne_valide_pas_un_cycle(self):
        b = Banc()
        b.jusqua("REPERAGE")
        b.action(0, True); b.guide.saisir("o")
        self.assertEqual(b.guide.phase, "REPERAGE")
        b.action(0, False); b.guide.saisir("o")
        b.avancer(4)
        self.assertEqual(b.guide.phase, "POSER")
        self.assertFalse(b.guide.courant["cycle_ir_confirme"])

    def test_presence_trop_courte_ne_passe_pas_a_la_suite(self):
        b = Banc()
        b.jusqua("REPERAGE"); b.guide.saisir("o")
        b.action(0, True); b.avancer(1); b.action(0, False)
        self.assertEqual(b.guide.phase, "POSER")
        self.assertFalse(b.guide.courant["cycle_ir_confirme"])
        b.action(0, True); b.jusqua("RETIRER")
        b.action(0, False); b.jusqua("VISUEL")
        self.assertEqual(b.guide.resultats, [])

    def test_absence_trop_courte_exige_nouveau_retrait(self):
        b = Banc()
        b.jusqua("REPERAGE"); b.guide.saisir("o")
        b.action(0, True); b.jusqua("RETIRER")
        b.action(0, False); b.avancer(1); b.action(0, True)
        self.assertEqual(b.guide.phase, "RETIRER")
        self.assertFalse(b.guide.courant["cycle_ir_confirme"])

    def test_changement_durant_vert_invalide_meme_si_absent_a_la_fin_du_lot(self):
        b = Banc()
        b.jusqua("REPERAGE"); b.guide.saisir("o")
        b.action(0, True); b.jusqua("RETIRER")
        b.action(0, False); b.jusqua("VERTE")
        b.can.presence(0, True); b.can.presence(0, False); b.tour()
        self.assertEqual(b.guide.phase, "AMBIGU")
        b.guide.saisir("o")
        self.assertEqual(b.guide.resultats, [])

    def test_non_visuel_et_passage_ne_sont_pas_des_validations(self):
        b = Banc(places=[1, 2])
        b.jusqua("REPERAGE"); b.guide.saisir("n DEL absente")
        b.jusqua("REPERAGE"); b.guide.saisir("p accès impossible")
        b.jusqua("TERMINE")
        self.assertEqual([r["statut"] for r in b.guide.resultats], ["VISUEL_NON_CONFIRME", "PASSE"])
        self.assertTrue(all(not r["cycle_ir_confirme"] for r in b.guide.resultats))

    def test_saisie_d_une_ancienne_etape_ignoree(self):
        b = Banc()
        b.jusqua("REPERAGE")
        generation = b.guide.generation
        b.guide.saisir("o", generation=generation)
        b.action(0, True); b.jusqua("RETIRER")
        b.action(0, False); b.jusqua("VISUEL")
        b.guide.saisir("o", generation=generation)
        self.assertEqual(b.guide.resultats, [])
        b.guide.saisir("o", generation=b.guide.generation)
        self.assertEqual(len(b.guide.resultats), 1)

    def test_heartbeat_perdu_pendant_saisie_ne_bloque_pas_surveillance(self):
        b = Banc()
        b.jusqua("REPERAGE")
        liberation = threading.Event()
        class ClavierBloque:
            def readline(self):
                liberation.wait(2)
                return ""
        entree = EntreeConsole(b.guide, ClavierBloque())
        entree.demarrer()
        try:
            b.can.hb_actifs = False
            b.avancer(1.6)
            self.assertTrue(b.guide.termine)
            self.assertIn("Heartbeat", b.guide.erreur)
        finally:
            liberation.set()

    def test_heartbeat_duplique_ne_rafraichit_pas_surveillance(self):
        b = Banc()
        b.jusqua("REPERAGE")
        dernier = b.can.hb
        b.can.hb_actifs = False
        for _ in range(40):
            b.can.emettre(0x042, [dernier, 1]); b.can.emettre(0x043, [dernier, 1])
            b.tour()
        self.assertTrue(b.guide.termine)
        self.assertIn("Heartbeat", b.guide.erreur)

    def test_reponse_del_absente_aucune_instruction_de_pose(self):
        b = Banc()
        b.can.ack = False
        b.avancer(3)
        self.assertTrue(b.guide.termine)
        self.assertIn("Réponse DEL absente", b.guide.erreur)
        self.assertFalse(any("[2/4]" in s for s in b.texte))

    def test_reponse_del_refusee_ou_mauvais_noeud(self):
        for ident, resultat in ((0x341, 0), (0x342, 1)):
            with self.subTest(ident=ident, resultat=resultat):
                b = Banc()
                b.can.ack = False
                while b.guide.attente is None:
                    b.tour()
                seq, place, _, _ = b.guide.attente
                b.can.emettre(ident, [seq, place, resultat]); b.tour()
                self.assertTrue(b.guide.termine)
                self.assertIn("refusée ou réponse", b.guide.erreur)

    def test_reponse_del_tardive_et_ancien_id_ne_valident_pas(self):
        b = Banc()
        b.can.ack = False
        while b.guide.attente is None:
            b.tour()
        seq, place, _, _ = b.guide.attente
        b.can.emettre(0x341, [seq + 1, place, 1]); b.tour()
        self.assertEqual(b.guide.reponses, 0)
        b.horloge.temps += .6
        b.can.emettre(0x341, [seq, place, 1]); b.tour()
        self.assertTrue(b.guide.termine)
        self.assertEqual(b.guide.reponses, 0)

    def test_ir_complet_absent_ou_invalide(self):
        b = Banc()
        b.can.ir = False
        b.avancer(2.5)
        self.assertIn("Réponse IR complète absente", b.guide.erreur)
        b = Banc()
        b.jusqua("REPERAGE")
        b.can.emettre(0x301, [0, 0, b.can.compteur, 0]); b.tour()
        self.assertIn("non fiable", b.guide.erreur)

    def test_compteur_ir_discontinu_et_complet_contradictoire(self):
        for ident, d in ((0x300, [0, 1, 3]), (0x301, [1, 0, 0, 1])):
            with self.subTest(ident=ident):
                b = Banc(); b.jusqua("REPERAGE")
                b.can.emettre(ident, d); b.tour()
                self.assertTrue(b.guide.erreur)

    def test_doublon_ir_ignore_et_bouclage_compteur_accepte(self):
        b = Banc(places=[1])
        b.can.compteur = 255
        b.jusqua("REPERAGE"); b.guide.saisir("o")
        b.action(0, True)
        b.can.emettre(0x300, [0, 1, 0]); b.tour()
        self.assertEqual(b.guide.changements, 1)
        b.jusqua("RETIRER"); b.action(0, False); b.jusqua("VISUEL")
        b.guide.saisir("o"); b.jusqua("TERMINE")

    def test_autre_emetteur_ou_defaut_arrete_sans_nouvelle_emission(self):
        for ident in (0x040, 0x100, 0x130, 0x340, 0x302, 0x080, 0x7F0, 0x004, 0x010):
            with self.subTest(ident=ident):
                b = Banc(); b.jusqua("REPERAGE")
                avant = list(b.can.envoyees)
                b.can.emettre(ident, [1, 1]); b.tour(); b.avancer(2)
                self.assertTrue(b.guide.termine)
                self.assertEqual(b.can.envoyees, avant)

    def test_queue_saturee_et_sequences_epuisees_ne_relancent_rien(self):
        b = Banc(); b.jusqua("REPERAGE")
        for _ in range(257):
            b.can.emettre(0x042, [b.can.hb, 1])
        avant = list(b.can.envoyees); b.tour()
        self.assertIn("saturée", b.guide.erreur)
        self.assertEqual(b.can.envoyees, avant)
        b = Banc(); b.jusqua("REPERAGE"); b.guide.saisir("o")
        b.guide.sequence = 254
        b.action(0, True)
        self.assertIn("254", b.guide.erreur)

    def test_operateur_quitte_sans_autres_commandes_et_garde_bilan_partiel(self):
        b = Banc()
        b.cycle(0); b.jusqua("REPERAGE")
        avant = list(b.can.envoyees)
        b.guide.saisir("q"); b.avancer(2)
        self.assertTrue(b.guide.arret_operateur)
        self.assertEqual(b.can.envoyees, avant)
        self.assertEqual(len(b.guide.resultats), 1)

    def test_delai_operateur_expire_sans_progresser(self):
        b = Banc(delai_etape=5)
        b.jusqua("REPERAGE"); b.avancer(5.1)
        self.assertTrue(b.guide.termine)
        self.assertIn("Délai de l'étape REPERAGE", b.guide.erreur)

    def test_rapport_partiel_json_preserve_et_pas_ecrasement(self):
        b = Banc()
        b.cycle(0)
        with TemporaryDirectory() as d:
            chemin = Path(d) / "releve.json"
            journal = JournalGuide(chemin)
            journal.sauver(b.guide)
            r = json.loads(chemin.read_text())
            self.assertEqual(r["mode"], "SIMULATION")
            self.assertEqual(len(r["resultats"]), 1)
            self.assertEqual(len(r["source_sha256"]), 64)
            avant = chemin.read_bytes()
            with self.assertRaises(FileExistsError):
                JournalGuide(chemin)
            self.assertEqual(chemin.read_bytes(), avant)
            b.guide.saisir("q")
            journal.sauver(b.guide)
            self.assertEqual(json.loads(chemin.read_text())["phase"], "INTERROMPU")
            self.assertEqual(list(Path(d).glob("*.tmp")), [])

    def test_programme_console_complet_et_rapport_avec_transport_simule(self):
        horloge = Horloge()
        can = CANSimule(horloge)
        class OperateurSimule:
            def __init__(self, guide):
                self.guide = guide
            def demarrer(self):
                pass
            def actualiser(self):
                g = self.guide
                if g.phase == "REPERAGE":
                    g.saisir("o repère de banc")
                elif g.phase == "POSER":
                    can.presence(g.place - 1, True)
                elif g.phase == "RETIRER":
                    can.presence(g.place - 1, False)
                elif g.phase == "VISUEL":
                    g.saisir("o")
        def tour(_):
            horloge.temps += .05
            can.heartbeat()
        def fabrique(*args, **kwargs):
            return GuideIRDEL(*args, horloge=horloge, simulation=True, **kwargs)
        with TemporaryDirectory() as d:
            chemin = Path(d) / "console.json"
            with patch.object(programme, "ServiceCAN", return_value=can), \
                 patch.object(programme, "GuideIRDEL", side_effect=fabrique), \
                 patch.object(programme, "EntreeConsole", OperateurSimule), \
                 patch.object(programme.time, "sleep", tour), redirect_stdout(io.StringIO()) as sortie:
                code = programme.main(["--places", "1,8", "--rapport", str(chemin)])
            self.assertEqual(code, 0)
            self.assertFalse(can.demarre)
            self.assertEqual(can.abonnes, [])
            resultat = json.loads(chemin.read_text())
            self.assertEqual(resultat["phase"], "TERMINE")
            self.assertEqual(resultat["mode"], "SIMULATION")
            self.assertEqual(len(resultat["resultats"]), 2)
            self.assertIn("[4/4] CONFIRMER", sortie.getvalue())

    def test_parametres_incoherents_refuses(self):
        for places in ([], [0], [15], [1, 1], [True]):
            with self.subTest(places=places), self.assertRaises(ValueError):
                Banc(places=places)
        for stabilite in (0, float("nan"), float("inf")):
            with self.subTest(stabilite=stabilite), self.assertRaises(ValueError):
                Banc(stabilite=stabilite)


if __name__ == "__main__":
    unittest.main()
