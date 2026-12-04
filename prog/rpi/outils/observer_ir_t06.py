"""
observer_ir_t06.py - T06 (RPi) : affiche en direct les états physiques IR reçus du CAN.

Pour la démonstration de T06 sur le vrai bus (STM32 BAS et HAUT branchés) :
  - demande les états complets au départ (0x302 [FF]) ;
  - affiche chaque changement : TRANSITION (0x300 / 0x310) ou synchronisation ;
  - affiche le tableau des 14 places et de la rampe toutes les 10 s (et à Ctrl+C) ;
  - signale la perte d'un heartbeat (BAS 0x042, HAUT 0x041) : états inconnus.

Usage (sur le Pi, can0 actif) :
  python3 outils/observer_ir_t06.py
  python3 outils/observer_ir_t06.py --interface virtual --channel esa     # essais sans matériel

Projet ESA - 243-557 - Automne 2026
Auteur : William MacDonald (T06)
"""
import argparse
import logging
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from communications.can_bus import ServiceCAN  # noqa: E402
from modules.etats_ir import RAMPE, EtatsIR  # noqa: E402
from modules.stationnement import ModeleStationnement, Presence, libelle_place  # noqa: E402

SYMBOLE = {Presence.PRESENT: "P", Presence.ABSENT: ".", Presence.INCONNU: "?"}


def tableau(ir):
    e = ir.etats()
    niveau1 = " ".join(SYMBOLE[e["places"][n]] for n in range(1, 8))
    niveau2 = " ".join(SYMBOLE[e["places"][n]] for n in range(8, 15))
    valide = e["valide"]
    return (f"E1.1-E1.7 : {niveau1}   E2.1-E2.7 : {niveau2}   rampe : {SYMBOLE[e['rampe']]}"
            f"   (BAS {'fiable' if valide['bas'] else 'NON FIABLE'}, "
            f"HAUT {'fiable' if valide['rampe'] else 'NON FIABLE'} ; P présent, . absent, ? inconnu)")


def afficher(evenement):
    lieu = "rampe" if evenement.groupe == RAMPE else libelle_place(evenement.numero)
    genre = "TRANSITION" if evenement.transition else "synchronisation"
    print(f"{time.strftime('%H:%M:%S')}  {lieu:6} -> {evenement.presence.value:8} ({genre})", flush=True)


def main():
    parser = argparse.ArgumentParser(description="T06 : états physiques IR reçus du CAN")
    parser.add_argument("--interface", default="socketcan")
    parser.add_argument("--channel", default="can0")
    args = parser.parse_args()

    logging.getLogger("modules.etats_ir").setLevel(logging.ERROR)   # anomalies affichées ci-dessous
    service = ServiceCAN(interface=args.interface, channel=args.channel)
    service.demarrer()
    ir = EtatsIR(service, ModeleStationnement())
    ir.abonner(afficher)
    ir.demander_lecture()
    print("T06 : lecture demandée (0x302 [FF]). Ctrl+C pour quitter.", flush=True)
    prochain_tableau, anomalies = time.monotonic() + 2, 0
    try:
        while True:
            ir.mettre_a_jour()
            diagnostic = ir.diagnostic()
            if diagnostic["anomalies"] != anomalies:
                for message in diagnostic["dernieres_anomalies"][-(diagnostic["anomalies"] - anomalies):]:
                    print(f"{time.strftime('%H:%M:%S')}  ATTENTION : {message}", flush=True)
                anomalies = diagnostic["anomalies"]
            if time.monotonic() >= prochain_tableau:
                print(tableau(ir), flush=True)
                prochain_tableau = time.monotonic() + 10
            time.sleep(0.1)
    except KeyboardInterrupt:
        print("\n" + tableau(ir))
        print("Trames reçues :", ir.diagnostic()["trames"])
    finally:
        ir.arreter()
        service.arreter()


if __name__ == "__main__":
    main()
