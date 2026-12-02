"""Observation du vrai RadarPresence T01, sans changer le module partenaire.

Le banc peut comparer l'accès SMBus actuel avec read_i2c_block_data utilisé par
DFRobot_C4001/python/raspberrypi/DFRobot_C4001.py. Aucun réglage du capteur n'est
écrit. Les erreurs restent transmises à T01 ; aucun repli en simulation.
"""
from threading import Lock

from modules.radar_presence import ADRESSE_DEFAUT, BUS_I2C, REG_RESULTAT, RadarPresence


def ouvrir_smbus(numero):
    from smbus2 import SMBus
    return SMBus(numero)


class RadarBancReel(RadarPresence):
    def __init__(self, *, adresse=ADRESSE_DEFAUT, bus=BUS_I2C, lecture="octet",
                 ouvrir_bus=ouvrir_smbus):
        if adresse not in (0x2A, 0x2B) or bus != 1:
            raise ValueError("Banc radar : I2C 1, adresse 0x2A ou 0x2B uniquement")
        if lecture not in ("octet", "bloc"):
            raise ValueError("Lecture radar : octet ou bloc")
        self.adresse, self.numero_bus, self.lecture = adresse, bus, lecture
        self._verrou_bilan = Lock()
        self._bilan = dict(lectures_valides=0, erreurs_lecture=0, erreurs_ouverture=0,
                           injections_refusees=0)

        def ouvrir(numero):
            try:
                physique = ouvrir_bus(numero)
            except Exception:
                self._compter("erreurs_ouverture")
                raise
            return _LectureObservee(physique, self)
        super().__init__(adresse=adresse, bus=bus, ouvrir_bus=ouvrir, simulation=False)

    def _compter(self, nom):
        with self._verrou_bilan:
            self._bilan[nom] += 1

    def bilan(self):
        with self._verrou_bilan:
            return dict(self._bilan)

    def simuler_presence(self, present):
        # Le reste du banc utilise Services(simulation=True), dont le raccourci
        # F2 de T01. Il ne doit jamais fabriquer une présence sur le radar réel.
        self._compter("injections_refusees")


class _LectureObservee:
    def __init__(self, physique, radar):
        self._physique, self._radar = physique, radar

    def read_byte_data(self, adresse, registre):
        r = self._radar
        if adresse != r.adresse or registre != REG_RESULTAT:
            raise ValueError("Seul le registre de présence 0x10 est lu par ce banc")
        try:
            if r.lecture == "bloc":
                valeur = self._physique.read_i2c_block_data(adresse, registre, 1)[0]
            else:
                valeur = self._physique.read_byte_data(adresse, registre)
        except OSError:
            r._compter("erreurs_lecture")
            raise
        r._compter("lectures_valides")
        return valeur

    def close(self):
        self._physique.close()
