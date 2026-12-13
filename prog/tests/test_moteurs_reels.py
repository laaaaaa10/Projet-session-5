"""Contrats moteur sur double CAN explicite ; aucun matériel validé par ces tests.
Adaptation et intégration : Sedrick Noiseux.
"""
from pathlib import Path
import sys
from types import SimpleNamespace
import json
import unittest
from unittest.mock import Mock

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'rpi'), str(Path(__file__).resolve().parents[1])]
from application.can_moteurs import CanMoteurs, PortMoteurs
from application.securite_moteurs import SecuriteMoteurs
from application.service_peripheriques import ArbitreEntree
from modules.depot import GestionDepot, EtapeDepot
from modules.stationnement import ModeleStationnement, EtatPlace, Presence


class Capture:
    actif = True
    def __init__(self):
        self.abonnements, self.envoyees = [], []
    def demarrer(self): pass
    def arreter(self): self.actif = False
    def envoyer(self, i, d): self.envoyees.append((i, bytes(d)))
    def abonner(self, ids, cb): self.abonnements.append((ids, cb))
    def recevoir(self, i, d):
        for ids, cb in self.abonnements:
            if ids is None or i in ids:
                cb(i, bytes(d))


class TestsMoteursReels(unittest.TestCase):
    def setUp(self):
        self.t = 10.
        self.c = Capture()
        self.can = CanMoteurs(PortMoteurs(self.c))
        self.can.arbitre_mecanique = ArbitreEntree()
        self.s = SecuriteMoteurs(self.can, horloge=lambda: self.t)
        self.s.entree = SimpleNamespace(incident='', barriere=SimpleNamespace(est_ouverte=lambda: False))
        self.compteur = 0

    def observations(self, *, niveau=0, rotation=0, bras=1, ref=2):
        self.s.battement_travailleur()
        self.compteur = (self.compteur + 1) % 256
        for ident in (0x041, 0x042, 0x043):
            self.c.recevoir(ident, [self.compteur, 1])
        for ident, d in ((0x200, [0, 2, niveau, 0, ref]), (0x210, [0, 2, rotation, 0]), (0x220, [0, 2, bras, 0])):
            self.s.lectures[(ident, 0)] = self.t
            self.c.recevoir(ident, d)

    def referencer(self):
        self.observations(ref=0)
        self.can.confirmer_rampe(False)
        self.s.referencer()
        seq = self.s.origine['seq']
        self.c.recevoir(0x051, [seq, 1, 0])
        self.c.recevoir(0x053, [seq, 1, 0])
        self.t += .1
        self.observations()
        self.s.actualiser()
        self.assertTrue(self.s.pret, self.s.incident)

    def test_aucun_mouvement_ni_reference_au_demarrage(self):
        for _ in range(3):
            self.s.actualiser(); self.t += .21
        self.assertTrue(all(i in (0x100, 0x110, 0x120) and d[1] == (3 if i == 0x120 else 2) for i, d in self.c.envoyees))
        self.observations()
        self.assertFalse(self.s.observer_service().reference_angulaire)
        with self.assertRaises(RuntimeError):
            self.can.envoyer(0x100, bytes([1, 1, 1]))
        with self.assertRaises(RuntimeError):
            self.can.envoyer(0x050, bytes([1, 1]))

    def test_acceptation_origine_ne_vaut_pas_fin_et_rearmement_pc_ne_bouge_pas(self):
        self.observations(ref=0)
        self.can.confirmer_rampe(False)
        self.s.referencer()
        seq = self.s.origine['seq']
        self.c.recevoir(0x051, [seq, 1, 0]); self.c.recevoir(0x053, [seq, 1, 0])
        self.s.actualiser()
        self.assertFalse(self.s.pret)
        self.t += .2; self.observations(); self.s.actualiser()
        self.assertTrue(self.s.pret)
        avant = list(self.c.envoyees)
        self.s.lancer_rearmement('reset1')
        self.assertEqual(self.s.resultat_rearmement('reset1').etat, 'TERMINE')
        self.assertEqual(self.c.envoyees, avant)
        self.assertIsNone(self.s.resultat_rearmement('ancien'))

    def test_origine_sans_ack_borne_refusee_et_aucun_rejeu(self):
        self.observations(ref=0); self.can.confirmer_rampe(False); self.s.referencer()
        self.c.recevoir(0x051, [self.s.origine['seq'], 1, 0])
        self.t += 1.1; self.observations(); self.s.actualiser()
        self.assertFalse(self.s.pret)
        self.assertIsNone(self.s.origine)
        self.assertEqual(sum(i == 0x050 for i, _ in self.c.envoyees), 1)
        self.assertTrue(any(i == 0x004 for i, _ in self.c.envoyees))

    def test_mouvement_43_secondes_accepte_avec_surveillance_continue(self):
        self.referencer()
        self.can.envoyer(0x100, bytes([30, 1, 1]))
        self.c.recevoir(0x200, [30, 1, 0, 0, 2])
        for _ in range(86):
            self.t += .5; self.observations(); self.s.actualiser()
        self.c.recevoir(0x200, [30, 2, 1, 0, 2])
        self.assertTrue(self.s.pret, self.s.incident)
        self.assertIsNone(self.s.mouvement)

    def test_fin_sans_ack_et_mauvaise_position_bloquent(self):
        for ack, cible in ((False, 1), (True, 2)):
            with self.subTest(ack=ack, cible=cible):
                self.setUp(); self.referencer()
                self.can.envoyer(0x100, bytes([30, 1, 1]))
                if ack: self.c.recevoir(0x200, [30, 1, 0, 0, 2])
                self.c.recevoir(0x200, [30, 2, cible, 0, 2])
                self.assertFalse(self.s.pret)
                self.assertEqual(self.c.envoyees[-1][0], 0x004)

    def test_ack_duplique_ne_repousse_pas_le_delai_90s(self):
        self.referencer(); self.can.envoyer(0x120, bytes([30, 1, 0]))
        self.c.recevoir(0x220, [30, 1, 1, 0])
        for _ in range(181):
            self.t += .5; self.observations(); self.c.recevoir(0x220, [30, 1, 1, 0]); self.s.actualiser()
        self.assertFalse(self.s.pret)

    def test_perte_heartbeat_et_retour_ne_rearme_pas(self):
        self.referencer(); self.t += 1.6; self.s.actualiser()
        self.observations(); self.s.actualiser()
        self.assertFalse(self.s.pret)
        self.assertEqual(sum(i == 0x050 for i, _ in self.c.envoyees), 1)

    def test_arret_can_et_perte_travailleur_ne_reprennent_pas(self):
        for cause in ('arret', 'travailleur'):
            with self.subTest(cause=cause):
                self.setUp(); self.referencer()
                if cause == 'arret':
                    self.c.recevoir(0x001, [1, 1, 0])
                else:
                    self.t += 2
                    derniere = self.s._boucle
                    self.observations(); self.s._boucle = derniere
                    self.s.actualiser()
                with self.assertRaises(RuntimeError):
                    self.can.envoyer(0x110, bytes([40, 1, 1]))

    def test_rampe_operateur_pas_de_faux_etat_moteur_ni_emission_ir(self):
        recues = []
        self.can.abonner(None, lambda i, d: recues.append((i, d)))
        self.c.recevoir(0x310, [0, 1, 4])
        self.assertEqual(recues, [])
        self.can.confirmer_rampe(False)
        self.can.envoyer(0x302, b'\xff')
        self.assertEqual([i for i, _ in recues], [0x310, 0x311])
        self.assertEqual(self.c.envoyees, [(0x302, b'\x01')])
        with self.assertRaises(ValueError):
            self.can.envoyer(0x200, bytes([1, 2, 0, 0, 2]))

    def test_arret_reste_emissible_apres_echec_autre_commande(self):
        self.can.port._erreur_envoi = 'bus défaillant'
        self.can.envoyer(0x004, bytes([1, 6, 0]))
        self.assertEqual(self.c.envoyees[-1], (0x004, bytes([1, 6, 0])))
        with self.assertRaises(RuntimeError):
            self.can.envoyer(0x040, bytes([1, 3]))

    def test_autre_heartbeat_pi_bloque_les_moteurs(self):
        self.referencer()
        self.c.recevoir(0x040, [2, 1])
        self.assertFalse(self.s.pret)
        with self.assertRaisesRegex(RuntimeError, 'autre émetteur'):
            self.s.referencer()

    def test_ir_places_malforme_ou_incoherent_n_arrive_pas_a_t11(self):
        recues = []
        self.can.abonner([0x300, 0x301], lambda i, d: recues.append((i, d)))
        self.c.recevoir(0x301, [0, 0, 1, 1])
        self.c.recevoir(0x301, [1, 0, 1, 1])
        self.c.recevoir(0x301, [1, 128, 2, 1])
        self.assertEqual(len(recues), 1)

    def test_premiere_cause_survit_aux_arrets_t11_t13_et_aux_heartbeats_revenus(self):
        self.referencer()
        self.can.envoyer(0x100, bytes([6, 3, 0]))
        self.c.recevoir(0x200, [6, 1, 0, 0, 2])
        self.t += 1.6
        self.s.actualiser()
        cause = self.s.incident
        initial = self.s.diagnostic()['premier_arret']
        self.assertIn('Surveillance perdue', cause)
        self.assertEqual(initial['contexte']['mouvement']['seq'], 6)
        self.assertEqual(initial['contexte']['heartbeats']['041']['age_s'], 1.6)
        self.can.envoyer(0x004, bytes([1, 6, 0]))
        self.c.recevoir(0x200, [6, 3, 0, 0, 0])
        self.observations()
        self.s.actualiser()
        self.assertEqual(self.s.incident, cause)
        self.assertEqual(self.s.diagnostic()['premier_arret'], initial)
        self.assertFalse(self.s.pret)
        self.assertIsNone(self.s.mouvement)

    def test_arret_carte_garde_charge_utile_avant_interruption_moteur_et_arret_pi(self):
        self.referencer()
        traces = []
        self.can.port.horloge = lambda: self.t
        self.can.port.publier = traces.append
        self.c.recevoir(0x003, [4, 7, 1])
        cause = self.s.incident
        self.c.recevoir(0x012, [7, 1, 2, 0])
        self.can.envoyer(0x004, bytes([1, 6, 0]))
        self.c.recevoir(0x200, [6, 3, 0, 0, 0])
        premier = self.s.diagnostic()['premier_arret']
        self.assertEqual((premier['source'], premier['ident'], premier['donnees']),
                         ('CAN_RECU', 0x003, '04 07 01'))
        self.assertEqual(self.s.incident, cause)
        self.assertEqual(sum(e.get('premier', False) for e in traces), 1)
        self.assertEqual(traces[0]['type'], 'CAN_MOTEURS_RECU')
        self.assertEqual(traces[0]['a_monotone'], self.t)
        self.assertEqual(traces[1]['type'], 'ARRET_MOTEURS')
        self.assertTrue(any(e.get('direction') == 'TX' for e in traces))
        json.dumps(traces)  # le diagnostic complet est sérialisable par Qt/MQTT

    def test_arret_application_ne_se_presente_pas_comme_un_appui_operateur(self):
        self.referencer()
        self.can.envoyer(0x004, bytes([1, 6, 0]))
        self.assertEqual(self.s.diagnostic()['premier_arret']['source'], 'CAN_EMIS')
        self.assertNotIn('opérateur', self.s.incident)

    def test_nouvelle_cause_seulement_apres_reference_locale_explicitement_demandee(self):
        self.referencer()
        self.c.recevoir(0x003, [4, 7, 1])
        ancien = self.s.diagnostic()['premier_arret']
        self.s.diagnostic()['premier_arret']['raison'] = 'modification extérieure'
        self.assertEqual(self.s.diagnostic()['premier_arret'], ancien)
        self.can.rampe = True
        with self.assertRaises(RuntimeError):
            self.s.referencer()
        self.assertEqual(self.s.diagnostic()['premier_arret'], ancien)
        self.referencer()
        self.assertIsNone(self.s.diagnostic()['premier_arret'])
        self.s.arreter('Arrêt demandé par l’opérateur', source='OPERATEUR')
        self.assertEqual(self.s.diagnostic()['premier_arret']['source'], 'OPERATEUR')

    def test_journal_defaillant_n_empeche_ni_arret_ni_distribution_can(self):
        self.referencer()
        recues = []
        self.can.abonner([0x200], lambda i, d: recues.append((i, d)))
        self.can.port.publier = Mock(side_effect=OSError('journal indisponible'))
        with self.assertLogs(level='ERROR'):
            self.c.recevoir(0x200, [6, 3, 0, 0, 0])
        self.assertFalse(self.s.pret)
        self.assertEqual(self.c.envoyees[-1], (0x004, bytes([1, 6, 0])))
        self.assertEqual(recues, [(0x200, bytes([6, 3, 0, 0, 0]))])

    def test_ir_refuse_reste_visible_dans_journal_sans_atteindre_t11(self):
        self.referencer()
        traces, recues = [], []
        self.can.port.publier = traces.append
        self.can.abonner([0x301], lambda i, d: recues.append((i, d)))
        self.c.recevoir(0x301, [0, 0, 1, 0])
        self.assertEqual(recues, [])
        self.assertFalse(self.s.pret)
        self.assertEqual(traces[0]['donnees'], '00 00 01 00')
        self.can.envoyer(0x004, bytes([1, 6, 0]))
        self.assertIn('IR places invalide', self.s.incident)


class TestsDepotStrict(unittest.TestCase):
    def test_t11_ne_valide_pas_une_fin_sans_ack(self):
        c = Capture(); m = ModeleStationnement(); factures = []
        m.changer_etat(1, EtatPlace.RESERVEE); m.changer_presence(1, Presence.ABSENT)
        d = GestionDepot(c, m, lambda *a: factures.append(a), resultats_stricts=True)
        self.assertTrue(d.demarrer(123456, 1, 1))
        for ident, position in ((0x220, 1), (0x200, 0), (0x210, 0)):
            seq = c.envoyees[-1][1][0]
            d.traiter_trame(ident, bytes([seq, 2, position, 0] + ([2] if ident == 0x200 else [])))
        seq = c.envoyees[-1][1][0]
        d.traiter_trame(0x220, bytes([seq, 2, 2, 0]))
        self.assertEqual(d.etape, EtapeDepot.DEFAUT)
        self.assertEqual(c.envoyees[-1][0], 0x004)
        self.assertEqual(factures, [])
