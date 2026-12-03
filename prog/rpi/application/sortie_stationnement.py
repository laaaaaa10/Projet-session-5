"""Libération du modèle partagé après le reçu durable T04 et la fin T12.

N'appelle jamais cloturer_sortie(), ne consomme aucun résultat de paiement.
À appeler dans le propriétaire T12. Le journal empêche une ancienne sortie de
libérer une place réutilisée depuis. Une incohérence exige une intervention.
"""
import sqlite3

from api.mecanique_retrait import SortieCloturee
from modules.retrait import EtapeRetrait
from modules.stationnement import EtatPlace, Presence


class LiberationPlace:
    def __init__(self, modele, facturation, journal):
        self.modele, self.facturation = modele, facturation
        self.db = sqlite3.connect(journal)
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("CREATE TABLE IF NOT EXISTS liberations "
                        "(retrait TEXT PRIMARY KEY, transaction_id INTEGER, place INTEGER)")

    def actualiser(self, retrait):
        if retrait.etape != EtapeRetrait.TERMINE:
            return False
        attendu = SortieCloturee(retrait.id_demande, retrait.transaction_id, retrait.place)
        ancienne = self.db.execute("SELECT transaction_id, place FROM liberations WHERE retrait=?",
                                   (attendu.id_retrait,)).fetchone()
        if ancienne is not None:
            if ancienne != (attendu.transaction_id, attendu.place):
                raise RuntimeError("Ancienne libération associée à une autre place/transaction")
            return False
        if not (retrait.place_liberee and retrait.arrivee_sortie and retrait.depart_confirme):
            raise RuntimeError("Sortie sans preuves IR complètes")
        if self.facturation.consulter_sortie(attendu.id_retrait) != attendu:
            raise RuntimeError("Reçu durable T04 absent ou non corrélé")
        with self.modele.verrou:
            if (self.modele.presence(attendu.place) != Presence.ABSENT
                    or self.modele.etat(attendu.place) != EtatPlace.OCCUPEE):
                raise RuntimeError("Libération refusée : place non occupée ou présence non absente")
            # Intention durable avant la mutation mémoire : après une panne dans
            # cet intervalle, réconciliation explicite, jamais libération aveugle.
            with self.db:
                self.db.execute("INSERT INTO liberations VALUES (?, ?, ?)",
                    (attendu.id_retrait, attendu.transaction_id, attendu.place))
            self.modele.changer_etat(attendu.place, EtatPlace.LIBRE)
        return True

    def fermer(self):
        self.db.close()
