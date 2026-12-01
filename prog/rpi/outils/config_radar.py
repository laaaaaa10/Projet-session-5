"""
config_radar.py - Lecture et réglage du radar C4001 (SEN0610) en I2C.

Le radar voit jusqu'à 12 m et traverse le plastique et le bois : installé
dans la borne, il détecte les gens de toute la salle et reste en « présence ».
Ce script réduit la zone de détection et la sensibilité, puis enregistre la
configuration DANS le radar (elle reste après une coupure d'alimentation).

Registres et commandes repris de la bibliothèque DFRobot_C4001 (mode I2C).

Usage :
  python3 prog/rpi/outils/config_radar.py --lire     lire la configuration actuelle
  python3 prog/rpi/outils/config_radar.py            appliquer les valeurs de la borne
  python3 prog/rpi/outils/config_radar.py --sens 1   autre sensibilité
  python3 prog/rpi/outils/config_radar.py --usine    revenir à la configuration d'usine

Projet ESA - 243-557 - Automne 2026
"""
import argparse
import time

from smbus2 import SMBus

BUS_I2C = 1
ADRESSE = 0x2A

# --- Registres (mode présence) ----------------------------------------------
REG_CTRL1 = 0x02
REG_SENS_DECLENCHEMENT = 0x20      # 0 (peu sensible) à 9
REG_SENS_MAINTIEN = 0x21           # 0 à 9
REG_DELAI_DECLENCHEMENT = 0x22     # unité 10 ms ; suivi du délai de maintien (unité 500 ms, 16 bits)
REG_PORTEE_MIN = 0x25              # cm, 16 bits ; suivi de max et de portée de déclenchement
CMD_ENREGISTRER = 0x5C
CMD_USINE = 0xAA

# --- Valeurs par défaut pour la borne (à ajuster sur place) -----------------
PORTEE_MIN_CM = 30         # ignore ce qui est collé au radar (la paroi de la borne)
PORTEE_MAX_CM = 240        # 2,4 m = minimum accepté par le radar
SENSIBILITE = 1            # déclenchement et maintien (1 = validé sur la borne)
DELAI_DECLENCHEMENT = 10   # x 10 ms = 0,1 s
DELAI_MAINTIEN = 10        # x 500 ms = 5 s sans mouvement avant « absence »


def lire_mot(bus, registre):
    bas, haut = bus.read_i2c_block_data(ADRESSE, registre, 2)
    return bas | haut << 8


def afficher(bus):
    print(f"  Portée min / max / déclenchement : {lire_mot(bus, 0x25)} / "
          f"{lire_mot(bus, 0x27)} / {lire_mot(bus, 0x29)} cm")
    print(f"  Sensibilité déclenchement / maintien : "
          f"{bus.read_byte_data(ADRESSE, REG_SENS_DECLENCHEMENT)} / "
          f"{bus.read_byte_data(ADRESSE, REG_SENS_MAINTIEN)}")
    print(f"  Délai déclenchement : {bus.read_byte_data(ADRESSE, REG_DELAI_DECLENCHEMENT) * 10} ms, "
          f"maintien : {lire_mot(bus, 0x23) * 0.5:.1f} s")


def ecrire(bus, registre, octets):
    bus.write_i2c_block_data(ADRESSE, registre, list(octets))
    time.sleep(0.1)
    bus.write_i2c_block_data(ADRESSE, REG_CTRL1, [CMD_ENREGISTRER])   # enregistrer dans le radar
    time.sleep(0.5)


def mot(valeur):
    return [valeur & 0xFF, valeur >> 8 & 0xFF]


def main():
    p = argparse.ArgumentParser(description="Réglage du radar C4001")
    p.add_argument("--lire", action="store_true", help="lire seulement")
    p.add_argument("--usine", action="store_true", help="configuration d'usine")
    p.add_argument("--min", type=int, default=PORTEE_MIN_CM, help="portée min en cm (30-2000)")
    p.add_argument("--max", type=int, default=PORTEE_MAX_CM, help="portée max en cm (240-2000)")
    p.add_argument("--sens", type=int, default=SENSIBILITE, help="sensibilité 0-9")
    p.add_argument("--maintien", type=int, default=DELAI_MAINTIEN,
                   help="délai avant absence, unité 0,5 s (4-3000)")
    a = p.parse_args()

    if not (240 <= a.max <= 2000 and 30 <= a.min <= a.max and 0 <= a.sens <= 9
            and 4 <= a.maintien <= 3000):
        p.error("valeurs hors limites (max 240-2000, min 30-max, sens 0-9, maintien 4-3000)")

    with SMBus(BUS_I2C) as bus:
        print("Configuration actuelle :")
        afficher(bus)
        if a.lire:
            return
        if a.usine:
            bus.write_i2c_block_data(ADRESSE, REG_CTRL1, [CMD_USINE])
            time.sleep(1.0)
        else:
            ecrire(bus, REG_PORTEE_MIN, mot(a.min) + mot(a.max) + mot(a.max))
            ecrire(bus, REG_SENS_DECLENCHEMENT, [a.sens])
            ecrire(bus, REG_SENS_MAINTIEN, [a.sens])
            ecrire(bus, REG_DELAI_DECLENCHEMENT, [DELAI_DECLENCHEMENT] + mot(a.maintien))
        print("\nNouvelle configuration :")
        afficher(bus)


if __name__ == "__main__":
    main()