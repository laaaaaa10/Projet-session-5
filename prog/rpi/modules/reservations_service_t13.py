"""Garde T13 autour des seules API publiques de GestionReservation (T03).

Installer AVANT la première réservation ; tous les clients T03 passent ensuite
par cette vue. Aucun accès à _reservations, aucune modification de T03.
Le verrou sérialise les appels UI et T13, pas les transactions financières T04.
"""
from threading import RLock


class ReservationsServiceT13:
    def __init__(self, reservation):
        self.reservation = reservation
        self._verrou = RLock()
        self._autorise = False
        self._sessions = {}  # sessions créées VIA cette vue ; valeur = transaction T03 ou None
        self.derniere_raison = ""

    def autoriser_nouvelles(self, autoriser):
        if type(autoriser) is not bool:
            raise ValueError("Autorisation booléenne attendue")
        with self._verrou:
            self._autorise = autoriser

    def reserver_place(self, place, session_id):
        with self._verrou:
            if not self._autorise:
                self.derniere_raison = "Borne hors service"
                return False
            resultat = self.reservation.reserver_place(place, session_id)
            self.derniere_raison = self.reservation.derniere_raison
            if resultat:
                self._sessions[session_id] = None
            return resultat

    def confirmer_depot(self, session_id):
        with self._verrou:
            if not self._autorise:
                self.derniere_raison = "Borne hors service"
                return None
            resultat = self.reservation.confirmer_depot(session_id)
            self.derniere_raison = self.reservation.derniere_raison
            if resultat is not None:
                self._sessions[session_id] = resultat
            return resultat

    def annuler_reservation(self, session_id):
        with self._verrou:
            resultat = self.reservation.annuler_reservation(session_id)
            self.derniere_raison = self.reservation.derniere_raison
            if resultat:
                self._sessions.pop(session_id, None)
            return resultat

    def expiration_reservation(self, session_id):
        with self._verrou:
            self.reservation.expiration_reservation(session_id)
            self._nettoyer()

    def terminer_session(self, session_id):
        with self._verrou:
            self.reservation.terminer_session(session_id)
            self._sessions.pop(session_id, None)

    def mettre_a_jour(self):
        with self._verrou:
            resultat = self.reservation.mettre_a_jour()
            self._nettoyer()
            return resultat

    def _nettoyer(self):
        for session in list(self._sessions):
            if self.reservation.place_de(session) is None:
                del self._sessions[session]

    def obtenir_places(self):
        with self._verrou:
            return {p: dict(v, selectionnable=v["selectionnable"] and self._autorise)
                    for p, v in self.reservation.obtenir_places().items()}

    def temps_restant(self, session_id):
        with self._verrou:
            return self.reservation.temps_restant(session_id)

    def place_de(self, session_id):
        with self._verrou:
            return self.reservation.place_de(session_id)

    def instantane_service(self):
        with self._verrou:
            self._nettoyer()
            return tuple(self._sessions.values())

    def annuler_non_confirmees(self):
        with self._verrou:
            self._nettoyer()
            for session, transaction in list(self._sessions.items()):
                if transaction is None and not self.annuler_reservation(session):
                    raise RuntimeError("Annulation T03 non confirmée")
