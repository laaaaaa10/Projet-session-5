"""Nouveau raccord T13 sur les vrais modules, partenaires explicitement simulés."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

PROG = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(PROG / "rpi"), str(PROG)]

from api.securite_service_t13 import ResultatRearmementT13
from application.integration_t12 import creer_module_t12
from application.raccordement_service_t13 import raccorder_service_t13
from commun.t13.protocole import encoder, nouvelle_commande
from commun.t13.transport import MessageMQTT
from exemples.banc_service_t12 import BancServiceT12
from exemples.banc_retrait import CARTE
from modules.adaptateur_service_t13 import AdaptateurServiceT13
from modules.demande_retrait import EtapeDemandeRetrait as D
from modules.depot import EtapeDepot as E
from modules.lecteur_nfc_rfid import EvenementRFID
from modules.retrait import EtapeRetrait as M
from modules.stationnement import EtatPlace, Presence


class TestsServiceT12(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.b = BancServiceT12(self.temp.name)
        self.addCleanup(self.b.fermer)

    def ouvrir(self):
        ident = self.b.commander("REMETTRE_EN_SERVICE")
        self.assertEqual(self.b.resultat(ident)["code"], "EN_SERVICE")

    def payer(self):
        self.ouvrir()
        self.b.demander_et_confirmer()
        self.b.payer()
        self.assertEqual(self.b.t12.etape, M.PREPARATION)

    def test_hors_service_initial_bloque_t03_et_t12(self):
        b = self.b
        self.assertEqual(b.service.etat, "HORS_SERVICE")
        self.assertFalse(b.reservations.reserver_place("E1.1", "s"))
        self.assertIsNone(b.reservations.confirmer_depot("s"))
        self.assertEqual(b.retrait.demander(123456, "r").phase, "REFUSE")
        self.assertEqual(b.notifications, [(False, "HORS_SERVICE")])
        self.assertEqual(b.can.envoyees, [])

    def test_mode_materiel_refuse_partenaire_simule(self):
        b = self.b
        with self.assertRaisesRegex(ValueError, "simulé"):
            AdaptateurServiceT13(retrait=b.retrait, depot=b.t11, reservations=b.reservations,
                securite=b.securite_service, simulation=False, horloge=b.horloge)

    def test_t12_reel_reste_indisponible_sans_t04(self):
        r = creer_module_t12(None, dossier=self.temp.name)
        self.assertEqual(r.demander(123456, "r").phase, "REFUSE")
        self.assertEqual(self.b.can.envoyees, [])

    def test_raccord_double_refuse(self):
        b = self.b
        with self.assertRaisesRegex(ValueError, "déjà"):
            raccorder_service_t13(b.supervision, retrait=b.retrait, depot=b.t11,
                reservations=b.reservations, securite=b.securite_service,
                journal=Path(self.temp.name) / "autre.sqlite3",
                simulation=True, horloge=b.horloge)

    def test_appel_hors_fil_proprietaire_refuse(self):
        with ThreadPoolExecutor(1) as executor:
            futur = executor.submit(self.b.service.adaptateur.conditions)
            with self.assertRaisesRegex(RuntimeError, "fil propriétaire"):
                futur.result()

    def test_service_ne_double_pas_progression_des_modules(self):
        b = self.b
        with patch.object(b.t12, "mettre_a_jour", wraps=b.t12.mettre_a_jour) as t12:
            with patch.object(b.t11, "mettre_a_jour", wraps=b.t11.mettre_a_jour) as t11:
                b.tour(0)
        self.assertEqual(t12.call_count, 1)
        self.assertEqual(t11.call_count, 1)

    def test_reservation_non_confirmee_liberee_par_api_t03(self):
        b = self.b
        self.ouvrir()
        self.assertTrue(b.reservations.reserver_place("E1.1", "s"))
        self.assertEqual(b.modele.etat(1), EtatPlace.RESERVEE)
        ident = b.commander("METTRE_HORS_SERVICE")
        self.assertEqual(b.resultat(ident)["code"], "HORS_SERVICE")
        self.assertEqual(b.modele.etat(1), EtatPlace.LIBRE)
        self.assertIsNone(b.reservations.place_de("s"))
        self.assertFalse(b.reservations.obtenir_places()["E1.1"]["selectionnable"])

    def test_expiration_t03_et_puis_mise_hors_service(self):
        b = self.b
        self.ouvrir()
        self.assertTrue(b.reservations.reserver_place("E1.1", "s"))
        b.tour(60)
        b.reservations.mettre_a_jour()
        self.assertEqual(b.reservations.instantane_service(), ())
        b.commander("METTRE_HORS_SERVICE")
        self.assertEqual(b.service.etat, "HORS_SERVICE")

    def test_transaction_t03_creee_sans_liaison_billet_bloque_sans_liberer(self):
        b = self.b
        self.ouvrir()
        b.reservations.reserver_place("E1.1", "s")
        self.assertEqual(b.reservations.confirmer_depot("s"), 654321)
        b.tour()
        self.assertEqual(b.service.etat, "ARRET_VERROUILLE")
        self.assertEqual(b.modele.etat(1), EtatPlace.RESERVEE)
        self.assertIn("billet/barrière/T11", b.service.adaptateur.diagnostic()["erreur"])

    def test_demande_avant_gel_annulee_sans_paiement(self):
        b = self.b
        self.ouvrir()
        b.retrait.demander(123456, "r")
        b.commander("METTRE_HORS_SERVICE")
        self.assertEqual(b.demande.etape, D.ANNULE)
        self.assertEqual(b.t04.gels, 0)
        self.assertEqual(b.can.envoyees, [])

    def test_attente_carte_annulee_avant_paiement(self):
        b = self.b
        self.ouvrir()
        b.demander_et_confirmer()
        b.commander("METTRE_HORS_SERVICE")
        self.assertEqual(b.service.etat, "HORS_SERVICE")
        self.assertEqual(b.demande.etape, D.ANNULE)
        self.assertIsNone(b.borne._demande)
        b.payer()  # badge après annulation : consultation, aucun débit
        self.assertEqual(b.comptes.consulter_compte(CARTE).solde_centimes, 1000)
        self.assertFalse(any(i in (0x100, 0x110, 0x120) for i, _ in b.can.envoyees))

    def test_paiement_acheve_pendant_annulation_passe_en_differe(self):
        b = self.b
        self.ouvrir()
        b.demander_et_confirmer()
        annuler = b.t04.annuler_retrait
        def paiement_concurrent(identifiant):
            self.assertTrue(b.t04.avant_presentation())
            b.borne.traiter_evenement(EvenementRFID("ACCEPTE", "simulation", CARTE))
            b.t04.apres_presentation()
            return annuler(identifiant)
        with patch.object(b.t04, "annuler_retrait", paiement_concurrent):
            ident = b.commander("METTRE_HORS_SERVICE")
        self.assertEqual(b.resultat(ident)["phase"], "ACCEPTEE")
        self.assertEqual(b.service.etat, "MISE_HORS_SERVICE")
        self.assertEqual(b.demande.etape, D.PAYE)
        b.tour()
        self.assertEqual(b.t12.etape, M.PREPARATION)
        self.assertEqual(b.comptes.consulter_compte(CARTE).solde_centimes, 800)

    def test_annulation_financiere_incertaine_verrouille(self):
        b = self.b
        self.ouvrir()
        b.demander_et_confirmer()
        with patch.object(b.t04, "annuler_retrait", side_effect=OSError("réponse perdue")):
            b.commander("METTRE_HORS_SERVICE")
        self.assertEqual(b.service.etat, "ARRET_VERROUILLE")
        self.assertFalse(any(i in (0x100, 0x110, 0x120) for i, _ in b.can.envoyees))
        self.assertEqual(b.t04.nombre_clotures, 0)

    def test_retrait_paye_differe_jusqua_depart_et_cloture_unique(self):
        b = self.b
        self.payer()
        ident = b.commander("METTRE_HORS_SERVICE")
        b.jusqu_a(M.ATTENTE_MANUEL)
        self.assertEqual(b.service.etat, "MISE_HORS_SERVICE")
        self.assertEqual(b.t04.nombre_clotures, 0)
        self.assertEqual(b.modele.etat(10), EtatPlace.OCCUPEE)
        b.can.ir_sortie(False)
        b.tour(); b.tour()
        self.assertEqual(b.service.etat, "HORS_SERVICE")
        self.assertEqual(b.resultat(ident)["phase"], "TERMINEE")
        self.assertEqual(b.t04.nombre_clotures, 1)
        avant = list(b.can.envoyees)
        b.retrait.demander(123456, "retrait-service")
        b.retrait.confirmer("retrait-service")
        b.tour()
        self.assertEqual(b.can.envoyees, avant)
        self.assertEqual(b.t04.nombre_clotures, 1)

    def test_coupure_mqtt_ne_bloque_pas_retrait_et_reponse_est_retrouvee(self):
        b = self.b
        self.payer()
        ident = b.commander("METTRE_HORS_SERVICE")
        b.pi.etat = b.pc.etat = (False, 1, "coupure simulée")
        b.jusqu_a(M.ATTENTE_MANUEL)
        b.can.ir_sortie(False)
        b.tour(); b.tour()
        self.assertEqual(b.service.etat, "HORS_SERVICE")
        self.assertEqual(b.resultat(ident)["phase"], "ACCEPTEE")
        b.pi.etat = b.pc.etat = (True, 2, "")
        b.tour(4); b.tour()
        self.assertEqual(b.resultat(ident)["phase"], "TERMINEE")
        self.assertTrue(b.resultat(ident)["donnees"]["deja_traitee"])
        self.assertEqual(b.t04.nombre_clotures, 1)

    def test_depot_t11_en_cours_termine_pendant_mise_hors_service(self):
        b = self.b
        self.ouvrir()
        b.modele.changer_etat(1, EtatPlace.RESERVEE)
        self.assertTrue(b.t11.demarrer(42, 1, 1))
        b.commander("METTRE_HORS_SERVICE")
        self.assertEqual(b.service.etat, "MISE_HORS_SERVICE")
        for _ in range(40):
            b.mouvement()
            if b.t11.etape == E.TERMINE:
                break
        b.tour()
        self.assertEqual(b.t11.etape, E.TERMINE)
        self.assertEqual(b.service.etat, "HORS_SERVICE")
        self.assertEqual(len(b.depots), 1)

    def test_arret_t11_interrompt_aussi_l_adaptateur_t12(self):
        b = self.b
        self.ouvrir()
        b.modele.changer_etat(1, EtatPlace.RESERVEE)
        self.assertTrue(b.t11.demarrer(42, 1, 1))
        b.commander("ARRET_IMMEDIAT")
        self.assertEqual(b.t11.etape, E.INTERROMPU)
        self.assertTrue(b.t12.arbitre.bloque)
        self.assertTrue(any(i == 0x004 for i, _ in b.can.envoyees))

    def test_arret_repete_et_reponses_tardives_sans_rejeu(self):
        b = self.b
        self.payer()
        ident = b.commander("ARRET_IMMEDIAT")
        avant = list(b.can.envoyees)
        b.pi.file.append(MessageMQTT(b.pi.config.topic("commande"),
                                     encoder(b.journal_pc.demande(ident))))
        b.can.accepter(); b.can.terminer()
        b.tour()
        self.assertEqual(b.can.envoyees, avant)
        self.assertEqual(b.t12.etape, M.INTERROMPU)
        self.assertEqual(b.t04.nombre_clotures, 0)

    def test_exception_t12_arret_n_empeche_pas_t11_arret(self):
        b = self.b
        with patch.object(b.t12, "arreter", side_effect=OSError("journal T12")):
            with patch.object(b.t11, "arreter", wraps=b.t11.arreter) as arret:
                b.commander("ARRET_IMMEDIAT")
                self.assertEqual(arret.call_count, 1)
        self.assertEqual(b.service.etat, "ARRET_VERROUILLE")
        self.assertIn("Arrêt incomplet", b.service.adaptateur.diagnostic()["erreur"])

    def test_securite_absente_bloque_et_ne_reprend_pas_au_retour(self):
        b = self.b
        b.securite_service.observation_absente = True
        b.commander("REMETTRE_EN_SERVICE")
        self.assertEqual(b.service.etat, "ARRET_VERROUILLE")
        b.securite_service.observation_absente = False
        b.tour()
        self.assertEqual(b.service.etat, "ARRET_VERROUILLE")
        self.assertFalse(b.t12.demande.nouvelles_autorisees)

    def test_observation_perimee_exactement_a_la_limite(self):
        b = self.b
        self.ouvrir()
        b.securite_service.retard = 1.5
        b.tour()
        self.assertEqual(b.service.etat, "ARRET_VERROUILLE")

    def test_reference_perdue_verrouille_meme_sans_sequence(self):
        b = self.b
        self.ouvrir()
        b.securite.valeurs = replace(b.securite.valeurs, reference_angulaire=False)
        b.tour()
        self.assertEqual(b.service.etat, "ARRET_VERROUILLE")

    def preparer_rearmement(self):
        b = self.b
        b.commander("ARRET_IMMEDIAT")
        b.securite_service.intervention()
        b.tour()
        return b.commander("REINITIALISER")

    def test_rearmement_acceptation_ne_vaut_pas_fin_et_aucun_redemarrage(self):
        b = self.b
        ident = self.preparer_rearmement()
        self.assertEqual(b.resultat(ident)["phase"], "ACCEPTEE")
        b.tour()
        self.assertEqual(b.service.etat, "ARRET_VERROUILLE")
        b.securite_service.resultat = ResultatRearmementT13(ident, "TERMINE")
        b.tour()
        self.assertEqual(b.service.etat, "HORS_SERVICE")
        self.assertFalse(b.t12.demande.nouvelles_autorisees)
        self.assertEqual(b.t12.etape, M.INACTIF)
        self.assertFalse(any(i in (0x100, 0x110, 0x120) for i, _ in b.can.envoyees))

    def test_rearmement_ancienne_reponse_ignoree_puis_delai(self):
        b = self.b
        ident = self.preparer_rearmement()
        b.securite_service.resultat = ResultatRearmementT13("ancien-id", "TERMINE")
        b.tour(5)
        self.assertEqual(b.resultat(ident)["code"], "REARMEMENT_SANS_REPONSE")
        self.assertTrue(b.t12.arbitre.bloque)

    def test_rearmement_fin_a_echeance_n_acquitte_pas_verrous(self):
        b = self.b
        ident = self.preparer_rearmement()
        b.horloge.temps += 5
        b.securite_service.resultat = ResultatRearmementT13(ident, "TERMINE")
        with patch.object(b.t12, "acquitter_intervention", wraps=b.t12.acquitter_intervention) as a:
            b.tour(0)
            self.assertEqual(a.call_count, 0)
        self.assertEqual(b.resultat(ident)["code"], "REARMEMENT_SANS_REPONSE")
        self.assertTrue(b.t12.arbitre.bloque)

    def test_echec_rearmement_reemet_arret_prioritaire(self):
        b = self.b
        ident = self.preparer_rearmement()
        arrets = sum(i == 0x004 for i, _ in b.can.envoyees)
        b.tour(5)
        self.assertEqual(b.resultat(ident)["code"], "REARMEMENT_SANS_REPONSE")
        self.assertEqual(sum(i == 0x004 for i, _ in b.can.envoyees), arrets + 1)
        b.securite_service.resultat = ResultatRearmementT13(ident, "TERMINE")
        b.tour()
        self.assertEqual(b.service.etat, "ARRET_VERROUILLE")
        self.assertTrue(b.t12.arbitre.bloque)

    def test_fermeture_arrete_t11_sans_relire_journal_t12(self):
        b = self.b
        self.ouvrir()
        b.modele.changer_etat(1, EtatPlace.RESERVEE)
        self.assertTrue(b.t11.demarrer(42, 1, 1))
        with patch.object(b.demande, "instantane", side_effect=AssertionError("journal déjà fermé")):
            b.service.adaptateur.fermer()
        self.assertEqual(b.t11.etape, E.INTERROMPU)
        self.assertTrue(b.t12.arbitre.bloque)
        self.assertFalse(b.reservations.reserver_place("E1.2", "s"))

    def test_rearmement_refuse_ou_non_type(self):
        b = self.b
        ident = self.preparer_rearmement()
        b.securite_service.resultat = True
        b.tour()
        self.assertEqual(b.resultat(ident)["code"], "REARMEMENT_REFUSE")
        self.assertEqual(b.service.etat, "ARRET_VERROUILLE")


if __name__ == "__main__":
    unittest.main()
