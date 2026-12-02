"""
facturation.py - T04 (RPi) : transactions, facturation, paiement et clôture.

Responsabilités (document maître v0.5, T04) :
  - créer un numéro de transaction unique à six chiffres, associé à une place,
    un billet et la carte initiale (appelé par T03 à la confirmation du dépôt) ;
  - suivre les états RESERVATION → STATIONNEMENT → PAIEMENT → RETRAIT → CLOTUREE ;
  - démarrer la facturation UNE seule fois, quand T11 confirme le dépôt par l'IR ;
  - calculer le coût en centimes, par minute commencée, selon un tarif configurable ;
  - figer le montant pendant une fenêtre de paiement de 60 s ; demander à T02 un
    débit intégral sur une seule carte ; après un refus, ouvrir une nouvelle
    tentative sans changer le montant ni prolonger l'échéance ;
  - à l'expiration, annuler et recalculer depuis l'heure de dépôt initiale ;
  - clôturer la transaction une seule fois, après la sortie confirmée par T12 ;
  - conserver transactions et paiements après redémarrage, sans double débit
    ni double clôture.

Contrats remplis (aucun autre module n'a à changer) :
  - api/paiements.py      ModuleT04.actualiser() ; seul consommateur des résultats T02 ;
  - api/retrait.py        InterfaceFacturationRetrait et InterfaceGardePaiementRetrait (T12) ;
  - api/mecanique_retrait.py  InterfaceSortieRetrait (clôture T12) ;
  - T03 : creer_transaction(place, id_uart) ; T11 : demarrer_facturation(numero, horodatage).

Temps : les durées facturées utilisent l'horloge murale (durable après un
redémarrage) ; la fenêtre de 60 s utilise l'horloge monotone du processus
(contrat T12). Une fenêtre ouverte avant un redémarrage n'est jamais reprise :
elle est réconciliée avec le journal T02 puis fermée.

Toutes les méthodes publiques sont protégées par un verrou : T03/T11 (fil de
l'interface) et la borne/T12 (travailleur Qt) peuvent appeler le même objet.
Les appels à T02 restent faits par le fil propriétaire de la borne.

Projet ESA - 243-557 - Automne 2026 - William MacDonald
"""
from dataclasses import asdict
from datetime import datetime
from enum import Enum
from hashlib import sha256
import json
import logging
import math
from pathlib import Path
import secrets
import sqlite3
import threading
import time

from api.mecanique_retrait import SortieCloturee
from api.paiements import DemandePaiement, InterfacePaiement, StatutOperation
from api.retrait import (
    DELAI_PAIEMENT_S, FenetreRetrait, RetraitRefuse, StatutRetrait,
    SuiviRetrait, TransactionRetrait, valider_id_retrait,
)
from modeles.comptes import (
    ResultatOperation, TypeOperation, valider_id_uart, valider_montant,
)

JOURNAL = logging.getLogger("esa.t04")

NOM_BASE = "transactions_t04.sqlite3"
TARIF_DEFAUT_CENTIMES_PAR_MINUTE = 10     # même valeur que l'affichage actuel de T03
NUMERO_MIN, NUMERO_MAX = 100_000, 999_999  # six chiffres, sans zéro initial
NB_PLACES = 14


class EtatTransaction(str, Enum):
    RESERVATION = "RESERVATION"       # créée par T03, billet émis, dépôt non confirmé
    STATIONNEMENT = "STATIONNEMENT"   # dépôt confirmé par l'IR (T11) : facturation en cours
    PAIEMENT = "PAIEMENT"             # montant figé, fenêtre de 60 s ouverte
    RETRAIT = "RETRAIT"               # payé intégralement : restitution par T12
    CLOTUREE = "CLOTUREE"             # sortie confirmée par T12
    ANNULEE = "ANNULEE"               # annulée avant le dépôt
    INCERTAIN = "INCERTAIN"           # débit constaté sans preuve dans le délai : intervention


# États d'une tentative de paiement T02
_A_SOUMETTRE = "A_SOUMETTRE"   # demande non acceptée par T02 (erreur technique) : même ID à reprendre
_EN_ATTENTE = "EN_ATTENTE"     # T02 attend une carte
_PAIE = "PAIE"
_REFUS = "REFUS"
_ANNULEE = "ANNULEE"

_ETATS_ACTIFS = (EtatTransaction.RESERVATION, EtatTransaction.STATIONNEMENT,
                 EtatTransaction.PAIEMENT, EtatTransaction.RETRAIT, EtatTransaction.INCERTAIN)


def _vers_epoch(horodatage):
    """datetime (naïf = heure locale, comme datetime.now() de T11) ou secondes epoch."""
    if isinstance(horodatage, datetime):
        return horodatage.timestamp()
    if type(horodatage) in (int, float) and math.isfinite(horodatage):
        return float(horodatage)
    raise ValueError("Horodatage attendu : datetime ou secondes epoch")


def _resultat_en_json(resultat: ResultatOperation) -> str:
    d = asdict(resultat)
    d["type_operation"] = resultat.type_operation.value
    d["statut"] = resultat.statut.value
    return json.dumps(d)


def _resultat_de_json(texte: str) -> ResultatOperation:
    d = json.loads(texte)
    d["type_operation"] = TypeOperation(d["type_operation"])
    d["statut"] = StatutOperation(d["statut"])
    return ResultatOperation(**d)


class FacturationT04:
    """Module T04 réel. Un seul objet par borne, construit par integration_t04."""

    def __init__(self, paiements: InterfacePaiement, *, dossier=None, chemin_base=None,
                 horloge=time.monotonic, maintenant=time.time):
        """
        paiements   : objet T02 (la Borne) ; T04 est le seul à vider sa file de résultats.
        dossier     : dossier des données (même dossier que comptes.csv) ; ou chemin_base.
        horloge     : temps monotone (fenêtre de 60 s, contrat T12).
        maintenant  : temps mural en secondes epoch (durées facturées, persistance).
        """
        if chemin_base is None:
            if dossier is None:
                raise ValueError("dossier ou chemin_base requis pour la persistance T04")
            chemin_base = Path(dossier) / NOM_BASE
        self.paiements = paiements
        self.horloge = horloge
        self.maintenant = maintenant
        self.chemin_base = Path(chemin_base)
        self.derniere_erreur = ""
        self._verrou = threading.RLock()
        self._courant = None            # id_retrait dont la fenêtre est ouverte dans CE processus
        self._admis = {}                # id_paiement -> instant monotone d'admission du badge
        self._valide = {}               # id_paiement -> fin de l'appel synchrone T02
        self._en_presentation = None    # id_paiement admis par avant_presentation()

        self.chemin_base.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.chemin_base, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA synchronous=FULL")
        with self.db:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS parametres (
                    cle TEXT PRIMARY KEY, valeur TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS transactions (
                    numero INTEGER PRIMARY KEY, place INTEGER NOT NULL, id_uart TEXT,
                    etat TEXT NOT NULL, tarif_centimes INTEGER NOT NULL,
                    cree_utc REAL NOT NULL, depot_utc REAL,
                    paye_utc REAL, montant_paye INTEGER, id_retrait_paye TEXT,
                    cloture_utc REAL, id_retrait_cloture TEXT,
                    message TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS retraits (
                    id_retrait TEXT PRIMARY KEY, numero INTEGER NOT NULL,
                    montant INTEGER NOT NULL, ouverte_a REAL NOT NULL, expire_a REAL NOT NULL,
                    ouverte_utc REAL NOT NULL, statut TEXT NOT NULL,
                    valide_a REAL, paiement TEXT, message TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS tentatives (
                    rang INTEGER PRIMARY KEY AUTOINCREMENT, id_paiement TEXT UNIQUE NOT NULL,
                    id_retrait TEXT NOT NULL, montant INTEGER NOT NULL,
                    cree_utc REAL NOT NULL, statut TEXT NOT NULL, resultat TEXT);
                CREATE TABLE IF NOT EXISTS evenements (
                    rang INTEGER PRIMARY KEY AUTOINCREMENT, utc REAL NOT NULL,
                    numero INTEGER, type TEXT NOT NULL, details TEXT NOT NULL DEFAULT '');
            """)
        self._reprendre_apres_redemarrage()

    # ================================================================== outils
    def fermer(self):
        with self._verrou:
            self.db.close()

    def _evenement(self, numero, type_, details=""):
        self.db.execute("INSERT INTO evenements (utc, numero, type, details) VALUES (?, ?, ?, ?)",
                        (self.maintenant(), numero, type_, details))

    def _transaction(self, numero):
        return self.db.execute("SELECT * FROM transactions WHERE numero=?", (numero,)).fetchone()

    def _retrait(self, id_retrait):
        return self.db.execute("SELECT * FROM retraits WHERE id_retrait=?", (id_retrait,)).fetchone()

    def _tentative_courante(self, id_retrait):
        return self.db.execute("SELECT * FROM tentatives WHERE id_retrait=? ORDER BY rang DESC LIMIT 1",
                               (id_retrait,)).fetchone()

    def _changer_etat(self, numero, etat, message=""):
        self.db.execute("UPDATE transactions SET etat=?, message=? WHERE numero=?",
                        (etat.value, message, numero))

    def _statut_retrait(self, id_retrait, statut, message="", *, valide_a=None, paiement=None):
        self.db.execute("""UPDATE retraits SET statut=?, message=?,
            valide_a=COALESCE(?, valide_a), paiement=COALESCE(?, paiement) WHERE id_retrait=?""",
                        (statut.value, message, valide_a, paiement, id_retrait))

    # ======================================================== tarif (configurable)
    @property
    def tarif_centimes_par_minute(self) -> int:
        with self._verrou:
            ligne = self.db.execute("SELECT valeur FROM parametres WHERE cle='tarif'").fetchone()
            return TARIF_DEFAUT_CENTIMES_PAR_MINUTE if ligne is None else int(ligne["valeur"])

    def definir_tarif(self, centimes_par_minute: int) -> None:
        """S'applique aux NOUVELLES transactions ; une transaction garde le tarif de son billet."""
        valider_montant(centimes_par_minute)
        with self._verrou, self.db:
            self.db.execute("INSERT OR REPLACE INTO parametres VALUES ('tarif', ?)",
                            (str(centimes_par_minute),))
            self._evenement(None, "TARIF", str(centimes_par_minute))

    @staticmethod
    def calculer_montant(duree_s: float, tarif_centimes_par_minute: int) -> int:
        """Centimes, par minute commencée. 0 s = 0 ; 0,001 s à 60 s = 1 minute."""
        duree = round(max(0.0, duree_s), 3)          # millisecondes : évite le bruit flottant
        return math.ceil(duree / 60) * tarif_centimes_par_minute

    # ============================================================ T03 : création
    def creer_transaction(self, place: int, id_uart=None) -> int | None:
        """Crée la transaction du dépôt (confirmation T03). None = dépôt refusé.

        Le numéro est tiré au hasard parmi les six chiffres, jamais réutilisé :
        un numéro de billet ne se devine pas à partir d'un autre.
        """
        if type(place) is not int or not 1 <= place <= NB_PLACES:
            raise ValueError("Place attendue : entier 1 à 14")
        carte = None if id_uart is None else valider_id_uart(id_uart)
        with self._verrou:
            occupee = self.db.execute(
                f"SELECT numero FROM transactions WHERE place=? AND etat IN ({','.join('?' * len(_ETATS_ACTIFS))})",
                (place, *[e.value for e in _ETATS_ACTIFS])).fetchone()
            if occupee is not None:
                self.derniere_erreur = f"Place {place} déjà associée à la transaction {occupee['numero']}"
                return None
            for _ in range(1000):
                numero = NUMERO_MIN + secrets.randbelow(NUMERO_MAX - NUMERO_MIN + 1)
                if self._transaction(numero) is None:
                    break
            else:
                self.derniere_erreur = "Aucun numéro de transaction disponible"
                return None
            with self.db:
                self.db.execute("""INSERT INTO transactions (numero, place, id_uart, etat,
                    tarif_centimes, cree_utc) VALUES (?, ?, ?, ?, ?, ?)""",
                                (numero, place, carte, EtatTransaction.RESERVATION.value,
                                 self.tarif_centimes_par_minute, self.maintenant()))
                self._evenement(numero, "CREATION", f"place {place}")
            self.derniere_erreur = ""
            return numero

    def annuler_transaction(self, numero: int) -> bool:
        """Annule une transaction dont le dépôt n'est pas confirmé (T03/T13)."""
        with self._verrou:
            t = self._transaction(numero)
            if t is None or t["etat"] != EtatTransaction.RESERVATION.value:
                return False
            with self.db:
                self._changer_etat(numero, EtatTransaction.ANNULEE)
                self._evenement(numero, "ANNULATION")
            return True

    # ================================================= T11 : début de facturation
    def demarrer_facturation(self, numero: int, horodatage) -> bool:
        """Appelée par T11 à la confirmation IR du dépôt. True = démarrée maintenant.

        Un second appel ne change rien (False) : la facturation démarre une seule fois.
        """
        depot = _vers_epoch(horodatage)
        with self._verrou:
            t = self._transaction(numero)
            if t is None:
                raise ValueError(f"Transaction inconnue : {numero}")
            if t["depot_utc"] is not None:
                return False
            if t["etat"] != EtatTransaction.RESERVATION.value:
                raise ValueError(f"Transaction {numero} dans l'état {t['etat']}")
            with self.db:
                self.db.execute("UPDATE transactions SET etat=?, depot_utc=? WHERE numero=?",
                                (EtatTransaction.STATIONNEMENT.value, depot, numero))
                self._evenement(numero, "DEBUT_FACTURATION")
            return True

    # Signature attendue par GestionDepot : facturation(transaction_id, horodatage)
    __call__ = demarrer_facturation

    # ==================================================== consultation (T01, T13)
    def etat_transaction(self, numero: int) -> EtatTransaction | None:
        with self._verrou:
            t = self._transaction(numero)
            return None if t is None else EtatTransaction(t["etat"])

    def montant_courant(self, numero: int) -> int | None:
        """Montant si la fenêtre s'ouvrait maintenant ; None si la facturation n'a pas démarré."""
        with self._verrou:
            t = self._transaction(numero)
            if t is None or t["depot_utc"] is None:
                return None
            return self.calculer_montant(self.maintenant() - t["depot_utc"], t["tarif_centimes"])

    def donnees_billet(self, numero: int) -> dict | None:
        """Champs du billet pour T05 : numéro, place, tarif et date de création."""
        with self._verrou:
            t = self._transaction(numero)
            if t is None:
                return None
            return {"transaction_id": t["numero"], "place": t["place"],
                    "tarif_centimes_par_minute": t["tarif_centimes"],
                    "cree_a": datetime.fromtimestamp(t["cree_utc"])}

    def lister_transactions(self) -> list[dict]:
        """Instantané pour la supervision (T13) : une entrée par transaction."""
        with self._verrou:
            return [dict(ligne) for ligne in
                    self.db.execute("SELECT * FROM transactions ORDER BY cree_utc")]

    def lire_evenements(self, depuis_rang: int = 0) -> list[dict]:
        """Journal des événements T04 (création, facturation, paiement, clôture...)."""
        with self._verrou:
            return [dict(ligne) for ligne in
                    self.db.execute("SELECT * FROM evenements WHERE rang>? ORDER BY rang", (depuis_rang,))]

    # ======================================================= T12 : gel et paiement
    def identifier_transaction(self, transaction_id: int) -> TransactionRetrait | None:
        """Lecture seule. None si le numéro est inconnu ou sans véhicule à restituer."""
        with self._verrou:
            t = self._transaction(transaction_id)
            if t is None or t["etat"] in (EtatTransaction.RESERVATION.value,
                                          EtatTransaction.CLOTUREE.value,
                                          EtatTransaction.ANNULEE.value):
                return None
            return TransactionRetrait(t["numero"], t["place"])

    def figer_montant(self, transaction_id: int, id_retrait: str) -> SuiviRetrait:
        """Ouvre la fenêtre de 60 s et demande le paiement. Même ID : même gel."""
        valider_id_retrait(id_retrait)
        TransactionRetrait(transaction_id, 1)        # même validation du numéro que T12
        with self._verrou:
            ancien = self._retrait(id_retrait)
            if ancien is not None:
                if ancien["numero"] != transaction_id:
                    raise RetraitRefuse("ID de retrait réutilisé pour une autre transaction")
                return self.consulter_retrait(id_retrait)
            t = self._transaction(transaction_id)
            if t is None:
                raise RetraitRefuse("Transaction inconnue")
            self.actualiser()
            if self._fenetre_active() is not None:
                raise RetraitRefuse("Un paiement attend déjà une carte")
            t = self._transaction(transaction_id)
            refus = {
                EtatTransaction.RESERVATION.value: "Dépôt non confirmé : facturation non démarrée",
                EtatTransaction.RETRAIT.value: "Transaction déjà payée",
                EtatTransaction.CLOTUREE.value: "Transaction déjà clôturée",
                EtatTransaction.ANNULEE.value: "Transaction annulée",
                EtatTransaction.INCERTAIN.value: "Paiement incertain : intervention requise",
                EtatTransaction.PAIEMENT.value: "Un paiement est déjà en cours pour cette transaction",
            }.get(t["etat"])
            if refus is not None:
                raise RetraitRefuse(refus)
            maintenant = self.maintenant()
            # Recalcul depuis l'heure de dépôt initiale, même après une fenêtre expirée.
            montant = self.calculer_montant(maintenant - t["depot_utc"], t["tarif_centimes"])
            ouverte = self.horloge()
            with self.db:   # intention durable AVANT toute demande à T02
                self.db.execute("""INSERT INTO retraits (id_retrait, numero, montant, ouverte_a,
                    expire_a, ouverte_utc, statut) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                                (id_retrait, transaction_id, montant, ouverte,
                                 ouverte + DELAI_PAIEMENT_S, maintenant, StatutRetrait.ATTENTE.value))
                self._changer_etat(transaction_id, EtatTransaction.PAIEMENT)
                self._evenement(transaction_id, "GEL", f"{id_retrait} : {montant} centimes")
            self._courant = id_retrait
            self._nouvelle_tentative(id_retrait)
            return self._suivi(id_retrait)

    def consulter_retrait(self, id_retrait: str) -> SuiviRetrait:
        """Instantané corrélé, incluant l'expiration. Ne retire aucune notification à T12."""
        with self._verrou:
            if self._retrait(id_retrait) is None:
                raise RetraitRefuse("Retrait inconnu")
            self.actualiser()
            return self._suivi(id_retrait)

    def annuler_retrait(self, id_retrait: str) -> SuiviRetrait:
        """Annule l'attente puis réconcilie le reçu durable T02. Ne rembourse jamais."""
        with self._verrou:
            r = self._retrait(id_retrait)
            if r is None:
                raise RetraitRefuse("Retrait inconnu")
            if r["statut"] in (StatutRetrait.ATTENTE.value, StatutRetrait.INCERTAIN.value):
                try:
                    self._terminer_attente(id_retrait, StatutRetrait.ANNULE)
                except Exception as erreur:
                    with self.db:
                        self._statut_retrait(id_retrait, StatutRetrait.INCERTAIN, str(erreur))
            return self._suivi(id_retrait)

    # ------------------------------------------------- garde RFID (travailleur Qt)
    def avant_presentation(self) -> bool:
        """Appelé AVANT chaque badge. True seulement si la tentative peut être débitée."""
        with self._verrou:
            self.actualiser()
            id_retrait = self._fenetre_active()
            if id_retrait is None:
                return False
            r = self._retrait(id_retrait)
            tentative = self._tentative_courante(id_retrait)
            if (r["statut"] != StatutRetrait.ATTENTE.value or tentative is None
                    or tentative["statut"] != _EN_ATTENTE):
                return False
            instant = self.horloge()
            if instant >= r["expire_a"]:
                self.actualiser()         # échéance : annuler l'attente T02 maintenant
                return False
            self._admis[tentative["id_paiement"]] = instant
            self._en_presentation = tentative["id_paiement"]
            return True

    def apres_presentation(self) -> None:
        """Horodate la fin de l'appel T02 (même sur exception). N'est pas une preuve de paiement."""
        with self._verrou:
            if self._en_presentation is not None:
                self._valide[self._en_presentation] = self.horloge()
                self._en_presentation = None

    # ============================================================ T12 : clôture
    def cloturer_sortie(self, id_retrait: str, transaction_id: int, place: int) -> SortieCloturee:
        """Clôture UNE seule fois après la sortie confirmée par T12. Même ID : même reçu."""
        recu = SortieCloturee(id_retrait, transaction_id, place)     # valide les champs
        with self._verrou:
            t = self._transaction(transaction_id)
            if t is None:
                raise RetraitRefuse("Transaction inconnue")
            if t["id_retrait_cloture"] is not None:
                if (t["id_retrait_cloture"], t["place"]) != (id_retrait, place):
                    raise RetraitRefuse("Transaction déjà clôturée par un autre retrait")
                return recu
            r = self._retrait(id_retrait)
            if r is None or r["numero"] != transaction_id:
                raise RetraitRefuse("Retrait inconnu pour cette transaction")
            if t["place"] != place:
                raise RetraitRefuse("Place différente de celle de la transaction")
            if r["statut"] != StatutRetrait.PAYE.value or t["etat"] != EtatTransaction.RETRAIT.value:
                raise RetraitRefuse("Paiement complet non confirmé : clôture refusée")
            with self.db:
                self.db.execute("""UPDATE transactions SET etat=?, cloture_utc=?,
                    id_retrait_cloture=?, message='' WHERE numero=?""",
                                (EtatTransaction.CLOTUREE.value, self.maintenant(),
                                 id_retrait, transaction_id))
                self._evenement(transaction_id, "CLOTURE", id_retrait)
            return recu

    def consulter_sortie(self, id_retrait: str) -> SortieCloturee | None:
        """Lecture seule, pour la réconciliation explicite de T12."""
        valider_id_retrait(id_retrait)
        with self._verrou:
            t = self.db.execute("SELECT * FROM transactions WHERE id_retrait_cloture=?",
                                (id_retrait,)).fetchone()
            return None if t is None else SortieCloturee(id_retrait, t["numero"], t["place"])

    # ============================================================ boucle borne
    def actualiser(self) -> None:
        """Seul consommateur des résultats T02 ; fait avancer la fenêtre courante. Rapide."""
        with self._verrou:
            try:
                resultats = self.paiements.lire_resultats_paiement()
            except Exception as erreur:
                self.derniere_erreur = f"Lecture des résultats T02 : {erreur}"
                resultats = []
            for resultat in resultats:
                self._noter_resultat(resultat)
            id_retrait = self._fenetre_active()
            if id_retrait is None:
                return
            try:
                self._faire_avancer(id_retrait)
            except Exception as erreur:
                JOURNAL.warning("T04 : %s", erreur)
                with self.db:
                    self._statut_retrait(id_retrait, StatutRetrait.INCERTAIN, str(erreur))

    # ======================================================== mécanique interne
    def _fenetre_active(self):
        """Fenêtre de CE processus dont une attente T02 peut encore être en cours."""
        if self._courant is None:
            return None
        r = self._retrait(self._courant)
        if r is None or r["statut"] not in (StatutRetrait.ATTENTE.value, StatutRetrait.INCERTAIN.value):
            return None
        t = self._tentative_courante(self._courant)
        if r["statut"] == StatutRetrait.INCERTAIN.value and (t is None or t["statut"] == _PAIE):
            return None          # débit constaté hors preuve : état final, intervention
        return self._courant

    def _nouvelle_tentative(self, id_retrait):
        r = self._retrait(id_retrait)
        rang = self.db.execute("SELECT COUNT(*) FROM tentatives WHERE id_retrait=?",
                               (id_retrait,)).fetchone()[0] + 1
        cle = sha256(id_retrait.encode()).hexdigest()[:16]
        id_paiement = f"t04-{r['numero']:06d}-{cle}-{rang}"
        with self.db:   # ID conservé AVANT de soumettre la demande (contrat T02)
            self.db.execute("""INSERT INTO tentatives (id_paiement, id_retrait, montant,
                cree_utc, statut) VALUES (?, ?, ?, ?, ?)""",
                            (id_paiement, id_retrait, r["montant"], self.maintenant(), _A_SOUMETTRE))
            self._statut_retrait(id_retrait, StatutRetrait.ATTENTE)
        self._soumettre(id_paiement, r["montant"], id_retrait)

    def _soumettre(self, id_paiement, montant, id_retrait):
        try:
            self.paiements.demander_paiement(DemandePaiement(id_paiement, montant))
        except Exception as erreur:
            # ErreurStockage, PaiementEnCours... : pas un refus. Reprendre le MÊME ID.
            with self.db:
                self._statut_retrait(id_retrait, StatutRetrait.INCERTAIN,
                                     f"Demande T02 non acceptée : {erreur}")
            return False
        with self.db:
            self.db.execute("UPDATE tentatives SET statut=? WHERE id_paiement=? AND statut=?",
                            (_EN_ATTENTE, id_paiement, _A_SOUMETTRE))
            self._statut_retrait(id_retrait, StatutRetrait.ATTENTE)
        return True

    def _noter_resultat(self, resultat):
        """Persiste un résultat T02 d'une de nos tentatives (une seule fois par ID)."""
        if resultat.type_operation != TypeOperation.PAIEMENT:
            return
        t = self.db.execute("SELECT * FROM tentatives WHERE id_paiement=?",
                            (resultat.id_transaction,)).fetchone()
        if t is None or t["statut"] in (_PAIE, _REFUS):
            return          # inconnu (autre client) ou déjà noté : aucun second effet
        statut = _PAIE if resultat.statut == StatutOperation.PAIE else _REFUS
        with self.db:
            self.db.execute("UPDATE tentatives SET statut=?, resultat=? WHERE id_paiement=?",
                            (statut, _resultat_en_json(resultat), resultat.id_transaction))
            r = self._retrait(t["id_retrait"])
            self._evenement(r["numero"], "PAIEMENT_" + statut,
                            f"{resultat.id_transaction} : {resultat.statut.value}")

    def _reconcilier(self, id_retrait):
        """None : aucun résultat ; True : débit observé (PAYE ou INCERTAIN) ; False : refus."""
        r = self._retrait(id_retrait)
        t = self._tentative_courante(id_retrait)
        if t is None or t["statut"] == _A_SOUMETTRE:
            return None
        resultat = self.paiements.retrouver_resultat_paiement(t["id_paiement"])
        if resultat is None:
            return None
        self._noter_resultat(resultat)
        if resultat.statut != StatutOperation.PAIE:
            return False
        admis, valide = self._admis.get(t["id_paiement"]), self._valide.get(t["id_paiement"])
        with self.db:
            if (resultat.montant_centimes != r["montant"]
                    or admis is None or valide is None
                    or not r["ouverte_a"] <= admis <= valide < r["expire_a"]):
                message = "Débit observé sans validation complète dans le délai : intervention requise"
                self._statut_retrait(id_retrait, StatutRetrait.INCERTAIN, message)
                self._changer_etat(r["numero"], EtatTransaction.INCERTAIN, message)
                self._evenement(r["numero"], "PAIEMENT_INCERTAIN", id_retrait)
            else:
                self._statut_retrait(id_retrait, StatutRetrait.PAYE, valide_a=valide,
                                     paiement=_resultat_en_json(resultat))
                self.db.execute("""UPDATE transactions SET etat=?, paye_utc=?, montant_paye=?,
                    id_retrait_paye=?, message='' WHERE numero=?""",
                                (EtatTransaction.RETRAIT.value, self.maintenant(),
                                 resultat.montant_centimes, id_retrait, r["numero"]))
                self._evenement(r["numero"], "PAYE", f"{id_retrait} : {resultat.montant_centimes} centimes")
        return True       # un débit observé interdit toujours une autre tentative

    def _faire_avancer(self, id_retrait):
        r = self._retrait(id_retrait)
        t = self._tentative_courante(id_retrait)
        echu = self.horloge() >= r["expire_a"]
        if t is not None and t["statut"] == _A_SOUMETTRE:
            if echu:
                self._fermer_fenetre(id_retrait, StatutRetrait.EXPIRE)
            else:
                self._soumettre(t["id_paiement"], t["montant"], id_retrait)   # même ID, même montant
            return
        resultat = self._reconcilier(id_retrait)
        if resultat is True:
            return
        if echu:
            self._terminer_attente(id_retrait, StatutRetrait.EXPIRE)
        elif resultat is False:
            # Refus terminé : NOUVEL ID T02, même montant, même échéance.
            self._nouvelle_tentative(id_retrait)
        elif r["statut"] == StatutRetrait.INCERTAIN.value:
            with self.db:       # l'attente T02 est toujours là : l'incertitude technique est levée
                self._statut_retrait(id_retrait, StatutRetrait.ATTENTE)

    def _terminer_attente(self, id_retrait, statut):
        t = self._tentative_courante(id_retrait)
        if t is not None and t["statut"] == _EN_ATTENTE:
            self.paiements.annuler_paiement(t["id_paiement"])
        # False ne prouve pas l'absence de débit : relire le journal T02.
        if self._reconcilier(id_retrait) is not True:
            self._fermer_fenetre(id_retrait, statut)

    def _fermer_fenetre(self, id_retrait, statut, message=""):
        r = self._retrait(id_retrait)
        with self.db:
            self.db.execute("UPDATE tentatives SET statut=? WHERE id_retrait=? AND statut IN (?, ?)",
                            (_ANNULEE, id_retrait, _EN_ATTENTE, _A_SOUMETTRE))
            self._statut_retrait(id_retrait, statut, message)
            t = self._transaction(r["numero"])
            if t["etat"] == EtatTransaction.PAIEMENT.value:
                self._changer_etat(r["numero"], EtatTransaction.STATIONNEMENT)
            self._evenement(r["numero"], statut.value, id_retrait)
        if self._courant == id_retrait:
            self._courant = None

    def _suivi(self, id_retrait) -> SuiviRetrait:
        r = self._retrait(id_retrait)
        t = self._transaction(r["numero"])
        fenetre = FenetreRetrait(id_retrait, TransactionRetrait(t["numero"], t["place"]),
                                 r["montant"], r["ouverte_a"], r["expire_a"])
        statut = StatutRetrait(r["statut"])
        if statut == StatutRetrait.PAYE:
            return SuiviRetrait(fenetre, statut, _resultat_de_json(r["paiement"]),
                                r["valide_a"], r["message"])
        return SuiviRetrait(fenetre, statut, message=r["message"])

    def _reprendre_apres_redemarrage(self):
        """Ferme les fenêtres d'une exécution précédente, sans reprendre aucun paiement.

        Les attentes T02 sont en mémoire : elles n'existent plus. Le journal T02
        dit si un débit a eu lieu ; sans preuve de validation dans le délai
        (temps monotone perdu), il reste INCERTAIN et bloque tout nouveau débit.
        """
        ouvertes = self.db.execute("SELECT id_retrait FROM retraits WHERE statut IN (?, ?)",
                                   (StatutRetrait.ATTENTE.value, StatutRetrait.INCERTAIN.value)).fetchall()
        for ligne in ouvertes:
            id_retrait = ligne["id_retrait"]
            r = self._retrait(id_retrait)
            t = self._tentative_courante(id_retrait)
            try:
                if t is not None and t["statut"] == _PAIE:
                    continue                       # débit déjà constaté : reste INCERTAIN
                if t is not None and t["statut"] in (_EN_ATTENTE, _A_SOUMETTRE):
                    resultat = self.paiements.retrouver_resultat_paiement(t["id_paiement"])
                    if resultat is not None:
                        self._noter_resultat(resultat)
                        if resultat.statut == StatutOperation.PAIE:
                            message = "Débit constaté avant un redémarrage : intervention requise"
                            with self.db:
                                self._statut_retrait(id_retrait, StatutRetrait.INCERTAIN, message)
                                self._changer_etat(r["numero"], EtatTransaction.INCERTAIN, message)
                                self._evenement(r["numero"], "PAIEMENT_INCERTAIN", id_retrait)
                            continue
                self._fermer_fenetre(id_retrait, StatutRetrait.EXPIRE, "Interrompu par un redémarrage")
            except Exception as erreur:
                JOURNAL.warning("T04 reprise %s : %s", id_retrait, erreur)
                with self.db:
                    self._statut_retrait(id_retrait, StatutRetrait.INCERTAIN,
                                         f"Reprise après redémarrage impossible : {erreur}")
        self._courant = None
