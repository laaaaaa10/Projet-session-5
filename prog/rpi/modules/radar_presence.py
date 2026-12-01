"""
radar_presence.py - T01 (RPi) : détection de présence d'un usager devant la borne.

Radar mmWave DFRobot C4001 (SEN0610) relié au RPi par I2C (bus 1, adresse 0x2A).
Commutateurs du capteur : 2 → I2C, 1 → 0x2A. Il partage le bus avec le PCA9685
de la barrière (0x40) sans conflit.

Fonctionnement :
  - un fil de lecture interroge le radar toutes les 100 ms (jamais dans le fil
    graphique : interface T01 v1.1, §3) ;
  - lire_presence() rend la DERNIÈRE présence valide ;
  - est_disponible() devient False après plusieurs erreurs I2C : une absence
    de réponse n'est JAMAIS prise pour une absence de personne (§5) ;
  - le fil réessaie seul : le radar rebranché redevient disponible ;
  - rappel(present) est appelé à chaque CHANGEMENT de présence, dans le fil
    de lecture (en Qt : passer par un signal pour revenir au fil graphique).

Mode simulation (PC, essais) : aucun accès I2C, simuler_presence(True/False).

La zone et la sensibilité du radar sont enregistrées DANS le capteur avec
outils/config_radar.py (borne : 30-240 cm, sensibilité 1, maintien 5 s).

Projet ESA - 243-557 - Automne 2026
"""
import threading
import time

BUS_I2C = 1
ADRESSE_DEFAUT = 0x2A
REG_RESULTAT = 0x10               # bit 0 : 1 = présence détectée
PERIODE_S = 0.1                   # interrogation toutes les 100 ms
ERREURS_AVANT_INDISPONIBLE = 10   # 3 lectures ratées de suite → indisponible
PERIODE_REESSAI_S = 1.0           # nouvel essai d'ouverture du bus toutes les 1 s


def _ouvrir_smbus(bus):
    from smbus2 import SMBus      # importé ici : le module s'importe sans smbus2 (PC)
    return SMBus(bus)


class RadarPresence:
    """Présence d'un usager devant la borne (interface T01 v1.1, §5)."""

    def __init__(self, rappel=None, adresse=ADRESSE_DEFAUT, bus=BUS_I2C,
                 simulation=False, periode_s=PERIODE_S, ouvrir_bus=_ouvrir_smbus):
        """
        rappel(present: bool) : appelé à chaque changement de présence (optionnel).
        ouvrir_bus(numero)    : fabrique du bus I2C (remplacée par un faux bus en test).
        """
        self._rappel = rappel
        self._adresse = adresse
        self._numero_bus = bus
        self._simulation = simulation
        self._periode = periode_s
        self._ouvrir_bus = ouvrir_bus
        self._verrou = threading.Lock()
        self._bus = None
        self._present = False          # dernière valeur VALIDE
        self._disponible = simulation  # en simulation : toujours disponible
        self._erreurs = 0
        self._derniere_erreur = ""
        self._actif = False
        self._fil = None

    # ============================================================= interface T01
    def lire_presence(self) -> bool:
        """Dernière présence valide. Si le radar est indisponible, la valeur ne
        doit pas être prise pour une absence : vérifier est_disponible()."""
        with self._verrou:
            return self._present

    def est_disponible(self) -> bool:
        with self._verrou:
            return self._disponible

    @property
    def derniere_erreur(self) -> str:
        with self._verrou:
            return self._derniere_erreur

    def demarrer(self):
        """Lance le fil de lecture (rien à lancer en simulation)."""
        if self._simulation or self._actif:
            return
        self._actif = True
        self._fil = threading.Thread(target=self._boucle, name="radar-c4001", daemon=True)
        self._fil.start()

    def arreter(self):
        self._actif = False
        if self._fil is not None:
            self._fil.join(timeout=2)
            self._fil = None
        self._fermer_bus()

    def simuler_presence(self, present: bool):
        """Mode simulation : remplace le radar (boutons d'essai, tests)."""
        self._mettre_a_jour(bool(present))

    def lire_une_fois(self):
        """Une lecture du registre de résultat (appelée par le fil ; utile en test)."""
        if self._bus is None and not self._ouvrir():
            return
        try:
            resultat = self._bus.read_byte_data(self._adresse, REG_RESULTAT)
        except OSError as erreur:            # le radar ne répond pas
            self._signaler_erreur(f"lecture 0x{self._adresse:02X} : {erreur}")
            with self._verrou:
                trop_d_erreurs = self._erreurs >= ERREURS_AVANT_INDISPONIBLE
            if trop_d_erreurs:
                self._fermer_bus()           # on rouvrira le bus au prochain essai
            return
        with self._verrou:
            self._erreurs = 0
            self._disponible = True
            self._derniere_erreur = ""
        self._mettre_a_jour(bool(resultat & 0x01))

    # ================================================================== interne
    def _boucle(self):
        while self._actif:
            if self._bus is None and not self._ouvrir():
                self._attendre(PERIODE_REESSAI_S)
                continue
            self.lire_une_fois()
            self._attendre(self._periode)

    def _attendre(self, duree):
        fin = time.monotonic() + duree
        while self._actif and time.monotonic() < fin:   # permet un arrêt rapide
            time.sleep(min(0.05, duree))

    def _ouvrir(self):
        try:
            self._bus = self._ouvrir_bus(self._numero_bus)
            return True
        except Exception as erreur:          # bus absent, I2C désactivé...
            self._signaler_erreur(f"ouverture du bus I2C {self._numero_bus} : {erreur}")
            return False

    def _signaler_erreur(self, message):
        with self._verrou:
            self._erreurs += 1
            self._derniere_erreur = message
            if self._erreurs >= ERREURS_AVANT_INDISPONIBLE:
                self._disponible = False

    def _mettre_a_jour(self, present):
        with self._verrou:
            change = present != self._present
            self._present = present
        if change and self._rappel is not None:
            try:
                self._rappel(present)
            except Exception as erreur:      # une erreur de l'interface n'arrête pas le radar
                with self._verrou:
                    self._derniere_erreur = f"rappel : {erreur}"

    def _fermer_bus(self):
        if self._bus is not None:
            try:
                self._bus.close()
            except Exception:
                pass
            self._bus = None