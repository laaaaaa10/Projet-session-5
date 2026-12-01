"""
simulateur_stm32_borne.py - Essais sans matériel : STM32 Borne simulé (T05).

Se branche sur un bus CAN virtuel et répond comme le vrai firmware aux
demandes d'impression : 0x360 + 0x361 de même séquence → 0x230 « données
validées » puis, après le temps d'envoi d'un billet, « envoyée sur UART ».

Luminosité (T01) : renvoie LUMINOSITE_ETAT 0x320 sur SYNCHRO_CMD 0x080, toutes
les periode_luminosite_s secondes, et à chaque changer_luminosite(adc) dont
l'écart dépasse le seuil (comme le firmware).

Usage :
  sim = SimulateurStm32Borne(channel="esa")   # même canal que ServiceCAN virtuel
  sim.demarrer() ... sim.arreter()

Projet ESA - 243-557 - Automne 2026
"""
import threading
import time

ID_CMD, ID_DATE, ID_ETAT = 0x360, 0x361, 0x230
ID_SYNCHRO, ID_LUMINOSITE = 0x080, 0x320
DUREE_IMPRESSION_S = 2.0     # billet avec logo à 9600 bauds
PERIODE_LUMINOSITE_S = 60.0  # envoi périodique (protocole v1.6)
SEUIL_LUMINOSITE = 100       # écart ADC minimal pour un envoi immédiat


class SimulateurStm32Borne:
    def __init__(self, channel="esa", duree_impression_s=DUREE_IMPRESSION_S,
                 adc_luminosite=2048, periode_luminosite_s=PERIODE_LUMINOSITE_S):
        self._channel = channel
        self._duree = duree_impression_s
        self.adc_luminosite = adc_luminosite
        self._adc_transmis = None
        self._periode_luminosite = periode_luminosite_s
        self._t_luminosite = 0.0
        self._bus = None
        self._fil = None
        self._actif = False
        self._en_attente = {}          # séquence → ensemble des trames reçues

    def demarrer(self):
        import can
        self._bus = can.Bus(interface="virtual", channel=self._channel)
        self._actif = True
        self._fil = threading.Thread(target=self._boucle, daemon=True)
        self._fil.start()

    def arreter(self):
        self._actif = False
        if self._fil is not None:
            self._fil.join(timeout=1)
        if self._bus is not None:
            self._bus.shutdown()

    def changer_luminosite(self, adc):
        """Nouvelle lumière ambiante simulée (0-4095) ; envoyée si l'écart dépasse le seuil."""
        self.adc_luminosite = adc
        if self._adc_transmis is None or abs(adc - self._adc_transmis) > SEUIL_LUMINOSITE:
            self._envoyer_luminosite()

    def _envoyer_luminosite(self):
        import can
        if not self._actif:
            return
        self._adc_transmis = self.adc_luminosite
        self._t_luminosite = time.monotonic()
        self._bus.send(can.Message(arbitration_id=ID_LUMINOSITE, is_extended_id=False,
                                   data=bytes([self.adc_luminosite & 0xFF, self.adc_luminosite >> 8])))

    def _repondre(self, sequence, resultat, erreur=0):
        import can
        self._bus.send(can.Message(arbitration_id=ID_ETAT, data=bytes([sequence, resultat, erreur]),
                                   is_extended_id=False))

    def _boucle(self):
        while self._actif:
            message = self._bus.recv(timeout=0.1)
            if time.monotonic() - self._t_luminosite >= self._periode_luminosite:
                self._envoyer_luminosite()                       # envoi périodique
            if message is None:
                continue
            if message.arbitration_id == ID_SYNCHRO and len(message.data) == 1 \
                    and message.data[0] in (0x01, 0x03):
                self._envoyer_luminosite()                       # réponse à la synchronisation
                continue
            if message.arbitration_id not in (ID_CMD, ID_DATE):
                continue
            sequence = message.data[0]
            recues = self._en_attente.setdefault(sequence, set())
            recues.add(message.arbitration_id)
            if recues == {ID_CMD, ID_DATE}:
                del self._en_attente[sequence]
                self._repondre(sequence, 1)
                threading.Timer(self._duree, self._repondre, args=(sequence, 2)).start()
