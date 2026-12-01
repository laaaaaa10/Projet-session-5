"""
essai_radar.py - T01 (RPi) : essai du module RadarPresence avec le vrai radar C4001.

Affiche chaque changement de présence et l'état de disponibilité du radar.
Essais à faire : se placer devant la borne (PRÉSENCE), s'éloigner (absence
après le délai de maintien), débrancher un fil (radar indisponible), le
rebrancher (reprise sans relancer le programme).

Usage : python3 prog/rpi/essais/essai_radar.py [adresse]   (0x2A par défaut, ex. 2B)

Projet ESA - 243-557 - Automne 2026
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))   # racine prog/rpi
from modules.radar_presence import ADRESSE_DEFAUT, RadarPresence  # noqa: E402


def main():
    adresse = int(sys.argv[1], 16) if len(sys.argv) > 1 else ADRESSE_DEFAUT
    radar = RadarPresence(
        rappel=lambda present: print(f"{time.strftime('%H:%M:%S')}  "
                                     f"{'PRÉSENCE' if present else 'absence'}"),
        adresse=adresse)
    radar.demarrer()
    print(f"Radar C4001 à 0x{adresse:02X} - bougez devant la borne (Ctrl+C pour quitter)\n")

    disponible = None
    try:
        while True:
            if radar.est_disponible() != disponible:      # afficher les pannes et reprises
                disponible = radar.est_disponible()
                if disponible:
                    print(f"{time.strftime('%H:%M:%S')}  radar disponible "
                          f"(présence actuelle : {'oui' if radar.lire_presence() else 'non'})")
                else:
                    print(f"{time.strftime('%H:%M:%S')}  radar INDISPONIBLE : "
                          f"{radar.derniere_erreur or 'en attente de la première lecture'}")
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("\nFin de l'essai")
    finally:
        radar.arreter()


if __name__ == "__main__":
    main()