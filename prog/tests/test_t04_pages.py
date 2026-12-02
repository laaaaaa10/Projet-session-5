"""T04 : pages PyQt6 de tarification et de paiement (sans écran : offscreen)."""

import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
RPI = Path(__file__).resolve().parents[1] / "rpi"
sys.path.insert(0, str(RPI))

from api.retrait import FenetreRetrait, StatutRetrait, SuiviRetrait, TransactionRetrait
from modules.facturation import FacturationT04

try:
    from PyQt6.QtWidgets import QApplication
    from interface.qt.pages_facturation import PagePaiement, PageTarification
    QT_DISPONIBLE = True
except ImportError:
    QT_DISPONIBLE = False


@unittest.skipUnless(QT_DISPONIBLE, "PyQt6 optionnel absent : installer requirements-qt.txt pour tester l'UI")
class TestsPagesT04(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = TemporaryDirectory(prefix="esa-test-t04-pages-")
        self.addCleanup(self.temp.cleanup)
        self.t04 = FacturationT04(Mock(), dossier=self.temp.name)
        self.addCleanup(self.t04.fermer)
        self.temps = 500.0

    def suivi(self, statut, message=""):
        fenetre = FenetreRetrait("r-1", TransactionRetrait(123456, 10), 150, 500.0, 560.0)
        return SuiviRetrait(fenetre, statut, message=message)

    def test_tarification_affiche_et_modifie_le_tarif(self):
        page = PageTarification(self.t04)
        self.assertIn("0,10 $ par minute", page._courant.text())
        self.assertIn("6,00 $ par heure", page._courant.text())
        recus = []
        page.tarif_modifie.connect(recus.append)
        page._tarif.setValue(25)
        page._bouton_appliquer.click()
        self.assertEqual(recus, [25])
        self.assertEqual(self.t04.tarif_centimes_par_minute, 25)
        self.assertIn("0,25 $ par minute", page._courant.text())

    def test_tarification_calcule_une_duree_connue(self):
        page = PageTarification(self.t04)
        page._duree.setValue(15)
        self.assertEqual(page._exemple.text(), "= 1,50 $")

    def test_paiement_attente_compte_a_rebours_et_annulation(self):
        page = PagePaiement(horloge=lambda: self.temps)
        page.afficher_suivi(self.suivi(StatutRetrait.ATTENTE))
        self.assertEqual(page._montant.text(), "1,50 $")
        self.assertEqual(page._titre.text(), "Présentez votre carte")
        self.assertEqual(page.secondes_restantes(), 60)
        self.temps = 540.2
        self.assertEqual(page.secondes_restantes(), 20)
        self.temps = 560.0
        self.assertEqual(page.secondes_restantes(), 0)
        annulations = []
        page.annulation_demandee.connect(annulations.append)
        page._bouton_annuler.click()
        self.assertEqual(annulations, ["r-1"])

    def test_paiement_etats_finaux(self):
        page = PagePaiement(horloge=lambda: self.temps)
        attendus = {StatutRetrait.PAYE: "Paiement accepté",
                    StatutRetrait.EXPIRE: "Délai de paiement écoulé",
                    StatutRetrait.ANNULE: "Paiement annulé",
                    StatutRetrait.INCERTAIN: "Vérification requise"}
        for statut, titre in attendus.items():
            page.afficher_suivi(self.suivi(statut))
            self.assertEqual(page._titre.text(), titre)
            self.assertTrue(page._bouton_annuler.isHidden())
            self.assertEqual(page.secondes_restantes(), 0)
        page.afficher_suivi(self.suivi(StatutRetrait.INCERTAIN, "Débit observé hors délai"))
        self.assertEqual(page._detail.text(), "Débit observé hors délai")


if __name__ == "__main__":
    unittest.main()
