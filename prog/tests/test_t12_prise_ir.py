"""Prise réelle représentée par un double CAN : IR instable pendant le geste.

Adaptation et intégration : Sedrick Noiseux. Aucun matériel n'est commandé.
"""
from modules.retrait import EtapeRetrait as E
from test_t12_retrait import Banc


class TestsPriseIR(Banc):
    def soulevement(self):
        self.demarrer()
        for _ in range(20):
            c = self.b.t12._cmd
            if c is not None and c.marque == 'prise':
                return
            self.b.mouvement()
        self.fail('Commande de soulèvement non atteinte')

    def retraction(self):
        self.soulevement()
        self.b.mouvement()
        self.assertEqual(self.b.t12._cmd.marque, 'place')
        self.assertFalse(self.b.t12.place_liberee)

    def test_absent_present_pendant_soulevement_ne_valide_pas_la_place(self):
        self.soulevement()
        b = self.b
        b.can.accepter(); b.tour()
        b.can.ir_place(10, False); b.tour()
        self.assertFalse(b.t12.place_liberee)
        self.assertTrue(b.t12._absence_place_observee)
        b.can.ir_place(10, True); b.tour()
        self.assertEqual(b.t12.etape, E.PRISE)
        self.assertFalse(b.t12._absence_place_observee)
        self.assertFalse(b.t12.place_liberee)
        self.assertFalse(b.can.arrete)
        # La fin du soulèvement seule ne vaut toujours pas rétraction du bras.
        b.can.terminer(); b.tour()
        self.assertEqual(b.t12._cmd.marque, 'place')
        self.assertFalse(b.t12.place_liberee)
        b.jusqu_a(E.ATTENTE_MANUEL)
        b.can.ir_sortie(False); b.tour()
        self.assertEqual(b.t12.etape, E.TERMINE)
        self.assertEqual(b.t04.nombre_clotures, 1)

    def test_absent_present_absent_pendant_retraction_attend_sa_fin(self):
        self.retraction()
        b = self.b
        b.can.accepter(); b.tour()
        for presence in (True, False, True, False):
            b.can.ir_place(10, presence); b.tour()
            self.assertEqual(b.t12.etape, E.PRISE)
            self.assertFalse(b.t12.place_liberee)
            self.assertFalse(b.can.arrete)
        b.can.terminer(); b.tour()
        self.assertTrue(b.t12.place_liberee)
        self.assertTrue(b.t12._prise_terminee)
        self.assertEqual(b.t12.etape, E.TRANSPORT)

    def test_voiture_encore_presente_apres_retraction_bloque_le_transport(self):
        self.retraction()
        b = self.b
        b.can.accepter(); b.tour()
        b.can.ir_place(10, True); b.tour()
        b.can.terminer(); b.tour()
        self.assertEqual(b.t12.etape, E.ATTENTE_PLACE)
        self.assertFalse(b.t12.place_liberee)
        commandes = list(b.can.envoyees)
        b.tour(1)
        self.assertEqual(b.can.envoyees, commandes)
        b.tour(4.1)
        self.verifier_defaut()
        self.assertIn('Absence IR', b.t12.derniere_erreur)
        self.assertFalse(b.t12.place_liberee)

    def test_retraction_seule_ne_valide_pas_une_absence_perimee(self):
        self.retraction()
        b = self.b
        b.can.accepter(); b.tour(1.6)
        b.can.terminer(); b.tour()
        self.assertTrue(b.t12._prise_terminee)
        self.assertEqual(b.t12.etape, E.ATTENTE_PLACE)
        self.assertFalse(b.t12.place_liberee)
        b.can.synchroniser_ir(); b.tour()
        self.assertTrue(b.t12.place_liberee)
        self.assertEqual(b.t12.etape, E.TRANSPORT)

    def test_fin_retraction_sans_acceptation_ne_valide_pas_la_place(self):
        self.retraction()
        b = self.b
        c = b.can.attentes[0]
        b.can.reponse(c, 2, position=1); b.tour()
        self.verifier_defaut()
        self.assertFalse(b.t12._prise_terminee)
        self.assertFalse(b.t12.place_liberee)

    def test_presence_du_meme_lot_que_fin_retraction_empeche_transport(self):
        self.retraction()
        b = self.b
        b.can.accepter(); b.tour()
        b.can.terminer()
        b.can.ir_place(10, True)
        b.tour()
        self.assertEqual(b.t12.etape, E.ATTENTE_PLACE)
        self.assertFalse(b.t12.place_liberee)
        self.assertIsNone(b.t12._cmd)

    def test_presence_apres_prise_validee_reste_une_anomalie(self):
        self.retraction()
        b = self.b
        b.mouvement()
        self.assertTrue(b.t12.place_liberee)
        self.assertEqual(b.t12.etape, E.TRANSPORT)
        b.can.ir_place(10, True); b.tour()
        self.verifier_defaut()
        self.assertIn('à nouveau détecté', b.t12.derniere_erreur)

    def test_absence_connue_uniquement_par_resynchronisation_reste_refusee(self):
        self.soulevement()
        b = self.b
        b.can.places[10] = False
        b.can.compteur_bas += 1
        b.can.synchroniser_ir(); b.tour()
        self.verifier_defaut()
        self.assertIn('seulement par resynchronisation', b.t12.derniere_erreur)
        self.assertFalse(b.t12.place_liberee)
