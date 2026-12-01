#!/usr/bin/env python3
"""Essai reproductible T12/T13, sans matériel ni connexion MQTT."""
import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

PROG = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(PROG / "rpi"), str(PROG)]

from api.securite_service_t13 import ResultatRearmementT13
from commun.t13.protocole import encoder
from commun.t13.transport import MessageMQTT
from exemples.banc_service_t12 import BancServiceT12
from modules.demande_retrait import EtapeDemandeRetrait as D
from modules.retrait import EtapeRetrait as M
from modules.stationnement import EtatPlace


def executer(b, scenario):
    b.commander("REMETTRE_EN_SERVICE")
    assert b.service.etat == "EN_SERVICE"
    print("T13 | EN_SERVICE ; admission T03/T12 ouverte")
    if scenario == "annulation":
        assert b.reservations.reserver_place("E1.1", "reservation-banc")
        b.demander_et_confirmer()
        b.commander("METTRE_HORS_SERVICE")
        assert b.demande.etape == D.ANNULE and b.service.etat == "HORS_SERVICE"
        assert b.modele.etat(1) == EtatPlace.LIBRE
        assert not any(i in (0x100, 0x110, 0x120) for i, _ in b.can.envoyees)
        print("VÉRIFIÉ | Réservation T03 libérée ; paiement annulé avant débit ; aucun mouvement")
    elif scenario == "blocage-depot":
        assert b.reservations.reserver_place("E1.1", "reservation-banc")
        assert b.reservations.confirmer_depot("reservation-banc") == 654321
        b.tour()
        assert b.service.etat == "ARRET_VERROUILLE"
        assert b.modele.etat(1) == EtatPlace.RESERVEE
        print("VÉRIFIÉ | Liaison billet/barrière/T11 absente : blocage explicite, réservation conservée")
    elif scenario == "rearmement":
        b.commander("ARRET_IMMEDIAT")
        b.securite_service.intervention()
        b.tour()
        ident = b.commander("REINITIALISER")
        b.tour()
        assert b.service.etat == "ARRET_VERROUILLE"
        print("RÉARMEMENT SIMULÉ | Acceptation reçue ; attente de la fin corrélée")
        b.securite_service.resultat = ResultatRearmementT13(ident, "TERMINE")
        b.tour()
        assert b.service.etat == "HORS_SERVICE" and not b.demande.nouvelles_autorisees
        assert not any(i in (0x100, 0x110, 0x120) for i, _ in b.can.envoyees)
        print("VÉRIFIÉ | Fin corrélée -> HORS_SERVICE ; aucun redémarrage mécanique")
    else:
        b.demander_et_confirmer()
        b.payer()
        assert b.t12.etape == M.PREPARATION
        print("T02/T04 | Paiement intégral via T04 simulé ; T12 démarré sur CAN simulé")
        if scenario in ("arret", "defaut"):
            if scenario == "defaut":
                b.securite_service.observation_absente = True
                b.tour()
            else:
                ident = b.commander("ARRET_IMMEDIAT")
                b.pi.file.append(MessageMQTT(b.pi.config.topic("commande"),
                                            encoder(b.journal_pc.demande(ident))))
            avant = list(b.can.envoyees)
            b.can.accepter(); b.can.terminer(); b.tour()
            assert b.service.etat == "ARRET_VERROUILLE" and b.t12.etape == M.INTERROMPU
            assert b.can.envoyees == avant and b.t04.nombre_clotures == 0
            print("VÉRIFIÉ | Arrêt verrouillé ; réponses tardives sans mouvement ni clôture")
        else:
            ident = b.commander("METTRE_HORS_SERVICE")
            assert b.service.etat == "MISE_HORS_SERVICE"
            if scenario == "coupure-mqtt":
                b.pi.etat = b.pc.etat = (False, 1, "coupure simulée")
                print("MQTT SIMULÉ | Liaison coupée ; progression locale maintenue")
            b.jusqu_a(M.ATTENTE_MANUEL)
            assert b.service.etat == "MISE_HORS_SERVICE" and b.t04.nombre_clotures == 0
            assert b.modele.etat(10) == EtatPlace.OCCUPEE
            print("T12 | Mécanique simulée terminée ; attente du départ manuel")
            b.can.ir_sortie(False)
            b.tour(); b.tour()
            assert b.service.etat == "HORS_SERVICE" and b.t04.nombre_clotures == 1
            if scenario == "coupure-mqtt":
                assert b.resultat(ident)["phase"] == "ACCEPTEE"
                b.pi.etat = b.pc.etat = (True, 2, "")
                b.tour(4); b.tour()
                assert b.resultat(ident)["donnees"]["deja_traitee"]
                print("MQTT SIMULÉ | Reconnexion ; résultat final retrouvé avec le même ID")
            assert b.resultat(ident)["phase"] == "TERMINEE"
            print("VÉRIFIÉ | Départ IR simulé ; clôture unique T04 ; HORS_SERVICE")
    print(f"FIN | T12={b.t12.etape.value}, T13={b.service.etat}, clôtures={b.t04.nombre_clotures}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scenario", default="nominal",
        choices=("nominal", "annulation", "arret", "rearmement", "defaut", "coupure-mqtt", "blocage-depot"))
    args = p.parse_args()
    print("CODE EXÉCUTÉ : T02/T03/T11/T12/T13 et nouvel adaptateur de service.")
    print("SIMULATION : MQTT/broker, CAN/STM32, T04, sécurité/réarmement, IR, barrière, RFID et horloge.")
    print("Comptes et journaux temporaires. Aucun matériel ; configuration principale inchangée.")
    with TemporaryDirectory(prefix="esa-service-t12-") as dossier:
        banc = BancServiceT12(dossier)
        try:
            executer(banc, args.scenario)
        finally:
            banc.fermer()


if __name__ == "__main__":
    main()
