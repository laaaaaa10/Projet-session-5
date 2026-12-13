"""Arrivée T12 avec coupures du faisceau pendant la restitution.

Adaptation et intégration : Sedrick Noiseux, 2026-12-08.
Vrai orchestrateur, CAN et mécanique simulés ; aucune commande matérielle.
"""
from test_t12_retrait import Banc
from modules.retrait import EtapeRetrait as E


class TestsArriveeRampe(Banc):
    def abaissement(self):
        self.demarrer()
        for _ in range(30):
            c = self.b.t12._cmd
            if c is not None and c.marque == 'sortie':
                self.b.can.accepter()
                self.b.tour()
                return
            self.b.mouvement()
        self.fail('Abaissement vers la sortie non atteint')

    def fluctuation(self):
        b = self.b
        for presence in (True, False, True):
            b.can.ir_sortie(presence)
            b.tour()
            self.assertNotEqual(b.t12.etape, E.DEFAUT, b.t12.derniere_erreur)
            self.assertFalse(b.t12.depart_confirme)
            self.assertEqual(b.t04.nombre_clotures, 0)

    def finir(self):
        b = self.b
        b.jusqu_a(E.ATTENTE_MANUEL)
        self.assertFalse(b.t12.depart_confirme)
        b.can.ir_sortie(False)
        b.tour()
        self.assertEqual(b.t12.etape, E.TERMINE, b.t12.derniere_erreur)
        self.assertEqual(b.t04.nombre_clotures, 1)

    def test_present_absent_present_pendant_abaissement_ne_signifie_pas_depart(self):
        self.abaissement()
        self.fluctuation()
        self.b.can.terminer()
        self.b.tour()
        self.finir()

    def test_fluctuation_pendant_retraction_ne_cloture_pas(self):
        self.abaissement()
        self.b.can.terminer()
        self.b.tour()
        self.assertEqual(self.b.can.attentes[0][0:1], (0x120,))
        self.b.can.accepter()
        self.b.tour()
        self.fluctuation()
        self.b.can.terminer()
        self.b.tour()
        self.finir()

    def test_fluctuation_pendant_retour_vertical_ne_declenche_pas_reoccupation(self):
        self.demarrer()
        self.b.jusqu_a(E.RETOUR)
        self.b.can.accepter()
        self.b.tour()
        self.fluctuation()
        self.b.can.terminer()
        self.b.tour()
        self.finir()

    def test_absence_puis_presence_dans_un_meme_lot_ne_cloture_pas(self):
        self.demarrer()
        b = self.b
        b.jusqu_a(E.ATTENTE_MANUEL)
        b.can.ir_sortie(False)
        b.can.ir_sortie(True)
        b.tour()
        self.assertEqual(b.t12.etape, E.ATTENTE_MANUEL, b.t12.derniere_erreur)
        self.assertFalse(b.t12.depart_confirme)
        self.assertEqual(b.t04.nombre_clotures, 0)
        self.finir()

    def test_voiture_retiree_avant_fin_retour_memorisee_sans_cloture_anticipee(self):
        self.demarrer()
        b = self.b
        b.jusqu_a(E.RETOUR)
        b.can.accepter()
        b.tour()
        b.can.ir_sortie(False)
        b.tour()
        self.assertFalse(b.t12.depart_confirme)
        self.assertEqual(b.t04.nombre_clotures, 0)
        b.can.terminer()
        b.tour()
        self.assertEqual(b.t12.etape, E.TERMINE, b.t12.derniere_erreur)
        self.assertEqual(b.t04.nombre_clotures, 1)

    def test_absence_perimee_attend_confirmation_fraiche_sans_inventer_transition(self):
        self.demarrer()
        b = self.b
        b.jusqu_a(E.RETOUR)
        b.can.accepter()
        b.tour()
        b.can.ir_sortie(False)
        b.tour(2)
        b.can.terminer()
        b.tour()
        self.assertFalse(b.t12.depart_confirme)
        self.assertEqual(b.t04.nombre_clotures, 0)
        b.can.synchroniser_ir()  # même état/compteur ; l'absence 0x310 a déjà été vue
        b.tour()
        self.assertEqual(b.t12.etape, E.TERMINE, b.t12.derniere_erreur)
        self.assertEqual(b.t04.nombre_clotures, 1)

    def test_ir_invalide_pendant_arrivee_reste_un_arret(self):
        self.abaissement()
        self.b.can.ir_sortie(True)
        self.b.tour()
        self.b.can.emettre(0x311, [1, self.b.can.compteur_sortie, 0])
        self.b.tour()
        self.verifier_defaut()
        self.assertFalse(self.b.t12.depart_confirme)

    def test_absence_seulement_par_etat_complet_reste_un_defaut(self):
        self.abaissement()
        b = self.b
        b.can.ir_sortie(True)
        b.tour()
        b.can.emettre(0x311, [0, b.can.compteur_sortie + 1, 1])
        b.tour()
        self.verifier_defaut()
        self.assertFalse(b.t12.depart_confirme)
